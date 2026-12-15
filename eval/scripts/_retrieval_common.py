#!/usr/bin/env python
"""检索评测共享纯函数:heading_path 命中判定 + 名次汇总 + 期望路径自检。

**为什么单独成文件**:``ablation.py``(纯向量消融)与 ``retrieval_eval.py``(生产混合检索)
必须用同一套命中口径,否则两份报告的数字没法放在一起解释。这里只放无状态纯函数,
不 import backend / numpy / 数据库,自测脚本 ``test_eval_paths.py`` 可以单独跑。

## 命中口径(2026-12-15 修正 + 多答案扩展)

### 1. path_hit:不允许祖先父块放水(2026-12-15 修正)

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

### 2. 多答案(multi-gold)口径(2026-12-15 落地)

同一问题若多篇笔记 / 多个小节都能正确回答,**全部列为可接受答案**。沿用
``expected_note_title`` / ``expected_heading_path`` 的 ``||`` 分隔备选;命中任意一对
(expected note title, expected heading path) 即算命中。

**按对配对,避免标题×路径跨乘误判**:

- 库内 ``heading_path`` 通常以笔记标题为面包屑根(如
  ``闭包 —— 面试必问，装逼必备 > 一、闭包到底是个什么玩意儿？ > 官方定义``)。
  当一条期望路径以某个期望笔记标题为根时,它**只与该标题配对**——检索结果里
  另一篇笔记的父块即使路径文本凑巧命中,也不算这条期望的命中。
- 若期望路径没有以任何期望标题为根(如少数笔记的 heading_path 直接以「一、…」开头),
  为向后兼容退回「标题 ∈ 期望标题 且 路径命中任一路径」的旧语义;这类题只应放
  单标题或同主题路径,避免跨乘歧义。
- 同一篇笔记多个小节(如 q11/q12 的跨节题,以及 q13 的多备选小节)全部以同一标题为根,
  天然都配到该标题,原有跨节多路径语义不变。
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


def allowed_titles_for_path(expected_path: str, expected_titles: Sequence[str]) -> tuple[str, ...]:
    """期望路径允许配对的笔记标题:优先按路径面包屑根配对,无根命中时退回全部期望标题。"""
    ep = norm_path(expected_path)
    rooted = tuple(
        t
        for t in expected_titles
        if t and (ep == norm_path(t) or ep.startswith(norm_path(t) + ">"))
    )
    return rooted or tuple(t for t in expected_titles if t)


def first_hit_rank(
    ranked_paths: Iterable[PathEntry],
    expected_titles: Sequence[str],
    expected_paths: Sequence[str],
) -> int | None:
    """按父块名次(1 起)找第一条命中;None = 前 k 条里没有。

    命中 = (实际笔记标题, 实际 heading_path) 命中任意一条期望配对:
    - 路径以某期望标题为面包屑根时只与该标题配对(避免跨标题×路径误判);
    - 路径无根归属时退回旧语义(标题 ∈ 期望标题 且 path_hit 任一路径);
    - 同标题的多条路径(跨节/多变体)均属于同一配对,任一命中即可。
    ``ranked_paths`` 是 (note_title, heading_path) 的有序序列。
    """
    rules = [
        (set(allowed_titles_for_path(exp, expected_titles)), exp) for exp in expected_paths
    ]
    for rank, (title, path) in enumerate(ranked_paths, start=1):
        for allowed_titles, expected_path in rules:
            if title in allowed_titles and path_hit(path, expected_path):
                return rank
    return None


def missing_expected_paths(
    entries: Iterable[PathEntry],
    expected_titles: Sequence[str],
    expected_paths: Sequence[str],
) -> list[str]:
    """返回在给定父块集合里找不到的期望路径(保持入参顺序,去重)。

    用于题面自检:找不到 = 题面/语料漂移,该 query 永远不可能命中,必须先修。
    只有标题的根父块**不能**让更深的期望路径通过(这正是 2026-12-15 修掉的漏洞);
    多答案时每条期望路径只对照它的配对标题(有面包屑根时),避免另一篇笔记的路径/
    标题把它掩盖成「已存在」。
    """
    entry_list = list(entries)
    missing: list[str] = []
    for expected in expected_paths:
        allowed = set(allowed_titles_for_path(expected, expected_titles))
        actual = [path for title, path in entry_list if title in allowed]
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
