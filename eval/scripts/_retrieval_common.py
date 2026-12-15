#!/usr/bin/env python
"""检索评测共享纯函数:heading_path 命中判定 + 名次汇总 + 期望路径自检。

**为什么单独成文件**:``ablation.py``(纯向量消融)与 ``retrieval_eval.py``(生产混合检索)
必须用同一套命中口径,否则两份报告的数字没法放在一起解释。这里只放无状态纯函数,
不 import backend / numpy / 数据库,自测脚本 ``test_eval_paths.py`` 可以单独跑。

## 命中口径(2026-12-15 修正)

``path_hit(actual, expected)`` 为真当且仅当:

- ``actual == expected``(去空白后相等),或
- ``actual`` 是 ``expected`` 的**更深子节**(``actual.startswith(expected + ">")``)。

**不允许反向**——只有标题的祖先父块(例如整篇笔记根块 ``笔记标题``)不能顶替
具体小节。旧实现允许双向前缀,后果有两个:

1. ``check_expected_paths`` 查不出陈旧标签:q08 期望的「最他妈实用的功能」早已被
   改成「最实用的功能」,但根父块 ``Fetch / Axios 完全指南`` 通过反向前缀匹配,
   自检显示「失配 0」;
2. 检索命中被根块放水:只要整篇笔记的标题父块排进前 k,任意期望小节都算命中。

q08/q18 的陈旧期望已于 2026-12-15 按库内实际标题修订(见 queries.csv note 列)。
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

PathEntry = tuple[str, str]  # (note_title, heading_path)


def norm_path(s: str | None) -> str:
    """去掉全部空白:标题里的空格/换行(编辑整理常见)不影响路径比对。"""
    return re.sub(r"\s+", "", s or "")


def path_hit(actual: str | None, expected: str) -> bool:
    """实际父块路径是否满足期望路径:相等,或实际是期望的更深子节。

    仅标题的祖先块(``expected`` 比 ``actual`` 深)不算命中——见模块 docstring。
    """
    a, e = norm_path(actual), norm_path(expected)
    if not a or not e:
        return False
    if a == e:
        return True
    return a.startswith(e + ">")


def first_hit_rank(
    ranked_paths: Iterable[PathEntry],
    expected_titles: Sequence[str],
    expected_paths: Sequence[str],
) -> int | None:
    """按父块名次(1 起)找第一条命中;None = 前 k 条里没有。

    命中 = 笔记标题在 ``expected_titles`` 里 **且** heading_path 命中任意一条期望。
    ``ranked_paths`` 是 (note_title, heading_path) 的有序序列。
    """
    titles = set(expected_titles)
    for rank, (title, path) in enumerate(ranked_paths, start=1):
        if title in titles and any(path_hit(path, exp) for exp in expected_paths):
            return rank
    return None


def missing_expected_paths(
    entries: Iterable[PathEntry],
    expected_titles: Sequence[str],
    expected_paths: Sequence[str],
) -> list[str]:
    """返回在给定父块集合里找不到的期望路径(保持入参顺序,去重)。

    用于题面自检:找不到 = 题面/语料漂移,该 query 永远不可能命中,必须先修。
    只有标题的根父块**不能**让更深的期望路径通过(这正是 2026-12-15 修掉的漏洞)。
    """
    titles = set(expected_titles)
    actual = [path for title, path in entries if title in titles]
    missing: list[str] = []
    for expected in expected_paths:
        if not any(path_hit(path, expected) for path in actual) and expected not in missing:
            missing.append(expected)
    return missing


def summarize_ranks(
    ranks: Sequence[int | None],
    *,
    k_recall: tuple[int, ...] = (5, 10),
    k_mrr: int = 10,
) -> dict[str, float | int]:
    """名次序列 → Recall@k / MRR@k / 全量 MRR / top1 命中率(n=0 时只返 n)。

    口径与 ``ablation.py`` 一致:未命中(None)在分母里,但 MRR 贡献 0。
    """
    n = len(ranks)
    if n == 0:
        return {"n": 0}
    out: dict[str, float | int] = {"n": n}
    for k in k_recall:
        out[f"recall@{k}"] = sum(1 for r in ranks if r is not None and r <= k) / n
    out[f"mrr@{k_mrr}"] = sum(1.0 / r for r in ranks if r is not None and r <= k_mrr) / n
    out["mrr"] = sum(1.0 / r for r in ranks if r is not None) / n
    out["top1"] = sum(1 for r in ranks if r == 1) / n
    return out
