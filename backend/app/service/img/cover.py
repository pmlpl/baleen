"""笔记封面:LLM 出「画什么」+ 画风常量统一「怎么画」→ 竖版封面图(2026-11-29 封面批)。

生图模型的正确分工(与主人对齐):知识图(流程/几何/带标注)走 mermaid/svg——扩散
模型文字必乱几何不准;封面/氛围图才是它的用武之地。**失败永不影响导入**:封面是
锦上添花,所有异常路径都是「留日志、不落库、不抛出」。
"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.notes import NotesRepo
from app.service.img.client import generate_image
from app.service.llm.client import LLMClient
from app.service.llm.resolve import resolve_img_config, resolve_llm_config
from app.service.media import store_media

logger = logging.getLogger(__name__)

# 统一画风是书架整体感的关键(批0 打样后定稿,别随手改;竖版构图+画面无文字是硬约束)。
# ⚠️ 2026-11-29 全员目检教训:画面描述里的「黄铜/暖光/机械」材质词会把画风拽去暖金/写实——
# 调色板必须写死(仅墨色+淡青),负面词(金属光泽/照片感/暖金色)压住主体描述,整屏才统一。
COVER_STYLE = (
    "中国水墨画风格,宣纸质感,墨色浓淡晕染,大量留白,竖版书籍封面构图;"
    "全画只用墨黑/灰/淡青的克制色阶,不要暖金色,不要金属光泽,不要写实摄影感"
)
# 竖版 2:3 像素对(批0 打样实测网关可接受的值;问答生图不传 size=网关默认)
COVER_SIZE = "1024x1536"
_MAX_PROMPT_CHARS = 600

_SCENE_SYSTEM = (
    "你是书籍封面画师。根据笔记标题与摘要,想一个具象画面作封面:\n"
    "· 主体是什么(人/物/场景)、姿态与构图、氛围与色调,一句中文描述(60 字内);\n"
    "· 只描述画面本身,不解释知识内容;\n"
    "· 画面里不能出现任何文字/字母/数字;\n"
    "· 抽象概念要落到具体意象(如「时间管理」→「沙漏旁散落的怀表,暖光」)。\n"
    "只输出这一句画面描述,不要任何其他内容。"
)


def style_cover_prompt(desc: str, style: str = COVER_STYLE) -> str:
    """画面描述 + 画风前缀 + 无文字约束 → 完整生图提示词(纯函数,画风可注入)。"""
    desc = desc.strip() or "一本安静的书"
    return f"{style};{desc};画面中不要出现任何文字、字母、数字"[:_MAX_PROMPT_CHARS]


def _usable(desc: str) -> bool:
    """画面描述可用性:非空、含汉字、没有 html 碎片(打样实测网关偶发吐 ``<br>``)。"""
    has_cjk = any("\u4e00" <= c <= "\u9fff" for c in desc)
    return bool(desc.strip()) and has_cjk and "<" not in desc


async def cover_scene_description(
    title: str, excerpt: str, session: AsyncSession, owner_id: int
) -> str:
    """LLM 单发:标题+摘要 → 一句画面描述;LLM 失败/未配置 → 降级用标题本身。

    LLM 只负责「画什么」(知识转意象);「怎么画」由 COVER_STYLE 统一。
    封面绝不该因为 LLM 挂了就不出——降级是标题直译成画面主体。

    推理网关 max_tokens 要给足(项目惯例 16000,120 会被 reasoning 烧穿导致
    输出截断/吐碎片);被截断(length)但内容可用时先收着,再试一次求完整。
    """
    messages = [
        {"role": "system", "content": _SCENE_SYSTEM},
        {"role": "user", "content": f"标题:{title.strip()}\n摘要:{excerpt.strip()[:400]}"},
    ]
    partial = ""
    try:
        base_url, api_key, model = await resolve_llm_config(session, owner_id)
        cli = LLMClient(base_url=base_url, api_key=api_key, model=model)
        for _ in range(2):
            chat = await asyncio.to_thread(lambda: cli.chat(messages, max_tokens=16_000))
            cand = chat.content.strip()
            if not _usable(cand):
                break  # 空或碎片,再试也一样——直接降级
            if chat.finish_reason != "length":
                return cand
            partial = cand  # 截断但可用:收着,再试一次
    except Exception:  # noqa: BLE001 —— LLM 任何故障都降级,封面照出
        logger.info("封面画面描述 LLM 降级(用标题),标题=%s", title[:30])
    if partial:
        return partial
    return f"以「{title.strip()}」为主题的意境画面"


async def generate_cover_for_note(
    *,
    note_id: int,
    title: str,
    excerpt: str,
    session: AsyncSession,
    owner_id: int,
) -> str | None:
    """给笔记生成封面并落库,返回 media key;未配置/失败 → None(绝不抛出)。

    调用方是导入管线钩子(在 job 标 done 之后):封面是锦上添花,任何异常
    都只留日志——**失败永不影响导入**。未配置生图三件套 → 静默跳过(零成本)。
    """
    cfg = await resolve_img_config(session, owner_id)
    if cfg is None:
        return None
    base_url, api_key, model = cfg
    try:
        desc = await cover_scene_description(title, excerpt, session, owner_id)
        prompt = style_cover_prompt(desc)
        data = await asyncio.to_thread(
            generate_image, base_url, api_key, model, prompt, size=COVER_SIZE
        )
        media_key = store_media(data)
        await NotesRepo(session, owner_id).set_cover(note_id, media_key)
        await session.commit()
    except Exception:  # noqa: BLE001 —— 封面失败绝不影响导入,只留日志
        logger.warning("封面生成失败 note=%s(不影响导入)", note_id, exc_info=True)
        return None
    logger.info("封面完成 note=%s key=%s", note_id, media_key[:12])
    return media_key
