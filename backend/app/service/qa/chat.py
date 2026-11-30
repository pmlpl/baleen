"""问答编排段(从 api/qa.py 迁出,2026-11-29 审计结构批:业务逻辑住 API 层的 P0 收口)。

chat 与 chat_stream 曾各自复制一整套决策树(预检联网 → 库内回答 → [NO_KB] 二段兜底)。
C1(2026-11-24)先在 API 层收成共享实现,本批把共享实现整体搬到 service 层——
API 层只留路由、Pydantic 契约模型与 SSE 包装。流式/非流式只差三件事:
① 事件包装(流式把共享事件映射成 SSE,非流式丢弃 status/delta 只取 result);
② 库内回答机制(service.qa.stream:非流式 answer() 一次拿全文 vs 流式 chat_stream + [NO_KB] 首行门);
③ user 消息落库时点(流式轮次开始即 commit,回答失败 user 消息不丢;非流式整体一事务)。
对外行为零变化(等价性基线 tests/api/test_qa_equivalence.py 先于 C1 重构写、跑绿)。

分层说明:本模块保留两处对 API 世界的**类型级**引用(运行时零导入,不构成环):
- ``ChatRequest``/``RetrieveCallable`` 经 TYPE_CHECKING 引入(注解惰性求值);
- 会话不存在时抛 fastapi 的 ``HTTPException(404)``——这是对外契约语义,由端点透传。
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.qa import KEEP_SESSIONS, QaRepo
from app.service.llm import LLMClient, LLMError, estimate_tokens
from app.service.llm.resolve import (
    resolve_active_project,
    resolve_agent_enabled,
    resolve_img_config,
    resolve_llm_budgets,
    resolve_nickname,
    resolve_tavily_key,
)
from app.service.qa.answerer import (
    ContextHit,
    QaResult,
    answer_web,
    build_citations,
    build_qa_messages,
    build_web_citations,
)
from app.service.qa.digest import DIGEST_FREEZE_BATCH, DIGEST_TRIGGER_TOKENS
from app.service.qa.rewriter import rewrite_question
from app.service.qa.websearch import search_web

if TYPE_CHECKING:  # 运行时不导入 API 层(注解惰性求值,见模块 docstring)
    from app.api.library import RetrieveCallable
    from app.api.qa import ChatRequest
    from app.models.qa import QaMessage, QaSession

logger = logging.getLogger(__name__)

TITLE_CHARS = 30  # 会话标题 = 首问前 30 字

# 问答输出 token 兜底:与 organizer 的兜底同口径(131072 = 模型上限级,不预设模型表)。
# 用户在设置页填 llm_max_output_tokens 则优先。max_tokens 只是上限,按实际用量计费。
QA_OUTPUT_TOKENS_FALLBACK = 131072

REF_NOTE_MAX_CHARS = 8000  # 单篇引用笔记喂给 LLM 的正文上限(超长截头部)


@dataclass
class _ChatRound:
    """一轮问答的准备结果(``_prepare_chat_round`` 产出,两端点同源消费)。"""

    repo: QaRepo
    payload: ChatRequest
    llm: LLMClient
    owner_id: int
    qa_session: QaSession
    window_msgs: list
    digest_summaries: list[str]
    history: list[dict[str, str]]
    history_chat: list[dict[str, str]]
    search_query: str
    kb_hits: list[ContextHit]
    ref_notes: list[dict]
    attachments: list[dict]
    user_images: list[dict]
    messages: list[dict[str, str]]
    llm_user_text: str
    tavily_key: str | None
    agent_enabled: bool
    nickname: str | None
    # 本轮输出 token 上限:设置页 llm_max_output_tokens 优先,没配按模型上限级兜底
    max_output_tokens: int
    # 生图能力是否可用(设置页三项配齐):决定 system prompt 里有没有 ```img 分流条目
    img_enabled: bool
    # 本会话选用的项目目录(ADR 0011);None = 纯问答,agent 不注册项目工具
    project_root: str | None


async def _create_session_and_trim(repo: QaRepo, title: str, *, owner_id: int) -> QaSession:
    """新建会话 + 保留策略裁剪:只留最新 KEEP_SESSIONS 个会话,更旧的硬删(级联删消息/摘要)。

    两条消息流(非流式/SSE)共用;裁剪只在新建会话后触发(只有新会话出现才可能超上限)。
    删了几个记日志留痕,不建表。
    """
    qa_session = await repo.create_session(title)
    trimmed = await repo.trim_sessions()
    if trimmed:
        logger.info(
            "会话保留策略:owner=%s 删除 %d 个旧会话(只保留最新 %d 个)",
            owner_id,
            trimmed,
            KEEP_SESSIONS,
        )
    return qa_session


async def _load_ref_notes(session: AsyncSession, owner_id: int, note_ids: list[int]) -> list[dict]:
    """加载用户引用的笔记(只取该用户的 active 笔记;非法/别人的 id 静默忽略)。

    正文 = 父块按 ord 拼接(与笔记详情页同一真源);去重保持首次引用顺序。
    """
    if not note_ids:
        return []
    from app.repo.library import LibraryRepo

    repo = LibraryRepo(session, owner_id)
    out: list[dict] = []
    seen: set[int] = set()
    for note_id in note_ids[:5]:  # 最多 5 篇,防 prompt 爆炸
        if note_id in seen:
            continue
        seen.add(note_id)
        note = await repo.get_active_note(note_id)
        if note is None:
            continue
        parents = await repo.list_parent_chunks(note_id)
        text = "\n\n".join(parent.text for parent in parents)[:REF_NOTE_MAX_CHARS]
        if not text.strip():
            continue
        out.append({"note_id": note.id, "title": note.title, "text": text})
    return out


def _has_relevant_hit(hits: list[ContextHit], query: str) -> bool:
    """简单相关性检查:至少一条命中的正文包含查询里的某个关键词。

    向量检索永远返回 top_k 条近邻,即使完全不相关——这个检查防止
    「库内其实没有但检索返回了 5 条不相干的」时联网兜底不触发。

    分两类词:
    - **专有词**(英文连续 ≥3 字母):必须至少一个整词命中才算相关
      (避免 "ReAct" 拆成 re/ea/ac/ct 在代码里到处匹配)
    - **通用词**(中文 2 字滑窗):无专有词时用,任一命中即可

    中英连写(如「给我讲讲关于workflow」)时,把英文段单独切出来,
    否则整段会被当成一个英文词、要求整串匹配永远不中 → 误判不相关 → 误触联网。
    """
    specific: set[str] = set()  # 英文整词(连续 ≥3 字母)
    generic: set[str] = set()  # 中文 2 字滑窗
    for part in re.split(r"[\s,，。、？?!！]+", query):
        part = part.strip()
        if not part:
            continue
        # 抽连续字母(≥3)作英文专有词;中英连写时英文段单独切出来(见上注)
        en_runs = re.findall(r"[A-Za-z][A-Za-z]{2,}", part)
        if en_runs:
            specific.update(r.lower() for r in en_runs)
        elif len(part) >= 2:
            generic.add(part)
            for i in range(len(part) - 1):
                generic.add(part[i : i + 2])
    if not specific and not generic:
        return bool(hits)  # 查询太短无法拆词,有命中就算相关
    for h in hits:
        text = (h.parent_text or "").lower()
        if specific:
            if any(t in text for t in specific):
                return True
        elif any(t in text for t in generic):
            return True
    return False


async def _prepare_chat_round(
    payload: ChatRequest,
    *,
    retrieve: RetrieveCallable,
    llm: LLMClient,
    session: AsyncSession,
    owner_id: int,
) -> _ChatRound:
    """两端点共享的准备段:会话(无则建+保留裁剪)→ 历史两版 → 改写 → 检索 →
    组装本轮 LLM 消息 → 联网 key / agent 开关。原两份逐字重复,现同一实现。"""
    repo = QaRepo(session, owner_id)

    # 1) 会话:无则建(title = 首问前 30 字;建新会话触发保留策略裁剪,只留最新 50 个)
    if payload.session_id is None:
        qa_session = await _create_session_and_trim(
            repo, payload.question[:TITLE_CHARS], owner_id=owner_id
        )
        # 新会话的初始选用项目(v49,ADR 0011):首问就带项目上下文。只在新会话生效,
        # 已有会话传了忽略(切换走 PATCH /api/qa/sessions/{id}/project,一个动作一个入口);
        # 项目不是本人的静默忽略(不 404——首问不该因为选错项目而整个失败)
        if payload.project_id is not None:
            from app.repo.project import ProjectRepo

            project = await ProjectRepo(session, owner_id).get(payload.project_id)
            if project is not None:
                qa_session.active_project_id = project.id
                await session.flush()
    else:
        qa_session = await repo.get_session(payload.session_id)
        if qa_session is None:
            raise HTTPException(status_code=404, detail=f"会话不存在:{payload.session_id}")

    # 2) 历史两版(在插入新消息之前读,天然不含本条):
    #    近窗 = 最后一段 digest 之后的消息(无 digest 则全部);老对话已冻结成 digest,
    #    作为第二条 system 重放(见 answerer.compose_digest_block),不再原文重放——
    #    既止住超长会话静默丢失,又用不可变分段保住前缀缓存命中。
    #    llm_content 重放版给 answer(近窗前缀对齐 → 缓存命中);
    #    content 可读版给改写器(它只需要「聊了什么」,不带旧检索片段)。
    digests = await repo.list_digests(qa_session.id)
    last_end = digests[-1].end_msg_id if digests else 0
    window_msgs = await repo.list_messages_after(qa_session.id, last_end)
    digest_summaries = [d.summary for d in digests]
    history = [
        {
            "role": m.role,
            "content": (m.llm_content or m.content) if m.role == "user" else m.content,
        }
        for m in window_msgs
    ]
    history_chat = [{"role": m.role, "content": m.content} for m in window_msgs]

    # 3) 检索词:追问先经 LLM 改写成独立完整的问题(best-effort,改写失败回退原问题)
    search_query = payload.question
    if history:
        try:
            search_query = await asyncio.to_thread(
                rewrite_question, payload.question, history_chat, client=llm
            )
        except LLMError:
            search_query = payload.question

    # 4) 检索 top-k + 组装本轮 LLM 消息(拿到含 <context> 的原文,存 llm_content 供下轮重放)
    result = await retrieve(search_query, top_k=payload.top_k, owner_id=owner_id)
    kb_hits = [
        ContextHit(
            note_id=h.note_id,
            note_title=h.note_title,
            heading_path=h.heading_path,
            parent_text=h.parent_text,
            child_text=h.child_text,
        )
        for h in result.hits
    ]
    ref_notes = await _load_ref_notes(session, owner_id, payload.note_ids)
    attachments = [{"name": a.name, "text": a.text} for a in payload.attachments]
    user_images = [{"mime": i.mime, "data_url": i.data_url} for i in payload.images]
    tavily_key = await resolve_tavily_key(session, owner_id)
    agent_enabled = await resolve_agent_enabled(session, owner_id)
    nickname = await resolve_nickname(session, owner_id)  # None = prompt 与现状字节一致
    # 生图是否可用:三项配齐才 True;只影响 prompt 里有没有 ```img 分流条目
    img_enabled = (await resolve_img_config(session, owner_id)) is not None
    # 本会话选用的项目目录(ADR 0011):没选用/项目已删/目录已挪走 → None(纯问答,现状)
    project_root = await resolve_active_project(qa_session.id, owner_id, session)
    messages, _build_meta = build_qa_messages(
        payload.question,
        kb_hits,
        history=history,
        nickname=nickname,
        ref_notes=ref_notes,
        attachments=attachments,
        digest_summaries=digest_summaries,
        img_enabled=img_enabled,
    )
    # 输出上限:设置页填了就用;没配走模型上限级兜底(131072,与 organizer 兜底同口径
    # ——max_tokens 是上限不是目标,给大不增计费;网关/模型侧自行 clamp。主人 2026-11-28
    # 拍板「不要默认固定,按模型上限来」;8000 固定值曾把带 SVG 的答案腰斩)。
    _, budget_out = await resolve_llm_budgets(session, owner_id)
    max_output_tokens = budget_out if budget_out else QA_OUTPUT_TOKENS_FALLBACK

    return _ChatRound(
        repo=repo,
        payload=payload,
        llm=llm,
        owner_id=owner_id,
        qa_session=qa_session,
        max_output_tokens=max_output_tokens,
        img_enabled=img_enabled,
        project_root=project_root,
        window_msgs=window_msgs,
        digest_summaries=digest_summaries,
        history=history,
        history_chat=history_chat,
        search_query=search_query,
        kb_hits=kb_hits,
        ref_notes=ref_notes,
        attachments=attachments,
        user_images=user_images,
        messages=messages,
        llm_user_text=messages[-1]["content"],
        tavily_key=tavily_key,
        agent_enabled=agent_enabled,
        nickname=nickname,
    )


async def _search_web_safe(
    rnd: _ChatRound, *, meta_out: dict | None = None
) -> list[dict[str, str]]:
    """决策树联网搜索统一入口(原 qa.py 里 5 处同形调用点合一):两级链的
    fallback_base_url/fallback_api_key 参数与降级留痕(meta_out)原样保留(64c3b61);
    任何失败走「没找到」口径,不让整轮失败。"""
    try:
        return await asyncio.to_thread(
            search_web,
            rnd.search_query,
            api_key=rnd.tavily_key,
            fallback_base_url=rnd.llm.base_url,
            fallback_api_key=rnd.llm.api_key,
            meta_out=meta_out,
        )
    except Exception:  # noqa: BLE001 —— 搜索失败走「没找到」/自答口径
        return []


async def _web_precheck(rnd: _ChatRound, *, meta_out: dict | None = None) -> list[dict[str, str]]:
    """决策树前置联网预检(原 3 处同形调用点合一:chat 前置 / 流式流前 / agent 回落流内)。

    库内没命中 OR 命中但不相关(正文不含查询关键词)→ 联网搜索;但用户挂了图时
    图本身就是内容(问的常是「这图讲什么」),搜「图片/内容」只会搜出 OCR 工具
    之类——所以挂图不走联网,让视觉模型直接看图回答。
    """
    kb_irrelevant = not rnd.kb_hits or not _has_relevant_hit(rnd.kb_hits, rnd.search_query)
    if not (kb_irrelevant and rnd.tavily_key and not rnd.user_images):
        return []
    return await _search_web_safe(rnd, meta_out=meta_out)


async def _answer_web_round(rnd: _ChatRound, web_results: list[dict[str, str]]) -> QaResult:
    """决策树联网回答(原 4 处 answer_web 同参调用点合一)。"""
    return await asyncio.to_thread(
        answer_web,
        rnd.payload.question,
        web_results,
        max_tokens=rnd.max_output_tokens,
        history=rnd.history,
        nickname=rnd.nickname,
        client=rnd.llm,
        ref_notes=rnd.ref_notes,
        attachments=rnd.attachments,
        digest_summaries=rnd.digest_summaries,
        images=rnd.user_images,
        img_enabled=rnd.img_enabled,
    )


_SELF_KNOWLEDGE_PREFIX = "（笔记库里没有相关内容，以下用 AI 自身的知识回答）\n\n"


def _self_knowledge_answer(body: str, *, has_user_images: bool) -> str:
    """[NO_KB] 无联网兜底(原 2 处同文案合一):挂图直接用 body(图是内容,不加前缀);
    否则加「笔记库没有,以下用 AI 自身知识」明示前缀(防瞎编纪律:不冒充库内答案)。"""
    return body if has_user_images else _SELF_KNOWLEDGE_PREFIX + body


def _agent_result_fields(rnd: _ChatRound, agent_qa: QaResult) -> dict:
    """agent 答案字段抽取(两端点同款):used_web/trace 从 meta,计费从 QaResult。"""
    agent_meta = agent_qa.meta.get("agent") or {}
    return {
        "answer_text": agent_qa.answer,
        "citations": agent_qa.citations,
        "cost_tokens": agent_qa.cost_tokens or 0,
        "model_name": agent_qa.model or rnd.llm.model,
        "cache_hit": agent_qa.prompt_cache_hit_tokens or 0,
        "cache_miss": agent_qa.prompt_cache_miss_tokens or 0,
        "trace_steps": agent_meta.get("steps"),
        "used_web": bool(agent_meta.get("used_web")),
    }


async def _decision_tree_answer(
    rnd: _ChatRound,
    *,
    web_results: list[dict[str, str]],
    kb_answer: AsyncIterator,
) -> AsyncIterator[dict]:
    """决策树回答段共享实现(原 chat/chat_stream 各一份,现两端点消费同一实现)。

    事件序:``status*``(联网降级留痕)→ ``delta*``(答案增量)→ ``result``(终事件,
    必有且唯一)。流式端点把事件映射成 SSE;非流式端点丢弃 status/delta(无流可发),
    只取 result——两端对外行为零变化。

    ``web_results``:调用方已算好的前置联网结果(流式在流开始前算好;非流式在存
    user 消息前算好;agent 回落时由流式端点在流内现算)。
    ``kb_answer``:库内回答机制(service.qa.stream:非流式 _kb_answer_full /
    流式 _stream_kb_answer),产出 delta 增量事件 + 终事件 kb_done(marker/body/计费字段)。
    """
    if web_results:
        # 联网兜底走非流式回答(web 上下文结构不同),整段作为一帧 delta 下发
        qa = await _answer_web_round(rnd, web_results)
        yield {"type": "delta", "text": qa.answer}
        yield {
            "type": "result",
            "answer_text": qa.answer,
            "citations": build_web_citations(web_results, qa.answer),
            "cost_tokens": qa.cost_tokens or 0,
            "model_name": qa.model or rnd.llm.model,
            "cache_hit": qa.prompt_cache_hit_tokens or 0,
            "cache_miss": qa.prompt_cache_miss_tokens or 0,
            "used_web": True,
        }
        return

    marker = False
    kb: dict = {}
    async for ev in kb_answer:
        if ev["type"] == "delta":
            yield ev  # 库内回答增量直通(流式机制才产 delta;非流式机制无增量)
        else:
            kb = ev
            marker = ev["marker"]
    if not marker:
        yield {
            "type": "result",
            "answer_text": kb["text"],
            "citations": build_citations(rnd.kb_hits, kb["text"]),
            "cost_tokens": kb["cost_tokens"],
            "model_name": kb["model_name"],
            "cache_hit": kb["cache_hit"],
            "cache_miss": kb["cache_miss"],
            "used_web": False,
        }
        return
    # 二段兜底:LLM 用 [NO_KB] 标记「笔记答不了」→ 联网搜;没配 Tavily 就用 LLM 已
    # 给出的自身知识正面回答(带明示前缀)。相关性检查只认字面(「数据库」会命中发票
    # 笔记),语义层面的「答不了」由 LLM 自己判。挂了图时不走联网(图本身是内容)。
    web_results2: list[dict[str, str]] = []
    if rnd.tavily_key and not rnd.user_images:
        fb_meta: dict = {}  # 两级链降级留痕(见 websearch.search_web)
        web_results2 = await _search_web_safe(rnd, meta_out=fb_meta)
        if fb_meta.get("fallback"):
            yield {"type": "status", "text": f"联网搜索降级:{fb_meta['fallback']}"}
    if web_results2:
        qa = await _answer_web_round(rnd, web_results2)
        yield {"type": "delta", "text": qa.answer}
        yield {
            "type": "result",
            "answer_text": qa.answer,
            "citations": build_web_citations(web_results2, qa.answer),
            "cost_tokens": qa.cost_tokens or 0,
            "model_name": qa.model or rnd.llm.model,
            "cache_hit": qa.prompt_cache_hit_tokens or 0,
            "cache_miss": qa.prompt_cache_miss_tokens or 0,
            "used_web": True,
        }
    else:
        answer_text = _self_knowledge_answer(kb["text"], has_user_images=bool(rnd.user_images))
        yield {"type": "delta", "text": answer_text}
        yield {
            "type": "result",
            "answer_text": answer_text,
            "citations": [],
            "cost_tokens": kb["cost_tokens"],
            "model_name": kb["model_name"],
            "cache_hit": kb["cache_hit"],
            "cache_miss": kb["cache_miss"],
            "used_web": False,
        }


async def _persist_assistant_round(
    rnd: _ChatRound, session: AsyncSession, *, fields: dict
) -> QaMessage:
    """存 assistant 消息(出处+计费+缓存计数+agent 留痕)+ commit + 冻结分段摘要
    (近窗超阈值则异步冻结成 digest,fire-and-forget;失败静默——digest 是
    best-effort,不能因入队失败影响已完成的回答)。两端点同款。"""
    assistant_msg = await rnd.repo.add_message(
        rnd.qa_session.id,
        role="assistant",
        content=fields["answer_text"],
        citations=[c.model_dump() for c in fields["citations"]],
        model=fields["model_name"],
        cost_tokens=fields["cost_tokens"],
        cache_hit_tokens=fields["cache_hit"],
        cache_miss_tokens=fields["cache_miss"],
        trace=fields.get("trace_steps"),
    )
    await session.commit()
    if sum(estimate_tokens(m["content"]) for m in rnd.history) > DIGEST_TRIGGER_TOKENS:
        freeze = rnd.window_msgs[:DIGEST_FREEZE_BATCH]
        try:
            from app.worker.worker import enqueue_digest

            await enqueue_digest(
                rnd.qa_session.id,
                owner_id=rnd.owner_id,
                start_msg_id=freeze[0].id,
                end_msg_id=freeze[-1].id,
            )
        except Exception:  # noqa: BLE001 —— Redis/入队失败不影响已完成的回答
            pass
    return assistant_msg
