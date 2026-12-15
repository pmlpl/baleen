#!/usr/bin/env python
"""`_retrieval_common` 的回归自测(纯标准库,不连库、不加载模型)。

    cd backend
    uv run python ..\\eval\\scripts\\test_eval_paths.py

也可以被 pytest 收集(函数名 test_*)。重点钉死两件事:

1. **祖先父块不能放水**(2026-12-15 修掉的 bug):只有标题的根父块不能匹配更深的具体小节;
2. **陈旧期望路径必须被自检抓出来**:q08「最他妈实用的功能」/ q18「别他妈再用」这类被
   笔记编辑整理改过标题的标签,旧反向前缀口径查不出、新口径必须报缺失。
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
    # 每条正例都写了期望路径
    for qid, row in rows.items():
        if row["kind"] != "negative":
            assert row["expected_heading_path"].strip(), f"{qid} 缺 expected_heading_path"


_ALL_TESTS = [
    test_path_hit_exact_and_deeper,
    test_path_hit_rejects_ancestor_and_root,
    test_path_hit_whitespace_and_empty,
    test_q08_q18_stale_labels_rejected_and_fixed_labels_accepted,
    test_missing_expected_paths_flags_stale_and_root_cannot_mask,
    test_missing_expected_paths_allows_deeper_actual_and_exact_root,
    test_first_hit_rank_checks_title_and_path,
    test_summarize_ranks,
    test_queries_csv_q08_q18_fixed_and_no_stale_labels,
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
