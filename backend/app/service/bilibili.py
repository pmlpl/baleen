"""B 站 URL 工具函数。

CC 字幕抓取(ADR 0007)已于 2026-12-07 废弃删除:主人判定 B 站 CC/AI 字幕
转出的笔记内容不可靠,视频导入统一走 whisper/ASR 深度路(见 video_extractor)。
本文件只剩 whisper 路在用的两个工具:``extract_bvid``(BV 号解析,
video_extractor/bilibili_extractor/upload 都在用)与 ``sanitize_filename``
(视频标题 → 安全文件名,worker 写暂存 md 用)。
"""

from __future__ import annotations

import re

__all__ = ["extract_bvid", "sanitize_filename"]

_BVID_RE = re.compile(r"BV[a-zA-Z0-9]{10}")


def extract_bvid(url: str) -> str | None:
    """从 B 站链接里提取 BV 号。

    支持的 URL 格式:
    - https://www.bilibili.com/video/BV1GJ411x7h7/
    - https://www.bilibili.com/video/BV1GJ411x7h7?p=2
    - https://m.bilibili.com/video/BV1GJ411x7h7
    - https://b23.tv/BV1GJ411x7h7(短链已展开的情况)
    - https://www.bilibili.com/list/watchlater/?bvid=BV1GJ411x7h7

    未展开的 b23.tv 短链(如 https://b23.tv/1xK9mZp)这里解不出 BV 号——
    whisper 路由 yt-dlp 自行跟随重定向(webpage_url),不走本函数。
    """
    m = _BVID_RE.search(url)
    return m.group(0) if m else None


def sanitize_filename(title: str) -> str:
    """视频标题 → 安全文件名(Windows 非法字符替换为 _，截断 100 字)。

    ⚠️ 换行/制表符也是 Windows 文件名非法字符（抖音简介多行，
    标题取自简介时会带上）——先压成空格再过滤，否则 io.open 直接 OSError 22。
    """
    safe = re.sub(r"[\r\n\t]+", " ", title)
    safe = re.sub(r'[<>:"/\\|?*]', "_", safe).strip()
    return safe[:100] if safe else "bilibili_video"
