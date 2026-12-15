#!/usr/bin/env python
"""`_retrieval_common` 的回归自测(纯标准库,不连库、不加载模型)。

    cd backend
    uv run python ..\\eval\\scripts\\test_eval_paths.py

也可以被 pytest 收集(函数名 test_*)。重点钉死四件事:

1. **祖先父块不能放水**(2026-12-15 修掉的 bug):只有标题的根父块不能匹配更深的具体小节;
2. **陈旧期望路径必须被自检抓出来**:q08「最他妈实用的功能」/ q18「别他妈再用」这类被
   笔记编辑整理改过标题的标签,旧反向前缀口径查不出、新口径必须报缺失;
3. **多答案(multi-gold)按对配对**:`expected_note_title` × `expected_heading_path`
   的 `||` 备选按路径面包屑根配标题,不能出现「B 笔记标题 + A 笔记路径」的跨乘误判;
4. **同标题跨节/多备选不回归**:q11/q12/q13 同笔记多路径与多篇备选均能命中。
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _retrieval_common import (  # noqa: E402
    first_hit_rank,
    missing_expected_paths,
    norm_path,
    path_hit,
    summarize_ranks,
)

ROOT = "闭包 —— 面试必问，装逼必备"
PARENT = f"{ROOT} > 四、闭包与内存泄漏"
LEAF = f"{PARENT} > 4.2 怎么解决？"

Q08_ACTUAL = (
    "Fetch / Axios 完全指南 > 四、Axios 拦截器（最实用的功能） > 4.3 拦截器实战 — Token 自动刷新"
)
Q08_STALE = (
    "Fetch / Axios 完全指南 > 四、Axios 拦截器（最他妈实用的功能） > "
    "4.3 拦截器实战 — Token 自动刷新"
)
Q18_ACTUAL = (
    "手写实战练习 —— 面试手撕题全集 > 二、深拷贝 —— 别再用 JSON.parse(JSON.stringify()) 了 > "
    "完整实现（递归 + WeakMap 防循环引用）"
)
Q18_STALE = (
    "手写实战练习 —— 面试手撕题全集 > 二、深拷贝 —— 别他妈再用 JSON.parse(JSON.stringify()) 了 > "
    "完整实现（递归 + WeakMap 防循环引用）"
)


def test_path_hit_exact_and_deeper() -> None:
    assert path_hit(LEAF, LEAF) is True
    assert path_hit(LEAF, PARENT) is True  # 实际是期望的更深子节 → 命中
    assert path_hit(PARENT, ROOT) is True


def test_path_hit_rejects_ancestor_and_root() -> None:
    # 回归:旧实现允许反向前缀,根父块/祖先块能顶替具体小节
    assert path_hit(PARENT, LEAF) is False
    assert path_hit(ROOT, PARENT) is False
    assert path_hit(ROOT, LEAF) is False


def test_path_hit_whitespace_and_empty() -> None:
    assert norm_path(" A > B\n") == "A>B"
    assert path_hit(" A > B ", "A>B") is True
    assert path_hit(None, LEAF) is False
    assert path_hit("", LEAF) is False
    assert path_hit(LEAF, "") is False
    # 只是字符串前缀但不是完整面包屑级 → 不算
    assert path_hit("A > BC > D", "A > B") is False


def test_q08_q18_stale_labels_rejected_and_fixed_labels_accepted() -> None:
    assert path_hit(Q08_ACTUAL, Q08_STALE) is False
    assert path_hit(Q08_ACTUAL, Q08_ACTUAL) is True
    assert path_hit(Q18_ACTUAL, Q18_STALE) is False
    assert path_hit(Q18_ACTUAL, Q18_ACTUAL) is True


def test_missing_expected_paths_flags_stale_and_root_cannot_mask() -> None:
    entries = [
        ("笔记", "笔记"),  # 只有标题的根父块
        ("笔记", "笔记 > 四、Axios 拦截器（最实用的功能）"),
        ("笔记", Q08_ACTUAL),
    ]
    stale = [
        "笔记 > 四、Axios 拦截器（最他妈实用的功能） > 4.3 拦截器实战 — Token 自动刷新",
    ]
    # 旧口径下根父块「笔记」会让它通过;新口径必须报缺失
    assert missing_expected_paths(entries, ["笔记"], stale) == stale
    # 已修订的正确路径不报
    assert missing_expected_paths(entries, ["笔记"], [Q08_ACTUAL]) == []
    # 标题不匹配也要报
    assert missing_expected_paths(entries, ["别的笔记"], [Q08_ACTUAL]) == [Q08_ACTUAL]


def test_missing_expected_paths_allows_deeper_actual_and_exact_root() -> None:
    entries = [("笔记", "笔记"), ("笔记", "笔记 > 一、A > 1.1 B")]
    assert missing_expected_paths(entries, ["笔记"], ["笔记"]) == []  # 期望就是根块
    assert missing_expected_paths(entries, ["笔记"], ["笔记 > 一、A"]) == []  # 实际更深
    assert missing_expected_paths(entries, ["笔记"], ["笔记 > 一、A > 1.1 B"]) == []


def test_first_hit_rank_checks_title_and_path() -> None:
    ranked = [
        ("干扰笔记", LEAF),  # 路径对但标题不对 → 不算
        ("闭包 —— 面试必问，装逼必备", ROOT),  # 标题对但只有根块 → 不算
        ("闭包 —— 面试必问，装逼必备", LEAF),
    ]
    assert first_hit_rank(ranked, [ROOT], [LEAF]) == 3
    assert first_hit_rank(ranked[:2], [ROOT], [LEAF]) is None
    # 多个期望(跨节):取最靠前命中的那一条
    other = f"{ROOT} > 五、经典面试题 > 5.1 经典错误"
    ranked2 = [("x", "y"), (ROOT, other), (ROOT, LEAF)]
    assert first_hit_rank(ranked2, [ROOT], [LEAF, other]) == 2


def test_multi_gold_paired_no_cross_product() -> None:
    """多答案：另一篇笔记的标题 + 本篇路径 不算命中；配对命中与更深子节命中正常。"""
    other_note = "闭包到底是什么？用大白话解释"
    other_path = f"{other_note} > 一、闭包是什么"
    # 标题与路径都来自第二篇 → 命中（rank=2）
    ranked = [("无关笔记", "无关 > 节"), (other_note, other_path)]
    assert first_hit_rank(ranked, [ROOT, other_note], [LEAF, other_path]) == 2
    # 跨乘误判防护：第二篇标题配第一篇路径 / 第一篇标题配第二篇路径都不算
    crossed = [(other_note, LEAF), (ROOT, other_path)]
    assert first_hit_rank(crossed, [ROOT, other_note], [LEAF, other_path]) is None
    # 实际是期望的更深子节仍命中（且仍按标题配对）
    deeper = f"{other_path} > 补充"
    assert first_hit_rank([(other_note, deeper)], [ROOT, other_note], [LEAF, other_path]) == 1
    assert first_hit_rank([(ROOT, deeper)], [ROOT, other_note], [LEAF, other_path]) is None


def test_same_note_multiple_paths_still_accepted() -> None:
    """q11/q12 同标题跨节多路径、q13 同标题多备选小节不因配对逻辑回归。"""
    note = "Fetch / Axios 完全指南"
    p1 = f"{note} > 五、并发请求"
    p2 = f"{note} > 七、取消请求"
    assert first_hit_rank([(note, p2)], [note], [p1, p2]) == 1
    assert first_hit_rank([(note, p1)], [note], [p1, p2]) == 1
    # 同笔记不同小节：实际更深也命中
    assert first_hit_rank([(note, f"{p2} > axios 取消")], [note], [p1, p2]) == 1


def test_missing_expected_paths_paired_titles() -> None:
    """多答案自检也按对核对：第二篇标题缺失时报缺失，不被第一篇的父块掩盖。"""
    other_note = "闭包到底是什么？用大白话解释"
    other_path = f"{other_note} > 一、闭包是什么"
    entries = [(ROOT, LEAF), (ROOT, ROOT)]
    assert missing_expected_paths(entries, [ROOT, other_note], [LEAF, other_path]) == [
        other_path
    ]
    entries.append((other_note, other_path))
    assert missing_expected_paths(entries, [ROOT, other_note], [LEAF, other_path]) == []


def test_multi_gold_unrooted_path_falls_back_to_flat_titles() -> None:
    """少数笔记 heading_path 不以笔记标题为根：退回旧语义，不会误伤单标题/单路径题。"""
    note = "示例笔记"
    unrooted = "一、某节 > 1.1 小节"
    assert first_hit_rank([("干扰", unrooted), (note, unrooted)], [note], [unrooted]) == 2
    assert missing_expected_paths([(note, unrooted)], [note], [unrooted]) == []


def test_summarize_ranks() -> None:
    out = summarize_ranks([1, 3, None, 12])
    assert out["n"] == 4
    assert out["recall@5"] == 2 / 4
    assert out["recall@10"] == 2 / 4
    assert abs(out["mrr@10"] - (1 + 1 / 3) / 4) < 1e-12
    assert abs(out["mrr"] - (1 + 1 / 3 + 1 / 12) / 4) < 1e-12
    assert out["top1"] == 1 / 4
    assert summarize_ranks([]) == {"n": 0}


def test_queries_csv_q08_q18_fixed_and_no_stale_labels() -> None:
    csv_path = Path(__file__).resolve().parents[1] / "queries" / "queries.csv"
    with csv_path.open(encoding="utf-8-sig", newline="") as fh:
        rows = {row["qid"]: row for row in csv.DictReader(fh)}
    q08 = rows["q08"]["expected_heading_path"]
    assert "最实用的功能" in q08 and "最他妈实用的功能" not in q08
    assert "4.3 拦截器实战 — Token 自动刷新" in q08
    q18 = rows["q18"]["expected_heading_path"]
    assert "别再用 JSON.parse(JSON.stringify()) 了" in q18
    assert "别他妈再用" not in q18
    # 每条正例都写了期望路径，且每条路径都以某个期望笔记标题为面包屑根
    # （保证多答案配对语义对正式题集无歧义）
    for qid, row in rows.items():
        if row["kind"] == "negative":
            continue
        titles = [t.strip() for t in row["expected_note_title"].split("||") if t.strip()]
        paths = [p.strip() for p in row["expected_heading_path"].split("||") if p.strip()]
        assert paths, f"{qid} 缺 expected_heading_path"
        for path in paths:
            np = norm_path(path)
            assert any(
                np == norm_path(t) or np.startswith(norm_path(t) + ">") for t in titles
            ), f"{qid} 期望路径未以期望标题为根: {path}"


def test_queries_csv_multi_gold_rows() -> None:
    """多答案扩展的正式题：多标题/多路径备选存在，且配对自检不依赖跨标题跨乘。"""
    csv_path = Path(__file__).resolve().parents[1] / "queries" / "queries.csv"
    with csv_path.open(encoding="utf-8-sig", newline="") as fh:
        rows = {row["qid"]: row for row in csv.DictReader(fh)}
    other = "闭包到底是什么？用大白话解释"
    other_q06 = f"{other} > 一、闭包是什么"
    # q06：两篇闭包笔记各一个可接受小节，跨乘配对被拒绝
    q06 = rows["q06"]
    ts = [t.strip() for t in q06["expected_note_title"].split("||")]
    ps = [p.strip() for p in q06["expected_heading_path"].split("||")]
    assert other in ts and other_q06 in ps and len(ts) == 2 and len(ps) == 2
    assert first_hit_rank([(other, LEAF), (ROOT, other_q06)], ts, ps) is None
    assert first_hit_rank([(other, other_q06)], ts, ps) == 1
    # q07/q09/q10/q13/q16/q17/q18 都落成多答案（至少 2 个期望标题）
    for qid in ("q07", "q09", "q10", "q13", "q16", "q17", "q18"):
        titles = [
            t.strip()
            for t in rows[qid]["expected_note_title"].split("||")
            if t.strip()
        ]
        assert len(titles) >= 2, f"{qid} 应为多答案题"
        assert "2026-12-15 多答案扩展" in rows[qid]["note"], f"{qid} note 缺多答案依据"
    # q11/q12 仍是同标题两路径的跨节题
    for qid in ("q11", "q12"):
        titles = [t.strip() for t in rows[qid]["expected_note_title"].split("||") if t.strip()]
        paths = [
            p.strip() for p in rows[qid]["expected_heading_path"].split("||") if p.strip()
        ]
        assert len(titles) == 1 and len(paths) == 2, f"{qid} 跨节多路径结构被破坏"


_ALL_TESTS = [
    test_path_hit_exact_and_deeper,
    test_path_hit_rejects_ancestor_and_root,
    test_path_hit_whitespace_and_empty,
    test_q08_q18_stale_labels_rejected_and_fixed_labels_accepted,
    test_missing_expected_paths_flags_stale_and_root_cannot_mask,
    test_missing_expected_paths_allows_deeper_actual_and_exact_root,
    test_first_hit_rank_checks_title_and_path,
    test_multi_gold_paired_no_cross_product,
    test_same_note_multiple_paths_still_accepted,
    test_missing_expected_paths_paired_titles,
    test_multi_gold_unrooted_path_falls_back_to_flat_titles,
    test_summarize_ranks,
    test_queries_csv_q08_q18_fixed_and_no_stale_labels,
    test_queries_csv_multi_gold_rows,
]


def main() -> int:
    failed = 0
    for fn in _ALL_TESTS:
        try:
            fn()
        except AssertionError as exc:  # pragma: no cover - 失败时给人看
            failed += 1
            print(f"[FAIL] {fn.__name__}: {exc}")
        else:
            print(f"[ok]   {fn.__name__}")
    if failed:
        print(f"\n{failed}/{len(_ALL_TESTS)} 失败")
        return 1
    print(f"\n全部通过:{len(_ALL_TESTS)} 条")
    return 0


if __name__ == "__main__":
    sys.exit(main())
