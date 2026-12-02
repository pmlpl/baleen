#!/usr/bin/env python3
"""doc_lint —— baleen 文档一致性检查。

为什么存在：文档漂移从来不是「忘了写」，而是「写错了没人发现」。
把可机械判定的一致性做成 0/1，AI 交付前跑一次，漂移当场暴露，
而不是等三周后某个会话打开 README 发现基线还是 334。

用法：
    python scripts/doc_lint.py            # 跑全部检查
    python scripts/doc_lint.py --quiet    # 只输出问题
退出码：有 ERROR → 1；只有 WARN/INFO → 0。
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOG_DIR = ROOT.parent / "日志"

ERROR = "ERROR"
WARN = "WARN"
INFO = "INFO"

results: list[tuple[str, str, str]] = []


def add(level: str, check: str, msg: str) -> None:
    results.append((level, check, msg))


def read(rel: str) -> str:
    p = ROOT / rel
    return p.read_text(encoding="utf-8") if p.exists() else ""


def git(*args: str) -> str:
    try:
        out = subprocess.run(
            ["git", *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
        return out.stdout
    except (OSError, subprocess.SubprocessError):
        return ""


# ---------------------------------------------------------------- 1. 契约版本
def check_api_version() -> None:
    text = read("docs/api.md")
    if not text:
        add(ERROR, "契约版本", "docs/api.md 不存在")
        return
    head = re.search(r"^#\s*API\s*契约\s*v(\d+)", text, re.M)
    rows = re.findall(r"^\|\s*\d{4}-\d{2}-\d{2}\s*\|\s*v(\d+)\s*\|", text, re.M)
    if not head:
        add(ERROR, "契约版本", "docs/api.md 头部没有『# API 契约 vN』")
        return
    if not rows:
        add(WARN, "契约版本", "docs/api.md 变更记录里没找到『| 日期 | vN |』格式的行")
        return
    head_v, latest = int(head.group(1)), max(int(x) for x in rows)
    if head_v != latest:
        add(ERROR, "契约版本", f"头部 v{head_v} ≠ 变更记录最新 v{latest}（改头部，别改记录）")
    else:
        add(INFO, "契约版本", f"v{head_v} 与变更记录一致")


# ------------------------------------------------- 2. 测试基线跨文档必须一致
# 约定：声明当前基线只有一种写法 —— `基线 **371 passed**`。
# 统一写法是「颗粒度对齐」的前提：机器只认一种格式，人才不会各写各的。
# 历史交付块里那些「62 passed」「误拒率基线 53.3%」不算，它们不带这个形状。
BASELINE_RE = re.compile(r"基线\s*\*\*(\d{2,4})\s*passed\*\*")


def check_test_baseline() -> None:
    docs = [
        "STATUS.md",
        "README.md",
        "HANDOFF.md",
        "SESSION-HANDOFF.md",
    ]
    found: dict[str, set[int]] = {}
    for rel in docs:
        nums = {int(n) for n in BASELINE_RE.findall(read(rel))}
        if nums:
            found[rel] = nums

    if not found:
        add(WARN, "测试基线", "四份文档里都没有『基线 N』，无从比对")
        return

    if "STATUS.md" not in found:
        add(ERROR, "测试基线", "STATUS.md 速览里没有『基线 N』（它是唯一真源）")
        return

    truth = found["STATUS.md"]
    if len(truth) > 1:
        add(
            ERROR,
            "测试基线",
            f"STATUS 内部声称了多个当前基线：{sorted(truth)}（轨迹历史别用『基线』二字）",
        )

    base = max(truth)
    # CI 摘要门是基线的**第三处声明**(2026-11-30 CI 报错后补:workflow grep 的数字
    # 在文档对码范围外,不同步 = 下一次 push 必红,本批刚踩过这个静默缺口)
    wf_grep = re.search(r'grep -qE "\^(\d+) passed', read(".github/workflows/ci.yml"))
    if wf_grep is not None and int(wf_grep.group(1)) != base:
        add(
            ERROR,
            "测试基线",
            f"CI workflow grep 门是 {wf_grep.group(1)}，STATUS 是 {base}（动测试的批次必须双处同步）",
        )
    compared = 0
    for rel, nums in found.items():
        if rel == "STATUS.md":
            continue
        compared += 1
        bad = sorted(n for n in nums if n != base)
        if bad:
            add(ERROR, "测试基线", f"{rel} 写 {bad}，STATUS 是 {base}")
        else:
            add(INFO, "测试基线", f"{rel} 与基线 {base} 一致")
    if compared == 0:
        # 2026-11-20 修的静默缺口:其余文档都不再声明基线时,循环体零执行导致
        # 本检查一声不吭——基线值本身必须可见,否则这条检查等于不存在
        add(INFO, "测试基线", f"基线 {base}（STATUS 唯一真源，其余文档无声明，无需比对）")


# ------------------------------------------------------- 3. 端点数量（若写了）
def check_endpoint_count() -> None:
    routers = list((ROOT / "backend" / "app" / "api").glob("*.py"))
    actual = 0
    for p in routers:
        actual += len(re.findall(r"@router\.(get|post|put|patch|delete)\(", p.read_text(encoding="utf-8")))

    text = read("STATUS.md")
    m = re.search(r"(\d+)\s*个[:：]", text)
    if not m:
        add(INFO, "端点数量", f"文档没写总数（实际 {actual} 个，建议继续保持不写）")
        return
    claimed = int(m.group(1))
    if claimed != actual:
        add(ERROR, "端点数量", f"STATUS 写『{claimed} 个端点』，实际 {actual} 个")
    else:
        add(INFO, "端点数量", f"{actual} 个，与文档一致")


# --------------------------------------------------- 4. 有提交就该有当天日志
def check_log_coverage(days: int = 45) -> None:
    raw = git("log", f"--since={days} days ago", "--pretty=format:%ad|%s", "--date=short")
    if not raw.strip():
        add(INFO, "日志覆盖", "最近没有提交")
        return

    commit_days: dict[str, int] = {}
    for line in raw.splitlines():
        if "|" not in line:
            continue
        day, subject = line.split("|", 1)
        if re.match(r"^(feat|fix|perf|refactor)", subject):
            commit_days[day] = commit_days.get(day, 0) + 1

    missing = [d for d in sorted(commit_days) if not (LOG_DIR / f"{d}.md").exists()]
    if missing:
        add(
            WARN,
            "日志覆盖",
            "这些日子有 feat/fix 提交但没有日志：" + "、".join(f"{d}({commit_days[d]}个)" for d in missing),
        )
    else:
        add(INFO, "日志覆盖", f"{len(commit_days)} 个提交日全部有日志")


# ------------------------------------------- 5. 有提交就该有交付块（最近 21 天）
def check_delivery_coverage(days: int = 21) -> None:
    raw = git("log", f"--since={days} days ago", "--pretty=format:%ad|%s", "--date=short")
    commit_days = {
        line.split("|", 1)[0]
        for line in raw.splitlines()
        if "|" in line and re.match(r"^(feat|fix|perf|refactor)", line.split("|", 1)[1])
    }
    if not commit_days:
        return

    block_days: set[str] = set()
    for p in list((ROOT / "backend" / "delivery").glob("*.md")) + [
        ROOT / "frontend" / "DELIVERY.md",
        ROOT / "eval" / "DELIVERY.md",
    ]:
        if p.exists():
            block_days |= set(re.findall(r"^##\s*(\d{4}-\d{2}-\d{2})", p.read_text(encoding="utf-8"), re.M))

    missing = sorted(d for d in commit_days if d not in block_days)
    if missing:
        add(
            WARN,
            "交付块覆盖",
            "这些日子有提交但没有交付块：" + "、".join(missing) + "（`backend/delivery/` 里补，或明确认账）",
        )
    else:
        add(INFO, "交付块覆盖", f"{len(commit_days)} 个提交日全部有交付块")


# --------------------------------------------------- 6. 速览比最新块还旧（倒挂）
def check_freshness() -> None:
    text = read("STATUS.md")
    m = re.search(r"\*\*最后更新\*\*[:：]\s*(\d{4}-\d{2}-\d{2})", text)
    if not m:
        add(ERROR, "速览新鲜度", "STATUS 速览没有『**最后更新**：YYYY-MM-DD』")
        return
    updated = m.group(1)

    block_days: list[str] = []
    for p in (ROOT / "backend" / "delivery").glob("*.md"):
        block_days += re.findall(r"^##\s*(\d{4}-\d{2}-\d{2})", p.read_text(encoding="utf-8"), re.M)

    if block_days and max(block_days) > updated:
        add(ERROR, "速览新鲜度", f"速览说 {updated}，但归档里有 {max(block_days)} 的块（速览比块旧）")
    else:
        add(INFO, "速览新鲜度", f"速览 {updated}，不早于最新交付块")


# ------------------------------------------------------- 7. 文档内相对路径存活
PATH_RE = re.compile(r"`([A-Za-z0-9_\-./]+\.(?:py|md|ts|vue|json|yml|yaml|toml|bat|css))`")


def _name_index() -> set[str]:
    """文件名索引：文档里常写短路径（`TASK.md` 其实在 eval/ 下），按 basename 认。"""
    skip = {".git", "node_modules", ".venv", "dist", "__pycache__", "storage"}
    names: set[str] = set()
    for p in ROOT.rglob("*"):
        if p.is_dir() or any(part in skip for part in p.parts):
            continue
        names.add(p.name)
    return names


def check_links() -> None:
    """只查「活文档」。历史交付块（delivery/、frontend/DELIVERY、eval/DELIVERY）记录的是当时的事实，
    里面提到的文件后来删了/改名了是正常的，改它反而篡改历史。"""
    candidates = [
        "README.md",
        "HANDOFF.md",
        "SESSION-HANDOFF.md",
        "STATUS.md",
        "docs/api.md",
    ]

    names = _name_index()
    broken: list[str] = []
    for rel in candidates:
        text = read(rel)
        for m in PATH_RE.finditer(text):
            ref = m.group(1)
            if ref.startswith(("http", "..")) or "{" in ref:
                continue
            if (ROOT / ref).exists() or (ROOT / rel).parent.joinpath(ref).exists():
                continue
            if Path(ref).name in names:
                continue
            # 与 check_doc_code_refs 同判据:文档明说「不存在/已删除/别去找」是有意记载
            if _negated_ref(text, ref):
                continue
            broken.append(f"{rel} → {ref}")

    if broken:
        shown = broken[:8]
        more = f" 等 {len(broken)} 处" if len(broken) > 8 else ""
        add(WARN, "文档链接", "引用了仓库里不存在的文件：" + "；".join(shown) + more)
    else:
        add(INFO, "文档链接", "全部可解析")


# --------------------------------------------- 8. 台账统计与分析层必须同步
def check_ledger_stats() -> None:
    """CSV 是真源，md 统计段是分析层——「改 CSV 必须同步 md 统计」是台账维护约定，
    但 2026-11-20 实际漂移过（md 说 90、CSV 已 96，跨会话追加时最容易漏的就是同步统计）。
    """
    import csv
    from collections import Counter

    csv_path = ROOT / "eval" / "analysis" / "defects_ledger.csv"
    if not csv_path.exists():
        add(WARN, "台账统计", "eval/analysis/defects_ledger.csv 不存在")
        return
    with open(csv_path, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    tiers = Counter(r["tier"] for r in rows)
    actual = (len(rows), tiers.get("A", 0), tiers.get("B", 0), tiers.get("C", 0))

    md = read("eval/analysis/defects_ledger.md")
    m = re.search(
        r"\*\*总数\s*(\d+)\*\*\s*=\s*A\s*(\d+)\s*/\s*B\s*(\d+)\s*/\s*C\s*(\d+)", md
    )
    if not m:
        add(WARN, "台账统计", "defects_ledger.md 统计段没有『**总数 N** = A x / B y / C z』")
        return
    claimed = tuple(int(x) for x in m.groups())
    if claimed != actual:
        add(
            ERROR,
            "台账统计",
            f"md 说 总数{claimed[0]}=A{claimed[1]}/B{claimed[2]}/C{claimed[3]}，"
            f"CSV 实际 总数{actual[0]}=A{actual[1]}/B{actual[2]}/C{actual[3]}"
            "——改台账后必须同步 md 统计段",
        )
    else:
        add(
            INFO,
            "台账统计",
            f"{actual[0]} 条（A{actual[1]}/B{actual[2]}/C{actual[3]}），md 与 CSV 一致",
        )


# --------------------------------------------- 9. 已删文件不该再被当成活文档
def check_no_dead_docs() -> None:
    dead = [
        "backend/notes_out",
        "backend/tmp/qa_exports",
    ]
    present = [d for d in dead if (ROOT / d).exists()]
    if present:
        add(INFO, "清理残留", "运行时目录存在（正常，落盘会重建）：" + "、".join(present))


# --------------------------------------------- 10. 视图 script 行数闸(AGENTS §9)
VIEW_SCRIPT_LIMIT = 1000


def _view_script_lines(path: Path) -> int:
    """<script> 段行数(含 <script setup lang="ts"> 与 </script> 边界行)。

    多段 script(SFC 允许 <script> + <script setup>)时累加。
    """
    total = 0
    inside = False
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = line.strip()
        if stripped.startswith("<script"):
            inside = True
            total += 1
            continue
        if inside:
            total += 1
            if "</script>" in stripped:
                inside = False
    return total


def _view_exemptions() -> dict[str, int]:
    """AGENTS.md §9 豁免表:视图名 → 登记时行数(| QaView.vue | 1234 | ...)。

    只认数据行(含 .vue),表头/分隔行/「（空）」占位行都不算。
    """
    out: dict[str, int] = {}
    for line in read("AGENTS.md").splitlines():
        s = line.strip()
        if not s.startswith("|") or ".vue" not in s:
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        name = cells[0]
        if not name.endswith(".vue"):
            continue
        try:
            out[name] = int(cells[1]) if len(cells) > 1 and cells[1].isdigit() else 0
        except ValueError:
            out[name] = 0
    return out


def check_view_script_limit() -> None:
    """视图 script 超 1000 行必须「做决定」:真拆(先测后拆)或豁免登记(AGENTS §9)。

    主人 2026-11-26 拍板:闸的语义是「必须决定」不是「必须拆」——没有自然边界的视图
    登记豁免即可(send() 读写 16 个父状态的历史教训:硬拆 props/emit 比大文件更难读)。
    """
    views_dir = ROOT / "frontend" / "src" / "views"
    if not views_dir.is_dir():
        add(INFO, "视图行数", "frontend/src/views 不存在,跳过")
        return
    exempt = _view_exemptions()
    over: list[str] = []
    stale: list[str] = []
    for path in sorted(views_dir.glob("*.vue")):
        n = _view_script_lines(path)
        name = path.name
        if n > VIEW_SCRIPT_LIMIT and name not in exempt:
            over.append(f"{name}={n}")
        elif n <= VIEW_SCRIPT_LIMIT and name in exempt:
            stale.append(f"{name}={n}")
    if over:
        add(
            ERROR,
            "视图行数",
            f"script 超 {VIEW_SCRIPT_LIMIT} 行且未登记豁免:{'、'.join(over)}"
            "——要么沿真实边界先测后拆,要么在 AGENTS.md §9 豁免表登记理由(不许为凑行数硬拆)",
        )
    if stale:
        add(
            WARN,
            "视图行数",
            f"豁免表过时(已回落 {VIEW_SCRIPT_LIMIT} 行内,删掉这几行):{'、'.join(stale)}",
        )
    if not over and not stale:
        peak = max((_view_script_lines(p) for p in views_dir.glob("*.vue")), default=0)
        if exempt:
            note = f"豁免 {len(exempt)} 个（{', '.join(f'{k}={v}' for k, v in exempt.items())}）"
        else:
            note = "无豁免"
        add(INFO, "视图行数", f"最高 {peak} 行，{note}")


# --------------------------------------------- 11. 活文档 ↔ 代码 引用存活(2026-11-29)
# 为什么加这条:原 check_links 只扫 5 份文档、且只问「文件在不在」。
# 实测漏掉了真实漂移——note-format.md 附录说「§2 编号规则 → rewrite/outline.py
# number_headings()」,而主链路早在 v21 就搬到 organizer.py 了;**文件还在,职责走了**。
# 这一类(「文档指向的模块已退居二线」)是静态检查能抓到的最有价值的一类漂移。

# 活文档 = 必须与代码保持一致的面板/契约;历史档案(delivery/ 交付块、proposal、
# review-*.md、ADR 的历史决策记录)不在此列——它们记录的是「当时的事实」,
# 改它等于篡改历史(与 check_links 的分寸一致)。
LIVING_DOCS = [
    "README.md",
    "STATUS.md",
    "NAVIGATION.md",
    "AGENTS.md",
    "HANDOFF.md",
    "docs/api.md",
    "docs/note-format.md",
    "docs/glossary.md",
    "docs/deployment-checklist.md",
]

# 代码索引范围(定向遍历,不 rglob 全仓——仓库里有 3 万个 node_modules 文件)
_INDEX_DIRS = [
    "backend/app",
    "backend/scripts",
    "backend/tests",
    "backend/eval",
    "frontend/src",
    "scripts",
]

_DEF_RE = re.compile(
    r"^\s*(?:async\s+)?def\s+([A-Za-z_]\w*)"
    r"|^\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)"
    r"|^(?:export\s+)?(?:const|let)\s+([A-Za-z_$][\w$]*)",
    re.M,
)


def _symbol_index() -> dict[str, set[str]]:
    """符号 → 定义所在文件集合。进程内缓存,一次构建多次复用。"""
    cached = getattr(_symbol_index, "_cache", None)
    if cached is not None:
        return cached
    idx: dict[str, set[str]] = {}
    for d in _INDEX_DIRS:
        base = ROOT / d
        if not base.is_dir():
            continue
        for p in base.rglob("*"):
            if p.suffix not in (".py", ".ts", ".vue") or not p.is_file():
                continue
            rel = str(p.relative_to(ROOT)).replace("\\", "/")
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for m in _DEF_RE.finditer(text):
                name = m.group(1) or m.group(2) or m.group(3)
                idx.setdefault(name, set()).add(rel)
    _symbol_index._cache = idx  # type: ignore[attr-defined]
    return idx


def _is_main_path(rel: str) -> bool:
    """主链路 = 生产代码。只剩测试/脚本/离线回填引用 = 已退居二线。"""
    return rel.startswith(("backend/app/", "frontend/src/"))


# `file.py` 后面紧跟(同一分句内,允许 `::`/`的`/`里的`/` ` 等连接)的反引号符号,
# 才算「文档断言该文件提供该符号」。
# 窗口必须紧(2026-11-29 实测:放到 200 字符会把「同一行里顺带提到的另一个文件的符号」
# 也算进来 → 6 条假阳)。分句边界 = 。；;、,和换行。
_PAIR_RE = re.compile(r"`([A-Za-z0-9_\-./]+\.(?:py|ts|vue))`([^。；;、,\n]{0,40})")
_SYM_RE = re.compile(r"`([A-Za-z_$][\w$]*)`")
# 连接词白名单:文件名与符号之间只能出现这些(或 `::`/空格)
_CONNECTORS = re.compile(r"^[\s的里中:：>`（）()\[\]*|·/、—-]*$")


def _distinctive(sym: str) -> bool:
    """只认特征名,避开 `app`/`mode`/`note`/`git` 这类普通英文词撞标识符的噪声。

    门槛:含下划线且 ≥6 字符(action_log),或 camelCase 且 ≥8 字符(resolveImgConfig)。
    """
    if "_" in sym and len(sym) >= 6:
        return True
    return bool(re.search(r"[a-z][A-Z]", sym)) and len(sym) >= 8


# 文档可以点名这些「有意不进 git」的产物(探针区 gitignore 设计如此,
# 交付块/STATUS 里引用它们是指向「本机可跑的取证脚本」,不是断裂链接)
UNTRACKED_OK_PREFIX = ("tmp/", "backend/tmp/")


def _tracked_files() -> dict[str, str]:
    """文件名 → 仓库相对路径(重名取字典序首个)。用 git ls-files 建,快且口径等于
    「CI 里这份文档的引用能不能落地」。"""
    cached = getattr(_tracked_files, "_cache", None)
    if cached is not None:
        return cached
    files: dict[str, str] = {}
    for line in git("ls-files").splitlines():
        line = line.strip()
        if line:
            files.setdefault(Path(line).name, line.replace("\\", "/"))
    _tracked_files._cache = files  # type: ignore[attr-defined]
    return files


def _resolve_ref(ref: str) -> tuple[Path | None, str]:
    """把文档里的路径引用解析到真实文件。返回 (路径 or None, 仓库相对路径)。

    文档常写短路径(`outline.py` 其实在 `backend/app/service/rewrite/`),
    所以先按完整路径找,找不到再按 basename 兜底——但**兜底成功也要返回真实路径**,
    因为调用方还要拿它做符号检查(2026-11-29 踩过:兜底后直接 continue,导致
    「文件还在但职责搬走了」这类漂移全部漏检)。
    """
    direct = ROOT / ref
    if direct.is_file():
        return direct, ref
    hit = _tracked_files().get(Path(ref).name)
    if hit:
        return ROOT / hit, hit
    return None, ref


_NEGATION_WORDS = ("不存在", "已删除", "已删", "已退役", "别去找", "不再存在", "已移除", "退役")


def _negated_ref(text: str, ref: str) -> bool:
    """引用附近有否定词 → 文档是在说「这个东西没有/已经删了」,不算断裂链接。

    为什么需要:历史变更记录会写「删 `charter.md`」,AGENTS 新会话清单会写
    「`docs/architecture.md` 不存在,别去找」——这类**提及一个不存在的文件本身就是
    文档的正确内容**,当成断裂会逼人删掉必要的告警(2026-11-30 实测 4 条假阳)。
    """
    for m in re.finditer(re.escape(ref), text):
        window = text[max(0, m.start() - 60) : m.end() + 60]
        if any(w in window for w in _NEGATION_WORDS):
            return True
    return False


def check_doc_code_refs() -> None:
    """活文档里点名的代码文件/符号必须真的还存在、且还在文档说的那个文件里。"""
    if not LIVING_DOCS:
        return
    missing_doc = [rel for rel in LIVING_DOCS if not (ROOT / rel).exists()]
    if missing_doc:
        add(ERROR, "文档引用", "活文档清单里的文件不存在：" + "、".join(missing_doc))
        return

    symbols = _symbol_index()
    broken_file: list[str] = []
    moved: list[str] = []
    for rel in LIVING_DOCS:
        text = read(rel)
        for m in _PAIR_RE.finditer(text):
            ref, gap = m.group(1), m.group(2)
            if ref.startswith(("http", "..")) or "{" in ref:
                continue
            if ref.startswith(UNTRACKED_OK_PREFIX):
                continue  # 有意不进 git 的探针区产物
            target, resolved = _resolve_ref(ref)
            if target is None:
                if _negated_ref(text, ref):
                    continue  # 文档明说「不存在/已删/已退役」→ 是有意的历史/告警记载
                broken_file.append(f"{rel} → {ref}")
                continue
            # 文件在 → 再查它是否真的提供文档点名的那几个符号
            try:
                src = target.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for sm in _SYM_RE.finditer(gap):
                if not _CONNECTORS.match(gap[: sm.start()]):
                    continue  # 文件名与符号之间夹了别的实词 = 不是同一断言,跳过
                sym = sm.group(1)
                if not _distinctive(sym) or sym in src:
                    continue
                homes = symbols.get(sym)
                if not homes:
                    continue  # 全仓无定义:可能是外部库/enum 值,不管
                main_homes = sorted(h for h in homes if _is_main_path(h))
                where = "、".join(main_homes) if main_homes else "、".join(sorted(homes))
                kind = "已迁至主链路" if main_homes else "仅剩离线/测试引用"
                moved.append(f"{rel} 称 `{ref}` 有 `{sym}`（{kind}：{where}）")

    if broken_file:
        add(ERROR, "文档引用", "活文档引用了不存在的文件：" + "；".join(broken_file[:6]))
    if moved:
        add(
            WARN,
            "文档引用",
            f"{len(moved)} 处「文件还在但职责搬走了」（文档描述可能过时）："
            + "；".join(moved[:5])
            + (" 等" if len(moved) > 5 else ""),
        )
    if not broken_file and not moved:
        add(INFO, "文档引用", f"{len(LIVING_DOCS)} 份活文档的文件/符号引用全部存活")


# ------------------------------------- 12. 围栏类型:prompt 教的和契约写的一致吗
_FENCE_RE = re.compile(r"```([a-z][a-z0-9]*)")
# 这些是通用的语言围栏,不算「产品特性围栏」,不参与比对
_PLAIN_LANGS = {
    "python", "javascript", "typescript", "bash", "shell", "sql", "json", "yaml",
    "html", "css", "js", "ts", "text", "log", "diff", "xml", "ini", "toml", "sh",
    "java", "go", "rust", "c", "cpp", "php", "ruby", "markdown", "md", "csv",
}


def check_fence_drift() -> None:
    """prompt 教模型用的产品特性围栏,必须都在笔记契约 note-format.md 里登记。

    反方向的漂移(契约写了但 prompt 不提)只会让特性少用,不误导,故不报。
    """
    blocked = read("docs/note-format.md")
    if not blocked:
        return
    declared = set(_FENCE_RE.findall(blocked)) - _PLAIN_LANGS

    taught: set[str] = set()
    for rel in ("backend/app/service/qa/answerer.py", "backend/app/service/qa/summarizer.py"):
        taught |= set(_FENCE_RE.findall(read(rel))) - _PLAIN_LANGS

    missing = sorted(taught - declared)
    if missing:
        langs = "、".join(f"```{x}" for x in missing)
        add(
            WARN,
            "围栏一致性",
            f"prompt 教模型用 {langs}，但 docs/note-format.md §3 未登记（契约落后于实现）",
        )
    else:
        add(INFO, "围栏一致性", f"prompt 提到的 {len(taught)} 类围栏契约均已登记")


# --------------------------------- 13. 活文档对码台账:机器抓不到的靠人定期对
# 为什么需要这条:像「note-format.md §7 描述了一道根本不存在的格式校验环节」
# 这种**凭空断言**,机器判不了——没有可机械比对的对象。唯一治本是给人定复审周期,
# 把「上次人工通读对码是哪天」记成数据,超期就提醒,而不是指望谁记得。

def _review_ledger() -> dict[str, str]:
    """从 AGENTS.md 的对码台账表读 {文档: 上次对码日期}。

    定位方式:找到「活文档对码」小节(标题可能带副标题),在其中找日期表格行。
    2026-11-29 教训:原来硬匹配「活文档对码台账」整串,小节改名后静默失效 →
    改为匹配稳定的前缀「活文档对码」。
    """
    text = read("AGENTS.md")
    marker = "活文档对码"
    if marker not in text:
        return {}
    section = text[text.index(marker) :]
    ledger: dict[str, str] = {}
    for line in section.splitlines():
        m = re.match(r"\|\s*`?([\w./\-]+\.md)`?\s*\|\s*(\d{4}-\d{2}-\d{2})\s*\|", line)
        if m:
            ledger[m.group(1)] = m.group(2)
    return ledger


def check_doc_review_ledger(days: int = 90) -> None:
    """活文档超期未对码 → WARN。台账本身缺项 → WARN。"""
    ledger = _review_ledger()
    if not ledger:
        add(
            WARN,
            "对码台账",
            "AGENTS.md 缺「活文档对码台账」表——机器抓不到的语义漂移没有兜底",
        )
        return

    import datetime as _dt

    today = _dt.date.today()
    unregistered = [d for d in LIVING_DOCS if d not in ledger]
    stale: list[str] = []
    for doc, day in ledger.items():
        try:
            when = _dt.date.fromisoformat(day)
        except ValueError:
            stale.append(f"{doc} 日期格式错({day})")
            continue
        age = (today - when).days
        if age > days:
            stale.append(f"{doc} 已 {age} 天未对码")

    if unregistered:
        add(WARN, "对码台账", f"未登记对码日期：{'、'.join(unregistered)}")
    if stale:
        add(WARN, "对码台账", f"超期 {days} 天：{'；'.join(stale)}")
    if not unregistered and not stale:
        add(INFO, "对码台账", f"{len(ledger)} 份活文档均在 {days} 天对码周期内")


# ------------------------- 14. 改动耦合:你动了 X,哪些文档在描述 X?(2026-11-29)
# 为什么加这条:§9.5 台账是「按日期」兜底,等于「90 天内没人碰过这文档才提醒」——
# 太晚。真正的触发条件应该是「你刚改了它描述的东西」:此刻我脑子里正好有上下文,
# 顺手对一遍成本最低;等三个月后早就忘了为什么这么写。
#
# 语义判断仍由 AI 做(机器判不了「文档说的行为对不对」),但**机器负责把我领到
# 该看的那份文档面前** —— 把「记得去检查」变成「不做就报出来」。

# 只对「描述行为/契约」的文档做耦合提醒。STATUS 与 HANDOFF 不进:它们大量引用代码
# 是为了记历史交付(STATH 的批次行),每批都必然触发 = 噪声淹掉信号。
COUPLED_DOCS = [
    "docs/note-format.md",
    "docs/api.md",
    "docs/glossary.md",
    "README.md",
    "NAVIGATION.md",
]

_FILE_REF_ONLY_RE = re.compile(r"`([A-Za-z0-9_\-./]+\.(?:py|ts|vue))`")


def _doc_file_map() -> dict[str, set[str]]:
    """文档 → 它引用到的仓库文件(相对路径,已解析短路径)。"""
    cached = getattr(_doc_file_map, "_cache", None)
    if cached is not None:
        return cached
    mapping: dict[str, set[str]] = {}
    for rel in COUPLED_DOCS:
        if not (ROOT / rel).exists():
            continue
        refs: set[str] = set()
        for m in _FILE_REF_ONLY_RE.finditer(read(rel)):
            ref = m.group(1)
            if ref.startswith(("http", "..", "tmp/", "backend/tmp/")):
                continue
            _target, resolved = _resolve_ref(ref)
            if resolved:
                refs.add(resolved)
        mapping[rel] = refs
    _doc_file_map._cache = mapping  # type: ignore[attr-defined]
    return mapping


def _changed_files() -> list[str]:
    """本次改动涉及的代码文件。

    两路合取,覆盖两个时机:
    - 工作区/暂存区改动 → pre-commit 时能提醒
    - 已提交但未推的提交 → 推之前还能补救(等 CI 才发现就晚了)
    """
    changed: set[str] = set()

    # porcelain 每行形如 " M path" / "?? path",前 2 字符是状态码,文件名从第 4 字符起
    for line in git("status", "--porcelain").splitlines():
        if len(line) > 3:
            path = line[3:].strip().replace("\\", "/")
            # 重命名显示为 "old -> new",取 new
            if " -> " in path:
                path = path.split(" -> ", 1)[1].strip()
            if path:
                changed.add(path)

    for line in git("diff", "--name-only", "origin/master...HEAD").splitlines():
        line = line.strip().replace("\\", "/")
        if line:
            changed.add(line)

    return sorted(f for f in changed if f.endswith((".py", ".ts", ".vue")))


def check_doc_change_coupling() -> None:
    """改了代码文件,而某份契约文档正引用着它 → 提醒我此刻复核那份文档。

    **怎么消掉这条 WARN**:按 §9.5 逐条核对完并把台账日期更新到今天,它就自动消失。
    这就是设计意图——WARN 不是「要关掉的警报」,而是「你还没登记对码」的状态显示。
    """
    mapping = _doc_file_map()
    changed = _changed_files()
    if not changed:
        add(INFO, "改动耦合", "本次无代码改动,无需复核契约文档")
        return

    import datetime as _dt

    ledger = _review_ledger()
    today = _dt.date.today().isoformat()

    hits: list[str] = []
    pending: list[str] = []
    for doc, refs in mapping.items():
        touched = sorted(refs & set(changed))
        if not touched:
            continue
        hits.append(f"{doc}（引用了 {', '.join(touched)}）")
        # 台账日期 != 今天 → 这份文档还没对码
        if ledger.get(doc) != today:
            pending.append(doc)

    if not hits:
        add(INFO, "改动耦合", f"本次改的 {len(changed)} 个代码文件未被契约文档引用")
        return
    if not pending:
        add(INFO, "改动耦合", f"改动涉及的 {len(hits)} 份文档今日均已对码")
        return

    add(
        WARN,
        "改动耦合",
        f"你改了这些文件,以下契约文档描述着它们且**今日未对码**：{'；'.join(hits)}。"
        "→ 按 AGENTS §9.5 逐条核对文档里的行为断言（找不到实现落点就改文档），"
        f"然后把台账里这些文档的日期更新为 {today}，本条即消失",
    )


# ------------------------------------- 15. 数字副本:同一个数写在多处必须同值
# 为什么加(2026-11-30 全库漂移审计):7 处真漂移里 4 处是同一个病——「一个数写
# 在好几处,只同步了一处」。doc_lint 原先只认 STATUS 那**一处**加粗声明,于是:
#   · STATUS 自己的「测试基线」代码块写 796(加粗真源早已 837)——同一份文件两个数
#   · glossary 基线词条停在 775(落后 62)
#   · NAVIGATION 自证测试数写 29(实际 31,CI 加了两条基线闸后没跟)
# 这些副本漂了闸一声不吭。本条把「当前值」类数字全部对**计算出的真源**核验:
#   真源 = 代码/仓库现状,不是另一份文档(文档互抄只会一起错)
# 历史记录不受影响:轨迹里的 `→ **423**`、变更记录里的「796→837」都不匹配下列形状。
NUMERIC_COPY_SHAPES: list[tuple[str, str, str]] = [
    # (正则, 真源 key, 人话名)  —— 只收「约定为当前值」的写法,历史叙述不匹配
    (r"基线\s*\*\*(\d{2,4})\s*passed\*\*", "baseline", "当前基线"),
    (r"当前\s*\*\*(\d{2,4})\s*passed", "baseline", "当前基线"),
    (r"(\d{2,4})\s*passed,?\s*1\s*xfailed", "baseline", "当前基线"),
    (r"(\d{1,2})\s*项检查", "lint_checks", "doc_lint 检查项数"),
    (r"自证测试[^\n]{0,20}?\*\*(\d{1,3})\s*条\*\*", "selftest_cases", "闸自证测试条数"),
    (r"(\d{1,3})\s*个端点", "endpoints", "API 端点总数"),
]


def _selftest_case_count() -> int | None:
    """self-证测试的真实条数 —— 口径就是 pytest --collect-only(含 parametrize 展开)。

    静态数 `def test_` 会漏掉 parametrize 展开的用例(实测 25 vs 31),所以真跑收集。
    收集失败返回 None(由调用方降级成 WARN,不许静默跳过)。
    """
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "scripts/test_doc_lint_checks.py",
             "--collect-only", "-q", "-p", "no:cacheprovider"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"(\d+)\s+tests?\s+collected", proc.stdout + proc.stderr)
    return int(m.group(1)) if m else None


def _numeric_truth() -> dict[str, int | None]:
    """每个真源都从仓库现状算出来,不从另一份文档抄。"""
    baseline_m = re.search(r"基线\s*\*\*(\d{2,4})\s*passed\*\*", read("STATUS.md"))
    endpoints = sum(
        len(re.findall(r"@router\.(get|post|put|patch|delete)\(", p.read_text(encoding="utf-8")))
        for p in (ROOT / "backend" / "app" / "api").glob("*.py")
    )
    return {
        "baseline": int(baseline_m.group(1)) if baseline_m else None,
        "lint_checks": len(ALL_CHECKS),
        "selftest_cases": _selftest_case_count(),
        "endpoints": endpoints,
    }


def check_numeric_copies() -> None:
    truth = _numeric_truth()
    unknown = sorted(k for k, v in truth.items() if v is None)
    if unknown:
        add(WARN, "数字副本", f"这些真源算不出来,跳过比对：{'、'.join(unknown)}")

    scanned = 0
    for rel in LIVING_DOCS:
        text = read(rel)
        if not text:
            continue
        for line_no, line in enumerate(text.splitlines(), 1):
            # 变更记录/历史轨迹是「当时的事实」,不回改——整行含箭头迁移写法就跳过
            if "→" in line and re.search(r"\d+\s*→\s*\*?\*?\d+", line):
                continue
            for pattern, key, label in NUMERIC_COPY_SHAPES:
                want = truth.get(key)
                if want is None:
                    continue
                for found in re.findall(pattern, line):
                    scanned += 1
                    got = int(found)
                    if got != want:
                        add(
                            ERROR,
                            "数字副本",
                            f"{rel}:{line_no} 写 {label} = {got}，真源算出 {want}"
                            f"（同一个数别抄在多处；改不动就删掉副本，只留真源）",
                        )
    if scanned and not any(name == "数字副本" and lvl == ERROR for lvl, name, _ in results):
        add(INFO, "数字副本", f"{scanned} 处当前值副本与真源一致")


# 检查项注册表：顺序即执行顺序。注释里写死「N 项检查」的文档对的就是它的长度，
# 所以增删检查项必须让文档跟着变(这条自我指涉不是炫技,是让「14 项」这类
# 数字再也不会只是历史遗留的化石)
ALL_CHECKS = (
    check_api_version,
    check_test_baseline,
    check_endpoint_count,
    check_log_coverage,
    check_delivery_coverage,
    check_freshness,
    check_ledger_stats,
    check_links,
    check_no_dead_docs,
    check_view_script_limit,
    check_doc_code_refs,
    check_fence_drift,
    check_doc_review_ledger,
    check_doc_change_coupling,
    check_numeric_copies,
)


def main() -> int:
    quiet = "--quiet" in sys.argv
    for fn in ALL_CHECKS:
        try:
            fn()
        except Exception as exc:  # 检查项自身崩了也要能看见
            add(ERROR, fn.__name__, f"检查本身出错：{exc}")

    order = {ERROR: 0, WARN: 1, INFO: 2}
    results.sort(key=lambda r: (order[r[0]], r[1]))
    errors = sum(1 for r in results if r[0] == ERROR)
    warns = sum(1 for r in results if r[0] == WARN)

    print("=" * 64)
    print(f"doc_lint · baleen 文档一致性    ERROR {errors} / WARN {warns}")
    print("=" * 64)
    for level, check, msg in results:
        if quiet and level == INFO:
            continue
        mark = {ERROR: "✗", WARN: "!", INFO: "·"}[level]
        print(f"{mark} [{level:<5}] {check:<12} {msg}")

    if errors == 0 and warns == 0:
        print("\n文档与代码一致。")
    elif errors:
        print("\n有 ERROR：提交前必须修掉。")
    else:
        print("\n只有 WARN：确认后可在交付块里认账。")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
