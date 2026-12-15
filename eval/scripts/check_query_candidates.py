#!/usr/bin/env python
"""检索题集(正式或候选)只读自检:期望路径是否真实存在 + 笔记覆盖情况。

    cd backend
    uv run python ..\\eval\\scripts\\check_query_candidates.py
    uv run python ..\\eval\\scripts\\check_query_candidates.py --queries <CSV 路径>

检查项:
- CSV 可解析、qid 不重复、kind/difficulty 取值合法、正例有期望标题与路径;
- 每条 expected_heading_path 用 ``_retrieval_common.missing_expected_paths`` 对照
  当前库 active 笔记的父块 heading_path 自检(按多答案配对语义逐条核对,任一缺失即非零);
- expected_note_title 均能在 active 笔记标题里找到;
- 覆盖率:current active 笔记中被本文件 expected_note_title 覆盖的篇数,以及带
  ``来源=库内笔记#ID`` 的 primary 笔记篇数;
- 按 kind / difficulty / 首个主题标签分布统计;候选残留占位题单列。

只读 DB(notes/chunks),不调用嵌入模型、不写库。
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import re
import sys
from collections import Counter
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = EVAL_DIR.parent / "backend"
for _p in (str(BACKEND_DIR), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from _retrieval_common import missing_expected_paths  # noqa: E402

from app.core.config import get_settings  # noqa: E402

DEFAULT_CANDIDATES = EVAL_DIR / "queries" / "queries_candidates_2026-12-15.csv"
VALID_KINDS = {"term", "paraphrase", "cross-section", "long", "short", "negative"}
VALID_DIFFICULTIES = {"easy", "medium", "hard"}
PRIMARY_RE = re.compile(r"来源=库内笔记#(\d+)")


async def load_corpus(owner_id: int) -> tuple[list[dict], list[tuple[int, str, str]]]:
    import asyncpg

    dsn = get_settings().database_url.replace("+asyncpg", "")
    conn = await asyncpg.connect(dsn)
    try:
        notes = await conn.fetch(
            "select id, title, tags from notes "
            "where owner_id = $1 and status = 'active' order by id",
            owner_id,
        )
        parents = await conn.fetch(
            "select c.note_id, n.title, c.heading_path from chunks c "
            "join notes n on n.id = c.note_id "
            "where n.owner_id = $1 and n.status = 'active' and c.is_parent "
            "order by c.note_id, c.id",
            owner_id,
        )
    finally:
        await conn.close()
    note_rows = [
        {"id": r["id"], "title": r["title"], "tags": list(r["tags"] or [])} for r in notes
    ]
    parent_rows = [(r["note_id"], r["title"], r["heading_path"] or "") for r in parents]
    return note_rows, parent_rows


def split_alts(value: str) -> list[str]:
    return [x.strip() for x in (value or "").split("||") if x.strip() and x.strip() != "NA"]


def run_check(queries_path: Path, notes: list[dict], parent_rows: list) -> int:
    with queries_path.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    print(f"题集: {queries_path} | {len(rows)} 行")

    errors: list[str] = []
    qids = [r["qid"] for r in rows]
    dup = [q for q, c in Counter(qids).items() if c > 1]
    if dup:
        errors.append(f"qid 重复: {dup}")

    active_titles = {n["title"] for n in notes}
    title_tags = {n["title"]: n["tags"] for n in notes}
    actual = [(title, path) for _, title, path in parent_rows]

    covered_titles: set[str] = set()
    primary_ids: set[int] = set()
    kind_counts: Counter[str] = Counter()
    diff_counts: Counter[str] = Counter()
    topic_counts: Counter[str] = Counter()
    residual_rows: list[str] = []
    missing_all: list[str] = []
    positive = 0

    for r in rows:
        qid = r["qid"]
        if r["kind"] not in VALID_KINDS:
            errors.append(f"{qid}: 非法 kind={r['kind']!r}")
        if r["difficulty"] not in VALID_DIFFICULTIES:
            errors.append(f"{qid}: 非法 difficulty={r['difficulty']!r}")
        if not (r["query"] or "").strip():
            errors.append(f"{qid}: query 为空")
        if r["kind"] == "negative":
            kind_counts["negative"] += 1
            continue
        positive += 1
        kind_counts[r["kind"]] += 1
        diff_counts[r["difficulty"]] += 1
        titles = split_alts(r["expected_note_title"])
        paths = split_alts(r["expected_heading_path"])
        if not titles:
            errors.append(f"{qid}: 缺 expected_note_title")
            continue
        if not paths:
            errors.append(f"{qid}: 缺 expected_heading_path")
            continue
        for t in titles:
            if t not in active_titles:
                errors.append(f"{qid}: expected_note_title 不在 active 笔记中: {t}")
            else:
                covered_titles.add(t)
                tags = title_tags.get(t) or []
                topic_counts[tags[0] if tags else "(无标签)"] += 1
        missing = missing_expected_paths(actual, titles, paths)
        if missing:
            missing_all.extend(f"{qid}: {m}" for m in missing)
        m = PRIMARY_RE.search(r.get("note") or "")
        if m:
            primary_ids.add(int(m.group(1)))
        note_text = r.get("note") or ""
        if "残留" in note_text or "建议清出" in note_text:
            residual_rows.append(qid)

    neg_count = kind_counts.get("negative", 0)
    print(f"正例 {len(rows) - neg_count} 条 / 负例 {neg_count} 条")
    uncovered = sorted(active_titles - covered_titles)
    print(
        f"覆盖: active {len(notes)} 篇 / 期望标题覆盖 {len(covered_titles)} 篇 "
        f"({len(covered_titles) / len(notes) * 100:.1f}%)"
    )
    print(f"primary 来源笔记 (#ID in note): {len(primary_ids)} 篇")
    if uncovered:
        print(f"未被期望标题覆盖的 active 笔记 ({len(uncovered)}):")
        for t in uncovered:
            print(f"  - {t}")
    print("按 kind:", dict(kind_counts))
    print("按 difficulty:", dict(diff_counts))
    print("按首个主题标签(多答案题按每个期望标题计):", dict(topic_counts.most_common()))
    print(f"带残留/建议清出标注的占位题 {len(residual_rows)} 条: {', '.join(residual_rows) or '—'}")
    if missing_all:
        print(f"\n[ERROR] 期望路径缺失 {len(missing_all)} 条:")
        for line in missing_all:
            print("  -", line)
    if errors:
        print(f"\n[ERROR] 结构/字段问题 {len(errors)} 条:")
        for line in errors:
            print("  -", line)
    if missing_all or errors:
        return 1
    print("\n[ok] 期望路径全部存在于当前 active 笔记父块;字段/覆盖率自检通过")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="检索题集/候选集只读自检")
    ap.add_argument("--queries", default=str(DEFAULT_CANDIDATES), help="题集 CSV 路径")
    ap.add_argument("--owner-id", type=int, default=1, help="租户 owner_id(默认 1)")
    args = ap.parse_args()
    notes, parent_rows = asyncio.run(load_corpus(args.owner_id))
    if not notes:
        print("[error] 库里没有 active 笔记")
        return 1
    return run_check(Path(args.queries), notes, parent_rows)


if __name__ == "__main__":
    sys.exit(main())
