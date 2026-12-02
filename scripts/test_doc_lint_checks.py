"""doc_lint 新增三条漂移闸的自证测试(2026-11-29 全方位扫描批)。

**为什么要测闸本身**：一条从不报红的检查等于不存在。本文件用「注入假漂移 →
断言必须报红」的方式给每条闸通电；再补「干净状态 → 必须报绿」防假阳。

配套的真闸在 ``scripts/doc_lint.py``:
- ``check_doc_code_refs``  : 活文档点名的文件/符号是否还存活、还在原处
- ``check_fence_drift``    : prompt 教的产品围栏是否都在 note-format.md 登记
- ``check_doc_review_ledger``: 活文档对码台账是否齐全、是否超期

跑法(与 doc_lint 同口径,从仓库根):
    uv run --project backend python -m pytest scripts/test_doc_lint_checks.py -q
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load_lint():
    """按路径载入 doc_lint(它不是包,是脚本),每次拿一份干净的 results 列表。"""
    spec = importlib.util.spec_from_file_location(
        "doc_lint_under_test", ROOT / "scripts" / "doc_lint.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.results.clear()
    # 每个用例都必须重建索引(monkeypatch 改了文件内容)
    for fn in (mod._symbol_index, mod._tracked_files):
        if hasattr(fn, "_cache"):
            delattr(fn, "_cache")
    return mod


def _levels(mod, check: str) -> list[str]:
    return [lvl for lvl, name, _ in mod.results if name == check]


def _msg(mod, check: str) -> str:
    return " ".join(m for _, name, m in mod.results if name == check)


# ---------------------------------------------------------------- 闸① 围栏一致性


def test_fence_drift_green_on_current_repo():
    mod = _load_lint()
    mod.check_fence_drift()
    assert _levels(mod, "围栏一致性") == ["INFO"], _msg(mod, "围栏一致性")


def test_fence_drift_red_when_contract_drops_a_fence(monkeypatch):
    """把 note-format.md 里 mindmap 那行删掉 → 必须 WARN「契约落后于实现」。"""
    mod = _load_lint()
    real = mod.read

    def fake_read(rel: str) -> str:
        text = real(rel)
        if rel == "docs/note-format.md":
            return "\n".join(line for line in text.splitlines() if "mindmap" not in line)
        return text

    monkeypatch.setattr(mod, "read", fake_read)
    mod.check_fence_drift()
    assert "WARN" in _levels(mod, "围栏一致性")
    assert "mindmap" in _msg(mod, "围栏一致性")


def test_fence_drift_ignores_plain_languages():
    """普通语言围栏(python/bash/json…)不算产品特性,不该被要求登记。"""
    mod = _load_lint()
    for lang in ("python", "bash", "json", "sql", "html"):
        assert lang in mod._PLAIN_LANGS


# ---------------------------------------------------------------- 闸② 文档引用存活


def test_doc_refs_green_on_current_repo():
    mod = _load_lint()
    mod.check_doc_code_refs()
    assert _levels(mod, "文档引用") == ["INFO"], _msg(mod, "文档引用")


def test_doc_refs_red_when_doc_cites_missing_file(monkeypatch):
    """文档点名一个 git 里不存在的文件 → ERROR。"""
    mod = _load_lint()
    real = mod.read

    def fake_read(rel: str) -> str:
        text = real(rel)
        if rel == "docs/glossary.md":
            return text + "\n\n详见 `app/service/nonexistent_module.py`。\n"
        return text

    monkeypatch.setattr(mod, "read", fake_read)
    mod.check_doc_code_refs()
    assert "ERROR" in _levels(mod, "文档引用")
    assert "nonexistent_module.py" in _msg(mod, "文档引用")


def test_doc_refs_detects_moved_responsibility(monkeypatch):
    """核心用例:文件还在、但文档点名的符号已经搬到别的模块 → WARN。

    这正是 note-format.md 附录『§2 编号规则 → rewrite/outline.py number_headings()』
    那类漂移;2026-11-29 之前 doc_lint 完全看不见它(只查文件存在)。
    """
    mod = _load_lint()
    real = mod.read

    def fake_read(rel: str) -> str:
        text = real(rel)
        if rel == "docs/glossary.md":
            # renumber_headings_in_blocks 实际定义在 organizer.py,不在 outline.py
            return (
                text
                + "\n\n`app/service/rewrite/outline.py` 里的 "
                + "`renumber_headings_in_blocks` 负责编号。\n"
            )
        return text

    monkeypatch.setattr(mod, "read", fake_read)
    mod.check_doc_code_refs()
    assert "WARN" in _levels(mod, "文档引用")
    msg = _msg(mod, "文档引用")
    assert "renumber_headings_in_blocks" in msg
    assert "organizer.py" in msg, f"诊断必须指出真实位置:{msg}"


def test_doc_refs_not_fooled_by_basename_fallback(monkeypatch):
    """回归(2026-11-29 真踩):文档写短路径时,兜底解析到真实文件后
    **不能跳过符号检查**——否则短路径写法成了逃避检查的后门。"""
    mod = _load_lint()
    real = mod.read

    def fake_read(rel: str) -> str:
        text = real(rel)
        if rel == "docs/glossary.md":
            # 短路径 + 错误归属:组织者里的函数被写成属于 outline.py
            return text + "\n\n`outline.py` 的 `renumber_headings_in_blocks` 负责编号。\n"
        return text

    monkeypatch.setattr(mod, "read", fake_read)
    mod.check_doc_code_refs()
    assert "WARN" in _levels(mod, "文档引用"), "短路径兜底后必须继续做符号检查"


def test_doc_refs_ignores_adjacent_unrelated_symbols(monkeypatch):
    """回归:同一句里顺带提到的别的模块符号,不该被算成「本文件提供它」。
    窗口放到 200 字符时曾误报 6 条。"""
    mod = _load_lint()
    real = mod.read

    def fake_read(rel: str) -> str:
        text = real(rel)
        if rel == "docs/glossary.md":
            return text + "\n\n`service/img/cover.py` 提供封面; 另外 `_finish` 在 pipeline 里。\n"
        return text

    monkeypatch.setattr(mod, "read", fake_read)
    mod.check_doc_code_refs()
    # cover.py 确实有 generate_cover_for_note;`_finish` 属于另一个分句 → 不该报
    assert "ERROR" not in _levels(mod, "文档引用")
    assert "_finish" not in _msg(mod, "文档引用")


def test_doc_refs_allows_untracked_probe_dir(monkeypatch):
    """backend/tmp/ 是 gitignore 的探针区,文档引用它是指向本机脚本,不算断裂。"""
    mod = _load_lint()
    real = mod.read

    def fake_read(rel: str) -> str:
        text = real(rel)
        if rel == "docs/glossary.md":
            return text + "\n\n巡检跑 `tmp/probe_patrol.py`。\n"
        return text

    monkeypatch.setattr(mod, "read", fake_read)
    mod.check_doc_code_refs()
    assert "ERROR" not in _levels(mod, "文档引用")


# ---------------------------------------------------------------- 闸③ 对码台账


def test_review_ledger_green_on_current_repo():
    mod = _load_lint()
    mod.check_doc_review_ledger()
    assert _levels(mod, "对码台账") == ["INFO"], _msg(mod, "对码台账")


def test_review_ledger_red_when_table_missing(monkeypatch):
    mod = _load_lint()
    real = mod.read

    def fake_read(rel: str) -> str:
        text = real(rel)
        if rel == "AGENTS.md":
            return text.replace("活文档对码", "被删掉的标题")
        return text

    monkeypatch.setattr(mod, "read", fake_read)
    mod.check_doc_review_ledger()
    assert "WARN" in _levels(mod, "对码台账")


def test_review_ledger_red_when_doc_unregistered(monkeypatch):
    """台账漏登记一份活文档 → WARN(否则那份文档永远不受提醒)。"""
    mod = _load_lint()
    real = mod.read

    def fake_read(rel: str) -> str:
        text = real(rel)
        if rel == "AGENTS.md":
            return "\n".join(line for line in text.splitlines() if "`docs/glossary.md`" not in line)
        return text

    monkeypatch.setattr(mod, "read", fake_read)
    mod.check_doc_review_ledger()
    assert "WARN" in _levels(mod, "对码台账")
    assert "glossary" in _msg(mod, "对码台账")


def test_review_ledger_red_when_stale(monkeypatch):
    """登记日期超过周期 → WARN。"""
    import datetime as _dt

    mod = _load_lint()
    real = mod.read
    long_ago = (_dt.date.today() - _dt.timedelta(days=400)).isoformat()

    def fake_read(rel: str) -> str:
        text = real(rel)
        if rel == "AGENTS.md":
            import re

            return re.sub(
                r"(活文档对码[\s\S]*?)\d{4}-\d{2}-\d{2}", r"\g<1>" + long_ago, text, count=1
            )
        return text

    monkeypatch.setattr(mod, "read", fake_read)
    mod.check_doc_review_ledger()
    assert "WARN" in _levels(mod, "对码台账")
    assert "超期" in _msg(mod, "对码台账")


# ---------------------------------------------------------------- 索引性能护栏


def test_symbol_index_is_fast_and_bounded():
    """索引必须只扫定向目录。全仓 rglob 会遍历 3 万 node_modules 文件(实测 >120s 超时)。"""
    import time

    mod = _load_lint()
    t0 = time.perf_counter()
    idx = mod._symbol_index()
    elapsed = time.perf_counter() - t0
    assert idx, "索引不能为空"
    assert elapsed < 30, f"索引太慢({elapsed:.1f}s)——是不是又 rglob 全仓了?"
    # 抽查:主链路的已知符号必须在索引里
    assert "renumber_headings_in_blocks" in idx
    assert any(p.startswith("backend/app/") for p in idx["renumber_headings_in_blocks"])


@pytest.mark.parametrize(
    "sym,expected",
    [
        ("renumber_headings_in_blocks", True),  # 蛇形 + 长
        ("generate_cover_for_note", True),
        ("resolveImgConfig", True),  # camelCase + 长
        ("app", False),  # 普通词,撞标识符的是噪声
        ("mode", False),
        ("git", False),
        ("note", False),
    ],
)
def test_distinctive_symbol_gate(sym, expected):
    """特征名门槛:挡住 2026-11-29 首版扫描器里 `app`/`mode`/`git` 那类噪声。"""
    mod = _load_lint()
    assert mod._distinctive(sym) is expected


# ---------------------------------------------------------------- 闸④ 改动耦合


def test_change_coupling_green_when_nothing_changed(monkeypatch):
    """无代码改动 → INFO,不打扰。"""
    mod = _load_lint()
    monkeypatch.setattr(mod, "_changed_files", lambda: [])
    mod.check_doc_change_coupling()
    assert _levels(mod, "改动耦合") == ["INFO"], _msg(mod, "改动耦合")


def test_change_coupling_warns_when_touching_referenced_file(monkeypatch):
    """改了被契约文档引用的文件、且那份文档今日未对码 → WARN 并点名。

    这是「AI 每次交付前必然看到该复核哪份文档」的机制:语义判断仍归 AI,
    但机器负责把人领到该看的那份文档面前。

    ⚠️ 必须把台账日期伪造成「非今天」:WARN 的判据是「改了被引用文件 **且** 该文档
    今日未对码」。若库里刚更新过日期,这条本应转 INFO(已完成对码)——
    这正是设计意图,不是 bug。测试用假台账隔离掉真实日期。
    """
    mod = _load_lint()
    monkeypatch.setattr(
        mod, "_changed_files", lambda: ["backend/app/service/rewrite/organizer.py"]
    )
    monkeypatch.setattr(
        mod, "_review_ledger", lambda: {"docs/glossary.md": "2020-01-01"}
    )
    mod.check_doc_change_coupling()
    assert "WARN" in _levels(mod, "改动耦合")
    msg = _msg(mod, "改动耦合")
    assert "glossary.md" in msg, msg


def test_change_coupling_silent_for_unreferenced_file(monkeypatch):
    """改了一个没被任何契约文档引用的文件 → INFO(不制造噪声)。"""
    mod = _load_lint()
    monkeypatch.setattr(
        mod, "_changed_files", lambda: ["backend/app/service/img/nobody_cites_me.py"]
    )
    mod.check_doc_change_coupling()
    assert _levels(mod, "改动耦合") == ["INFO"]


def test_change_coupling_excludes_status_and_handoff():
    """STATUS/HANDOFF 不在耦合表里——它们大量引用代码是为记历史交付,
    每批必然触发,进表等于把信号淹掉。"""
    mod = _load_lint()
    assert "STATUS.md" not in mod.COUPLED_DOCS
    assert "HANDOFF.md" not in mod.COUPLED_DOCS


def test_change_coupling_goes_green_after_reviewing_today(monkeypatch):
    """对码完当天 → INFO(不是把警报关掉,是「已登记对码」的状态显示)。

    闭环语义:WARN 出现 → 逐条核对文档 → 台账日期改成今天 → WARN 自动消失。
    """
    import datetime as _dt

    mod = _load_lint()
    today = _dt.date.today().isoformat()
    monkeypatch.setattr(
        mod, "_changed_files", lambda: ["backend/app/service/rewrite/organizer.py"]
    )
    # 台账里所有被引用的文档都标成今天已对码
    monkeypatch.setattr(mod, "_review_ledger", lambda: dict.fromkeys(mod.COUPLED_DOCS, today))
    mod.check_doc_change_coupling()
    assert _levels(mod, "改动耦合") == ["INFO"], _msg(mod, "改动耦合")


def test_negated_missing_ref_is_not_broken(monkeypatch):
    """文档明说「不存在/已删除」的引用 → 不算断裂(提及一个不存在的文件
    本身就是文档的正确内容,比如「docs/architecture.md 不存在,别去找」)。"""
    mod = _load_lint()
    real = mod.read

    def fake_read(rel: str) -> str:
        text = real(rel)
        if rel == "docs/glossary.md":
            return text + "\n\n注意:`docs/architecture.md` **不存在,别去找**。\n"
        return text

    monkeypatch.setattr(mod, "read", fake_read)
    mod.check_doc_code_refs()
    assert "ERROR" not in _levels(mod, "文档引用"), _msg(mod, "文档引用")


def test_plain_missing_ref_still_errors(monkeypatch):
    """没有否定词的缺失引用仍然必须报 ERROR(别把豁免做成后门)。"""
    mod = _load_lint()
    real = mod.read

    def fake_read(rel: str) -> str:
        text = real(rel)
        if rel == "docs/glossary.md":
            # 用 .py 触发「文件+符号」配对(配对正则只认 py/ts/vue)
            return (
                text
                + "\n\n规则见 `app/service/guideline_helpers.py` 的 "
                + "`renumber_headings_in_blocks`。\n"
            )
        return text

    monkeypatch.setattr(mod, "read", fake_read)
    mod.check_doc_code_refs()
    assert "ERROR" in _levels(mod, "文档引用"), _msg(mod, "文档引用")
    assert "guideline_helpers.py" in _msg(mod, "文档引用")


def test_negation_words_cover_retired_history():
    """历史变更记录里的「删 `charter.md`」「`charter.md` 退役」也要能豁免。"""
    mod = _load_lint()
    text = "① 删 `charter.md`（charter 已问卷化存 DB）；`charter.md` 退役 + 引用清理"
    assert mod._negated_ref(text, "charter.md") is True
    assert mod._negated_ref("cat charter.md content", "charter.md") is False


# ------------------------------------------------------ 闸⑥ CI workflow 基线同步
# 2026-11-30 补(当天 CI 报错后):pytest 摘要门的 grep 数字是基线的第三处声明,
# 在文档对码范围外——不同步 = 下一次 push 必红,只能靠这条闸抓。


def test_baseline_sync_green_on_current_repo():
    """干净仓库:STATUS 基线与 CI workflow grep 门同数,不报 ERROR。"""
    mod = _load_lint()
    mod.check_test_baseline()
    assert "ERROR" not in _levels(mod, "测试基线"), _msg(mod, "测试基线")


def test_baseline_sync_red_when_workflow_grep_drifts(monkeypatch):
    """把 workflow grep 的数字改歪 → 必须 ERROR 点名双处同步(本批刚踩的坑)。"""
    import re as _re

    mod = _load_lint()
    real = mod.read

    def wrong_wf(rel: str) -> str:
        text = real(rel)
        if rel == ".github/workflows/ci.yml":
            return _re.sub(
                r'grep -qE "\^(\d+) passed',
                lambda m: f'grep -qE "^{int(m.group(1)) + 1} passed',
                text,
            )
        return text

    monkeypatch.setattr(mod, "read", wrong_wf)
    mod.check_test_baseline()
    assert "ERROR" in _levels(mod, "测试基线")
    assert "双处同步" in _msg(mod, "测试基线")


# ------------------------------------------------------ 闸⑦ 数字副本一致性
# 2026-11-30 全库漂移审计后补:7 处真漂移里 4 处同病——「一个数写多处，只同步一处」。
# 原先闸只认 STATUS 那一处加粗声明,于是 STATUS 代码块/glossary/NAV 的副本漂了都看不见。


def test_numeric_copies_green_on_current_repo():
    """干净仓库:所有「当前值」副本都与算出来的真源同数。"""
    mod = _load_lint()
    mod.check_numeric_copies()
    assert "ERROR" not in _levels(mod, "数字副本"), _msg(mod, "数字副本")


def test_numeric_copies_red_when_status_codeblock_baseline_drifts(monkeypatch):
    """复现 2026-11-30 真漂移①:STATUS「测试基线」代码块写 796，加粗真源是 837。

    同一份文件里两个数——原闸只认加粗那处,一声不吭。
    """
    mod = _load_lint()
    real = mod.read
    truth = mod._numeric_truth()["baseline"]
    assert truth, "真源必须算得出来"

    def stale_status(rel: str) -> str:
        text = real(rel)
        if rel == "STATUS.md":
            return text.replace(
                f"{truth} passed, 1 xfailed", f"{truth - 41} passed, 1 xfailed", 1
            )
        return text

    monkeypatch.setattr(mod, "read", stale_status)
    mod.check_numeric_copies()
    assert "ERROR" in _levels(mod, "数字副本"), _msg(mod, "数字副本")
    assert "STATUS.md" in _msg(mod, "数字副本")


def test_numeric_copies_red_when_glossary_baseline_drifts(monkeypatch):
    """复现真漂移②:glossary 基线词条停在 775(落后 62)。"""
    mod = _load_lint()
    real = mod.read
    truth = mod._numeric_truth()["baseline"]

    def stale_glossary(rel: str) -> str:
        text = real(rel)
        if rel == "docs/glossary.md":
            return text.replace(f"当前 **{truth} passed", f"当前 **{truth - 62} passed", 1)
        return text

    monkeypatch.setattr(mod, "read", stale_glossary)
    mod.check_numeric_copies()
    assert "ERROR" in _levels(mod, "数字副本"), _msg(mod, "数字副本")
    assert "glossary" in _msg(mod, "数字副本")


def test_numeric_copies_red_when_check_count_drifts(monkeypatch):
    """检查项数自我指涉:文档写「14 项检查」而 ALL_CHECKS 已是 15 → ERROR。

    加这条时真抓到 NAV/glossary 两处还在写 14。
    """
    mod = _load_lint()
    real = mod.read
    real_n = len(mod.ALL_CHECKS)

    def stale_nav(rel: str) -> str:
        text = real(rel)
        if rel == "NAVIGATION.md":
            return text.replace(f"{real_n} 项检查", f"{real_n - 1} 项检查", 1)
        return text

    monkeypatch.setattr(mod, "read", stale_nav)
    mod.check_numeric_copies()
    assert "ERROR" in _levels(mod, "数字副本"), _msg(mod, "数字副本")
    assert "检查项数" in _msg(mod, "数字副本")


def test_numeric_copies_red_when_selftest_count_drifts(monkeypatch):
    """复现真漂移③:NAV 写 29 条自证测试(实际 31,CI 加两条基线闸后没跟)。"""
    mod = _load_lint()
    real = mod.read
    truth = mod._numeric_truth()["selftest_cases"]
    assert truth, "自证条数必须真的收集得到"

    def stale_nav(rel: str) -> str:
        text = real(rel)
        if rel == "NAVIGATION.md":
            return text.replace(f"**{truth} 条**", f"**{truth - 2} 条**", 1)
        return text

    monkeypatch.setattr(mod, "read", stale_nav)
    mod.check_numeric_copies()
    assert "ERROR" in _levels(mod, "数字副本"), _msg(mod, "数字副本")
    assert "自证测试条数" in _msg(mod, "数字副本")


def test_numeric_copies_ignores_history_arrows(monkeypatch):
    """历史迁移写法 `796→**830**` 是「当时的事实」,不许当成当前值副本。"""
    mod = _load_lint()
    real = mod.read

    def add_history(rel: str) -> str:
        text = real(rel)
        if rel == "docs/glossary.md":
            return text + "\n\n历史:基线 796→**830**、端点 36→40 都已归档。\n"
        return text

    monkeypatch.setattr(mod, "read", add_history)
    mod.check_numeric_copies()
    assert "ERROR" not in _levels(mod, "数字副本"), _msg(mod, "数字副本")


def test_numeric_copy_shapes_cover_known_drift_forms():
    """防回退:四种真漂移的原始写法必须都被形状表覆盖(别把形状删窄了)。"""
    mod = _load_lint()
    samples = {
        "baseline": [
            "测试基线 **837 passed**（+1 xfailed）",
            "当前 **775 passed +1 xfailed**",
            "cd backend && uv run pytest -q → 796 passed, 1 xfailed（2026-11-30…）",
        ],
        "lint_checks": ["14 项检查，其中四条防漂移闸"],
        "selftest_cases": ["上述四条闸的**自证测试**（**29 条**，口径=pytest）"],
        "endpoints": ["✅ 41 个端点：healthz 1"],
    }
    for key, lines in samples.items():
        pats = [p for p, k, _ in mod.NUMERIC_COPY_SHAPES if k == key]
        assert pats, f"{key} 没有对应形状"
        for line in lines:
            assert any(re.search(p, line) for p in pats), f"形状覆盖不到:{line}"
