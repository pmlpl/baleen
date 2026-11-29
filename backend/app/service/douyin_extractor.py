"""抖音视频提取器——Playwright 拦截详情接口，免 cookie。

原理（2026-11-14 实测）：
- 抖音网页版视频页自己会带合法签名调用 ``aweme/v1/web/aweme/detail``，
  响应 JSON 里有标题/作者/时长/播放地址；
- 用系统自带 Edge（Playwright channel=msedge）打开页面、拦截该响应，
  即可拿到全部元信息 + 播放地址——**不需要用户配置任何 cookie**；
- 播放地址（douyinvod CDN）用普通 HTTP + UA/Referer 就能下载，无需 yt-dlp。

为什么不用 yt-dlp：抖音接口已要求一整套浏览器 cookie（msToken 等），
yt-dlp 无法自动获取；用户手动复制完整 Cookie 头对普通用户太复杂（主人 2026-11-14 反馈）。

⚠️ 提取过程中会在用户桌面弹出一个浏览器窗口约 10 秒（有头模式，降低被反爬识别概率）。
"""

from __future__ import annotations

import re
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path

# 桌面版视频页 URL（分享短链会重定向到这里）
_VIDEO_PAGE_RE = re.compile(r"/video/(\d+)")
# 详情接口路径（页面自己调用，响应里有 aweme_detail）
_DETAIL_API_MARK = "aweme/v1/web/aweme/detail"
_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)


@dataclass
class DouyinVideo:
    """抖音视频元信息 + 已下载的视频文件。"""

    video_id: str
    title: str
    description: str
    author: str
    duration_s: int  # 秒
    video_path: Path
    # 封面图 media key（2026-11-26）：抖音不支持网页内嵌播放，前端拿它渲染海报卡
    # 代替「纯黑占位框」。**存的是本项目 media 的内容寻址 key，不是抖音原始 URL** ——
    # 抖音封面是两周过期的签名链，存原样会变裂图（实测 x-expires 见 _download_cover）。
    # 取不到就是 None（前端退化成无封面的提示条），不抛错。
    cover_key: str | None = None


def resolve_video_id(url: str) -> str:
    """从抖音链接解析数字视频 ID。短链（v.douyin.com）跟随重定向展开。"""
    from app.service.douyin import extract_douyin_id

    m = _VIDEO_PAGE_RE.search(url)
    if m:
        return m.group(1)
    # 短链：跟随重定向
    try:
        req = urllib.request.Request(url, headers={"User-Agent": _UA})
        resp = urllib.request.urlopen(req, timeout=15)
        final = resp.url
        m = _VIDEO_PAGE_RE.search(final)
        if m:
            return m.group(1)
    except Exception:  # noqa: BLE001 —— 分享文案/短链解析 best-effort:解不出退回 hash 占位,dedupe 键仍稳定
        pass
    # 实在解不开，退回 hash 占位（提取流程会失败，但至少 dedupe 键稳定）
    return extract_douyin_id(url) or "unknown"


def _pick_cover_url(aweme: dict) -> str | None:
    """从 aweme_detail 里取封面图地址(2026-11-26,海报卡用)。

    抖音的封面有多个键,按「清晰度/完整度」优先级取第一个可用的:
    - ``video.origin_cover``   原始封面(最清晰,优先)
    - ``video.cover``          静态封面(最常见)
    - ``video.dynamic_cover``  动态封面(取它的地址当静图也能显示)
    每种的 ``url_list`` 是候选地址数组(CDN 多活),取第一个 http 地址。

    取不到返回 None —— 封面是锦上添花,不能因为平台改字段就让整个导入失败。
    """
    video = aweme.get("video") or {}
    for key in ("origin_cover", "cover", "dynamic_cover"):
        node = video.get(key)
        if not isinstance(node, dict):
            continue
        urls = node.get("url_list") or []
        for url in urls:
            if isinstance(url, str) and url.startswith("http"):
                return url
    return None


def _download_cover(cover_url: str) -> str | None:
    """下载封面 → 存进本项目 media 存储 → 返回内容寻址 key。

    **为什么必须转存而不是直接把抖音 URL 存进 DB**(2026-11-26 实测):
    抖音封面是签名链(``x-expires=1796914800`` = 2026-12-10),两周后就过期变裂图;
    而且签名无法续期(要重新走详情接口)。存原 URL 等于给每个导入埋一颗定时炸弹。
    ``store_media`` 是内容寻址(sha256),永不失效、同图自动去重。

    任何失败都返回 None(封面是锦上添花):网络失败、超 20MB 闸、非图片都不影响导入。
    """
    from app.service.media import MediaTooLargeError, store_media

    try:
        req = urllib.request.Request(
            cover_url,
            headers={"User-Agent": _UA, "Referer": "https://www.douyin.com/"},
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = resp.read()
        if not data:
            return None
        return store_media(data)
    except MediaTooLargeError:
        return None
    except Exception:
        # 封面下载失败不能拖垮导入:主流程有视频文件就够了
        return None


def _pick_play_url(aweme: dict) -> str:
    """从 aweme_detail 里挑一个播放地址（去水印：playwm → play）。"""
    video = aweme.get("video", {})
    bit_rate = video.get("bit_rate", [])
    play_addr = {}
    if bit_rate:
        play_addr = bit_rate[0].get("play_addr", {})
    if not play_addr:
        play_addr = video.get("play_addr", {})
    urls = play_addr.get("url_list", [])
    if not urls:
        raise RuntimeError("抖音响应里没有播放地址（页面结构可能变了）")
    return urls[0].replace("playwm", "play")


def _launch_browser(p):
    """依次尝试系统 Edge → 系统 Chrome → 默认 chromium（后者需要 playwright install）。"""
    last_err: Exception | None = None
    for channel in ("msedge", "chrome", None):
        try:
            kwargs = {"headless": False, "args": ["--disable-blink-features=AutomationControlled"]}
            if channel:
                kwargs["channel"] = channel
            return p.chromium.launch(**kwargs)
        except Exception as exc:  # noqa: BLE001
            last_err = exc
    raise RuntimeError(
        f"无法启动浏览器（Playwright）：{last_err}。"
        "请确认系统装有 Edge 或 Chrome，或执行 `playwright install chromium`。"
    )


def fetch_douyin_video(
    url: str,
    *,
    output_dir: Path | None = None,
    max_duration_s: int = 5400,
    progress_cb=None,
    cover_cb=None,
) -> DouyinVideo:
    """打开视频页 → 拦截详情接口 → 下载视频到临时目录。同步（worker 在线程里调）。

    max_duration_s：时长上限，**在下载之前检查**（否则 1 小时视频会先白下几百 MB 才报错）。
    progress_cb：下载阶段回调（"下载视频中"），供前端进度条。
    cover_cb：拿到封面 media key 时**立即**回调（2026-11-26）。

    为什么要有 cover_cb 而不是等返回值：封面在下载视频之前就拿到了，但
    ``extract_video_content`` 还要跑完 whisper 转写 + 帧提取才算返回 —— 40 分钟的视频
    要等十几分钟。用户粘完链接到导入完成这段时间里，海报卡本可以显示封面，
    却因为「等返回值」白等一场（实测：转写阶段 video_cover_url 仍是 None）。
    所以提取到就立刻上报，前端轮询一次就能看到海报。"""
    from playwright.sync_api import sync_playwright

    out_dir = output_dir or Path(tempfile.mkdtemp(prefix="douyin_dl_"))
    out_dir.mkdir(parents=True, exist_ok=True)

    video_id = resolve_video_id(url)
    page_url = f"https://www.douyin.com/video/{video_id}"

    captured: dict = {}

    with sync_playwright() as p:
        browser = _launch_browser(p)
        try:
            ctx = browser.new_context(
                user_agent=_UA, viewport={"width": 1280, "height": 800}, locale="zh-CN"
            )
            ctx.add_init_script(
                'Object.defineProperty(navigator, "webdriver", {get: () => undefined})'
            )
            page = ctx.new_page()

            def on_response(resp) -> None:  # noqa: ANN001
                if _DETAIL_API_MARK not in resp.url or "data" in captured:
                    return
                try:
                    data = resp.json()
                except Exception:  # noqa: BLE001
                    return
                # 跳过风控空壳响应(aweme_detail=null)：只存真正含视频数据的，
                # 否则第一个空壳会把后续真响应挡掉 → 拿到 None 报「没有 aweme_detail」
                # （2026-11-16 复现：抖音会先回一个 aweme_detail=null 的变体）
                aweme = data.get("aweme_detail")
                if isinstance(aweme, dict) and (aweme.get("video") or aweme.get("desc")):
                    captured["data"] = data
                elif data.get("item_list"):
                    captured["data"] = data

            page.on("response", on_response)
            # 两次机会：抖音偶发返回无 aweme_detail 的页面变体（风控插页/布局变体），
            # reload 一次通常就正常了（2026-11-15 实测 SpaceX 课程链接复现）
            for _attempt in range(2):
                page.goto(page_url, wait_until="domcontentloaded", timeout=30000)
                for _ in range(30):  # 最多等 15s 让页面自己调详情接口
                    if "data" in captured:
                        break
                    page.wait_for_timeout(500)
                if "data" in captured:
                    break
                try:
                    page.reload(wait_until="domcontentloaded", timeout=30000)
                except Exception:  # noqa: BLE001 —— 重载被导航打断也算一次尝试
                    break
        finally:
            browser.close()

    if "data" not in captured:
        raise RuntimeError(
            "没能从抖音页面获取视频信息（页面结构可能变了，或视频不可见）。请把链接发给开发者核查。"
        )

    # 时长检查提前：1 小时的视频先白下几百 MB 才报错，谁也受不了
    pre_dur = (
        int(((captured["data"].get("aweme_detail") or {}).get("video") or {}).get("duration") or 0)
        // 1000
    )
    if pre_dur > max_duration_s:
        raise RuntimeError(
            f"视频时长 {pre_dur // 60} 分钟，超过 whisper 模式 {max_duration_s // 60} 分钟上限。"
        )

    aweme = captured["data"].get("aweme_detail")
    if not aweme:
        items = captured["data"].get("item_list") or []
        aweme = items[0] if items else None
    if not aweme:
        raise RuntimeError("抖音详情响应格式变化（没有 aweme_detail），请把链接发给开发者核查。")

    desc = re.sub(r"\s+", " ", (aweme.get("desc") or "")).strip()
    author = (aweme.get("author") or {}).get("nickname", "")
    duration_s = int((aweme.get("video") or {}).get("duration") or 0) // 1000
    title = re.sub(r"\s+", " ", desc.split("#")[0]).strip() or f"抖音视频{video_id}"

    play_url = _pick_play_url(aweme)
    # 封面先处理（几 KB，几乎不耗时）：拿到就立即回调写库，让海报卡尽早出现
    raw_cover_url = _pick_cover_url(aweme)
    cover_key = _download_cover(raw_cover_url) if raw_cover_url else None
    if cover_key and cover_cb is not None:
        try:
            cover_cb(cover_key)
        except Exception:  # noqa: BLE001 —— 回调失败不能影响下载主流程
            pass
    video_path = out_dir / f"douyin_{video_id}.mp4"
    if progress_cb:
        # 大视频（1 小时课 ≈ 几百 MB）下载要几分钟，给个阶段提示免得像卡死
        progress_cb("下载视频中（大视频需要几分钟）…", 15)
    _download(play_url, video_path)

    return DouyinVideo(
        video_id=video_id,
        title=title,
        description=desc,
        author=author,
        duration_s=duration_s,
        video_path=video_path,
        cover_key=cover_key,
    )


def _download(play_url: str, target: Path) -> None:
    """流式下载视频（douyinvod CDN：普通 HTTP + UA/Referer 即可，无需 cookie）。"""
    req = urllib.request.Request(
        play_url,
        headers={"User-Agent": _UA, "Referer": "https://www.douyin.com/"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp, target.open("wb") as out:
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
    if target.stat().st_size < 1024:
        raise RuntimeError(f"抖音视频下载异常（只有 {target.stat().st_size} 字节）")


__all__ = ["DouyinVideo", "fetch_douyin_video", "resolve_video_id"]
