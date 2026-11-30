"""项目目录工具的沙箱与预算测试(ADR 0011)。

三工具(list_dir / read_file / grep_code)+ 目录树,重点是**边界**:路径逃逸必须
被拒、排除目录/二进制必须进不了树和 grep、大文件必须分页而不是硬塞。
用 tmp_path 造一个迷你项目树,不碰真实磁盘。
"""

from __future__ import annotations

from pathlib import Path

from app.service.qa import project_tools as pt


def _make_project(root: Path) -> Path:
    """造一个够用的项目树:根文件 + 深层文件 + 排除目录 + 二进制 + 大文件。"""
    (root / "docs").mkdir()
    (root / "src" / "deep").mkdir(parents=True)
    (root / "node_modules").mkdir()
    (root / "README.md").write_text("# demo\n", encoding="utf-8")
    (root / "docs" / "guide.md").write_text("guide: search_web\n", encoding="utf-8")
    (root / "src" / "app.py").write_text("print(1)\nsearch_web(x)\n", encoding="utf-8")
    (root / "src" / "deep" / "x.py").write_text("x = 1\n", encoding="utf-8")
    (root / "node_modules" / "pkg.json").write_text("nope", encoding="utf-8")
    (root / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 8)
    return root


class TestResolveWithin:
    """路径沙箱:所有逃逸形态都要拒,项目内一律放行。"""

    def test_root_itself_ok(self, tmp_path: Path) -> None:
        assert pt.resolve_within(tmp_path, "") == tmp_path.resolve()

    def test_blank_means_root(self, tmp_path: Path) -> None:
        assert pt.resolve_within(tmp_path, "   ") == tmp_path.resolve()

    def test_dotdot_escape_rejected(self, tmp_path: Path) -> None:
        assert pt.resolve_within(tmp_path, "../outside") is None

    def test_absolute_rejected(self, tmp_path: Path) -> None:
        assert pt.resolve_within(tmp_path, "/etc/passwd") is None
        assert pt.resolve_within(tmp_path, "C:\\Windows\\system32") is None

    def test_internal_dotdot_allowed(self, tmp_path: Path) -> None:
        """项目**内部**的 .. 是正常相对路径(src/../docs),不能误伤。"""
        _make_project(tmp_path)
        target = pt.resolve_within(tmp_path, "src/../docs/guide.md")
        assert target is not None
        assert target.name == "guide.md"

    def test_symlink_escape_rejected(self, tmp_path: Path) -> None:
        """符号链接指向项目外 = 逃逸,必须拒(即便名字看着无害)。"""
        outside = tmp_path / "outside.txt"
        outside.write_text("secret", encoding="utf-8")
        link = tmp_path / "sneaky.txt"
        link.symlink_to(outside)
        # resolve() 会把链接解到项目内(outside.txt 在 tmp_path 下)→ 放行是对的;
        # 真正出界的要链接到 tmp_path 之外:
        far = Path("/nonexistent-far-target")
        (tmp_path / "far").symlink_to(far)
        assert pt.resolve_within(tmp_path, "far") is None


class TestListDir:
    def test_root_listing(self, tmp_path: Path) -> None:
        _make_project(tmp_path)
        out = pt.list_dir(tmp_path)
        assert "docs/" in out
        assert "src/" in out
        assert "README.md" in out
        # 排除目录不进清单
        assert "node_modules" not in out

    def test_binary_marked(self, tmp_path: Path) -> None:
        _make_project(tmp_path)
        out = pt.list_dir(tmp_path)
        assert "logo.png [二进制]" in out

    def test_missing_dir_message(self, tmp_path: Path) -> None:
        _make_project(tmp_path)
        assert "不是目录" in pt.list_dir(tmp_path, "no/such/dir")

    def test_escape_returns_human_message(self, tmp_path: Path) -> None:
        assert "越界" in pt.list_dir(tmp_path, "../..")


class TestReadFile:
    def test_numbered_lines(self, tmp_path: Path) -> None:
        _make_project(tmp_path)
        out = pt.read_file(tmp_path, "src/app.py")
        assert "1→print(1)" in out
        assert "2→search_web(x)" in out
        assert "行 1-2/2" in out

    def test_paging_header_offers_next_offset(self, tmp_path: Path) -> None:
        (tmp_path / "big.py").write_text("".join(f"l{i}\n" for i in range(500)), encoding="utf-8")
        out = pt.read_file(tmp_path, "big.py", offset=1, limit=10)
        assert "还有" in out
        assert "offset=11" in out

    def test_binary_not_read(self, tmp_path: Path) -> None:
        _make_project(tmp_path)
        assert "二进制" in pt.read_file(tmp_path, "logo.png")

    def test_missing_file_message(self, tmp_path: Path) -> None:
        _make_project(tmp_path)
        assert "不存在" in pt.read_file(tmp_path, "docs/nope.md")


class TestGrepCode:
    def test_hit_and_no_hit(self, tmp_path: Path) -> None:
        _make_project(tmp_path)
        out = pt.grep_code(tmp_path, "search_web")
        assert "src/app.py:2" in out
        assert "docs/guide.md:1" in out
        assert "没有命中" in pt.grep_code(tmp_path, "zzz_no_such")

    def test_path_glob_filters(self, tmp_path: Path) -> None:
        _make_project(tmp_path)
        out = pt.grep_code(tmp_path, "search_web", path_glob="docs/*")
        assert "docs/guide.md:1" in out
        assert "src/app.py" not in out

    def test_excluded_dirs_not_scanned(self, tmp_path: Path) -> None:
        _make_project(tmp_path)
        out = pt.grep_code(tmp_path, "nope")
        assert "node_modules" not in out

    def test_case_insensitive(self, tmp_path: Path) -> None:
        _make_project(tmp_path)
        assert "src/app.py:2" in pt.grep_code(tmp_path, "SEARCH_WEB")

    def test_empty_pattern(self, tmp_path: Path) -> None:
        _make_project(tmp_path)
        assert "为空" in pt.grep_code(tmp_path, "   ")


class TestBuildProjectIndex:
    def test_tree_shape_and_exclusions(self, tmp_path: Path) -> None:
        _make_project(tmp_path)
        tree = pt.build_project_index(tmp_path)
        assert "docs/" in tree and "src/deep/" in tree
        assert "docs/guide.md" in tree
        assert "node_modules" not in tree
        assert "logo.png" not in tree  # 二进制不进树

    def test_empty_project_message(self, tmp_path: Path) -> None:
        assert "没有可读的文本文件" in pt.build_project_index(tmp_path)

    def test_tiny_budget_truncates(self, tmp_path: Path) -> None:
        _make_project(tmp_path)
        tree = pt.build_project_index(tmp_path, token_budget=1)
        assert "已截断" in tree
