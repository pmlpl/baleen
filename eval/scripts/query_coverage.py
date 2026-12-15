#!/usr/bin/env python
"""查询集覆盖率审计:当前 queries.csv 覆盖了全库多少篇 active 笔记、空白在哪。

    cd backend
    uv run python ..\\eval\\scripts\\query_coverage.py --report ..\\eval\\analysis\\retrieval_coverage_2026-12-15.md

只读数据库(notes/sources),不调用嵌入模型、不写库。输出:

- 总览:active 笔记数 / 被题集覆盖数 / 覆盖率;
- 标签覆盖矩阵:每个 tags 主题下总篇数、已覆盖、未覆盖(一篇多标签会重复计数);
- 未覆盖清单:按首个标签分组,含 id / 标题 / 质量 / 来源文件;
- 扩题候选:每个主题按 quality + id 挑前几篇**供人工出题**(不是标注,不写回 queries.csv);
- 英文标题候选:跨语言检索题面的潜在素材。

**不编造人工标注**:本脚本只做统计与候选提示,期望小节仍需人工打开笔记确认。
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = EVAL_DIR.parent / "backend"

for _p in (str(BACKEND_DIR),):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from app.core.config import get_settings  # noqa: E402

QUERIES_CSV = EVAL_DIR / "queries" / "queries.csv"
PROBE_HINTS = ("临时探针", "probe_", "smoke", "解析选型测试")
QUALITY_ORDER = {"core": 0, "normal": 1, "reference": 2, "junk": 3, None: 4}


def load_expected_titles(path: Path) -> dict[str, list[str]]:
    """期望笔记标题 → 引用它的 qid 列表。"""
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    out: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        if row["kind"] == "negative":
            continue
        for title in (row["expected_note_title"] or "").split("||"):
            title = title.strip()
            if title and title != "NA":
                out[title].append(row["qid"])
    return dict(out)


async def load_notes(owner_id: int) -> list[dict]:
    import asyncpg

    dsn = get_settings().database_url.replace("+asyncpg", "")
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch(
            """
            select n.id, n.title, n.tags, n.quality, n.created_at,
                   s.filename, s.ext
            from notes n
            left join sources s on s.id = n.source_id
            where n.owner_id = $1 and n.status = 'active'
            order by n.id
            """,
            owner_id,
        )
        archived = await conn.fetchval(
            "select count(*) from notes where owner_id = $1 and status = 'archived'", owner_id
        )
    finally:
        await conn.close()
    notes = [dict(row) for row in rows]
    for note in notes:
        note["tags"] = list(note["tags"] or [])
    return notes, int(archived or 0)


def is_probe(note: dict) -> bool:
    text = f"{note['title']} {note['filename'] or ''}".lower()
    return any(h.lower() in text for h in PROBE_HINTS)


def is_english_title(note: dict) -> bool:
    title = note["title"]
    letters = [c for c in title if c.isalpha()]
    if not letters:
        return False
    ascii_letters = sum(1 for c in letters if c.isascii())
    return ascii_letters / len(letters) > 0.6


def _md_escape(s: object) -> str:
    return str(s if s is not None else "").replace("|", "\\|")


def build_report(
    *, owner_id: int, notes: list[dict], archived: int, expected: dict[str, list[str]]
) -> str:
    covered = [n for n in notes if n["title"] in expected]
    uncovered = [n for n in notes if n["title"] not in expected]
    total = len(notes)
    rate = len(covered) / total if total else 0.0

    tag_total: Counter[str] = Counter()
    tag_covered: Counter[str] = Counter()
    for note in notes:
        for tag in note["tags"]:
            tag_total[tag] += 1
            if note["title"] in expected:
                tag_covered[tag] += 1
    untagged = [n for n in notes if not n["tags"]]
    untagged_covered = [n for n in untagged if n["title"] in expected]

    lines = [
        "# 检索题集覆盖率审计(2026-12-15)",
        "",
        "> 只读审计,不改题集、不写库。脚本:`eval/scripts/query_coverage.py`。",
        "> **没有编造人工标注**:下面的「扩题候选」只是按标签/质量列出的待人工出题素材,"
        "期望小节必须打开笔记逐字确认后才可写进 `queries.csv`。",
        "",
        "## 口径",
        "",
        f"- 语料:`owner_id={owner_id}` 的 active 笔记(archived {archived} 篇不计);",
        "- 覆盖判定:正例 `expected_note_title` 与笔记标题**逐字相等**(题集支持 `||` 多标题);",
        f"- 题集:`eval/queries/queries.csv`({len(expected)} 个不同期望标题,18 条正例);",
        "- 未覆盖 ≠ 该笔记没被检索到过:只表示没有专门为它写的评测题。",
        "",
        "## 总览",
        "",
        "| 项 | 值 |",
        "|---|---|",
        f"| active 笔记 | **{total}** 篇 |",
        f"| 被题集覆盖 | **{len(covered)}** 篇({rate * 100:.1f}%) |",
        f"| 未覆盖 | **{len(uncovered)}** 篇 |",
        f"| 未打标签笔记 | {len(untagged)} 篇(其中已覆盖 {len(untagged_covered)} 篇) |",
        "",
        "已覆盖的笔记:",
        "",
        "| id | 标题 | qid |",
        "|---|---|---|",
    ]
    for note in covered:
        lines.append(
            f"| {note['id']} | {_md_escape(note['title'])} | "
            f"{', '.join(expected.get(note['title'], []))} |"
        )

    lines += [
        "",
        "## 标签覆盖矩阵",
        "",
        "一篇笔记可有多个标签,所以各行之和 > 总篇数。",
        "",
        "| 标签 | active 篇数 | 已覆盖 | 未覆盖 | 覆盖率 |",
        "|---|---|---|---|---|",
    ]
    for tag, count in tag_total.most_common():
        cov = tag_covered[tag]
        lines.append(
            f"| {_md_escape(tag)} | {count} | {cov} | {count - cov} | {cov / count * 100:.1f}% |"
        )
    lines.append(
        f"| (无标签) | {len(untagged)} | {len(untagged_covered)} | "
        f"{len(untagged) - len(untagged_covered)} | "
        f"{(len(untagged_covered) / len(untagged) * 100) if untagged else 0:.1f}% |"
    )

    by_source: dict[str, list[dict]] = defaultdict(list)
    for note in notes:
        if note["filename"]:
            by_source[note["filename"]].append(note)
    dup_sources = {src: rows for src, rows in by_source.items() if len(rows) > 1}

    lines += [
        "",
        "## 同源多笔记(标注口径风险)",
        "",
        "同一个原始文件生成了多篇笔记:写题时若只认其中一篇,另一篇答对也会被记成未命中。",
        "",
        "| 来源文件 | 笔记 id / 标题 |",
        "|---|---|",
    ]
    for src, rows in sorted(dup_sources.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        shown = src if len(src) <= 60 else src[:57] + "…"
        items = "；".join(f"#{n['id']} {n['title']}" for n in rows)
        lines.append(f"| {_md_escape(shown)} | {_md_escape(items)} |")
    if not dup_sources:
        lines.append("| (无) | — |")

    lines += [
        "",
        "## 未覆盖清单(按首个标签分组)",
        "",
        "多标签笔记只在首个标签下出现一次;完整标签见括号。",
        "",
    ]
    groups: dict[str, list[dict]] = defaultdict(list)
    for note in uncovered:
        groups[note["tags"][0] if note["tags"] else "(无标签)"].append(note)
    for tag in sorted(groups, key=lambda t: (-len(groups[t]), t)):
        rows = groups[tag]
        lines += [
            f"### {tag}({len(rows)} 篇)",
            "",
            "| id | 标题 | 标签 | 质量 | 来源文件 |",
            "|---|---|---|---|---|",
        ]
        for note in rows:
            tags = "、".join(note["tags"]) or "—"
            lines.append(
                f"| {note['id']} | {_md_escape(note['title'])} | {_md_escape(tags)} | "
                f"{note['quality'] or '—'} | {_md_escape(note['filename'])} |"
            )
        lines.append("")

    lines += [
        "## 扩题候选(供人工出题,不是标注)",
        "",
        "每个主题取 `quality` 为 core/normal 的前 5 篇(排除明显的测试/探针残留);"
        "**期望小节需人工逐字核对后另开标注批,本批不改 queries.csv**。",
        "",
        "| 标签 | 候选 id | 标题 | 质量 |",
        "|---|---|---|---|",
    ]
    for tag in [t for t, _ in tag_total.most_common() if t != "(无标签)"]:
        pool = [
            n
            for n in uncovered
            if tag in n["tags"] and not is_probe(n) and n["quality"] in ("core", "normal")
        ]
        pool.sort(key=lambda n: (QUALITY_ORDER.get(n["quality"], 9), n["id"]))
        for note in pool[:5]:
            lines.append(
                f"| {_md_escape(tag)} | {note['id']} | {_md_escape(note['title'])} | "
                f"{note['quality']} |"
            )

    english = [n for n in uncovered if is_english_title(n) and not is_probe(n)]
    if english:
        lines += [
            "",
            "### 英文/跨语言候选(中文题面问英文笔记,验证跨语言召回)",
            "",
            "| id | 标题 | 标签 | 质量 |",
            "|---|---|---|---|",
        ]
        for note in english[:10]:
            lines.append(
                f"| {note['id']} | {_md_escape(note['title'])} | "
                f"{_md_escape('、'.join(note['tags']) or '—')} | {note['quality'] or '—'} |"
            )

    lines += [
        "",
        "## 审计建议",
        "",
        f"1. **样本量**:{len(covered)}/{total} = {rate * 100:.1f}% 的笔记覆盖、18 条正例,"
        "论文里单条 query 就是 5.6 个百分点;扩题优先补**未覆盖标签**与低覆盖主题,"
        "而不是继续在 7 篇旧笔记上加题。",
        "2. **多篇同主题是真实风险**:全库存在同主题多笔记(闭包 ×2: #156/#6002、"
        "深拷贝/JSON ×2: #158/#6006、Git ×2: #5670/#8462、Kubernetes ×2: #13885/#14546、"
        "财富自由 ×3: #3605/#6096/#7082)。单相关标注会把「另一篇笔记其实答对了」"
        "记成未命中;扩题时应先决定「是否允许多篇可接受答案」,再写期望。",
        "3. **测试/探针残留**:标题含「临时探针」「probe」「smoke」的笔记不应作为出题素材,"
        "也不应进入正式评测语料(本报告只在候选里排除,未删库)。",
        "4. **负例**:queries.csv 只有 q20 一条内嵌负例,题集扩容时同步补 negative_queries.csv"
        "(设计方法见 `eval/runs/negative_queries_design_2026-11-23.md`)。",
        "5. **跨语言**:英文笔记(如 ComfyUI Workflows / Contributing to pi)是现成的跨语言题素材,"
        "但答案标注要按英文原文小节写,不能只写笔记标题。",
        "",
        "## 复现",
        "",
        "```powershell",
        "cd backend",
        "uv run python ..\\eval\\scripts\\query_coverage.py --report ..\\eval\\analysis\\"
        "retrieval_coverage_2026-12-15.md",
        "```",
        "",
        f"> 生成日期:{date.today().isoformat()} · 只读数据库 · 不调用嵌入模型",
        "",
    ]
    return "\n".join(lines)


async def main_async(args: argparse.Namespace) -> int:
    expected = load_expected_titles(Path(args.queries))
    notes, archived = await load_notes(args.owner_id)
    if not notes:
        print("[error] 库里没有 active 笔记")
        return 1
    report = build_report(
        owner_id=args.owner_id, notes=notes, archived=archived, expected=expected
    )
    covered = sum(1 for n in notes if n["title"] in expected)
    print(
        f"active {len(notes)} 篇 / 覆盖 {covered} 篇({covered / len(notes) * 100:.1f}%) / "
        f"未覆盖 {len(notes) - covered} 篇"
    )
    if args.report:
        out = Path(args.report)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report, encoding="utf-8", newline="\n")
        print(f"[ok] 报告已写:{out}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="查询集覆盖率审计(只读)")
    ap.add_argument("--queries", default=str(QUERIES_CSV), help="query 集 CSV 路径")
    ap.add_argument("--owner-id", type=int, default=1, help="租户 owner_id(默认 1)")
    ap.add_argument("--report", default=None, help="Markdown 报告输出路径")
    return asyncio.run(main_async(ap.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
