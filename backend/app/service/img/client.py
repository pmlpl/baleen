"""生图客户端:OpenAI 兼容 ``/v1/images/generations``(2026-11-29 生图批)。

与 LLMClient 同栈(urllib,代理行为一致);**同步**函数——生图 10~60s+ 常见,
调用方必须 ``asyncio.to_thread`` 包装,别卡事件循环。按张计费:张数上限在
materialize 管,prompt 长度上限在这里挡。
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import urllib.error
import urllib.request

logger = logging.getLogger(__name__)

IMG_TIMEOUT_SECONDS = 120.0  # 生图比对话慢一个量级(10~60s 常见),给足
MAX_PROMPT_CHARS = 1000  # prompt 上限:超长多半是模型把正文粘进来了,拦一道


class ImageGenError(RuntimeError):
    """生图失败(网络/HTTP/响应形态不认识);message 会原样进降级文案,要写清楚原因。"""


def _request_json(url: str, api_key: str, payload: dict, timeout: float) -> dict:
    """POST JSON 并解析响应(urllib,与 LLMClient 同栈同代理口径)。"""
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 —— url 来自用户自己的设置页配置
        return json.loads(resp.read().decode("utf-8"))


def _download(url: str, timeout: float) -> bytes:
    """GET 下载图片字节(响应形态是 url 而非 b64_json 的网关用)。"""
    with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310 —— 同上,设置页自配的服务
        return resp.read()


def generate_image(
    base_url: str,
    api_key: str,
    model: str,
    prompt: str,
    *,
    timeout: float = IMG_TIMEOUT_SECONDS,
    size: str | None = None,
) -> bytes:
    """调生图端点,返回图片字节(调用方 store_media 落库)。

    ``size`` 形如 ``"1024x1536"``(WxH 像素对,传了才进 payload;None=网关默认,
    问答生图保持默认,封面传竖版)。响应兼容两种形态:``data[0].b64_json``(主流)
    与 ``data[0].url``(部分网关只给 URL,再 GET 下载)。HTTP/网络/形态错误统一抛
    ``ImageGenError`` 带可读原因——生图失败绝不能炸回答,调用方只拿原因写降级文案。
    """
    prompt = prompt.strip()[:MAX_PROMPT_CHARS]
    if not prompt:
        raise ImageGenError("生图提示词为空")
    url = base_url.rstrip("/") + "/images/generations"
    # watermark=False:SenseNova 系生图网关不传就默认打水印,显式关掉(官方 SDK 同款参数)
    payload = {
        "model": model,
        "prompt": prompt,
        "n": 1,
        "response_format": "b64_json",
        "watermark": False,
    }
    if size:
        payload["size"] = size
    try:
        data = _request_json(url, api_key, payload, timeout)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:  # fp 可能是 None(连接层面失败),body 也可能读一半断了——detail 只是辅助
            detail = exc.read().decode("utf-8", errors="replace")[:200]
        except Exception:  # noqa: BLE001
            detail = ""
        raise ImageGenError(f"生图接口 HTTP {exc.code}:{detail}") from exc
    except OSError as exc:  # URLError/超时/连接拒绝都在这
        raise ImageGenError(f"生图网络异常:{type(exc).__name__}") from exc

    items = data.get("data") or []
    if not items:
        raise ImageGenError("生图接口返回空 data")
    item = items[0]
    b64 = item.get("b64_json")
    if b64:
        try:
            raw = base64.b64decode(b64)
        except (ValueError, binascii.Error) as exc:
            raise ImageGenError("生图结果 b64 解码失败") from exc
    else:
        img_url = item.get("url")
        if not img_url:
            raise ImageGenError("生图响应既无 b64_json 也无 url,形态不认识")
        try:
            raw = _download(img_url, timeout)
        except OSError as exc:
            raise ImageGenError(f"生图结果下载失败:{type(exc).__name__}") from exc
    logger.info("生图完成 model=%s %d bytes", model, len(raw))
    return raw
