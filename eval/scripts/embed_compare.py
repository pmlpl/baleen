"""嵌入模型对比 spike(2026-11-29 换装拍板依据;基线 bge-zh-v1.5 已删,重跑需重下并改 MODELS 路径)。

离线口径,与 eval/scripts/ablation.py 的指标语义对齐:
- 语料=全库子块(is_parent=false,active 笔记),子块余弦降序折成父块(TOP_CHILD=80);
- 命中=父块 note_title ∈ 期望标题 且 heading_path 过 path_hit(去空白,相等或实际更深子节;
  2026-12-15 起与 ablation 共用 `_retrieval_common.path_hit`,不再允许祖先块反向前缀。
  历史报告生成时是双向前缀口径,重跑个别名次可能变化);
- R@5/R@10(标题+路径双匹配)+ MRR@10;纯中文 19 条来自 queries/queries.csv;
- 跨语言组 3 条新造(中文问英文笔记 12540「ComfyUI Workflows」),口径=笔记级命中(只对标题)。

跑法: cd backend && uv run python tmp/eval_embed_models.py
输出: tmp/eval_embed_models_report.md + 逐模型 stdout。GPU 逐模型加载,跑完即卸。
"""

from __future__ import annotations

import csv
import gc
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, ".")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _retrieval_common import norm_path, path_hit  # noqa: E402

TOP_CHILD = 80  # 与 ablation.py 同口径

MODELS = [
    (
        "bge-zh-v1.5(现役)",
        r"C:\Users\MOM\Desktop\学习项目\智能笔记库\models\bge-large-zh-v1.5",
        False,
    ),
    (
        "Qwen3-Embedding-0.6B",
        r"C:\Users\MOM\Desktop\学习项目\智能笔记库\models\Qwen3-Embedding-0.6B",
        True,
    ),
    ("bge-m3", r"C:\Users\MOM\Desktop\学习项目\智能笔记库\models\bge-m3", False),
]

QUERIES_CSV = Path("../eval/queries/queries.csv")
REPORT = Path("../eval/runs/embed_model_switch_report.md")

# 跨语言组:中文问英文笔记(note 12540),笔记级命中(只对标题)
XL_QUERIES = [
    ("x1", "ComfyUI 工作流仓库是干什么的？项目定位是什么", "ComfyUI Workflows"),
    ("x2", "怎么把生成的图片放大提清晰度", "ComfyUI Workflows"),
    ("x3", "文生图的流程归在哪个分类里", "ComfyUI Workflows"),
]


def norm_path(s: str | None) -> str:
    return re.sub(r"\s+", "", s or "")


def path_hit(actual: str | None, expected: str) -> bool:
    a, e = norm_path(actual), norm_path(expected)
    if not a or not e:
        return False
    return a == e or a.startswith(e + ">") or e.startswith(a + ">")


def load_corpus():
    """全库子块+父块(与 ablation 同构)。返回 parents, children。"""
    import asyncio
    import os

    import asyncpg
    from dotenv import load_dotenv

    load_dotenv("../.env")

    async def fetch():
        conn = await asyncpg.connect(
            os.environ["DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://")
        )
        rows = await conn.fetch(
            """
            SELECT c.id AS child_id, c.text AS child_text,
                   p.id AS parent_id, p.heading_path,
                   n.title AS note_title
            FROM chunks c
            JOIN chunks p ON c.parent_id = p.id
            JOIN notes n ON p.note_id = n.id
            WHERE c.is_parent = false AND n.status = 'active'
            """
        )
        await conn.close()
        return rows

    rows = asyncio.run(fetch())
    parents: list[dict] = []
    pidx_by_id: dict[int, int] = {}
    children: list[dict] = []
    for r in rows:
        pid = r["parent_id"]
        if pid not in pidx_by_id:
            pidx_by_id[pid] = len(parents)
            parents.append({"note_title": r["note_title"], "heading_path": r["heading_path"]})
        children.append(
            {
                "text": r["child_text"],
                "parent_idx": pidx_by_id[pid],
            }
        )
    return parents, children


def load_queries() -> list[dict]:
    out = []
    with open(QUERIES_CSV, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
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
                    "titles": titles,
                    "paths": paths,
                    "xl": False,
                }
            )
    for qid, q, title in XL_QUERIES:
        out.append({"qid": qid, "query": q, "titles": [title], "paths": [], "xl": True})
    return out


def main() -> None:
    from sentence_transformers import SentenceTransformer

    t0 = time.time()
    parents, children = load_corpus()
    queries = load_queries()
    child_texts = [c["text"] for c in children]
    query_texts = [q["query"] for q in queries]
    print(
        f"语料 子块 {len(children)}/父块 {len(parents)};查询 {len(queries)} 条(含跨语言 {sum(q['xl'] for q in queries)});加载 {time.time() - t0:.0f}s"
    )

    import torch

    results: dict[str, list[dict]] = {}
    timings: dict[str, float] = {}
    for name, path, is_qwen in MODELS:
        print(f"\n=== {name}")
        t0 = time.time()
        model = SentenceTransformer(path, device="cuda")
        print(f"加载 {time.time() - t0:.0f}s")
        t0 = time.time()
        corpus_mat = model.encode(
            child_texts, batch_size=64, normalize_embeddings=True, show_progress_bar=False
        )
        enc_kw = {"prompt_name": "query"} if is_qwen else {}
        query_mat = model.encode(
            query_texts, normalize_embeddings=True, show_progress_bar=False, **enc_kw
        )
        timings[name] = time.time() - t0
        print(f"嵌入 语料{corpus_mat.shape}+查询 {timings[name]:.0f}s")

        per_query = []
        for qi, q in enumerate(queries):
            scores = corpus_mat @ query_mat[qi]
            order = np.argsort(-scores)[:TOP_CHILD]
            seen: set[int] = set()
            ranked: list[int] = []
            for ci in order:
                pidx = children[int(ci)]["parent_idx"]
                if pidx in seen:
                    continue
                seen.add(pidx)
                ranked.append(pidx)
            hit_rank = None
            for rank, pidx in enumerate(ranked, start=1):
                parent = parents[pidx]
                if parent["note_title"] not in q["titles"]:
                    continue
                if q["xl"] or any(path_hit(parent["heading_path"], e) for e in q["paths"]):
                    hit_rank = rank
                    break
            per_query.append(
                {
                    "qid": q["qid"],
                    "xl": q["xl"],
                    "hit_rank": hit_rank,
                    "top1": parents[ranked[0]]["note_title"] if ranked else "",
                }
            )
        results[name] = per_query
        del model, corpus_mat, query_mat
        gc.collect()
        torch.cuda.empty_cache()
        print(f"已卸载 {name}")

    # 汇总
    lines = [
        "# 嵌入模型对比 spike(2026-11-29)",
        "",
        f"语料 子块 {len(children)}/父块 {len(parents)};中文查询 {sum(1 for q in queries if not q['xl'])} 条(标题+路径双匹配,R@5/R@10/MRR@10);跨语言 {sum(q['xl'] for q in queries)} 条(笔记级,中文问英文笔记 12540)",
        "",
    ]
    lines.append(
        "| 模型 | 中文 R@5 | 中文 R@10 | 中文 MRR@10 | 跨语言 R@5 | 跨语言 R@10 | 嵌入耗时 |"
    )
    lines.append("|---|---|---|---|---|---|---|")
    for name in results:
        zh = [r for r in results[name] if not r["xl"]]
        xl = [r for r in results[name] if r["xl"]]
        r5 = sum(1 for r in zh if r["hit_rank"] and r["hit_rank"] <= 5) / max(len(zh), 1)
        r10 = sum(1 for r in zh if r["hit_rank"] and r["hit_rank"] <= 10) / max(len(zh), 1)
        mrr = sum(1.0 / r["hit_rank"] for r in zh if r["hit_rank"] and r["hit_rank"] <= 10) / max(
            len(zh), 1
        )
        xr5 = sum(1 for r in xl if r["hit_rank"] and r["hit_rank"] <= 5) / max(len(xl), 1)
        xr10 = sum(1 for r in xl if r["hit_rank"] and r["hit_rank"] <= 10) / max(len(xl), 1)
        lines.append(
            f"| {name} | {r5:.1%} | {r10:.1%} | {mrr:.3f} | {xr5:.1%} | {xr10:.1%} | {timings[name]:.0f}s |"
        )

    # 明细:跨语言逐条 + 中文掉名次的查询
    lines += ["", "## 跨语言逐条(命中名次,None=没命中)", ""]
    for r in results["Qwen3-Embedding-0.6B"]:
        if r["xl"]:
            zr = next(x for x in results["bge-zh-v1.5(现役)"] if x["qid"] == r["qid"])
            mr = next(x for x in results["bge-m3"] if x["qid"] == r["qid"])
            lines.append(
                f"- {r['qid']}: zh={zr['hit_rank']} m3={mr['hit_rank']} qwen3={r['hit_rank']}"
            )
    lines += ["", "## 中文查询名次对比(仅列与基线不同的)", ""]
    base = {r["qid"]: r["hit_rank"] for r in results["bge-zh-v1.5(现役)"] if not r["xl"]}
    for name in ("Qwen3-Embedding-0.6B", "bge-m3"):
        diffs = [r for r in results[name] if not r["xl"] and r["hit_rank"] != base.get(r["qid"])]
        lines.append(
            f"- **{name}**: {[(r['qid'], base.get(r['qid']), r['hit_rank']) for r in diffs] or '与基线完全一致'}"
        )
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print("\n" + "\n".join(lines))


if __name__ == "__main__":
    main()
