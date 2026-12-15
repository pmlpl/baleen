"""bilibili.py 单测:纯函数逻辑,不联网。

(原 CC 字幕抓取测试 2026-12-07 随 ADR 0007 废弃删除;本文件只剩
whisper 路在用的 extract_bvid / sanitize_filename 两个工具。)
"""

from __future__ import annotations

import pytest

from app.service.bilibili import extract_bvid, sanitize_filename

# ----------------------------------------------------------------- extract_bvid


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://www.bilibili.com/video/BV1GJ411x7h7/", "BV1GJ411x7h7"),
        ("https://www.bilibili.com/video/BV1GJ411x7h7", "BV1GJ411x7h7"),
        ("https://www.bilibili.com/video/BV1GJ411x7h7?p=2&t=30", "BV1GJ411x7h7"),
        ("https://m.bilibili.com/video/BV1abc12345d", "BV1abc12345d"),
        ("https://b23.tv/BV1GJ411x7h7", "BV1GJ411x7h7"),
        ("随便说一段 BV1GJ411x7h7 夹在中间", "BV1GJ411x7h7"),
    ],
)
def test_extract_bvid(url: str, expected: str) -> None:
    assert extract_bvid(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=abc",
        "https://www.bilibili.com/",
        "不是链接",
        "",
    ],
)
def test_extract_bvid_none(url: str) -> None:
    assert extract_bvid(url) is None


# ----------------------------------------------------------------- sanitize_filename


def test_sanitize_filename() -> None:
    assert sanitize_filename("正常标题") == "正常标题"
    assert sanitize_filename("含/斜\\杠:的*标题?") == "含_斜_杠_的_标题_"
    assert sanitize_filename("") == "bilibili_video"
    assert sanitize_filename("   ") == "bilibili_video"
    assert len(sanitize_filename("A" * 200)) == 100


def test_sanitize_filename_strips_newlines() -> None:
    """多行简介生成的标题带换行 → 压成空格（Windows 文件名不允许换行）。"""
    raw = "去看这个SpaceX AI工程师1小时的课程。\n这是我见过最清晰的课。\n从单.md"
    safe = sanitize_filename(raw)
    assert "\n" not in safe and "\r" not in safe and "\t" not in safe
    assert "从单" in safe
