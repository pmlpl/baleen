#!/usr/bin/env python
"""现行生产混合检索评测:queries.csv 正例 → 生产检索链路(pg_trgm + pgvector + RRF)。

    cd backend
    uv run python ..\\eval\\scripts\\retrieval_eval.py [--json] [--report PATH] [--include-negative]
    uv run python ..\\eval\\scripts\\retrieval_eval.py --queries ..\\eval\\queries\\queries_candidates_2026-12-15.csv --candidate --report ...

与 ``ablation.py`` 的分工:

- ``ablation.py``:纯向量单路 + 进程内重切块,回答「切块尺度/嵌入模型本身」的问题;
- 本脚本:**直接调用生产 ``app.service.retrieve.retriever.retrieve``**(与 ``POST /api/search``
  同一条链路),回答「用户现在实际能搜到什么」的问题。不另起服务器、不改业务代码、不写库。

口径:

- 题集 = 默认 ``eval/queries/queries.csv`` 的正例(18 条;``--include-negative`` 才附负例行);
  可用 ``--queries`` 指定其它题集(如候选集);
- ``--candidate``:按候选题集报告口径生成(顶部标注「候选题集·待人工复核·非正式成绩」,
  增加覆盖篇数、按主题分项、未命中清单);不改变检索链路与指标公式;
- 检索深度 ``top_k=10``(生产 API 默认 5,但 R@10/MRR@10 需要 10;链路与参数不变);
- 命中 = (父块笔记标题, heading_path) 命中任一期望配对(多答案按路径面包屑根配对标题;
  路径相等或实际为更深子节,与 ablation 共用 ``_retrieval_common``,2026-12-15 起不允许
  祖先根块反向前缀,2026-12-15 起支持 ``||`` 多答案备选);
- 指标 = R@5 / R@10 / MRR@10 / top1 命中率 + 逐条名次与单条检索耗时(毫秒);
- 结果只打印/写 Markdown,不写数据库。

复现要求:docker compose up -d(db/redis 在跑)、``.env`` 的 ``EMBEDDING_MODEL_PATH``
指向本地 Qwen3-Embedding-0.6B;API 服务不需要启动。
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import statistics
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parents[1]  # eval/
BACKEND_DIR = EVAL_DIR.parent / "backend"
REPO_DIR = BACKEND_DIR.parent
for _p in (str(BACKEND_DIR), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from _retrieval_common import first_hit_rank, summarize_ranks  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.service.embed import EMBEDDING_MODEL  # noqa: E402
from app.service.retrieve.retriever import retrieve  # noqa: E402

QUERIES_CSV = EVAL_DIR / "queries" / "queries.csv"
K_RECALL = (5, 10)
K_MRR = 10
KINDS = ("term", "paraphrase", "cross-section", "long", "short")


def load_queries(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    out = []
    for row in rows:
        titles = [
            t.strip() for t in (row["expected_note_title"] or "").split("||") if t.strip()
        ]
        paths = [
            p.strip() for p in (row["expected_heading_path"] or "").split("||") if p.strip()
        ]
        out.append(
            {
                "qid": row["qid"],
                "query": row["query"],
                "kind": row["kind"],
                "difficulty": row["difficulty"],
                "titles": [t for t in titles if t != "NA"],
                "paths": [p for p in paths if p != "NA"],
                "is_negative": row["kind"] == "negative",
            }
        )
    return out


async def corpus_stats(owner_id: int) -> dict:
    """只读统计当前语料规模(与报告里「81 篇 / 1259 父 / 2022 子」同口径)。"""
    import asyncpg

    dsn = get_settings().database_url.replace("+asyncpg", "")
    conn = await asyncpg.connect(dsn)
    try:
        row = await conn.fetchrow(
            """
            select
              (select count(*) from notes
                 where owner_id = $1 and status = 'active') as notes_active,
              (select count(*) from notes
                 where owner_id = $1 and status = 'archived') as notes_archived,
              (select count(*) from chunks c join notes n on n.id = c.note_id
                 where n.owner_id = $1 and n.status = 'active' and c.is_parent) as parents,
              (select count(*) from chunks c join notes n on n.id = c.note_id
                 where n.owner_id = $1 and n.status = 'active' and not c.is_parent) as children,
              (select count(*) from embeddings e
                 join chunks c on c.id = e.chunk_id
                 join notes n on n.id = c.note_id
                 where n.owner_id = $1 and n.status = 'active' and e.model = $2) as embeddings
            """,
            owner_id,
            EMBEDDING_MODEL,
        )
    finally:
        await conn.close()
    return dict(row) if row else {}


async def note_topics(owner_id: int) -> dict[str, list[str]]:
    """只读取 active 笔记标题 → 标签列表(候选报告按主题分项用)。"""
    import asyncpg

    dsn = get_settings().database_url.replace("+asyncpg", "")
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch(
            "select title, tags from notes "
            "where owner_id = $1 and status = 'active' order by id",
            owner_id,
        )
    finally:
        await conn.close()
    return {row["title"]: list(row["tags"] or []) for row in rows}


async def coverage_stats(queries: list[dict], owner_id: int) -> dict:
    """候选集覆盖:active 笔记标题被 queries 的 expected_note_title 并集覆盖多少篇。"""
    import asyncpg

    dsn = get_settings().database_url.replace("+asyncpg", "")
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch(
            "select title from notes where owner_id = $1 and status = 'active'",
            owner_id,
        )
    finally:
        await conn.close()
    active = {row["title"] for row in rows}
    covered: set[str] = set()
    for q in queries:
        if not q["is_negative"]:
            covered.update(q["titles"])
    return {
        "active": len(active),
        "covered": len(active & covered),
        "uncovered": sorted(active - covered),
    }


def git_info() -> dict:
    def _run(*args: str) -> str:
        try:
            return subprocess.run(
                ["git", *args],
                cwd=REPO_DIR,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            ).stdout.strip()
        except OSError:
            return ""

    status = _run("status", "--porcelain", "--untracked-files=normal")
    return {
        "head": _run("rev-parse", "--short", "HEAD") or "unknown",
        "dirty_files": len([line for line in status.splitlines() if line.strip()]),
    }


def _pct(v: float | int | None) -> str:
    return "—" if v is None else f"{float(v) * 100:.1f}%"


def _ms_list(rows: list[dict]) -> list[float]:
    return [row["elapsed_ms"] for row in rows if row["elapsed_ms"] is not None]


def _latency_summary(rows: list[dict]) -> dict:
    vals = sorted(_ms_list(rows))
    if not vals:
        return {}
    idx = min(len(vals) - 1, int(round(0.95 * (len(vals) - 1))))
    return {
        "median_ms": round(statistics.median(vals), 1),
        "p95_ms": round(vals[idx], 1),
        "min_ms": round(vals[0], 1),
        "max_ms": round(vals[-1], 1),
    }


async def evaluate(
    queries: list[dict],
    *,
    owner_id: int,
    top_k: int,
    topics: dict[str, list[str]] | None = None,
) -> dict:
    positives = [q for q in queries if not q["is_negative"]]
    negatives = [q for q in queries if q["is_negative"]]
    print(f"正例 {len(positives)} 条 / 负例 {len(negatives)} 条;检索深度 top_k={top_k}")

    print("预热检索模型……")
    t0 = time.perf_counter()
    await retrieve("检索模型预热", top_k=1, owner_id=owner_id)
    print(f"  预热完成 {time.perf_counter() - t0:.2f}s")

    rows: list[dict] = []
    for q in positives:
        t0 = time.perf_counter()
        result = await retrieve(q["query"], top_k=top_k, owner_id=owner_id)
        elapsed = (time.perf_counter() - t0) * 1000.0
        ranked = [(h.note_title, h.heading_path or "") for h in result.hits]
        rank = first_hit_rank(ranked, q["titles"], q["paths"])
        top1 = result.hits[0] if result.hits else None
        hit = result.hits[rank - 1] if rank else None
        primary_title = q["titles"][0] if q["titles"] else ""
        tags = (topics or {}).get(primary_title) or []
        rows.append(
            {
                "qid": q["qid"],
                "kind": q["kind"],
                "difficulty": q["difficulty"],
                "topic": tags[0] if tags else "(无标签)",
                "query": q["query"],
                "expected_titles": " || ".join(q["titles"]),
                "expected_paths": " || ".join(q["paths"]),
                "rank": rank,
                "elapsed_ms": round(elapsed, 1),
                "top1_note": top1.note_title if top1 else "",
                "top1_path": top1.heading_path if top1 else "",
                "top1_rrf": top1.rrf_score if top1 else None,
                "hit_note": hit.note_title if hit else "",
                "hit_path": hit.heading_path if hit else "",
                "hits": [
                    {
                        "rank": i,
                        "note_title": h.note_title,
                        "heading_path": h.heading_path,
                        "rrf_score": h.rrf_score,
                        "vector_rank": h.vector_rank,
                        "lexical_rank": h.lexical_rank,
                    }
                    for i, h in enumerate(result.hits, start=1)
                ],
            }
        )
        mark = f"#{rank}" if rank else "未命中"
        print(f"  {q['qid']} {q['kind']:<14} 名次={mark:<5} {elapsed:6.1f}ms")

    neg_rows = []
    for q in negatives:
        t0 = time.perf_counter()
        result = await retrieve(q["query"], top_k=top_k, owner_id=owner_id)
        elapsed = (time.perf_counter() - t0) * 1000.0
        top1 = result.hits[0] if result.hits else None
        neg_rows.append(
            {
                "qid": q["qid"],
                "query": q["query"],
                "elapsed_ms": round(elapsed, 1),
                "top1_note": top1.note_title if top1 else "",
                "top1_path": top1.heading_path if top1 else "",
                "top1_rrf": top1.rrf_score if top1 else None,
            }
        )
        print(f"  {q['qid']} negative top1={top1.note_title[:20] if top1 else '—'}")

    overall = summarize_ranks(
        [row["rank"] for row in rows], k_recall=K_RECALL, k_mrr=K_MRR
    )
    by_kind: dict[str, dict] = {}
    for kind in KINDS:
        subset = [row["rank"] for row in rows if row["kind"] == kind]
        if subset:
            by_kind[kind] = summarize_ranks(subset, k_recall=K_RECALL, k_mrr=K_MRR)
    return {
        "overall": overall,
        "by_kind": by_kind,
        "latency": _latency_summary(rows),
        "per_query": rows,
        "negatives": neg_rows,
    }


def _md_escape(value: object) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ")


def _top1_label(note: str, path: str) -> str:
    if not note:
        return path or "—"
    if not path or path.startswith(note):
        return path or note
    return f"{note} > {path}"


def _expected_label(titles: str, paths: str) -> str:
    """未命中清单里展示期望:路径已含笔记标题根时不再重复拼标题。"""
    title = (titles or "").split(" || ")[0].strip()
    path = (paths or "").split(" || ")[0].strip()
    if title and path and not path.startswith(title):
        return f"{title} > {path}"
    return path or title


def build_report(
    *,
    queries_path: Path,
    owner_id: int,
    top_k: int,
    corpus: dict,
    git: dict,
    result: dict,
    candidate: bool = False,
    coverage: dict | None = None,
) -> str:
    overall = result["overall"]
    latency = result["latency"]
    try:
        shown_queries = queries_path.resolve().relative_to(REPO_DIR).as_posix()
    except ValueError:
        shown_queries = queries_path.as_posix()
    if candidate:
        lines = [
            "# 生产混合检索评测(retrieval_eval)· 候选题集基线",
            "",
            "> ⚠️ **候选题集 · 待人工复核 · 非正式成绩**:题集为代理初拟"
            "(`queries_candidates_2026-12-15.csv`),尚未经主人逐条复核;"
            "不得作为论文正式成绩,也不得与正式题集(`queries.csv`)成绩混排。",
            f"> 生成:{date.today().isoformat()} · 脚本 `eval/scripts/retrieval_eval.py --candidate` · "
            "逐条只读检索,不写库",
            f"> 题集:`{shown_queries}` · 正例 {overall.get('n', 0)} 条 · "
            f"检索深度 top_k={top_k}(报告 R@5/R@10/MRR@10)",
            "> 链路:生产 `retrieve()`(pg_trgm 词法 + pgvector 向量 + RRF k=60 + small-to-big),"
            "与 `POST /api/search` 同一条",
            "",
            "## 环境",
            "",
            "| 项 | 值 |",
            "|---|---|",
            f"| git | `{git['head']}`({'工作树有未提交改动' if git['dirty_files'] else '工作树干净'}"
            f"，{git['dirty_files']} 项) |",
            f"| 嵌入模型 | `{EMBEDDING_MODEL}`(查询侧 `embed_query` 指令感知) |",
            f"| 语料 | active {corpus.get('notes_active', '?')} 篇 / archived "
            f"{corpus.get('notes_archived', '?')} 篇 / 父块 {corpus.get('parents', '?')} / "
            f"子块 {corpus.get('children', '?')} / 当前模型向量 {corpus.get('embeddings', '?')} 条 |",
            f"| owner_id | {owner_id} |",
            "| 题集性质 | **候选(代理初拟·待主人复核·非正式成绩)** |",
            "",
        ]
        if coverage is not None:
            active = coverage.get("active", 0)
            covered = coverage.get("covered", 0)
            rate = covered / active * 100 if active else 0.0
            lines += [
                "## 候选集覆盖",
                "",
                "| 项 | 值 |",
                "|---|---|",
                f"| active 笔记 | {active} 篇 |",
                f"| 题集覆盖笔记(`expected_note_title` 并集) | **{covered}/{active}({rate:.1f}%)** |",
                f"| 正例题量 | {overall.get('n', 0)} 条 |",
                "| 标注状态 | 候选·代理初拟·待主人复核 |",
                "| 负例 | 无(候选集仅正例;负例口径见 `negative_eval.py` 的 25 条) |",
                "",
            ]
            if coverage.get("uncovered"):
                lines.append(
                    "未被覆盖的 active 笔记:"
                    + "、".join(_md_escape(t) for t in coverage["uncovered"])
                )
                lines.append("")
        lines += [
            "## 汇总",
            "",
            "| 指标 | 值 | 分子/分母 |",
            "|---|---|---|",
        ]
    else:
        lines = [
            "# 生产混合检索评测(retrieval_eval)",
            "",
            f"> 生成:{date.today().isoformat()} · 脚本 `eval/scripts/retrieval_eval.py` · "
            f"逐条只读检索,不写库",
            f"> 题集:`{shown_queries}` · 正例 {overall.get('n', 0)} 条 · "
            f"检索深度 top_k={top_k}(报告 R@5/R@10/MRR@10)",
            "> 链路:生产 `retrieve()`(pg_trgm 词法 + pgvector 向量 + RRF k=60 + small-to-big),"
            "与 `POST /api/search` 同一条",
            "",
            "## 环境",
            "",
            "| 项 | 值 |",
            "|---|---|",
            f"| git | `{git['head']}`({'工作树有未提交改动' if git['dirty_files'] else '工作树干净'}"
            f"，{git['dirty_files']} 项) |",
            f"| 嵌入模型 | `{EMBEDDING_MODEL}`(查询侧 `embed_query` 指令感知) |",
            f"| 语料 | active {corpus.get('notes_active', '?')} 篇 / archived "
            f"{corpus.get('notes_archived', '?')} 篇 / 父块 {corpus.get('parents', '?')} / "
            f"子块 {corpus.get('children', '?')} / 当前模型向量 {corpus.get('embeddings', '?')} 条 |",
            f"| owner_id | {owner_id} |",
            "",
            "## 汇总",
            "",
            "| 指标 | 值 | 分子/分母 |",
            "|---|---|---|",
        ]
    n = overall.get("n", 0)
    for key, label in (
        ("recall@5", "R@5"),
        ("recall@10", "R@10"),
        ("mrr@10", "MRR@10"),
        ("top1", "top1 命中率"),
    ):
        value = overall.get(key)
        if key.startswith("recall"):
            k = int(key.split("@", 1)[1])
            num = sum(1 for r in result["per_query"] if r["rank"] and r["rank"] <= k)
            lines.append(f"| {label} | **{_pct(value)}** | {num}/{n} |")
        elif key == "top1":
            num = sum(1 for r in result["per_query"] if r["rank"] == 1)
            lines.append(f"| {label} | **{_pct(value)}** | {num}/{n} |")
        else:
            lines.append(f"| {label} | **{value:.3f}** | — |")
    if latency:
        lines.append(
            f"| 单条检索耗时 | 中位 **{latency['median_ms']}ms** / P95 {latency['p95_ms']}ms | "
            f"{latency['min_ms']}–{latency['max_ms']}ms |"
        )

    if result["by_kind"]:
        lines += ["", "## 按 kind", "", "| kind | n | R@5 | R@10 | MRR@10 |", "|---|---|---|---|---|"]
        for kind in KINDS:
            sub = result["by_kind"].get(kind)
            if not sub:
                continue
            lines.append(
                f"| {kind} | {sub['n']} | {_pct(sub['recall@5'])} | "
                f"{_pct(sub['recall@10'])} | {sub['mrr@10']:.3f} |"
            )

    if candidate:
        by_topic: dict[str, list[int | None]] = {}
        for row in result["per_query"]:
            by_topic.setdefault(row.get("topic") or "(无标签)", []).append(row["rank"])
        lines += [
            "",
            "## 按主题(笔记首个标签;多答案题按首个期望标题)",
            "",
            "| 主题 | n | R@5 | R@10 | MRR@10 |",
            "|---|---|---|---|---|",
        ]
        for topic, ranks in sorted(by_topic.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            sub = summarize_ranks(ranks, k_recall=K_RECALL, k_mrr=K_MRR)
            lines.append(
                f"| {_md_escape(topic)} | {sub['n']} | {_pct(sub['recall@5'])} | "
                f"{_pct(sub['recall@10'])} | {sub['mrr@10']:.3f} |"
            )

    lines += [
        "",
        "## 逐条",
        "",
        "| qid | kind | 名次 | 耗时 | top1 笔记 | top1 小节 | 命中父块 |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in result["per_query"]:
        rank = f"**{row['rank']}**" if row["rank"] else "未命中(top10)"
        lines.append(
            f"| {row['qid']} | {row['kind']} | {rank} | {row['elapsed_ms']}ms | "
            f"{_md_escape(row['top1_note'])} | {_md_escape(row['top1_path'])} | "
            f"{_md_escape(row['hit_path']) or '—'} |"
        )

    if candidate:
        r5_miss = [
            row for row in result["per_query"] if row["rank"] is None or row["rank"] > 5
        ]
        top10_miss = [row for row in result["per_query"] if row["rank"] is None]
        lines += [
            "",
            "## 未命中清单",
            "",
            f"### R@5 未进前 5(共 {len(r5_miss)} 条)",
            "",
        ]
        if r5_miss:
            lines += [
                "| qid | kind | 主题 | 名次 | query | top1 笔记/小节 | 期望笔记/小节(首条) |",
                "|---|---|---|---|---|---|---|",
            ]
            for row in sorted(r5_miss, key=lambda r: (r["rank"] is None, r["rank"] or 99)):
                rank = f"**{row['rank']}**" if row["rank"] else "未命中(top10)"
                exp_label = _expected_label(
                    row.get("expected_titles") or "", row.get("expected_paths") or ""
                )
                lines.append(
                    f"| {row['qid']} | {row['kind']} | {_md_escape(row.get('topic'))} | {rank} | "
                    f"{_md_escape(row['query'])} | "
                    f"{_md_escape(_top1_label(row['top1_note'], row['top1_path']))} | "
                    f"{_md_escape(exp_label)} |"
                )
        else:
            lines.append("(无)")
        lines += [
            "",
            f"### top10 完全未命中(共 {len(top10_miss)} 条)",
            "",
        ]
        if top10_miss:
            lines += [
                "| qid | kind | query | top1 笔记/小节 | 期望笔记/小节(首条) |",
                "|---|---|---|---|---|",
            ]
            for row in top10_miss:
                exp_label = _expected_label(
                    row.get("expected_titles") or "", row.get("expected_paths") or ""
                )
                lines.append(
                    f"| {row['qid']} | {row['kind']} | {_md_escape(row['query'])} | "
                    f"{_md_escape(_top1_label(row['top1_note'], row['top1_path']))} | "
                    f"{_md_escape(exp_label)} |"
                )
        else:
            lines.append("(无)")

    if result["negatives"]:
        lines += [
            "",
            "## 负例(仅诊断,不判 PASS/FAIL)",
            "",
            "纯检索总会返回 top-k,负例是否算「瞎答」由问答闸/LLM 判据决定(见 negative_eval.py)。"
            "这里只记录 top1 供对照。",
            "",
            "| qid | top1 笔记 | top1 小节 | rrf | 耗时 |",
            "|---|---|---|---|---|",
        ]
        for row in result["negatives"]:
            rrf = f"{row['top1_rrf']:.6f}" if row["top1_rrf"] is not None else "—"
            lines.append(
                f"| {row['qid']} | {_md_escape(row['top1_note'])} | "
                f"{_md_escape(row['top1_path'])} | {rrf} | {row['elapsed_ms']}ms |"
            )

    if candidate:
        lines += [
            "",
            "## 口径说明(不可混用)",
            "",
            "- 本报告是**候选题集**基线:候选题为代理初拟,未经主人逐条复核,"
            "**不是论文正式成绩**;复核转正后以正式题集 `queries.csv` 重跑为准。",
            "- 正式题集(18 正例、多答案口径)现行生产混合检索成绩见 "
            "`eval/runs/retrieval_eval_2026-12-15_multigold.md`;与本报告不可混排对比。",
            "- 历史 94.4%(bge 15 篇纯向量)与 63.2%(Qwen3 换装 spike 19 题)同样不可与"
            "本报告或正式成绩混排。",
            "",
            "## 已知局限",
            "",
            "- **候选未经人工复核**:期望小节与多答案备选均为代理按库内正文初判;"
            "主人复核可能判「勉强/不对」或改锚小节,指标会随之变化。",
            "- **覆盖含残留占位题**:81/81 的机械覆盖包含 8 条测试残留/探针/冒烟占位候选"
            "(#27、#70、#14805、#14807–#14811;note 列已标「建议清出/复核清出」);若清出语料,"
            "应从候选集移除对应题并重算覆盖与指标。",
            "- **按主题取首个标签**:多标签笔记(如工程架构+AI)只按第一个标签归类,"
            "主题分项各行之和等于题量而非笔记篇数。",
            "- **题量与标注粒度**:94 条候选均为正例,无候选负例;多答案题共用一条题,"
            "不是每篇笔记各自一条。",
            "- **无 Precision@k / nDCG**:只有 R@k / MRR / top1;不能据此评估「不该答」。",
            "- **检索深度**:top_k=10 是为 R@10/MRR@10;生产 API 默认 top_k=5,链路/参数不变。",
            "- **耗时**:单次实测,含数据库往返与模型推理;受 DB/GPU 状态影响,不是压力测试。",
            "",
            "## 复现",
            "",
            "```powershell",
            "cd backend",
            "uv run python ..\\eval\\scripts\\check_query_candidates.py",
            "uv run python ..\\eval\\scripts\\retrieval_eval.py --queries ..\\eval\\queries\\"
            "queries_candidates_2026-12-15.csv --candidate --json "
            "--report ..\\eval\\runs\\retrieval_candidates_eval_2026-12-15.md",
            "```",
            "",
            "要求:docker compose 的 db/redis 在跑;`.env` 的 `EMBEDDING_MODEL_PATH` 指向本地 "
            "Qwen3-Embedding-0.6B;API 服务不需要启动。",
            "",
        ]
        return "\n".join(lines)

    lines += [
        "",
        "## 与历史数字的关系(不可直接比较)",
        "",
        "| 数字 | 当时口径 | 为什么不能与本次直比 |",
        "|---|---|---|",
        "| 300 档 R@5 94.4%(17/18),`eval/analysis/ablation.md` §12 | 2026-10-31,bge-large-zh-v1.5,"
        "15 篇 / 225 父块 / 358 子块,纯向量,20 query(18 正例 + 2 负例) | 模型、语料规模、题集都不同;"
        "本次是 Qwen3 现行 81 篇 + 混合检索 |",
        "| 中文 R@5 63.2%(19 题),`eval/runs/embed_model_switch_2026-11-29.md` | 2026-11-29 换装 spike,"
        "1752 子块 / 1099 父块,中文 19 条,纯向量 | 语料/题集不同,且当时 q08/q18 陈旧标签未修;"
        "**不是现行生产成绩** |",
        "| 单答案口径 88.9%(16/18),R@10 94.4%,MRR 0.586,top1 44.4%,"
        "`eval/runs/retrieval_eval_2026-12-15.md` | 2026-12-15 同一 18 题,多答案扩展**之前** | "
        "多答案扩展(q06/q07/q09/q10/q13/q16/q17/q18)后为本次报告值;差异来自标注口径,不是检索链路变化 |",
        "",
        "**引用口径**:现行生产混合检索成绩 = 本报告(多答案口径),2026-12-15,81 篇,18 条正例,"
        "Qwen3-Embedding-0.6B。历史 94.4% 必须标「bge 时代 15 篇纯向量」,63.2% 必须标"
        "「换装 spike 19 题」。",
        "",
        "## 已知局限",
        "",
        "- **样本小**:18 条正例,1 条 = 5.6 个百分点;R@5 的 95% 区间很宽(本脚本未计算)。",
        "- **覆盖仍窄**:18 条正式正例以 7 篇原题笔记为主,多答案扩展另引用 #6002/#433/#6006 三篇,"
        "期望标题并集覆盖 10/81 篇;全库 81 篇覆盖的候选基线见 "
        "`eval/runs/retrieval_candidates_eval_2026-12-15.md`(待主人复核·非正式成绩)。",
        "- **多答案口径**:2026-12-15 起同一问题的多篇/多节可接受答案全部列入"
        "(`expected_note_title`/`expected_heading_path` 用 `||`,按路径面包屑根配对标题);"
        "口径与历史单答案成绩不可直接比较;备选是否成立仍待主人复核。",
        "- **无 Precision@k / nDCG**:只有 R@k / MRR / top1;负例只附 q20 top1 诊断,"
        "不能据此评估「不该答」(由 negative_eval.py 负责)。",
        "- **检索深度**:top_k=10 是为 R@10/MRR@10;生产 API 默认 top_k=5,链路/参数不变。",
        "- **耗时**:单次实测,含数据库往返与模型推理;受 DB/GPU 状态影响,不是压力测试。",
        "",
        "## 复现",
        "",
        "```powershell",
        "cd backend",
        "uv run python ..\\eval\\scripts\\retrieval_eval.py --json",
        "```",
        "",
        "要求:docker compose 的 db/redis 在跑;`.env` 的 `EMBEDDING_MODEL_PATH` 指向本地 "
        "Qwen3-Embedding-0.6B;API 服务不需要启动。",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="生产混合检索评测(与 /api/search 同链路)")
    ap.add_argument("--queries", default=str(QUERIES_CSV), help="query 集 CSV 路径")
    ap.add_argument("--owner-id", type=int, default=1, help="租户 owner_id(默认 1)")
    ap.add_argument("--top-k", type=int, default=10, help="检索深度(默认 10,R@10/MRR@10 需要)")
    ap.add_argument("--include-negative", action="store_true", help="附带 kind=negative 的 top1 诊断")
    ap.add_argument(
        "--candidate",
        action="store_true",
        help="按候选题集报告口径输出(顶部非正式成绩警示+覆盖篇数+按主题+未命中清单)",
    )
    ap.add_argument("--json", action="store_true", help="额外把结构化结果打到 stdout")
    ap.add_argument("--report", default=None, help="把 Markdown 报告写到该路径")
    args = ap.parse_args()

    queries_path = Path(args.queries)
    all_queries = load_queries(queries_path)
    queries = all_queries
    if not args.include_negative:
        queries = [q for q in queries if not q["is_negative"]]
    if not any(not q["is_negative"] for q in queries):
        print("[error] 题集里没有正例")
        return 1

    corpus = asyncio.run(corpus_stats(args.owner_id))
    topics = asyncio.run(note_topics(args.owner_id)) if args.candidate else None
    coverage = asyncio.run(coverage_stats(all_queries, args.owner_id)) if args.candidate else None
    result = asyncio.run(
        evaluate(queries, owner_id=args.owner_id, top_k=args.top_k, topics=topics)
    )
    git = git_info()

    print("\n" + "=" * 72)
    overall = result["overall"]
    print(
        f"R@5={_pct(overall.get('recall@5'))}  R@10={_pct(overall.get('recall@10'))}  "
        f"MRR@10={overall.get('mrr@10', 0):.3f}  top1={_pct(overall.get('top1'))}  "
        f"n={overall.get('n')}"
    )
    lat = result["latency"]
    if lat:
        print(f"耗时:中位 {lat['median_ms']}ms / P95 {lat['p95_ms']}ms")
    print("=" * 72)

    report = build_report(
        queries_path=queries_path,
        owner_id=args.owner_id,
        top_k=args.top_k,
        corpus=corpus,
        git=git,
        result=result,
        candidate=args.candidate,
        coverage=coverage,
    )
    if args.report:
        out = Path(args.report)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report, encoding="utf-8", newline="\n")
        print(f"[ok] 报告已写:{out}")

    if args.json:
        payload = {
            "generated_at": date.today().isoformat(),
            "git": git,
            "model": EMBEDDING_MODEL,
            "corpus": corpus,
            "queries": str(queries_path),
            "candidate": args.candidate,
            "coverage": coverage,
            "top_k": args.top_k,
            **result,
        }
        print("\nJSON-BEGIN")
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        print("JSON-END")
    return 0


if __name__ == "__main__":
    sys.exit(main())
