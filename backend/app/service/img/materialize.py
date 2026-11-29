"""```img 围栏兑现:LLM 输出的生图围栏 → 真图落 media(2026-11-29 生图批)。

生命周期:answer 文本落库前扫描 ```img 围栏 → resolve_img_config → 逐张调生图
(asyncio.to_thread)→ ``store_media`` 落库 → 围栏**原位**替换为
``![alt](/api/media/{key})``(media key 64 位 hex,前端白名单直渲,存笔记时
md_parser 识别同一形态直接复用 key,零二次下载)。

三条降级路——**答案永不因生图失败而失败**:
- 未配置(三项没配齐)→ 围栏换「生图模型未配置」引用行;
- 生图接口失败/超时 → 围栏换「图片生成失败:{原因}」;
- 张数超上限 → 超出部分换「数量已达上限」引用行。
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession

from app.service.img.client import ImageGenError, generate_image
from app.service.llm.resolve import resolve_img_config
from app.service.media import store_media

logger = logging.getLogger(__name__)

# ```img 围栏:开头行只许 img(前后可有空格),正文一行/多行都行(取整段 strip 成 prompt)
IMG_FENCE_RE = re.compile(r"```img[ \t]*\r?\n(.*?)```", re.DOTALL)
MAX_IMAGES_PER_ANSWER = 2  # 生图按张计费:单轮回答最多兑现 2 张,超出降级
ALT_MAX_CHARS = 40  # 替换后 alt 取 prompt 头部,太长会把消息列表撑爆

_UNCONFIGURED_LINE = "> (生图模型未配置:在设置页填齐生图网关/API Key/模型后可用)"
_CAP_LINE = "> (本轮图片数量已达上限,这张未生成)"
_EMPTY_PROMPT_LINE = "> (生图提示词为空,未生成)"


async def materialize_images(
    text: str, session: AsyncSession, owner_id: int
) -> AsyncIterator[dict]:
    """扫描并兑现 ```img 围栏(异步生成器)。

    yield 序列:每张图生成**前**发一个 ``{"type": "status", "text": …}``(流式端点
    映射成 SSE status,用户知道在等图);最后必有且只有一个
    ``{"type": "result", "text": 最终文本, "count": 成功张数}``。
    无围栏时立刻发 result 且**不读设置**(普通回答零额外 DB 查询)。
    """
    if "```img" not in text:
        yield {"type": "result", "text": text, "count": 0}
        return

    cfg = await resolve_img_config(session, owner_id)
    if cfg is None:
        yield {"type": "result", "text": IMG_FENCE_RE.sub(_UNCONFIGURED_LINE, text), "count": 0}
        return
    base_url, api_key, model = cfg

    matches = list(IMG_FENCE_RE.finditer(text))
    total = min(len(matches), MAX_IMAGES_PER_ANSWER)
    out: list[str] = []
    last = 0
    count = 0
    for i, m in enumerate(matches):
        out.append(text[last : m.start()])
        last = m.end()
        if i >= MAX_IMAGES_PER_ANSWER:
            out.append(_CAP_LINE)
            continue
        prompt = m.group(1).strip()
        if not prompt:
            out.append(_EMPTY_PROMPT_LINE)
            continue
        yield {"type": "status", "text": f"正在生成图片({i + 1}/{total})…"}
        try:
            data = await asyncio.to_thread(generate_image, base_url, api_key, model, prompt)
            key = store_media(data)
            out.append(f"![{prompt[:ALT_MAX_CHARS]}](/api/media/{key})")
            count += 1
        except (ImageGenError, ValueError) as exc:  # ValueError = store_media 拒收(超 20MB 等)
            logger.warning("生图失败已降级 model=%s err=%s", model, exc)
            out.append(f"> 图片生成失败:{exc}")
    out.append(text[last:])
    yield {"type": "result", "text": "".join(out), "count": count}
