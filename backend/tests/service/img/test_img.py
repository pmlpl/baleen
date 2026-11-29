"""生图服务单测(2026-11-29 生图批):client 响应形态/错误包装 + materialize 围栏兑现四路降级。

generate_image 是同步 urllib(与 LLMClient 同栈),测试 monkeypatch 模块级
``_request_json``/``_download`` 做假响应,零真网络。materialize 是 async 生成器,
``asyncio.run`` 驱动(charter 测试同款惯例);resolve/generate/store_media 全部
monkeypatch,不碰 DB 不落盘。
"""

from __future__ import annotations

import asyncio

import pytest

from app.service.img import client as img_client
from app.service.img import materialize as mat

# ---------------------------------------------------------------- client


def test_generate_image_b64_response(monkeypatch: pytest.MonkeyPatch) -> None:
    """主流形态:data[0].b64_json → 解码返回原始字节。"""
    import base64

    raw = b"\x89PNG-fake-bytes"
    seen: dict = {}

    def fake_request(url, api_key, payload, timeout):
        seen.update(url=url, api_key=api_key, payload=payload)
        return {"data": [{"b64_json": base64.b64encode(raw).decode("ascii")}]}

    monkeypatch.setattr(img_client, "_request_json", fake_request)
    out = img_client.generate_image(
        "https://img.example.com/v1/", "sk-x", "gpt-image-1", "一只柴犬,水彩风"
    )
    assert out == raw
    assert seen["url"] == "https://img.example.com/v1/images/generations"  # 末斜杠归一化+拼端点
    assert seen["payload"]["model"] == "gpt-image-1"
    assert seen["payload"]["response_format"] == "b64_json"
    assert seen["payload"]["watermark"] is False  # 显式关水印(SenseNova 网关不传=默认打)
    assert "size" not in seen["payload"], "不传 size=网关默认(问答生图保持旧行为)"
    assert "柴犬" in seen["payload"]["prompt"]

    # 传 size(封面批):竖版像素对必须原样进 payload
    img_client.generate_image("https://x/v1", "k", "m", "p", size="1024x1536")
    assert seen["payload"]["size"] == "1024x1536"


def test_generate_image_url_response_downloads(monkeypatch: pytest.MonkeyPatch) -> None:
    """兼容形态:只给 url → 再 GET 下载字节。"""
    monkeypatch.setattr(
        img_client, "_request_json", lambda *a, **k: {"data": [{"url": "https://cdn/x.png"}]}
    )
    monkeypatch.setattr(img_client, "_download", lambda url, timeout: b"img-bytes")
    assert img_client.generate_image("https://x/v1", "k", "m", "提示词") == b"img-bytes"


def test_generate_image_http_error_wrapped(monkeypatch: pytest.MonkeyPatch) -> None:
    """HTTP 错误 → ImageGenError 带状态码(降级文案直接用)。"""
    import urllib.error

    def fake_request(*a, **k):
        raise urllib.error.HTTPError("u", 429, "Too Many Requests", {}, b"pool limit")

    monkeypatch.setattr(img_client, "_request_json", fake_request)
    with pytest.raises(img_client.ImageGenError, match="HTTP 429"):
        img_client.generate_image("https://x/v1", "k", "m", "提示词")


def test_generate_image_unknown_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(img_client, "_request_json", lambda *a, **k: {"data": [{"weird": 1}]})
    with pytest.raises(img_client.ImageGenError, match="形态不认识"):
        img_client.generate_image("https://x/v1", "k", "m", "提示词")

    monkeypatch.setattr(img_client, "_request_json", lambda *a, **k: {})
    with pytest.raises(img_client.ImageGenError, match="空 data"):
        img_client.generate_image("https://x/v1", "k", "m", "提示词")

    with pytest.raises(img_client.ImageGenError, match="提示词为空"):
        img_client.generate_image("https://x/v1", "k", "m", "   ")


# ---------------------------------------------------------------- materialize


def _collect(text: str) -> list[dict]:
    """驱动 async 生成器;session/owner 不会被用到(resolve 已被 patch)。"""

    async def run() -> list[dict]:
        return [ev async for ev in mat.materialize_images(text, None, 1)]

    return asyncio.run(run())


def test_no_fence_passthrough(monkeypatch: pytest.MonkeyPatch) -> None:
    """无围栏 → 原文返回且**不读设置**(普通回答零额外 DB 查询)。"""
    called = []

    def fake_resolve(*a, **k):
        called.append(1)
        return None

    monkeypatch.setattr(mat, "resolve_img_config", fake_resolve)
    text = "普通回答,没有围栏。"
    evs = _collect(text)
    assert called == []  # 快路径连配置都没碰
    assert evs[-1]["type"] == "result"
    assert evs[-1]["text"] == text
    assert evs[-1]["count"] == 0


def test_unconfigured_degrades_to_quote(monkeypatch: pytest.MonkeyPatch) -> None:
    """未配置 → 围栏换「未配置」引用行,答案其余部分原样。"""

    async def fake_cfg(*a, **k):
        return None

    monkeypatch.setattr(mat, "resolve_img_config", fake_cfg)
    text = "前文。\n```img\n一只柴犬\n```\n后文。"
    evs = _collect(text)
    out = evs[-1]["text"]
    assert "前文。" in out and "后文。" in out
    assert "生图模型未配置" in out
    assert "```img" not in out  # 不留孤儿围栏
    assert evs[-1]["count"] == 0


def test_generated_replacement(monkeypatch: pytest.MonkeyPatch) -> None:
    """配置齐 → 生成+落库 → 围栏原位换 md 图片;status 事件在生成**前**发出。"""

    async def fake_cfg(*a, **k):
        return ("https://img/v1", "sk", "gpt-image-1")

    monkeypatch.setattr(mat, "resolve_img_config", fake_cfg)
    monkeypatch.setattr(mat, "generate_image", lambda *a, **k: b"PNG")
    monkeypatch.setattr(mat, "store_media", lambda data, alt="": "a" * 64)
    text = "前文。\n```img\n一只柴犬,水彩风\n```\n后文。"
    evs = _collect(text)
    assert evs[0] == {"type": "status", "text": "正在生成图片(1/1)…"}
    assert evs[-1]["type"] == "result"
    out = evs[-1]["text"]
    assert f"![一只柴犬,水彩风](/api/media/{'a' * 64})" in out
    assert "```img" not in out
    assert "前文。" in out and "后文。" in out
    assert evs[-1]["count"] == 1


def test_failure_degrades_answer_intact(monkeypatch: pytest.MonkeyPatch) -> None:
    """生图失败 → 换失败引用行,**答案永不因生图失败而失败**。"""

    async def fake_cfg(*a, **k):
        return ("b", "k", "m")

    monkeypatch.setattr(mat, "resolve_img_config", fake_cfg)
    monkeypatch.setattr(
        mat,
        "generate_image",
        lambda *a, **k: (_ for _ in ()).throw(img_client.ImageGenError("生图接口 HTTP 500:boom")),
    )
    evs = _collect("```img\n猫\n```")
    assert "图片生成失败:生图接口 HTTP 500:boom" in evs[-1]["text"]
    assert evs[-1]["count"] == 0


def test_cap_two_fences(monkeypatch: pytest.MonkeyPatch) -> None:
    """3 个围栏 → 只兑现前 2 张,第 3 张换「数量已达上限」。"""

    async def fake_cfg(*a, **k):
        return ("b", "k", "m")

    monkeypatch.setattr(mat, "resolve_img_config", fake_cfg)
    monkeypatch.setattr(mat, "generate_image", lambda *a, **k: b"PNG")
    monkeypatch.setattr(mat, "store_media", lambda data, alt="": "b" * 64)
    text = "\n".join(f"```img\n图{i}\n```" for i in range(3))
    evs = _collect(text)
    out = evs[-1]["text"]
    assert out.count("/api/media/") == 2
    assert "数量已达上限" in out
    assert evs[-1]["count"] == 2


def test_store_media_reject_degrades(monkeypatch: pytest.MonkeyPatch) -> None:
    """store_media 拒收(ValueError)→ 同样走失败降级,不炸回答。"""

    async def fake_cfg(*a, **k):
        return ("b", "k", "m")

    monkeypatch.setattr(mat, "resolve_img_config", fake_cfg)
    monkeypatch.setattr(mat, "generate_image", lambda *a, **k: b"PNG")
    monkeypatch.setattr(
        mat, "store_media", lambda data, alt="": (_ for _ in ()).throw(ValueError("too big"))
    )
    evs = _collect("```img\n猫\n```")
    assert "图片生成失败" in evs[-1]["text"]


def test_system_prompt_really_includes_img_guide(monkeypatch: pytest.MonkeyPatch) -> None:
    """回归:``_system_prompt(img_enabled=True)`` 必须真的变长并含 img 条目。

    2026-11-29 踩过的坑:批量字符串替换静默失败(format_guide 定义了但 system prompt
    末尾仍是 + FORMAT_GUIDE),配了生图模型模型依然只会画 svg。这条测试直接比对
    两版 prompt,任何「忘了接线」都会被抓住。
    """
    from app.service.qa.answerer import _system_prompt

    off = _system_prompt("小明")
    on = _system_prompt("小明", img_enabled=True)
    assert "```img" not in off, "未启用时不应出现生图指引(旧行为逐字不变)"
    assert "```img" in on, "启用后必须出现生图指引"
    assert len(on) > len(off), "启用版必须比未启用版长(证明真的拼进去了)"
    assert "真实感" in on and "结构示意" in on, "分流规则必须在"


def test_agent_path_passes_img_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """回归:agent 路径(默认开的模式)必须把 img_enabled 透传给 build_qa_messages。

    2026-11-29 真机事故:决策树路径接了 img_enabled,agent 路径漏了 →
    主人问「画张图」AI 只输出 svg(它压根不知道有生图能力)。
    """
    import inspect

    from app.service.qa.agent import run_agent, run_agent_iter

    for fn in (run_agent, run_agent_iter):
        params = inspect.signature(fn).parameters
        assert "img_enabled" in params, f"{fn.__name__} 缺 img_enabled 参数"

    # 且 agent 内部调 build_qa_messages 时必须传这个参数(源码级检查,防再次漏接)
    import app.service.qa.agent as agent_mod

    src = inspect.getsource(agent_mod)
    assert src.count("img_enabled=img_enabled") >= 2, "run_agent_iter 内 build_qa_messages 必须透传"


def test_format_guide_img_rule_gated(monkeypatch: pytest.MonkeyPatch) -> None:
    """生图分流条目**按配置门控**(2026-11-29 二次修):没配生图模型时 prompt 里
    完全不出现 img 条目(模型不知道有这个能力,旧行为);配了才出现,且写清分流规则。"""
    from app.service.qa.answerer import IMG_GUIDE, format_guide

    # 默认关:普通回答的 prompt 与生图批之前逐字一致(不引入无关 token)
    assert "```img" not in format_guide()
    assert "```img" not in format_guide(img_enabled=False)

    # 开了才有,且分流规则写清(烧钱闸:真实感→img,结构示意→mermaid/svg;每轮 1 张;不主动)
    g = format_guide(img_enabled=True)
    assert "```img" in g
    assert "生图能力已启用" in g
    assert "结构示意" in g and "mermaid" in g  # 明确分流,不再一律投奔 svg
    assert "每轮最多 1 张" in g
    assert "用户没要求就绝不输出" in g
    assert IMG_GUIDE in g
