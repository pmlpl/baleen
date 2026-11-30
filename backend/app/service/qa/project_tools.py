"""项目目录问答的三个 agent 工具:list_dir / read_file / grep_code(ADR 0011)。

为什么是工具而不是「把项目压成摘要喂进去」:学项目要的是**自己翻**——目录结构、
文件边界、代码与文档的对应关系,压成一份报告就全没了。Claude Code 同理(`Glob`
找文件、`Read` 读单文件、`Grep` 跨文件搜),从不把仓库整层塞进上下文。

沙箱边界(代码层,不靠模型自觉):
- 所有路径都经 ``resolve_within``——绝对路径、`..`、符号链接逃逸一律拒绝;
- 排除目录/二进制不进树,也不被 grep 扫(否则 ``.git`` 一个项目就灌爆预算);
- 大文件分页、匹配数封顶——工具结果本身再进 ``TOOL_RESULT_TOKEN_BUDGET`` 截断
  (``app/service/qa/agent.py``),两道闸都不放水。

不引 ripgrep:本机零依赖,``Path.rglob`` + ``fnmatch`` 够用(项目是本机目录,不是
海量语料检索);要跨行/正则高级特性时,让模型改读文件而不是升级搜索器。
"""

from __future__ import annotations

from collections.abc import Iterator
from fnmatch import fnmatch
from pathlib import Path, PurePosixPath, PureWindowsPath

# ---- 预算(照 agent.py 顶部常量的写法;工具结果还会再被 TOOL_RESULT_TOKEN_BUDGET 截)----
PROJECT_INDEX_TOKEN_BUDGET = 12_000  # 目录树喂 system 的上限(≈4.8 万字符),超了提示用 list_dir
MAX_LIST_ENTRIES = 300  # 单层列出的条目上限
MAX_READ_CHARS = 100_000  # read_file 单次返回上限(超出按行号继续翻)
PAGING_THRESHOLD_BYTES = 256 * 1024  # 超此体积必须带 offset/limit 才读(Claude Code 同口径)
SKIP_FILE_BYTES = 1_048_576  # >1MB 跳过(锁文件/数据库/生成物)
MAX_GREP_MATCHES = 80  # grep 命中条数上限(再多的说明关键词太泛,该让模型收窄)
MAX_GREP_FILE_BYTES = 512 * 1024  # 单文件 grep 上限
INDEX_MAX_LINES = 1500  # 目录树行数硬顶
INDEX_DEPTH = 3  # 目录树展开深度(条目过多时才折,小项目整树照给;更深用 list_dir 逐层钻)
INDEX_COLLAPSE_MIN_ENTRIES = 300  # 条目数超过它才按 INDEX_DEPTH 折深层(否则整树照给)

# 这些目录永远不进树/不被扫:依赖、缓存、构建产物、VCS 元数据
EXCLUDED_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        "venv",
        ".venv",
        "env",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "dist",
        "build",
        "out",
        ".idea",
        ".vscode",
        ".next",
        "target",
        ".tox",
    }
)

# 二进制:不进树(标不出内容)、不读、不 grep。扩展名一律小写比较
BINARY_EXTS = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".bmp",
        ".ico",
        ".tif",
        ".tiff",
        ".pdf",
        ".zip",
        ".tar",
        ".gz",
        ".7z",
        ".rar",
        ".exe",
        ".dll",
        ".so",
        ".dylib",
        ".bin",
        ".dat",
        ".db",
        ".sqlite",
        ".mp3",
        ".mp4",
        ".mov",
        ".avi",
        ".mkv",
        ".wav",
        ".aac",
        ".flac",
        ".woff",
        ".woff2",
        ".ttf",
        ".otf",
        ".eot",
        ".pyc",
        ".pyo",
        ".class",
        ".jar",
        ".war",
        ".lock",
    }
)

_TEXT_ENCODINGS = ("utf-8-sig", "gb18030")


def _is_binary_name(name: str) -> bool:
    return Path(name).suffix.lower() in BINARY_EXTS


def _iter_files(root: Path) -> Iterator[Path]:
    """项目内所有候选文本文件:排除目录/符号链接/二进制名/超大文件。

    符号链接目录整个跳过——``rglob`` 不追它,但要保证排序确定(按 posix 相对路径)。
    """
    seen: set[Path] = set()
    for path in sorted(root.rglob("*")):
        try:
            if path in seen or path.is_symlink():
                continue
            seen.add(path.resolve())
        except OSError:
            continue
        if any(part in EXCLUDED_DIRS for part in path.relative_to(root).parts[:-1]):
            continue
        if not path.is_file():
            continue
        if _is_binary_name(path.name):
            continue
        try:
            if path.stat().st_size > SKIP_FILE_BYTES:
                continue
        except OSError:
            continue
        yield path


def _read_text(path: Path, budget: int) -> str | None:
    """读文本文件(按 baleen 的编码口径 utf-8-sig → gb18030);二进制/读失败返回 None。"""
    raw = path.read_bytes()[:budget]
    for enc in _TEXT_ENCODINGS:
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return None


def resolve_within(root: Path, rel: str) -> Path | None:
    """把相对路径解析到 root 之内;越界返回 None(调用方给模型一句人话)。

    空参 = 项目根本身(list_dir 空参、grep 不限目录都用它),不是错误。
    拒绝:绝对路径、`..` 逃出、符号链接指向 root 之外。
    """
    root_resolved = root.resolve()
    raw = (rel or "").strip()
    # 绝对路径判定必须在剥斜杠**之前**:否则 "/etc/passwd" 被 strip 成 etc/passwd,
    # 变成项目内的相对路径放行(2026-11-30 测试抓到的沙箱逃逸)
    if raw.startswith(("/", "\\")) or (len(raw) > 2 and raw[1] == ":"):
        return None  # POSIX 绝对 / Windows 盘符绝对
    cleaned = raw.strip("/")
    if not cleaned:
        return root_resolved  # 空参 = 项目根本身
    parts = PureWindowsPath(cleaned.replace("\\", "/")).parts or PurePosixPath(cleaned).parts
    norm: list[str] = []
    for part in parts:
        if part in (".", ""):
            continue
        if part == "..":
            if not norm:
                return None  # 从 root 往上一级 = 逃逸
            norm.pop()
            continue
        norm.append(part)
    target = (root_resolved / PurePosixPath(*norm)).resolve() if norm else root_resolved
    if not target.is_relative_to(root_resolved):
        return None
    return target


def list_dir(root: Path, rel: str = "") -> str:
    """列一个目录:子目录在前、文件在后,超出上限截断并明说还有多少。"""
    target = resolve_within(root, rel)
    if target is None:
        return "(路径越界或格式不对:请给项目内的相对路径,不带盘符、不用 ..)"
    if not target.is_dir():
        return f"(不是目录或不存在:{rel or '.'})"
    entries = sorted(
        (e for e in target.iterdir() if e.name not in EXCLUDED_DIRS),
        key=lambda p: (not p.is_dir(), p.name.lower()),
    )
    lines: list[str] = []
    for entry in entries[:MAX_LIST_ENTRIES]:
        name = entry.name
        suffix = ""
        if entry.is_symlink():
            suffix = " [符号链接]"
        elif entry.is_dir():
            suffix = "/"
        elif _is_binary_name(name):
            suffix = " [二进制]"
        lines.append(f"{name}{suffix}")
    if len(entries) > MAX_LIST_ENTRIES:
        lines.append(f"(还有 {len(entries) - MAX_LIST_ENTRIES} 项未列出)")
    return "\n".join(lines) if lines else "(空目录)"


def read_file(root: Path, rel: str, offset: int = 1, limit: int | None = None) -> str:
    """读单个文件的一段,带行号(``   12→内容``),便于模型引用具体行。

    offset/limit 是**行号**(1 起),不是字符数——模型看的是行,分页也按行。
    超 ``PAGING_THRESHOLD_BYTES`` 且没给分页参数 → 提示分页而不是硬塞。
    """
    target = resolve_within(root, rel)
    if target is None:
        return "(路径越界或格式不对:请给项目内的相对路径,不带盘符、不用 ..)"
    if not target.is_file():
        return f"(不存在或不是文件:{rel})"
    if _is_binary_name(target.name):
        return f"(二进制文件,不读内容:{rel})"
    size = target.stat().st_size
    if size > PAGING_THRESHOLD_BYTES and (offset is None or offset <= 1) and limit is None:
        return (
            f"(文件 {size / 1024:.0f}KB 较大:请带 offset/limit 分页读,"
            f"或用 grep_code 先定位到具体行)"
        )
    text = _read_text(target, SKIP_FILE_BYTES)
    if text is None:
        return f"(读不到文本内容,可能是二进制或编码不支持:{rel})"
    if size > SKIP_FILE_BYTES:
        return f"(文件 {size / 1024:.0f}KB 超过 {SKIP_FILE_BYTES // 1024}KB 上限,不读)"

    lines = text.splitlines()
    start = max(1, offset or 1)
    end = len(lines) if limit is None else min(len(lines), start - 1 + max(1, limit))
    selected = lines[start - 1 : end]
    width = len(str(end))
    body = "\n".join(f"{i:>{width}}→{ln}" for i, ln in enumerate(selected, start=start))
    header = f"# {rel}  行 {start}-{end}/{len(lines)}"
    if end < len(lines):
        header += f"  (还有 {len(lines) - end} 行,继续传 offset={end + 1})"
    if not body:
        return f"{header}\n(该区间没有内容)"
    return f"{header}\n{body}"[:MAX_READ_CHARS]


def grep_code(
    root: Path, pattern: str, path_glob: str | None = None, max_matches: int = MAX_GREP_MATCHES
) -> str:
    """跨文件搜文本,输出 ``相对路径:行号: 内容``。

    纯文本子串匹配(大小写不敏感),不是正则——模型传正则进来只会得到「按字面找」。
    ``path_glob`` 是 fnmatch 模式,同时匹配文件名与相对路径(``*.py`` / ``docs/*``)。
    """
    needle = (pattern or "").strip().lower()
    if not needle:
        return "(搜索词为空)"
    cap = min(max(1, max_matches), MAX_GREP_MATCHES)
    hits: list[str] = []
    files_scanned = 0
    for path in _iter_files(root):
        rel = path.relative_to(root).as_posix()
        if path_glob and not (
            fnmatch(path.name.lower(), path_glob.lower()) or fnmatch(rel.lower(), path_glob.lower())
        ):
            continue
        try:
            if path.stat().st_size > MAX_GREP_FILE_BYTES:
                continue
        except OSError:
            continue
        text = _read_text(path, MAX_GREP_FILE_BYTES)
        if text is None:
            continue
        files_scanned += 1
        for lineno, line in enumerate(text.splitlines(), start=1):
            if needle in line.lower():
                hits.append(f"{rel}:{lineno}: {line.strip()[:200]}")
                if len(hits) >= cap:
                    break
        if len(hits) >= cap:
            break
    if not hits:
        return f"(没有命中「{pattern}」;扫了 {files_scanned} 个文本文件)"
    note = f"\n(扫了 {files_scanned} 个文件,命中 {len(hits)} 处)"
    if len(hits) >= cap:
        note += f",已达上限 {cap} 条——换更窄的关键词或 path_glob 再搜"
    return "\n".join(hits) + note


def build_project_index(root: Path, token_budget: int = PROJECT_INDEX_TOKEN_BUDGET) -> str:
    """项目目录树(相对路径,深度 ``INDEX_DEPTH``),给 agent 当「这项目有什么」的地图。

    超预算时按行截断并在末尾说明——模型该用 ``list_dir`` 逐层钻,而不是猜。
    字节跨轮不变(同一项目同一时刻输出同一串),所以能作为稳定的 system 消息保缓存。
    """
    root_resolved = root.resolve()
    files = [
        path.relative_to(root_resolved).as_posix()
        for path in _iter_files(root_resolved)
        if path.is_file()
    ]
    # 目录从文件路径推出(空目录进不了树——它没有任何内容可读)
    dirs: set[str] = set()
    for rel in files:
        parts = rel.split("/")
        for i in range(1, len(parts)):
            dirs.add("/".join(parts[:i]))
    collapse = len(dirs) + len(files) > INDEX_COLLAPSE_MIN_ENTRIES
    entries: list[tuple[int, str]] = []
    for name in dirs:
        if collapse and name.count("/") + 1 > INDEX_DEPTH:
            continue  # 折掉深层目录:模型该用 list_dir 逐层钻
        entries.append((name.count("/") + 1, name + "/"))
    for name in files:
        if collapse and name.count("/") + 1 > INDEX_DEPTH:
            continue
        entries.append((name.count("/") + 1, name))
    entries.sort(key=lambda t: t[1])
    lines: list[str] = []
    truncated = False
    budget_chars = token_budget * 4  # 粗略 token→字符(中文约 1 字 ≈ 0.5~1 token)
    used = 0
    for _depth, label in entries:
        line = label
        if len(lines) >= INDEX_MAX_LINES or used + len(line) > budget_chars:
            truncated = True
            break
        lines.append(line)
        used += len(line)
    tree = "\n".join(lines) if lines else "(项目里没有可读的文本文件)"
    if truncated:
        tree += (
            f"\n… 目录过大已截断(共 {len(dirs)} 个目录 / {len(files)} 个文件,"
            f"只列出前 {len(lines)} 行):用 list_dir 逐层看子目录"
        )
    return tree


__all__ = [
    "BINARY_EXTS",
    "EXCLUDED_DIRS",
    "INDEX_DEPTH",
    "MAX_GREP_MATCHES",
    "MAX_LIST_ENTRIES",
    "MAX_READ_CHARS",
    "PAGING_THRESHOLD_BYTES",
    "PROJECT_INDEX_TOKEN_BUDGET",
    "SKIP_FILE_BYTES",
    "build_project_index",
    "grep_code",
    "list_dir",
    "read_file",
    "resolve_within",
]
