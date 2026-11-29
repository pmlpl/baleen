"""库内回答机制 + SSE 事件包装(从 api/qa.py 迁出,2026-11-29 审计结构批)。

两个「库内回答机制」实现,由 chat._decision_tree_answer 以 AsyncIterator 消费:
- ``_kb_answer_full``:非流式——answer() 一次拿全文([NO_KB] 整体判定,无增量 delta 事件);
- ``_stream_kb_answer``:流式——llm.chat_stream 逐段推进放线程里 + [NO_KB] 首行门
  (缓冲到能判定首行再放行,标记答案整体扣下不外泄);usage 事件攒计费。

``_sse`` 是流式端点的事件包装(fastapi.responses.StreamingResponse 消费)。
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING

from app.service.qa.answerer import _EMPTY_ANSWER, QaResult, answer

if TYPE_CHECKING:  # 运行时不导入编排段(注解惰性求值)
    from app.service.qa.chat import _ChatRound


async def _kb_answer_full(rnd: _ChatRound, *, images: list[dict]) -> AsyncIterator[dict]:
    """非流式库内回答机制:answer() 一次拿全文([NO_KB] 整体判定,无增量 delta 事件)。"""
    qa: QaResult = await asyncio.to_thread(
        answer,
        rnd.payload.question,
        rnd.kb_hits,
        max_tokens=rnd.max_output_tokens,
        history=rnd.history,
        nickname=rnd.nickname,
        client=rnd.llm,
        ref_notes=rnd.ref_notes,
        attachments=rnd.attachments,
        digest_summaries=rnd.digest_summaries,
        images=images,
    )
    marker = qa.answer.startswith("[NO_KB]")
    body = qa.answer.removeprefix("[NO_KB]").strip()
    yield {
        "type": "kb_done",
        "marker": marker,
        "text": body if marker else qa.answer,
        "cost_tokens": qa.cost_tokens or 0,
        "model_name": qa.model,
        "cache_hit": qa.prompt_cache_hit_tokens or 0,
        "cache_miss": qa.prompt_cache_miss_tokens or 0,
    }


async def _stream_kb_answer(rnd: _ChatRound) -> AsyncIterator[dict]:
    """流式库内回答机制:llm.chat_stream 逐段推进放线程里 + [NO_KB] 首行门
    (缓冲到能判定首行再放行,标记答案整体扣下不外泄);usage 事件攒计费。

    终事件 kb_done:marker=True 时 text=去掉标记的 body,否则 text=放行全文
    (短回答没到放行阈值,流结束后整段放行);计费取 usage 事件。"""
    accumulated: list[str] = []
    usage_event: dict | None = None
    # 决策树流式与 agent 共用同一输出预算(单一真源):3000 会被 reasoning+SVG
    # 腰斩(2026-11-28 现场:10928 msg14 的 ```svg 截断在半截,前端只能按代码显示)
    iterator = rnd.llm.chat_stream(rnd.messages, max_tokens=rnd.max_output_tokens)
    marker = False  # [NO_KB] = 笔记答不了,LLM 会给自身知识回答(不外发)
    buffered = ""
    streaming = False
    try:
        while True:
            event = await asyncio.to_thread(next, iterator, None)
            if event is None:
                break
            if event["type"] == "usage":
                usage_event = event
                continue
            if event["type"] != "content":
                continue
            piece = event["text"]
            if marker:
                buffered += piece  # 静默收完自身知识回答
                continue
            if streaming:
                accumulated.append(piece)
                yield {"type": "delta", "text": piece}
                continue
            buffered += piece
            combined = buffered.lstrip()
            if combined.startswith("[NO_KB]"):
                marker = True
                continue
            # 缓冲到能判定首行再放行,防止标记漏给用户
            if "\n" in buffered or (len(combined) >= 8 and not combined.startswith("[")):
                streaming = True
                accumulated.append(buffered)
                yield {"type": "delta", "text": buffered}
                buffered = ""
            # else: 继续缓冲直到可判定
    finally:
        close = getattr(iterator, "close", None)
        if close is not None:
            close()

    if not marker and buffered:  # 短回答没到放行阈值,流结束后整段放行
        accumulated.append(buffered)
        yield {"type": "delta", "text": buffered}
    yield {
        "type": "kb_done",
        "marker": marker,
        "text": (
            buffered.removeprefix("[NO_KB]").strip()
            if marker
            else "".join(accumulated).strip() or _EMPTY_ANSWER
        ),
        "cost_tokens": (usage_event or {}).get("total_tokens") or 0,
        "model_name": rnd.llm.model,
        "cache_hit": (usage_event or {}).get("prompt_cache_hit_tokens") or 0,
        "cache_miss": (usage_event or {}).get("prompt_cache_miss_tokens") or 0,
    }


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
