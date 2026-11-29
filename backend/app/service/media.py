"""媒体(图片)存储:内容寻址落盘 + 只读访问。

md 里的本地图片在导入时经此存字节——doc 里只留 ``media`` key(sha256),
笔记详情页按 key 取原图。与源文件 blob 用同一套内容寻址思路(AGENTS §4),
但独立目录 ``storage/media/``:源文件的 blob 是「用户上传的原始文档」,
媒体是「文档里引用的图片」,生命周期与去重范围都不同。

安全:key 必须是纯 hex(64 位),路径由 key 拼出——**不接受任何用户给的路径**,
杜绝路径穿越;读不到返回 None 由 API 层转 404。
"""

from __future__ import annotations

import hashlib
import mimetypes
from pathlib import Path

from app.core.config import ROOT_DIR

MEDIA_ROOT = ROOT_DIR / "storage" / "media"

# 单个媒体文件上限:md 里引用的插图不该超过这个(超过多半是误引用大文件)
MAX_MEDIA_BYTES = 20 * 1024 * 1024

_HEX = set("0123456789abcdef")


class MediaTooLargeError(ValueError):
    """单张媒体超过 MAX_MEDIA_BYTES;调用方应降级为「跳过这张图」而不是炸整个导入。"""


def is_media_key(key: str) -> bool:
    """合法 key = 64 位小写 hex(sha256 的 hexdigest)。"""
    return len(key) == 64 and all(c in _HEX for c in key)


def store_media(data: bytes, _alt: str = "") -> str:
    """存字节,返回内容寻址 key(sha256 hex);同内容复用同一文件。

    第二个参数是 ``ImageResolver`` 的 alt(md 解析器回调约定的一部分),这里不用。

    超过 ``MAX_MEDIA_BYTES`` 抛 ``MediaTooLargeError``,**不落盘**——调用方按
    「这张图跳过、退 alt + 警告」降级,不炸整个导入。
    """
    if len(data) > MAX_MEDIA_BYTES:
        raise MediaTooLargeError(f"媒体 {len(data)} 字节,超过单张上限 {MAX_MEDIA_BYTES} 字节")
    key = hashlib.sha256(data).hexdigest()
    target = MEDIA_ROOT / key[:2] / key
    if target.exists():
        return key
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(target)
    return key


def media_path(key: str) -> Path | None:
    """key → 磁盘路径;key 非法或文件不存在返回 None(调用方转 404)。"""
    if not is_media_key(key):
        return None
    path = MEDIA_ROOT / key[:2] / key
    return path if path.is_file() else None


def media_mime(key: str) -> str:
    """按文件头嗅探常见图片类型;认不出按 octet-stream。"""
    path = media_path(key)
    if path is None:
        return "application/octet-stream"
    head = path.read_bytes()[:12]
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head.startswith(b"BM"):
        return "image/bmp"
    # SVG 是文本:按扩展名兜底(存储时没留扩展名,这里按内容前缀判断)
    text_head = path.read_bytes()[:200].lstrip()
    if text_head.startswith(b"<svg") or text_head.startswith(b"<?xml"):
        return "image/svg+xml"
    return mimetypes.guess_type(path.name)[0] or "application/octet-stream"


def video_frame_resolver(video_images: list[dict], *, keep_external: bool):
    """视频帧 ``baleen-image:N`` → image 块 attrs 工厂(pipeline 与 organizer 共用)。

    帧字节已 store_media 存库,按 N 取回 media_key 还原 image 节点;越界/缺失 →
    None(md_parser 退化成 alt 文本,不崩)。非帧图策略由调用方定——两处历史实现
    曾各自演化出不同行为(copy-drift 现行犯),现在参数化收编:
    - keep_external=True(organizer 重写路径):外链图保留 ``{"src": src}``(data URI 仍 None)
    - keep_external=False(pipeline 组装路径):一律 None——video md 里不该有别图,落不了地
    """
    from app.service.parse.md_parser import IMAGE_SCHEME  # 懒加载:沿用原两处实现,不动导入图

    by_index = {int(img.get("index", i)): img for i, img in enumerate(video_images)}

    def resolve(src: str, alt: str) -> dict | None:
        if not src.startswith(IMAGE_SCHEME):
            if keep_external:
                return {"src": src} if src and not src.startswith("data:") else None
            return None
        try:
            index = int(src[len(IMAGE_SCHEME) :])
        except ValueError:
            return None
        img = by_index.get(index)
        if img is None or not img.get("media_key"):
            return None
        restored = {"media": img["media_key"], "alt": alt or str(img.get("alt") or "")}
        if img.get("timestamp") is not None:
            restored["timestamp"] = img["timestamp"]
        return restored

    return resolve


__all__ = [
    "MAX_MEDIA_BYTES",
    "MEDIA_ROOT",
    "MediaTooLargeError",
    "is_media_key",
    "media_mime",
    "media_path",
    "store_media",
    "video_frame_resolver",
]
