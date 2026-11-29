"""封面批测试(2026-11-29):prompt 构造 / LLM 降级三路 / 三项闸 / 失败不炸 / 落库链。

推理网关坑打样实测:max_tokens 会被 reasoning 烧穿导致截断/吐 ``<br>`` 碎片——
_usable 判定 + 截断重试是这套的命门,别的测试别删这些断言。
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app.service.img import cover
from app.service.img.client import ImageGenError

# ---------------------------------------------------------------- prompt 构造


def test_style_cover_prompt_full() -> None:
    p = cover.style_cover_prompt("老式木架垂下细线与黄铜摆锤")
    assert cover.COVER_STYLE in p, "画风前缀必须在(书架统一感)"
    assert "老式木架垂下细线与黄铜摆锤" in p
    assert "不要出现任何文字" in p, "无字约束必须在(扩散模型写不了字)"


def test_style_cover_prompt_empty_desc() -> None:
    assert "一本安静的书" in cover.style_cover_prompt("  ")


def test_usable_rejects_garbage() -> None:
    assert not cover._usable("<br>"), "打样实测网关吐过 <br>,必须判废"
    assert not cover._usable("")
    assert not cover._usable("hello world"), "无汉字=没有可用画面描述"
    assert not cover._usable("木架<br>垂线"), "带标签碎片判废"
    assert cover._usable("老式木架垂下细线与黄铜摆锤")


# ---------------------------------------------------------------- LLM 出「画什么」


def _patch_llm(monkeypatch: pytest.MonkeyPatch, replies: list) -> list[dict]:
    """cover.LLMClient 换桩:chat 依次吐 replies(异常对象=抛出);记录 max_tokens。"""
    seen: list[dict] = []

    class Stub:
        def __init__(self, **kwargs: object) -> None:
            pass

        def chat(self, messages: list, max_tokens: int = 0) -> object:
            seen.append({"max_tokens": max_tokens, "n_msgs": len(messages)})
            item = replies.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

    async def fake_cfg(*args: object, **kwargs: object) -> tuple[str, str, str]:
        return ("http://x/v1", "k", "m")

    monkeypatch.setattr(cover, "LLMClient", Stub)
    monkeypatch.setattr(cover, "resolve_llm_config", fake_cfg)
    return seen


def _desc(title: str = "单摆原理") -> str:
    return asyncio.run(cover.cover_scene_description(title, "摘要", None, 1))  # type: ignore[arg-type]


def test_scene_desc_success(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _patch_llm(
        monkeypatch, [SimpleNamespace(content="黄铜摆锤悬于木架,暖光拉影", finish_reason="stop")]
    )
    assert _desc() == "黄铜摆锤悬于木架,暖光拉影"
    assert seen[0]["max_tokens"] == 16_000, "推理网关要给足,120 会被 reasoning 烧穿"


def test_scene_desc_truncated_retries_for_full(monkeypatch: pytest.MonkeyPatch) -> None:
    """截断(length)但内容可用 → 先收着再试一次求完整;第二次完整用第二次。"""
    _patch_llm(
        monkeypatch,
        [
            SimpleNamespace(content="深色木架垂下细线", finish_reason="length"),
            SimpleNamespace(content="木架垂线,黄铜摆锤,暖光拉影", finish_reason="stop"),
        ],
    )
    assert _desc() == "木架垂线,黄铜摆锤,暖光拉影"


def test_scene_desc_all_truncated_takes_partial(monkeypatch: pytest.MonkeyPatch) -> None:
    """两轮都截断 → 用最后一轮的可用半句(比丢掉强)。"""
    _patch_llm(
        monkeypatch,
        [
            SimpleNamespace(content="深色木架垂下细线", finish_reason="length"),
            SimpleNamespace(content="黄铜摆锤,暖光斜照", finish_reason="length"),
        ],
    )
    assert _desc() == "黄铜摆锤,暖光斜照"


def test_scene_desc_llm_error_falls_back_to_title(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.service.llm import LLMError

    _patch_llm(monkeypatch, [LLMError("网关抽风")])
    assert _desc("单摆原理") == "以「单摆原理」为主题的意境画面"


def test_scene_desc_junk_falls_back_to_title(monkeypatch: pytest.MonkeyPatch) -> None:
    """垃圾内容(无汉字/带标签)直接降级,不再试——再试也一样。"""
    _patch_llm(monkeypatch, [SimpleNamespace(content="<br>", finish_reason="stop")])
    assert "以「" in _desc("温水煮青蛙")


# ---------------------------------------------------------------- 生成落库链


class _Session:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1


def _patch_gen(
    monkeypatch: pytest.MonkeyPatch, cfg, gen, media="a" * 64
) -> tuple[list, list, list]:
    """生成链全打桩;返回 (set_cover 调用, generate 入参, store 入参)。"""

    async def cfg_async(*args, **kwargs):
        return cfg

    monkeypatch.setattr(cover, "resolve_img_config", cfg_async)

    async def desc(*args, **kwargs):
        return "黄铜摆锤悬于木架"

    monkeypatch.setattr(cover, "cover_scene_description", desc)

    seen_gen: list = []

    def real_gen(base_url, api_key, model, prompt, *, timeout=0.0, size=None):
        seen_gen.append({"prompt": prompt, "size": size})
        return gen(base_url, api_key, model, prompt, size=size)

    monkeypatch.setattr(cover, "generate_image", real_gen)
    seen_store: list = []
    monkeypatch.setattr(cover, "store_media", lambda data: (seen_store.append(data), media)[1])
    seen_cover: list = []

    class StubRepo:
        def __init__(self, session, owner_id: int) -> None:
            pass

        async def set_cover(self, note_id: int, key: str) -> None:
            seen_cover.append((note_id, key))

    monkeypatch.setattr(cover, "NotesRepo", StubRepo)
    return seen_cover, seen_gen, seen_store


def test_unconfigured_skips_everything(monkeypatch: pytest.MonkeyPatch) -> None:
    """三项闸:没配生图 → 连「画什么」都不问,静默返回 None(零 LLM 零生图)。"""
    seen_cover, seen_gen, seen_store = _patch_gen(monkeypatch, None, lambda *a, **k: b"PNG")

    async def desc_should_not_run(*args, **kwargs):
        raise AssertionError("未配置时不该问「画什么」")

    monkeypatch.setattr(cover, "cover_scene_description", desc_should_not_run)
    out = asyncio.run(
        cover.generate_cover_for_note(
            note_id=7,
            title="单摆原理",
            excerpt="",
            session=_Session(),
            owner_id=1,  # type: ignore[arg-type]
        )
    )
    assert out is None
    assert seen_cover == [] and seen_gen == [] and seen_store == []


def test_success_writes_cover(monkeypatch: pytest.MonkeyPatch) -> None:
    seen_cover, seen_gen, seen_store = _patch_gen(
        monkeypatch, ("http://x", "k", "m"), lambda *a, **k: b"PNG"
    )
    sess = _Session()
    out = asyncio.run(
        cover.generate_cover_for_note(
            note_id=7,
            title="单摆原理",
            excerpt="x",
            session=sess,
            owner_id=1,  # type: ignore[arg-type]
        )
    )
    assert out == "a" * 64
    assert seen_cover == [(7, "a" * 64)], "media key 必须落到 notes.cover_key"
    assert sess.commits == 1
    assert seen_gen[0]["size"] == cover.COVER_SIZE, "封面必须传竖版尺寸"
    assert "黄铜摆锤悬于木架" in seen_gen[0]["prompt"]
    assert seen_store == [b"PNG"]


def test_gen_failure_returns_none_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args, **kwargs):
        raise ImageGenError("生图接口 HTTP 429:池限流")

    _patch_gen(monkeypatch, ("http://x", "k", "m"), boom)
    out = asyncio.run(
        cover.generate_cover_for_note(
            note_id=7,
            title="单摆原理",
            excerpt="",
            session=_Session(),
            owner_id=1,  # type: ignore[arg-type]
        )
    )
    assert out is None, "封面失败绝不炸——调用方是导入管线的收尾钩子"


# ---------------------------------------------------------------- 管线钩子挂点


def test_pipeline_hook_after_finish_guarded() -> None:
    """源码级防回归:钩子必须在 _finish 之后(job 先 done 笔记立即可见)且自包
    try/except(失败只留日志,不落入管线外层 except 把已 done 的 job 标 failed)。"""
    import inspect

    from app.service.imports import pipeline

    src = inspect.getsource(pipeline)
    assert "await generate_cover_for_note(" in src, "钩子必须真接到管线里"
    finish_at = src.index("result = await _finish")
    hook_at = src.index("await generate_cover_for_note(")
    assert finish_at < hook_at, "封面钩子必须在 _finish 之后"
    guarded = src[src.index("# ---- 封面") : src.index("return result", hook_at)]
    assert "except Exception" in guarded, "钩子必须自包 try/except"
