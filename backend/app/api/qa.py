"""问答 API(阶段2:聊天式多轮)。

- POST   /api/qa/chat            提问(session_id 为空自动建会话);存 user/assistant 两条消息
- GET    /api/qa/sessions        会话列表(侧栏)
- GET    /api/qa/sessions/{id}   重开会话(全部消息)
- DELETE /api/qa/sessions/{id}   删会话(消息靠 FK CASCADE 连带删)

无状态的 ``POST /api/qa`` 已被替换(唯一消费者 QaView 同步改造)。
复用线 K 的 ``retrieve``(延迟导入,启动不拉 torch);LLM 同步调用用 ``asyncio.to_thread``;
LLM 异常向上抛(与 G2 同口径)。一条提问 = 建/找会话 + 存两条消息,原子(失败整体回滚)。

编排段(准备/决策树/持久化/库内回答机制)已迁 ``service/qa/chat.py`` + ``service/qa/stream.py``
(2026-11-29 审计结构批,行为零变化);本文件只留路由、Pydantic 契约模型、命中图回传与导出。
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    CurrentOwnerDep,
    LLMClientDep,
    SessionDep,
    get_llm_client,  # noqa: F401 -- 测试 overrides 键(见 deps docstring)
)
from app.api.library import RetrieveDep
from app.models.qa import QaMessage, QaSession
from app.repo.notes import NotesRepo
from app.repo.project import ProjectRepo
from app.repo.qa import QaRepo
from app.service.img.materialize import materialize_images
from app.service.llm import LLMError
from app.service.qa.agent import run_agent, run_agent_iter
from app.service.qa.answerer import ContextHit, QaResult, attach_images
from app.service.qa.chat import (
    TITLE_CHARS,
    _agent_result_fields,
    _decision_tree_answer,
    _has_relevant_hit,  # noqa: F401 -- 重导出:测试按 qa_module 属性访问
    _persist_assistant_round,
    _prepare_chat_round,
    _web_precheck,
)
from app.service.qa.stream import _kb_answer_full, _sse, _stream_kb_answer
from app.service.qa.summarizer import (
    NoteTopic,
    append_citation_appendix,
    note_dialogue,
    organize_session_note,
    plan_note_split,
)

router = APIRouter(prefix="/api/qa", tags=["qa"])

logger = logging.getLogger(__name__)

# 提问长度上限:原 500 常把长提示词挡成 422;放宽到远超模型上下文的量级,
# 不再因 question 字符数校验失败,实际长度仍受 LLM 上下文约束(超了是模型层错误)
MAX_QUERY_CHARS = 200_000
DEFAULT_TOP_K = 5
MAX_TOP_K = 20

# 导出落盘目录:gitignored 的 backend/tmp/qa_exports/,给协调方/agent 直接读取用
EXPORT_DIR = Path(__file__).resolve().parents[2] / "tmp" / "qa_exports"
# 阶段4(D2=B):会话产出的笔记落盘目录(「项目文件夹」愿景的最小落地)
NOTES_OUT_DIR = Path(__file__).resolve().parents[2] / "notes_out"


class AttachmentInput(BaseModel):
    """对话附件:用户临时上传给 AI 看的参考文件文本(不入库,纯对话上下文)。

    前端把文本类文件读成 text 透传;PDF/DOCX/PPTX/图片等二进制走导入笔记库路径。
    """

    name: str = Field(min_length=1, max_length=200)
    # 上限与 /api/parse 的 FILE_FULL_CHARS 对齐:小文件全文直塞,大文件在解析层已被
    # 分析成报告,这里不再收 20000 那种小上限(20000 是纯正文前的旧口径,太保守)
    text: str = Field(min_length=1, max_length=40000)


class ImageInput(BaseModel):
    """对话图片附件:用户临时上传给 AI 看的图片(不入库),走视觉通道。

    前端把图片读成 data URL(``data:<mime>;base64,…``)透传;后端复用
    ``attach_images``(OpenAI 视觉 content 数组)附到最后一条 user 消息。
    与命中笔记图(hit_images)合并附图,但不受其 MAX_HIT_IMAGES 上限约束。
    """

    name: str = Field(min_length=1, max_length=200)
    mime: str = Field(min_length=1, max_length=100)
    data_url: str = Field(min_length=1, max_length=8_000_000)


class ChatRequest(BaseModel):
    """POST /api/qa/chat 请求体:session_id 为空 = 新会话。"""

    session_id: int | None = None
    question: str = Field(min_length=1, max_length=MAX_QUERY_CHARS)
    top_k: int = Field(default=DEFAULT_TOP_K, ge=1, le=MAX_TOP_K)
    # 用户引用的笔记(@ 某篇):告诉 AI「在问什么」;检索照跑找关联笔记
    note_ids: list[int] = Field(default_factory=list)
    # 对话附件(参考文件文本):不入库,注入 prompt 的 <reference_files> 块;≤5 个
    attachments: list[AttachmentInput] = Field(default_factory=list, max_length=5)
    # 对话图片附件(参考图):不入库,走视觉通道 attach_images;≤4 张
    images: list[ImageInput] = Field(default_factory=list, max_length=4)
    # 新会话的初始选用项目(v49):**只在 session_id 为空(建新会话)时生效**,
    # 首问就带项目上下文;已有会话传了忽略——切换走 PATCH …/sessions/{id}/project
    project_id: int | None = None

    @field_validator("question")
    @classmethod
    def _strip_and_reject_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("question 不能为空白")
        return stripped


class CitationOut(BaseModel):
    n: int
    # None = 联网出处(url 指向来源网页);int = 库内笔记出处
    note_id: int | None
    note_title: str
    heading_path: str | None
    snippet: str
    url: str | None = None


class MessageOut(BaseModel):
    id: int
    role: str
    content: str
    citations: list[CitationOut]
    model: str | None
    cost_tokens: int
    cache_hit_rate: float | None  # None = 该条没有缓存数据(user 消息 / 首调双 0)
    # 原始计数:前端用来算会话级「平均缓存命中率」Σhit/Σ(hit+miss),
    # 比按轮次平均各轮 rate 更接近真实的 token 级缓存效率
    cache_hit_tokens: int
    cache_miss_tokens: int
    # agent 步骤留痕(ADR 0010 授权审计):每步 {step, kind, tool, arg, result, latency_ms}。
    # None = 老路径(决策树)回答 / user 消息;开关开且回答出自 agent loop 才有值。
    agent_trace: list[dict] | None = None


class ChatResponse(BaseModel):
    session_id: int
    session_title: str
    user_message: MessageOut
    assistant_message: MessageOut
    search_query: str  # 实际用于检索的词(追问会先经 LLM 改写,与原话可能不同)
    used_web: bool  # True = 库内没找到,回答基于联网搜索(出处带 url)
    took_ms: int


class SessionItem(BaseModel):
    id: int
    title: str
    created_at: datetime


class SessionsPage(BaseModel):
    total: int
    items: list[SessionItem]


class SessionDetail(BaseModel):
    id: int
    title: str
    created_at: datetime
    # 本会话选用的项目(ADR 0011):null = 纯问答;前端据此回显「📁」chip
    active_project_id: int | None = None
    active_project_name: str | None = None
    messages: list[MessageOut]


class RenameSessionRequest(BaseModel):
    """PATCH /api/qa/sessions/{id} 请求体:重命名会话(侧栏行内编辑/右键菜单)。"""

    title: str = Field(min_length=1, max_length=TITLE_CHARS)

    @field_validator("title")
    @classmethod
    def _strip_and_reject_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("title 不能为空白")
        return stripped


def _cache_hit_rate(hit: int | None, miss: int | None) -> float | None:
    """hit/(hit+miss);双 0(该条没有缓存数据)→ None。"""
    h, m = hit or 0, miss or 0
    total = h + m
    return round(h / total, 4) if total else None


# ---- 命中图片笔记回传原图(caption 路线的后半步,ADR 0006)----
# 检索靠识别出的文字;回答时把原图一并给视觉模型「看着补细节」。
_HIT_IMAGE_MIME = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
}
MAX_HIT_IMAGES = 2
MAX_IMAGE_BYTES = 10 * 1024 * 1024


async def _load_hit_images(
    session: AsyncSession, owner_id: int, kb_hits: list[ContextHit]
) -> list[dict]:
    """按命中顺序找出「来自图片文件」的笔记,读原图转 data URL;最多 MAX_HIT_IMAGES 张。

    大图/读不到/不是图片来源的命中静默跳过——回传原图是增强,不能让它拖垮回答。
    """
    ids: list[int] = []
    for h in kb_hits:
        if h.note_id not in ids:
            ids.append(h.note_id)
    if not ids:
        return []
    by_note = await NotesRepo(session, owner_id).get_source_files_for_notes(ids)
    images: list[dict] = []
    for nid in ids:
        if len(images) >= MAX_HIT_IMAGES:
            break
        ext, storage_path = by_note.get(nid, (None, None))
        mime = _HIT_IMAGE_MIME.get(ext or "")
        if mime is None or not storage_path:
            continue
        try:
            raw = await asyncio.to_thread(Path(storage_path).read_bytes)
        except OSError:
            continue
        if len(raw) > MAX_IMAGE_BYTES:
            continue
        images.append(
            {
                "note_id": nid,
                "mime": mime,
                "data_url": f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}",
            }
        )
    return images


def _message_out(m: QaMessage) -> MessageOut:
    return MessageOut(
        id=m.id,
        role=m.role,
        content=m.content,
        citations=[CitationOut(**c) for c in (m.citations or [])],
        model=m.model,
        cost_tokens=m.cost_tokens,
        cache_hit_rate=_cache_hit_rate(m.cache_hit_tokens, m.cache_miss_tokens),
        cache_hit_tokens=m.cache_hit_tokens,
        cache_miss_tokens=m.cache_miss_tokens,
        agent_trace=m.trace,
    )


@router.post("/chat", response_model=ChatResponse)
async def chat(
    payload: ChatRequest,
    retrieve: RetrieveDep,
    llm: LLMClientDep,
    session: SessionDep,
    owner_id: CurrentOwnerDep,
) -> ChatResponse:
    started = time.perf_counter()
    rnd = await _prepare_chat_round(
        payload, retrieve=retrieve, llm=llm, session=session, owner_id=owner_id
    )

    # 4.4) 问答 agent 灰度(ADR 0010):开关开 → 脑在 loop 里选工具(换词再搜/何时转联网),
    #   入口契约/预算三道闸/出口校验在马具;脑没给出答案(预算耗尽/LLM 失败/空答案)→
    #   返回 None,回落下面 4.5/5 的现有决策树——最坏情况 = 现状。
    agent_qa: QaResult | None = None
    if rnd.agent_enabled:
        agent_qa = await run_agent(
            payload.question,
            rnd.kb_hits,
            retrieve=retrieve,
            client=llm,
            owner_id=owner_id,
            top_k=payload.top_k,
            history=rnd.history,
            nickname=rnd.nickname,
            ref_notes=rnd.ref_notes,
            attachments=rnd.attachments,
            digest_summaries=rnd.digest_summaries,
            images=rnd.user_images + await _load_hit_images(session, owner_id, rnd.kb_hits),
            has_user_images=bool(rnd.user_images),
            tavily_key=rnd.tavily_key,
            fallback_base_url=llm.base_url,
            fallback_api_key=llm.api_key,
            max_output_tokens=rnd.max_output_tokens,
            img_enabled=rnd.img_enabled,
            project_root=rnd.project_root,
        )

    # 4.5) 工具链兜底(决策树,agent 关/agent 回落时走):前置联网预检(共享 _web_precheck)
    web_results: list[dict[str, str]] = []
    if agent_qa is None:
        web_results = await _web_precheck(rnd)

    # 4) 存 user 消息(两份:content 给人看,llm_content 给下轮 LLM 重放)
    user_msg = await rnd.repo.add_message(
        rnd.qa_session.id, role="user", content=payload.question, llm_content=rnd.llm_user_text
    )

    # 5) 回答:agent 开且成功 → agent 答案;否则共享决策树(联网/库内/[NO_KB] 二段兜底)。
    #    非流式端点丢弃决策树事件(无流可发),只取终事件 result。
    fields: dict = {}
    if agent_qa is not None:
        fields = _agent_result_fields(rnd, agent_qa)
    else:
        # 命中图片笔记 → 回传原图给视觉模型(联网路径不附图,上下文来自搜索结果)
        hit_images = [] if web_results else await _load_hit_images(session, owner_id, rnd.kb_hits)
        async for ev in _decision_tree_answer(
            rnd,
            web_results=web_results,
            kb_answer=_kb_answer_full(rnd, images=rnd.user_images + hit_images),
        ):
            if ev["type"] == "result":
                fields = ev

    # 5.5) 兑现 ```img 生图围栏(答案落库前原位替换;非流式丢弃 status 事件,无流可发)
    async for ev in materialize_images(fields["answer_text"], session, owner_id):
        if ev["type"] == "result":
            fields["answer_text"] = ev["text"]

    # 5) 存 assistant 消息 + 整体 commit(失败全回滚)+ 冻结分段摘要(共享 _persist_assistant_round)
    assistant_msg = await _persist_assistant_round(rnd, session, fields=fields)

    took_ms = int(round((time.perf_counter() - started) * 1000))
    return ChatResponse(
        session_id=rnd.qa_session.id,
        session_title=rnd.qa_session.title,
        user_message=_message_out(user_msg),
        assistant_message=_message_out(assistant_msg),
        search_query=rnd.search_query,
        used_web=fields["used_web"],
        took_ms=took_ms,
    )


@router.post("/chat/stream")
async def chat_stream_endpoint(
    payload: ChatRequest,
    retrieve: RetrieveDep,
    llm: LLMClientDep,
    session: SessionDep,
    owner_id: CurrentOwnerDep,
) -> StreamingResponse:
    """流式问答:SSE 事件流 meta → status* → delta* → done(error 兜底)。

    改写与检索在流开始**之前**完成(客户端等待期间显示「思考中」);
    轮次开始即 commit 用户消息(回答失败它也不丢),回答完成再 commit 助手消息。
    决策树回答段与非流式端点共享 ``_decision_tree_answer``,事件包装是唯一差异。
    """
    started = time.perf_counter()
    rnd = await _prepare_chat_round(
        payload, retrieve=retrieve, llm=llm, session=session, owner_id=owner_id
    )

    # 决策树前置(agent 关时):流开始**前**算好联网预检/命中图/附图——决策树段要消费。
    # agent 开时:命中图预加载(meta 计数 + 回落时 attach 复用)。
    # used_web 不进 meta 事件(2026-11-27 挂账②收口):meta 时点 agent 模式真值未知,
    # 结构性只能瞎报;前端也零消费。唯一真源 = done 事件的 citations(any url)。
    web_results: list[dict[str, str]] = []
    if rnd.agent_enabled:
        hit_images = await _load_hit_images(session, owner_id, rnd.kb_hits)
    else:
        web_results = await _web_precheck(rnd)
        # 命中图片笔记 → 回传原图给视觉模型(联网路径不附图);须在 gen() 闭包捕获 messages 前完成
        hit_images = [] if web_results else await _load_hit_images(session, owner_id, rnd.kb_hits)
        attach_images(rnd.messages, rnd.user_images + hit_images)

    user_msg = await rnd.repo.add_message(
        rnd.qa_session.id, role="user", content=payload.question, llm_content=rnd.llm_user_text
    )
    await session.commit()  # 轮次开始落库;回答完成后再 commit 助手消息
    user_out = _message_out(user_msg)

    async def gen():
        nonlocal web_results  # agent 回落在流内现算决策树前置时改写
        try:
            yield _sse(
                "meta",
                {
                    "session_id": rnd.qa_session.id,
                    "session_title": rnd.qa_session.title,
                    "search_query": rnd.search_query,
                    # 本轮意图是否 agent loop(ADR 0010)。used_web 不在此事件:
                    # 唯一真源是 done 的 citations(任何带 url 的出处即联网轮)
                    "agent": rnd.agent_enabled,
                    "images_attached": len(hit_images) + len(rnd.user_images),  # 命中图+附件图
                    "model": llm.model,  # 本次回答用的模型,前端状态行显示
                    # 检索/改写花了多久(秒):前端据此区分「在检索」还是「在等模型」
                    "prepare_ms": int(round((time.perf_counter() - started) * 1000)),
                    "user_message": user_out.model_dump(),
                },
            )
            agent_qa: QaResult | None = None
            if rnd.agent_enabled:
                # agent 路径:loop 在流内跑——最终答案边生成边放行(流式,主人验收反馈),
                # 工具轮发 status;[NO_KB] 标记由首行门扣下、兜底文本整段补发
                async for ev in run_agent_iter(
                    payload.question,
                    rnd.kb_hits,
                    retrieve=retrieve,
                    client=llm,
                    owner_id=owner_id,
                    top_k=payload.top_k,
                    history=rnd.history,
                    nickname=rnd.nickname,
                    ref_notes=rnd.ref_notes,
                    attachments=rnd.attachments,
                    digest_summaries=rnd.digest_summaries,
                    images=rnd.user_images + hit_images,
                    has_user_images=bool(rnd.user_images),
                    tavily_key=rnd.tavily_key,
                    fallback_base_url=llm.base_url,
                    fallback_api_key=llm.api_key,
                    max_output_tokens=rnd.max_output_tokens,
                    img_enabled=rnd.img_enabled,
                    project_root=rnd.project_root,
                    streaming=True,
                ):
                    if ev["type"] == "status":
                        yield _sse("status", {"text": ev["text"]})
                    elif ev["type"] == "delta":
                        yield _sse("delta", {"text": ev["text"]})
                    elif ev["type"] == "result":
                        agent_qa = ev["qa"]
            fields: dict = {}
            if agent_qa is not None:
                fields = _agent_result_fields(rnd, agent_qa)
            else:
                if rnd.agent_enabled:
                    # agent 回落(预算耗尽/LLM 失败):gen 内现算决策树前置(预检 + 附图),
                    # 结果写进 web_results —— 共享决策树照常消费,最坏情况 = 现状
                    fb_meta: dict = {}  # 两级链降级留痕(见 websearch.search_web)
                    web_results = await _web_precheck(rnd, meta_out=fb_meta)
                    if fb_meta.get("fallback"):
                        yield _sse("status", {"text": f"联网搜索降级:{fb_meta['fallback']}"})
                    attach_images(rnd.messages, rnd.user_images + hit_images)
                # 共享决策树回答段:status(降级留痕)/delta(答案增量)映射成 SSE,取终事件 result
                async for ev in _decision_tree_answer(
                    rnd,
                    web_results=web_results,
                    kb_answer=_stream_kb_answer(rnd),
                ):
                    if ev["type"] == "status":
                        yield _sse("status", {"text": ev["text"]})
                    elif ev["type"] == "delta":
                        yield _sse("delta", {"text": ev["text"]})
                    elif ev["type"] == "result":
                        fields = ev

            # 5.5) 兑现 ```img 生图围栏(落库前原位替换;status 映射 SSE,回答增量已放行完不重播)
            async for ev in materialize_images(fields["answer_text"], session, owner_id):
                if ev["type"] == "status":
                    yield _sse("status", {"text": ev["text"]})
                elif ev["type"] == "result":
                    fields["answer_text"] = ev["text"]

            assistant_msg = await _persist_assistant_round(rnd, session, fields=fields)
            yield _sse(
                "done",
                {
                    "assistant_message": _message_out(assistant_msg).model_dump(),
                    "took_ms": int(round((time.perf_counter() - started) * 1000)),
                },
            )
        except LLMError as exc:
            yield _sse("error", {"detail": str(exc)})
        except Exception:  # noqa: BLE001 —— 未分类异常不外泄内部细节(可能含敏感栈),只给通用文案;真实原因链走上面的 LLMError 分支(680409c)
            yield _sse("error", {"detail": "流式回答中断,请重试"})

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/sessions", response_model=SessionsPage)
async def list_sessions(
    session: SessionDep,
    owner_id: CurrentOwnerDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> SessionsPage:
    total, rows = await QaRepo(session, owner_id).list_sessions(limit=limit)
    return SessionsPage(
        total=total,
        items=[SessionItem(id=s.id, title=s.title, created_at=s.created_at) for s in rows],
    )


@router.get("/sessions/{session_id}", response_model=SessionDetail)
async def get_session_detail(
    session_id: int, session: SessionDep, owner_id: CurrentOwnerDep
) -> SessionDetail:
    repo = QaRepo(session, owner_id)
    qa_session = await repo.get_session(session_id)
    if qa_session is None:
        raise HTTPException(status_code=404, detail=f"会话不存在:{session_id}")
    messages = await repo.list_messages(session_id)
    project = await ProjectRepo(session, owner_id).get_active_project(session_id)
    return SessionDetail(
        id=qa_session.id,
        title=qa_session.title,
        created_at=qa_session.created_at,
        active_project_id=project.id if project else None,
        active_project_name=project.name if project else None,
        messages=[_message_out(m) for m in messages],
    )


@router.delete("/sessions/{session_id}", status_code=204)
async def delete_session(session_id: int, session: SessionDep, owner_id: CurrentOwnerDep) -> None:
    deleted = await QaRepo(session, owner_id).delete_session(session_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"会话不存在:{session_id}")
    await session.commit()


@router.patch("/sessions/{session_id}", response_model=SessionItem)
async def rename_session(
    session_id: int, body: RenameSessionRequest, session: SessionDep, owner_id: CurrentOwnerDep
) -> SessionItem:
    """重命名会话。updated_at 语义是「最近活跃」——重命名不算活跃不刷它,列表位次不动。"""
    qa_session = await QaRepo(session, owner_id).rename_session(session_id, body.title)
    if qa_session is None:
        raise HTTPException(status_code=404, detail=f"会话不存在:{session_id}")
    await session.commit()
    return SessionItem(id=qa_session.id, title=qa_session.title, created_at=qa_session.created_at)


def _export_markdown(qa_session: QaSession, messages: list[QaMessage]) -> str:
    """会话 → Markdown(人可直接读,agent 可直接解析);出处/缓存/计费都带上。"""
    lines = [
        f"# 问答会话导出:{qa_session.title}",
        "",
        f"- 会话 id:{qa_session.id}",
        f"- 创建时间:{qa_session.created_at:%Y-%m-%d %H:%M:%S}",
        f"- 消息数:{len(messages)}",
        f"- 导出时间:{datetime.now():%Y-%m-%d %H:%M:%S}",
        "",
        "---",
        "",
    ]
    for i, m in enumerate(messages, start=1):
        who = "用户" if m.role == "user" else "助手"
        head = f"## [{i}] {who} · {m.created_at:%Y-%m-%d %H:%M:%S}"
        if m.role == "assistant" and m.model:
            rate = _cache_hit_rate(m.cache_hit_tokens, m.cache_miss_tokens)
            rate_text = f"{rate * 100:.1f}%" if rate is not None else "—"
            head += f"(model={m.model} · {m.cost_tokens} tok · 缓存命中率 {rate_text})"
        lines += [head, "", m.content, ""]
        if m.citations:
            lines += ["**出处**", ""]
            for c in m.citations:
                path = c.get("heading_path") or ""
                lines.append(f"{c['n']}. 《{c['note_title']}》{path}")
                snippet = c.get("snippet") or ""
                if snippet:
                    lines.append(f"   > {snippet}")
            lines.append("")
        lines += ["---", ""]
    return "\n".join(lines)


@router.get("/sessions/{session_id}/export")
async def export_session(
    session_id: int, session: SessionDep, owner_id: CurrentOwnerDep
) -> Response:
    """导出会话为 Markdown:浏览器下载一份,同时在 tmp/qa_exports/ 落一份给 agent 读。"""
    repo = QaRepo(session, owner_id)
    qa_session = await repo.get_session(session_id)
    if qa_session is None:
        raise HTTPException(status_code=404, detail=f"会话不存在:{session_id}")
    messages = await repo.list_messages(session_id)
    md = _export_markdown(qa_session, messages)

    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    (EXPORT_DIR / f"session-{session_id}.md").write_text(md, encoding="utf-8")

    return Response(
        content=md,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="session-{session_id}.md"'},
    )


class SaveNoteResponse(BaseModel):
    note_file: str
    organized_chars: int
    import_enqueued: bool
    import_job_id: str | None
    # 多篇模式(split/topics)的完整产物;旧字段取第一篇以保持兼容
    notes: list[SaveNoteItem] = Field(default_factory=list)


class SaveNoteItem(BaseModel):
    note_file: str
    title: str
    organized_chars: int
    import_enqueued: bool
    import_job_id: str | None


class NoteTopicOut(BaseModel):
    """note-plan 返回的一个主题;id 即 topics 数组下标。"""

    id: int
    title: str
    summary: str
    msg_start: int
    msg_end: int


class NotePlanResponse(BaseModel):
    topics: list[NoteTopicOut]
    suggestion: str  # "split"(主题无关,建议拆) | "single"(同一主题)


class SaveNoteRequest(BaseModel):
    """存为笔记的选项(不带 body = 旧行为:整段一篇)。

    mode: single=合成一篇;split=按计划每主题一篇;topics=只生成选中的主题。
    instruction: 用户自由输入的补充要求,拼进整理 prompt。
    """

    mode: Literal["single", "split", "topics"] = "single"
    topic_ids: list[int] = Field(default_factory=list)
    instruction: str = Field(default="", max_length=500)


def _sanitize_filename(title: str) -> str:
    safe = re.sub(r'[<>:"/\\|?*\s]+', "-", title).strip("-.")[:40] or "session"
    return safe if safe.endswith(".md") else f"{safe}.md"


async def _organize_and_enqueue(note_title: str, note_md: str, owner_id: int) -> SaveNoteItem:
    """一篇笔记的落盘 + 入库(save-note 与多篇模式共用)。"""
    NOTES_OUT_DIR.mkdir(parents=True, exist_ok=True)
    filename = f"{datetime.now():%Y-%m-%d}-{_sanitize_filename(note_title)}"
    (NOTES_OUT_DIR / filename).write_text(note_md, encoding="utf-8")

    # 入库:写暂存区 → no_llm 导入(G0 解析→G1→切块→向量化;跳过 G2,来源是自家整理产物)
    from app.worker.worker import STAGING_ROOT, enqueue_import

    STAGING_ROOT.mkdir(parents=True, exist_ok=True)
    staging_path = STAGING_ROOT / filename
    staging_path.write_text(note_md, encoding="utf-8")
    dedupe_key = hashlib.sha256(note_md.encode("utf-8")).hexdigest()
    job_id = await enqueue_import(
        str(staging_path), dedupe_key=dedupe_key, no_llm=True, owner_id=owner_id
    )
    return SaveNoteItem(
        note_file=f"notes_out/{filename}",
        title=note_title,
        organized_chars=len(note_md),
        import_enqueued=job_id is not None,
        import_job_id=job_id,
    )


@router.post("/sessions/{session_id}/note-plan", response_model=NotePlanResponse)
async def note_plan(
    session_id: int, llm: LLMClientDep, session: SessionDep, owner_id: CurrentOwnerDep
) -> NotePlanResponse:
    """存笔记前的主题分析:跨主题的对话让用户选「拆几篇/要哪篇」,再生成。"""
    repo = QaRepo(session, owner_id)
    qa_session = await repo.get_session(session_id)
    if qa_session is None:
        raise HTTPException(status_code=404, detail=f"会话不存在:{session_id}")
    messages = await repo.list_messages(session_id)
    if len(messages) < 2:
        raise HTTPException(status_code=400, detail="会话还没有可整理的问答内容")

    plain = [{"role": m.role, "content": m.content} for m in messages]
    plan = await plan_note_split(qa_session.title, plain, client=llm)
    return NotePlanResponse(
        topics=[
            NoteTopicOut(
                id=i,
                title=t.title,
                summary=t.summary,
                msg_start=t.msg_start,
                msg_end=t.msg_end,
            )
            for i, t in enumerate(plan.topics)
        ],
        suggestion=plan.suggestion,
    )


@router.post("/sessions/{session_id}/save-note", response_model=SaveNoteResponse)
async def save_session_as_note(
    session_id: int,
    llm: LLMClientDep,
    session: SessionDep,
    owner_id: CurrentOwnerDep,
    payload: SaveNoteRequest | None = None,
) -> SaveNoteResponse:
    """阶段4(D2=B):把会话整理成 Markdown 笔记 → 落 notes_out/ → no_llm 入库(异步)。

    直接入库跳过 G2(来源是自家整理产物);G0/G1/切块/向量化照常走,保证可检索。
    带 body 时支持跨主题拆分:split=每主题一篇,topics=只生成选中的;
    instruction 是用户自由输入的补充要求。
    """
    repo = QaRepo(session, owner_id)
    qa_session = await repo.get_session(session_id)
    if qa_session is None:
        raise HTTPException(status_code=404, detail=f"会话不存在:{session_id}")
    messages = await repo.list_messages(session_id)
    if len(messages) < 2:
        raise HTTPException(status_code=400, detail="会话还没有可整理的问答内容")

    req = payload or SaveNoteRequest()
    # citations 要跟着进整理流程:[W1]/[1] 只是各条回答的本地编号,合并成一篇会串号,
    # 由 note_dialogue 统一重编后再交给模型,文末按编号补真实地址。
    plain = [
        {"role": m.role, "content": m.content, "citations": list(m.citations or [])}
        for m in messages
    ]
    instruction = req.instruction.strip()

    # 拆分/选主题 → 先拿计划(不信任前端传的区间,按 id 从本会话现算的计划里取)
    topics_for_notes: list[NoteTopic] = []
    if req.mode in ("split", "topics"):
        plan = await plan_note_split(qa_session.title, plain, client=llm)
        if plan.suggestion == "single" and len(plan.topics) == 1:
            # 单主题对话,拆分无意义 → 合成一篇(带上 instruction)
            topics_for_notes = []
        elif req.mode == "topics":
            picked = {i for i in req.topic_ids if 0 <= i < len(plan.topics)}
            topics_for_notes = [t for i, t in enumerate(plan.topics) if i in picked] or list(
                plan.topics
            )
        else:
            topics_for_notes = list(plan.topics)

    items: list[SaveNoteItem] = []
    if not topics_for_notes:
        dialogue, citations = note_dialogue(plain)
        note_md = await organize_session_note(
            qa_session.title, dialogue, instruction=instruction, client=llm
        )
        note_md = append_citation_appendix(note_md, citations)
        items.append(await _organize_and_enqueue(qa_session.title, note_md, owner_id))
    else:
        # 每主题一篇,串行(D3 口径);区间外的闲聊不带进单篇,保持笔记聚焦
        for topic in topics_for_notes:
            dialogue, citations = note_dialogue(plain, topic.msg_start, topic.msg_end)
            note_title = topic.title if topic.title else qa_session.title
            note_md = await organize_session_note(
                note_title, dialogue, instruction=instruction, client=llm
            )
            note_md = append_citation_appendix(note_md, citations)
            items.append(await _organize_and_enqueue(note_title, note_md, owner_id))

    first = items[0]
    return SaveNoteResponse(
        note_file=first.note_file,
        organized_chars=first.organized_chars,
        import_enqueued=first.import_enqueued,
        import_job_id=first.import_job_id,
        notes=items,
    )
