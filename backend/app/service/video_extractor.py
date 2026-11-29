"""视频内容提取：下载 → ffmpeg 提取音频 → faster-whisper 转写
→ PySceneDetect 场景检测抽帧 → DeepSeek-flash 视觉逐字转录 + 真嵌图。

不依赖平台 AI 字幕系统（已证实不可靠），直接从视频本身提取内容：
- 下载视频/音频（抖音 Playwright 免 cookie；B站 yt-dlp + 浏览器兜底）
- ffmpeg 提取音频（16kHz mono WAV）→ faster-whisper（ctranslate2）转写，带时间戳段
- **场景检测抽帧**（PySceneDetect ContentDetector threshold=27 HSV）替换固定间隔：
  每个场景中点抽 1 帧 + dHash 去重（同一幻灯片讲半天只留 1 帧）+ 上限 30 帧
- **每帧视觉逐字转录**：DeepSeek-flash 逐字转录屏幕代码（保留缩进/符号）+ 描述图/动画
- 帧字节经 ``store_media`` 内容寻址存库 → markdown 里插 ``![alt](baleen-image:N)`` 真嵌图
  （按 transcript 时间戳对齐到段；下游 G0/organizer 用 baleen-image:N 往返还原 image 块）
- 合并：whisper 转写（文字）+ 关键帧（嵌图 + 文字层）→ 富 markdown

⚠️ 较慢（3-5 分钟视频约需 1-3 分钟；长视频十几分钟可接受），异步后台执行。
"""

from __future__ import annotations

import base64
import io
import json
import logging
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from app.core.config import get_settings

log = logging.getLogger(__name__)

# 从分享文本提取 URL（用户常把整段分享文本直接粘贴进来）。
# 停在空白/中日韩字符/常见中文标点处——抖音短链后常直接跟「复制此链接」。
_URL_RE = re.compile(r"https?://[^\s\u4e00-\u9fff，。；！？、\"'（）【】<>《》]+")


def _extract_url(text: str) -> str:
    """分享文本 → 真 URL。纯 URL 原样返回；找不到 URL 也原样返回（让 yt-dlp 报错）。"""
    if text.startswith(("http://", "https://")):
        return text
    m = _URL_RE.search(text)
    return m.group(0) if m else text


# whisper 模型懒加载（第一次调用时加载，后续复用）
_whisper_model = None
_whisper_device = ""  # 当前模型所在设备（"cuda"/"cpu"），GPU 推理失败退 CPU 后据此跳过重试

# 场景检测抽帧参数（替换旧的固定间隔抽帧）
# ContentDetector threshold=27（HSV 差异，PySceneDetect 默认值）；min_scene_len 防闪烁
SCENE_THRESHOLD = 27.0
SCENE_MIN_LEN_S = 2.0  # 最短场景时长（秒）
# 关键帧上限（防止超长视频烧太多视觉调用；超限均匀采样，后续可换信息量打分 top-N）
MAX_SCENE_FRAMES = 30
# dHash 去重阈值（汉明距离 ≤ 此值视为近重复，同一幻灯片只留 1 帧）
DHASH_DEDUP_THRESHOLD = 5
# 算 dHash 前裁掉底部比例：视频字幕条常驻底部，字幕逐句变会让同一画面判成不同帧
DHASH_CROP_BOTTOM = 0.25
# faster-whisper 模型名（2026-11-22 转写治本批：small → large-v3-turbo——spike 实测
# 专名原生准确率接近 large-v3、速度等同 small（RTF 34x）、显存 Δ2.3GB（6G 卡贴上限）；
# large-v3 full 在本卡 2.7 倍实时+加载 63min，淘汰。模型文件预置在仓库根之外的
# models/faster-whisper-large-v3-turbo/（.env WHISPER_MODEL_DIR 指路，禁运行时在线下载）
WHISPER_MODEL = "large-v3-turbo"


@dataclass
class FrameContent:
    """一个关键帧的提取结果（场景检测 + 视觉转录 + 真嵌图）。"""

    timestamp: float  # 秒（场景内采样点）
    alt: str  # 画面简短描述（当图片 alt）
    text_layer: str  # 逐字转录的屏幕代码/文字（保留缩进/符号；无则空）
    media_key: str  # store_media 存的帧字节 key（内容寻址）
    scene_idx: int = -1  # 来源场景序号（-1=无场景信息，不参与同场景择优）


@dataclass
class FrameStats:
    """帧提取四个去向的计数（2026-11-28：全灭时 worker 要能区分筛除 vs 提取失败——
    11876 教训：视觉网关挂了 30 帧全异常跳过，日志只含糊说「筛除或失败」，无从定性）。"""

    candidates: int = 0  # 进入视觉筛选的候选帧数（=transcribe_frames 收到的 frames 数）
    kept: int = 0  # 终态存活进笔记（经同场景择优+跨帧去重）
    dropped: int = 0  # 判定筛除总数（VLM 判 low + 同场景择优 + 跨帧去重兜底,均属「判定不要」）
    failed: int = 0  # 视觉调用/解析异常（网络问题会表现为全部 failed）
    timed_out: int = 0  # 总时限截断，未处理的剩余帧


@dataclass
class VideoContent:
    """视频提取结果。"""

    title: str
    description: str
    owner_name: str
    duration: int  # 秒
    transcript_segments: list[dict] = field(default_factory=list)  # [{start, end, text}]
    frame_contents: list[FrameContent] = field(default_factory=list)
    markdown: str = ""
    source: str = "video-extraction"  # 标识来源
    # 关键帧元信息（供下游 G0/organizer 把 baleen-image:N 还原成 image 块）：
    # [{"index": N, "media_key": str, "alt": str, "text_layer": str, "timestamp": float}]
    frame_images: list[dict] = field(default_factory=list)
    # 抽出的候选帧数（去重后、视觉筛选前）：>0 但 frame_images 空 = 全被筛除/失败,
    # worker 依此显式告警（2026-11-19 P1a）
    frame_candidates: int = 0
    # 帧四去向计数（2026-11-28）：全灭时区分「筛除」与「提取失败」，worker 据此
    # 给出可定性的告警。None = 未走帧统计的旧调用方（字幕模式等）
    frame_stats: FrameStats | None = None
    # 转写 LLM 自校正留痕（2026-11-22 治本批）：{n_proposed, n_applied, corrections[],
    # n_missed, missed[]} 或 {"skipped": 原因} / {"error": 原因}——worker 写进
    # source.parse_meta.llm_transcript_fix（pipeline video_ 前缀保留机制的例外键）。
    # None = 非 whisper 路径（字幕模式无转写）
    transcript_fix: dict | None = None
    # 封面图 media key（2026-11-26）：抖音不支持网页内嵌播放，前端拿它渲染海报卡
    # 代替「纯黑占位框」。存的是本项目 media 的内容寻址 key（**不是**抖音原始 URL ——
    # 那是两周过期的签名链）。目前只有抖音路径能拿到；其他平台留 None。
    cover_key: str | None = None


def _load_whisper(device: str):
    """按设备构建 faster-whisper 模型。GPU 用 float16，CPU 用 int8。

    模型来源优先取 settings.whisper_model_dir（本地目录，spike 实测 load 4.3s；
    生产禁止运行时在线下载——spike 实测在线 load 63min 教训），未配置/目录不存在
    则退回 hub 模型名（首次会在线下载，HF 需代理）。
    """
    from faster_whisper import WhisperModel

    model_source = WHISPER_MODEL
    local_dir = get_settings().whisper_model_dir
    if local_dir and Path(local_dir).exists():
        model_source = local_dir
    elif local_dir:
        log.warning(
            "WHISPER_MODEL_DIR=%s 不存在,退回 hub 模型名 %s(可能在线下载)", local_dir, WHISPER_MODEL
        )

    if device == "cuda":
        return WhisperModel(model_source, device="cuda", compute_type="float16")
    return WhisperModel(model_source, device="cpu", compute_type="int8")


def _register_cuda_dll_dirs() -> None:
    """Windows: ctranslate2 动态加载 cublas64_12.dll/cudnn，但 DLL 在 torch/lib 里不在 PATH 上。

    先 import torch（把 CUDA 运行时加载进进程），再显式注册 torch/lib 为 DLL 搜索目录。
    两者都失败也不致命——WhisperModel 会再抛错，由上层降级到 CPU。
    """
    import os

    try:
        import torch

        lib_dir = Path(torch.__file__).parent / "lib"
        if lib_dir.exists():
            os.add_dll_directory(str(lib_dir))
    except Exception:  # noqa: BLE001 —— torch 都没有则 CUDA 必然不可用，交给上层降级
        pass


def _get_whisper_model():
    """懒加载 faster-whisper 模型（全局单例复用；先试 CUDA float16，失败退 CPU int8）。"""
    global _whisper_model, _whisper_device
    if _whisper_model is None:
        _register_cuda_dll_dirs()
        try:
            _whisper_model = _load_whisper("cuda")
            _whisper_device = "cuda"
        except Exception:  # noqa: BLE001 —— CUDA/cuDNN 不可用（无卡/驱动/DLL 缺失）退 CPU
            _whisper_model = _load_whisper("cpu")
            _whisper_device = "cpu"
    return _whisper_model


def download_video(
    url: str,
    *,
    sessdata: str = "",
    cookies_str: str = "",
    cookies_file: str = "",
    output_dir: Path | None = None,
) -> Path:
    """用 yt-dlp 下载视频（含音频），返回视频文件路径。

    B 站 CDN 不稳定，视频文件大，下载可能失败/超时。调用方应捕获异常并降级。
    cookies_str 用于抖音等需要 cookie 字符串的平台（B站用 sessdata）。
    cookies_file 是现成 Netscape cookie 文件路径（优先级最高，B站风控兜底收获的）。
    """
    import sys

    out_dir = output_dir or Path(tempfile.mkdtemp(prefix="video_dl_"))
    out_dir.mkdir(parents=True, exist_ok=True)
    output_template = str(out_dir / "video.%(ext)s")

    cmd = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--proxy",
        "",
        "-f",
        "bestvideo[ext=mp4][height<=720]+bestaudio[ext=m4a]/best[height<=720]/best",
        "--merge-output-format",
        "mp4",
        "--no-warnings",
        "--no-playlist",
        "--quiet",
        "--retries",
        "3",
        "--socket-timeout",
        "30",
        "-o",
        output_template,
    ]
    cookie = _resolve_cookie_file(
        sessdata=sessdata, cookies_str=cookies_str, cookies_file=cookies_file, output_dir=out_dir
    )
    if cookie:
        cmd.extend(["--cookies", cookie])
    cmd.append(url)

    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        raise RuntimeError(f"yt-dlp 视频下载失败: {result.stderr[-300:]}")

    candidates = sorted(out_dir.glob("video.*"), key=lambda f: f.stat().st_size, reverse=True)
    if not candidates:
        raise RuntimeError(f"下载完成但找不到视频文件: {out_dir}")
    return candidates[0]


def download_audio(
    url: str,
    *,
    sessdata: str = "",
    cookies_str: str = "",
    cookies_file: str = "",
    output_dir: Path | None = None,
) -> Path:
    """用 yt-dlp 只下载音频（m4a），返回音频文件路径。

    音频文件小（~8MB/10分钟），下载快。whisper 只需要音频。
    cookies_str 用于抖音等需要 cookie 字符串的平台（B站用 sessdata）。
    cookies_file 是现成 Netscape cookie 文件路径（优先级最高，B站风控兜底收获的）。
    """
    import sys

    out_dir = output_dir or Path(tempfile.mkdtemp(prefix="audio_dl_"))
    out_dir.mkdir(parents=True, exist_ok=True)
    output_template = str(out_dir / "audio.%(ext)s")

    cmd = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--proxy",
        "",
        "-f",
        "bestaudio[ext=m4a]/best",
        "--no-warnings",
        "--no-playlist",
        "--quiet",
        "--retries",
        "5",
        "--socket-timeout",
        "30",
        "-o",
        output_template,
    ]
    cookie = _resolve_cookie_file(
        sessdata=sessdata, cookies_str=cookies_str, cookies_file=cookies_file, output_dir=out_dir
    )
    if cookie:
        cmd.extend(["--cookies", cookie])
    cmd.append(url)

    result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise RuntimeError(f"yt-dlp 下载失败: {result.stderr[-500:]}")

    candidates = sorted(out_dir.glob("audio.*"), key=lambda f: f.stat().st_size, reverse=True)
    if not candidates:
        raise RuntimeError(f"下载完成但找不到音频文件: {out_dir}")
    return candidates[0]


def _write_cookies(sessdata: str, output_dir: Path) -> Path:
    """把 SESSDATA 写成 Netscape cookie 文件（yt-dlp 要求的格式）。"""
    cookie_file = output_dir / "cookies.txt"
    cookie_file.write_text(
        "# Netscape HTTP Cookie File\n"
        ".bilibili.com\tTRUE\t/\tFALSE\t0\tSESSDATA\t" + sessdata + "\n",
        encoding="utf-8",
    )
    return cookie_file


def _resolve_cookie_file(
    *,
    sessdata: str = "",
    cookies_str: str = "",
    cookies_file: str = "",
    output_dir: Path | None = None,
) -> str | None:
    """统一 cookie 处理，优先级：cookies_file（现成 Netscape 文件，B站风控兜底收获的）
    > cookies_str（抖音 cookie 字符串）> sessdata（B站 SESSDATA）。

    返回 cookie 文件路径或 None（无 cookie）。
    """
    if cookies_file:
        from pathlib import Path as _P

        p = _P(cookies_file)
        if p.is_file():
            return str(p)
    if cookies_str:
        out_dir = output_dir or Path(tempfile.mkdtemp(prefix="cookies_"))
        return str(_write_cookie_string(cookies_str, out_dir))
    if sessdata:
        out_dir = output_dir or Path(tempfile.mkdtemp(prefix="cookies_"))
        return str(_write_cookies(sessdata, out_dir))
    return None


def _write_cookie_string(cookies_str: str, output_dir: Path) -> Path:
    """把 cookie 字符串（key=value; key=value 格式，从浏览器 dev tools 复制）
    写成 Netscape cookie 文件。

    用于抖音等需要多个 cookie 的平台（ttwid/msToken/__ac_nonce 等）。
    兼容粘贴整个 Cookie 请求头（带 "Cookie:" 前缀）——自动剥掉前缀再解析。
    用户只粘贴单个裸值（如 ttwid 的 Value，没有 = 号）→ 默认当作 ttwid。
    """
    cookie_file = output_dir / "cookies.txt"
    text = cookies_str.strip()
    if text.lower().startswith("cookie:"):
        text = text[7:].strip()
    # 裸值（无 = 号）→ 当作 ttwid 的值
    if "=" not in text:
        text = f"ttwid={text}"
    lines = ["# Netscape HTTP Cookie File\n"]
    for part in text.split(";"):
        part = part.strip()
        if "=" not in part:
            continue
        name, _, value = part.partition("=")
        name = name.strip()
        value = value.strip()
        if name and " " not in name:
            lines.append(f".douyin.com\tTRUE\t/\tFALSE\t0\t{name}\t{value}\n")
    cookie_file.write_text("".join(lines), encoding="utf-8")
    return cookie_file


def extract_audio(video_path: Path, output_dir: Path) -> Path:
    """用 ffmpeg 从视频提取音频（16kHz mono WAV，whisper 要求）。"""
    audio_path = output_dir / "audio.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-i",
            str(video_path),
            "-vn",  # 不要视频
            "-acodec",
            "pcm_s16le",
            "-ar",
            "16000",  # 16kHz
            "-ac",
            "1",  # 单声道
            "-y",  # 覆盖
            str(audio_path),
        ],
        capture_output=True,
        check=True,
    )
    return audio_path


def transcribe_audio(audio_path: Path) -> list[dict]:
    """用 faster-whisper 转写音频，返回段列表 [{start, end, text}]（下游拼 markdown 依赖此结构）。

    GPU 模型构造成功但推理时报错（Windows 上 cuDNN 版本不匹配的典型表现）→
    自动退 CPU int8 重建模型重跑一次；CPU 模型再报错则原样抛出。
    """
    global _whisper_model, _whisper_device

    def _run(model) -> list[dict]:
        segments_iter, _info = model.transcribe(
            str(audio_path),
            language=None,  # 自动检测（2026-11-22 治本批：zh 强制对英文视频是灾难放大器——
            # 8093 英文演讲被按中文强解码，专名错字 ≥20；spike 实测 None 零速度代价）
        )
        return [
            {"start": seg.start, "end": seg.end, "text": seg.text.strip()}
            for seg in segments_iter
            if seg.text.strip()
        ]

    model = _get_whisper_model()
    try:
        return _run(model)
    except Exception:
        if _whisper_device != "cuda":
            raise
        _whisper_model = _load_whisper("cpu")
        _whisper_device = "cpu"
        return _run(_whisper_model)


# ------------------------------------------------- 转写 LLM 自校正（2026-11-22 治本批）
# spike 实测（eval/runs/transcribe_spike_2026-11-22.md）：whisper 专名错听是转写错字的根源，
# LLM 盲修（零词典、只出修改清单、程序化应用留痕）11 修 0 漏；v1「让模型重发全文」必截断，
# v2 只出 corrections 清单（spike_llm_fix.py 同款 prompt）。
# 成本上限 3 万字符（spike 同款）；max_tokens 16000
# （推理网关把 8000 全烧在 reasoning 上 0 输出的教训）。

TRANSCRIPT_FIX_PROMPT = (
    "你是「智能笔记库」的转写自校正员。输入是一段视频语音转写的原始文本(未经整理,可能全英文)。"
    "请凭你自己的知识,只找一类错误:**疑似错听的专有名词/成语/术语**(人名、产品名、库名、"
    "技术名词的拼写错误,如 Claude 被写成 Cloud 这类错听)。"
    "判据:结合上下文,这个词在这个语境里几乎不可能是对的,而你的修正几乎必然是对的。"
    "宁缺毋滥——没把握的不要动;普通单词、大小写、标点、分段、语法、粘连断句都不要动;不要改写句子。\n\n"
    "只输出一个 JSON 对象(不要多余文字、不要 markdown 围栏):\n"
    '{"corrections":[{"evidence":"原文中的错误片段(逐字符来自原文,够定位即可)","fixed":"修正后片段","reason":"一句话"}]}\n'
    "没有要修的就给空数组。不要输出修正后的全文。"
)
TRANSCRIPT_FIX_MAX_CHARS = 30000
TRANSCRIPT_FIX_MAX_TOKENS = 16000


def correct_transcript_segments(
    segments: list[dict], client, progress_cb=None
) -> tuple[list[dict], dict]:
    """转写后、organizer 前：LLM 盲修疑似错听的专名/成语/术语，逐段程序化应用并留痕。

    - 输入封顶 3 万字符（超长掐头留尾，spike 同款）；LLM 只出 corrections 清单，
      应用端逐段 replace（evidence 跨段/找不到 → 记 missed，不硬改）。
    - **凡失败必留痕、绝不抛**：LLM 调用/解析失败 → 原转写原样继续（organizer 不受阻），
      留痕记 {"error": …}；无 client / 空转写 → {"skipped": …}。留痕由 worker 写进
      parse_meta.llm_transcript_fix。
    - client 可注入（worker 传生产 LLMClient，测试传 FakeClient）。
    """
    full_text = " ".join(seg.get("text", "") for seg in segments)
    if client is None:
        return segments, {"skipped": "no_client"}
    if not full_text.strip():
        return segments, {"skipped": "empty_transcript"}

    if progress_cb:
        progress_cb("转写校正中…", 70)

    body = (
        full_text
        if len(full_text) <= TRANSCRIPT_FIX_MAX_CHARS
        else full_text[: TRANSCRIPT_FIX_MAX_CHARS // 2]
        + "\n……(中段截断)……\n"
        + full_text[-TRANSCRIPT_FIX_MAX_CHARS // 2 :]
    )
    try:
        chat = client.chat(
            [
                {"role": "system", "content": TRANSCRIPT_FIX_PROMPT},
                {"role": "user", "content": f"转写原始文本:\n{body}"},
            ],
            temperature=0.0,
            max_tokens=TRANSCRIPT_FIX_MAX_TOKENS,
        )
        content = chat.content or ""
        m = re.search(r"\{.*\}", content, re.S)
        if not m:
            raise ValueError(f"LLM 输出无 JSON: {content[:120]!r}")
        corrections = json.loads(m.group(0)).get("corrections", [])
    except Exception as exc:  # noqa: BLE001 —— 降级：原转写继续，不让导入失败
        log.warning("转写 LLM 自校正失败,降级用原转写: %s", exc)
        return segments, {"error": f"{type(exc).__name__}: {str(exc)}"[:300]}

    applied: list[dict] = []
    missed: list[dict] = []
    for c in corrections:
        ev, fx = str(c.get("evidence", "")), str(c.get("fixed", ""))
        if not ev:
            missed.append({"evidence": ev, "fixed": fx, "why": "empty-evidence"})
            continue
        hit = next((s for s in segments if ev in s.get("text", "")), None)
        if hit is None:
            missed.append({"evidence": ev[:80], "fixed": fx[:80], "why": "evidence-not-found"})
            continue
        occurrences = hit["text"].count(ev)
        hit["text"] = hit["text"].replace(ev, fx, 1)
        applied.append(
            {
                "evidence": ev[:80],
                "fixed": fx[:80],
                "reason": str(c.get("reason", ""))[:120],
                "occurrences": occurrences,
            }
        )
        log.info("转写校正: %r -> %r", ev[:40], fx[:40])

    record = {
        "n_proposed": len(corrections),
        "n_applied": len(applied),
        "corrections": applied,
        "n_missed": len(missed),
        "missed": missed,
    }
    return segments, record


def detect_scenes(
    video_path: Path,
    *,
    threshold: float = SCENE_THRESHOLD,
    min_scene_len_s: float = SCENE_MIN_LEN_S,
) -> list[tuple[float, float]]:
    """PySceneDetect ContentDetector 检测场景切换，返回 [(start_s, end_s)]。

    threshold=27（HSV 差异，PySceneDetect 默认）；min_scene_len_s 防闪烁（短于该值的场景并入相邻）。
    视频无切换（单一场景）→ 返回 [(0, duration)]。
    """
    from scenedetect import SceneManager, open_video
    from scenedetect.detectors import ContentDetector

    video = open_video(str(video_path))
    sm = SceneManager()
    min_scene_len = max(1, int(min_scene_len_s * video.frame_rate))
    sm.add_detector(ContentDetector(threshold=threshold, min_scene_len=min_scene_len))
    sm.detect_scenes(video, show_progress=False)
    scenes = sm.get_scene_list()
    if not scenes:
        duration = video.duration.get_seconds() if video.duration else 0.0
        return [(0.0, duration)]
    return [(s[0].get_seconds(), s[1].get_seconds()) for s in scenes]


def _dhash(path: Path, size: int = 8, crop_bottom: float = 0.0) -> int:
    """dHash：图片缩成 (size+1)×size 灰度，比较相邻像素 → size*size bit 感知哈希。

    ``crop_bottom``：裁掉底部比例（视频字幕条常驻底部，字幕逐句变会让同一画面
    判成不同帧——实测裁 25% 后同一白板帧的汉明距离从 8 降到 1）。
    比 pHash 简单（无需 DCT），对「同一幻灯片」去重够用；Pillow 已装，无新依赖。
    """
    from PIL import Image

    with Image.open(path) as img:
        if crop_bottom > 0:
            w, h = img.size
            img = img.crop((0, 0, w, max(1, int(h * (1 - crop_bottom)))))
        gray = img.convert("L").resize((size + 1, size))
        pixels = list(gray.tobytes())  # L 模式每像素 1 字节；tobytes 替代 deprecated getdata
    bits = 0
    for row in range(size):
        for col in range(size):
            idx = row * (size + 1) + col
            if pixels[idx] > pixels[idx + 1]:
                bits |= 1 << (row * size + col)
    return bits


def _hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def _dedup_by_dhash(
    frames: list[tuple],
    *,
    threshold: int = DHASH_DEDUP_THRESHOLD,
    crop_bottom: float = DHASH_CROP_BOTTOM,
) -> list[tuple]:
    """近重复（汉明距离 ≤ threshold）只留第一个——同一幻灯片讲半天只留 1 帧。

    元组不定长（中点/75% 候选带场景序号，旧调用方是二元组）：只取 [0]=时间戳
    [1]=路径参与判定，整个元组原样保留。``crop_bottom`` 裁掉底部字幕条再算 hash：
    实际视频字幕逐句变但画面没变，不裁的话同一白板会被判成多帧（SpaceX 样本实测：
    帧1/帧2 距离 8→裁 25% 后 1）。
    """
    if len(frames) <= 1:
        return frames
    kept: list[tuple] = []
    hashes: list[int] = []
    for frame in frames:
        path = frame[1]
        try:
            h = _dhash(path, crop_bottom=crop_bottom)
        except Exception:  # noqa: BLE001 —— 读图失败按「独一无二」处理，不丢帧
            h = -1
        if any(h != -1 and _hamming(h, h2) <= threshold for h2 in hashes):
            continue
        hashes.append(h)
        kept.append(frame)
    return kept


def extract_scene_frames(
    video_path: Path,
    scenes: list[tuple[float, float]],
    output_dir: Path,
    *,
    max_frames: int = MAX_SCENE_FRAMES,
) -> list[tuple[float, Path, int]]:
    """每场景抽中点+75%+95% 三个候选（ffmpeg -ss seek）+ dHash 去重 + 超上限均匀采样。

    多候选（2026-11-19 复核批起步双候选，当晚复核扩三点）：场景中点常截在动画淡入
    淡出过程上（豆包淡帧/NestJS 错位帧）；75% 点对慢速逐字/打字机动画仍不够——
    6096 财富自由公式帧截在「下划线占位+零散加号」的半截状态（主人复核实锤）。
    95% 点几乎必然在逐字动画完成后；同场景多候选都活过视觉筛选时，
    ``transcribe_frames`` 末尾同场景择优只留时间靠后（画面最稳定）的一帧。
    静止场景多候选 dHash 近似会自动去重回 1 帧，不涨视觉成本。
    """
    frames_dir = output_dir / "frames"
    frames_dir.mkdir(exist_ok=True)

    result: list[tuple[float, Path, int]] = []
    for i, (start, end) in enumerate(scenes):
        span = end - start
        for j, ts in enumerate(((start + end) / 2, start + span * 0.75, start + span * 0.95)):
            frame_path = frames_dir / f"frame_{i:04d}_{j}.jpg"
            # -ss 放在 -i 前是 fast seek（跳到最近 keyframe），单帧抽取足够快且准
            subprocess.run(
                [
                    "ffmpeg",
                    "-ss",
                    f"{ts:.3f}",
                    "-i",
                    str(video_path),
                    "-frames:v",
                    "1",
                    "-q:v",
                    "2",
                    "-y",
                    str(frame_path),
                ],
                capture_output=True,
                check=True,
            )
            if frame_path.is_file():
                result.append((ts, frame_path, i))

    result = _dedup_by_dhash(result)
    if len(result) > max_frames:
        # 超上限均匀采样（样本阶段；后续可换视觉模型评信息量取 top-N）
        step = len(result) / max_frames
        result = [result[int(i * step)] for i in range(max_frames)]
    return result


def _parse_frame_output(content: str) -> tuple[str, str, bool]:
    """解析视觉模型输出 → (text_layer, desc, is_informative)。

    约定输出格式：
        INFO: high|low
        TEXT_LAYER:
        <逐字转录的文字，没有则「无」>

        DESC:
        <简短画面描述>
    ``is_informative``：画面是否值得嵌进笔记（有实质文字/图表/代码/界面 = high；
    表情包/黑屏/纯标题卡/转场动画 = low）。解析不出 INFO 时**保守当 informative=True**
    （宁留勿删，避免漏掉信息帧）。
    """
    import re

    text = content.strip()
    text_layer = ""
    desc = text  # 兜底：整体当描述
    is_informative = True  # 默认保守：判定不出就当有信息

    info_m = re.search(r"INFO\s*[:：]\s*(high|low)", text, re.IGNORECASE)
    if info_m:
        is_informative = info_m.group(1).lower() == "high"

    m = re.search(
        r"TEXT_LAYER\s*[:：]\s*(.*?)(?:\n\s*DESC\s*[:：]|$)", text, re.DOTALL | re.IGNORECASE
    )
    if m:
        text_layer = m.group(1).strip()
        m2 = re.search(r"DESC\s*[:：]\s*(.*)", text, re.DOTALL | re.IGNORECASE)
        desc = m2.group(1).strip() if m2 else ""
    if text_layer.lower() in ("无", "none", "（无）", "(无)", ""):
        text_layer = ""
    return text_layer, desc, is_informative


# 视觉逐字转录 prompt：逐字转录屏幕代码 + 知识相关性判定（2026-11-19 从「信息密度」升级：
# 原标准判「画面有没有字」——搜索框/互动引导页/主播口播帧因为有字幕文本全被判 high 混进
# 笔记（6009 一箭三连帧/6011 点赞收藏帧/6015 主播字幕帧实证）；且讲解动画的美术帧被
# 「转场动画」误伤整类丢光（6014 零图实证））
_FRAME_TRANSCRIBE_PROMPT = (
    "这是视频的一个关键画面截图。请做三件事：\n"
    "1. 【知识相关性】判断这个画面该不该放进笔记（标准是「画面是否承载正文讲解的"
    "知识内容」，不是「画面里有没有字」）：\n"
    "   - high：画面承载知识——代码、命令行、幻灯片要点、表格、图表、架构图、流程示意、"
    "软件操作/演示界面、正在讲解的知识内容本身的示意图/动画关键帧\n"
    "   - low：与知识无关——互动引导画面（点赞/收藏/关注/一键三连/评论区）、搜索框/"
    "地址栏自动补全、片头片尾包装、纯人物口播的特写（**即使画面有字幕，字幕内容口播里"
    "已经说了**）、转场动画的过渡帧、表情包/梗图、纯黑屏/纯标题卡\n"
    "   - low 三条硬规则（2026-11-28 补,先于上面的一般标准）：\n"
    "     a. **纯装饰动画/B-roll**：抽象 3D 渲染、氛围场景、运镜空镜等与正在讲解的"
    "软件或知识点无直接关系的画面——**画面里的字幕和叠加大字不算画面内容**"
    "（字幕是口播的转录,不是画面知识）；\n"
    "     b. **关键内容被遮挡**：鼠标/手势/弹窗/动效大面积挡住主体,或主体上的关键"
    "文字不可读——被挡住的帧救不回来,宁可丢弃；\n"
    "     c. **与已保留帧重复**：若消息附有【已保留的帧】清单,本帧与其中的某一张"
    "是**同一张图/同一张幻灯片/同一张示意图**（内容完全相同,仅多强调性手绘圈划/箭头"
    "也算重复）,且没有新增可读信息（新标注内容/新状态/新数值/新结果）"
    "——同一段知识内容只值一张帧。**注意:同一软件界面的不同操作状态不算重复**"
    "（同一工作流改了参数、输入了不同提示词、展示了不同结果,画面相似但内容变了"
    "就是新信息;判定时对照各帧的「画面文字」差异）。\n"
    "2. 【逐字转录】画面里如果有代码/命令行/终端/幻灯片文字/表格，逐字转录出来，"
    "严格保留缩进、符号、大小写、表格结构，不要改写或修正，不要添加解释。"
    "是代码就用代码块包裹（标注语言，如 ```python）；表格用 markdown 表格；是纯文字就直接给。\n"
    "3. 【画面描述】用一句话描述这个画面展示什么"
    "（图表/架构图/动画的某一帧/纯人物说话/页面截图）。\n\n"
    "严格按以下格式输出（不要加额外说明）：\n"
    "INFO: high 或 low\n\n"
    "TEXT_LAYER:\n<转录的文字；画面里没有可读文字就写「无」>\n\n"
    "DESC:\n<一句话画面描述>"
)

# 解析失败时的兜底重试 prompt：只要描述（保证至少有 alt，不再产出「画面截图」空壳）
_FRAME_DESC_ONLY_PROMPT = (
    "这是视频的一个关键画面截图。请用一句话准确描述画面展示的内容："
    "是纯人物说话、还是图表/曲线图（说明图表讲什么）、架构图（说明结构）、"
    "软件界面截图（说明是什么软件和页面）、幻灯片（说明标题）、白板（说明画了什么）。"
    "只输出这一句话，不要解释。"
)


def _image_hashes(raw: bytes) -> tuple[int, int]:
    """帧内容签名 (dHash, pHash)，都裁底部 25%（避开字幕条，同 _dedup_by_dhash 口径）。

    pHash 用纯 Python DCT-II（32x32 灰度取左上 8x8 低频系数做中位数阈值）——Pillow
    已装、无新依赖。dHash 对整体渐变敏感，pHash 对局部改动（红笔圈划）更稳，两把尺
    互补。cos 表预计算，避免逐系数重算三角函数（64 系数 × 1024 像素纯 Python 也够快）。
    """
    from math import cos, pi, sqrt

    from PIL import Image

    N = 32
    with Image.open(io.BytesIO(raw)) as img:
        w, h = img.size
        gray = img.crop((0, 0, w, max(1, int(h * 0.75)))).convert("L")
        px = list(gray.resize((9, 8)).tobytes())
        g32 = list(gray.resize((N, N)).tobytes())
    d = 0
    for row in range(8):
        for col in range(8):
            idx = row * 9 + col
            if px[idx] > px[idx + 1]:
                d |= 1 << (row * 8 + col)
    mat = [[g32[y * N + x] for x in range(N)] for y in range(N)]
    cos_x = [[cos((2 * x + 1) * u * pi / (2 * N)) for u in range(8)] for x in range(N)]
    cos_y = [[cos((2 * y + 1) * v * pi / (2 * N)) for v in range(8)] for y in range(N)]
    coeffs = [0.0] * 64
    for x in range(N):
        cx = cos_x[x]
        row_px = mat[x]
        for y in range(N):
            v0 = row_px[y]
            if not v0:
                continue
            cy = cos_y[y]
            for u in range(8):
                f = v0 * cx[u]
                base = u * 8
                for v in range(8):
                    coeffs[base + v] += f * cy[v]
    scaled = []
    for i, c in enumerate(coeffs):
        u, v = divmod(i, 8)
        cu = sqrt(1 / N) if u == 0 else sqrt(2 / N)
        cv = sqrt(1 / N) if v == 0 else sqrt(2 / N)
        scaled.append(c * cu * cv)
    med = sorted(scaled)[32]
    p = 0
    for i, c in enumerate(scaled):
        if c > med:
            p |= 1 << i
    return d, p


def _dedupe_kept_frames(
    results: list[FrameContent], sigs: dict[int, tuple[int, int]]
) -> tuple[list[FrameContent], int]:
    """跨帧内容去重兜底（2026-11-28）：VLM 判定难免漏网，产出后机械复核。

    三信号同时命中才判重复——阈值用 p03 实测 21 帧标定：同 UI 布局不同内容的工作流
    截图 dHash 距离可低至 7，纯哈希会误杀好帧，所以必须再过描述词面相似度闸。
    同组保留时间最早的一帧（与跨帧记忆判定同向：首见帧已进记忆清单，后续重复帧
    在判定阶段就该被拦；兜底只收拾漏网的）。
    """
    from difflib import SequenceMatcher

    if len(results) <= 1:
        return results, 0
    kept: list[FrameContent] = []
    kept_sigs: list[tuple[int, int, str]] = []
    dropped = 0
    for fc in sorted(results, key=lambda f: f.timestamp):
        d, p = sigs.get(id(fc), (0, 0))
        alt = fc.alt or ""
        dup = any(
            _hamming(d, kd) <= 10
            and _hamming(p, kp) <= 10
            and SequenceMatcher(None, alt, kalt).ratio() >= 0.5
            for kd, kp, kalt in kept_sigs
        )
        if dup:
            dropped += 1
            continue
        kept.append(fc)
        kept_sigs.append((d, p, alt))
    if dropped:
        log.info("跨帧内容去重兜底：同内容帧再丢 %d 张", dropped)
    return kept, dropped


def transcribe_frames(
    frames: list[tuple],
    *,
    client,
    deadline_s: float = 600,
) -> tuple[list[FrameContent], FrameStats]:
    """DeepSeek-flash 视觉：逐字转录屏幕代码 + 知识相关性判定 + 描述画面；帧字节 store_media 存库。

    返回 ``(存活帧, 四去向计数)``——计数供 worker 在全灭时区分「筛除」与「提取失败」
    （2026-11-28，11876 教训：异常静默 continue 连计数都没有，无从定性）。

    **知识相关性筛选**（2026-11-19 从「信息密度」升级）：模型判 INFO=low 的帧直接丢弃，
    不存 media、不进笔记。判定标准是「画面是否承载知识」，不是「有没有字」——原标准下
    搜索框/互动引导/主播口播帧靠字幕文本豁免混进笔记，讲解动画帧反被整类误杀。
    ⚠️ 同场景双候选（中点+75%）都活过筛选时只留时间靠后的一帧：中点常截在淡入淡出上，
    后段画面已稳定（2026-11-19 复核批：豆包淡帧/NestJS 错位帧）。
    ⚠️ 带总时限 deadline_s：LLM 网关挂起时单帧最多等满 client 超时，N 帧×超时=假死，
    超过总时限放弃剩余帧（帧是锦上添花，不能拖死导入）。
    ⚠️ 模型偶尔不守 TEXT_LAYER/DESC 格式（只回一句描述/废话）→ 兜底用纯描述 prompt
    重试一次，保证 alt 有真实画面描述而不是兜底的「画面截图」。
    """
    import time as _time

    from app.service.media import store_media

    results: list[FrameContent] = []
    started = _time.monotonic()
    kept = dropped = failed = 0
    # 跨帧冗余判定（2026-11-28）：已保留帧的「时间戳+描述」随判定逐帧累积,让模型
    # 看得见之前收过什么（硬规则 c 的依据）;签名表供产出后的双哈希兜底去重。
    kept_notes: list[str] = []
    sigs: dict[int, tuple[int, int]] = {}
    for frame in frames:
        timestamp, frame_path = frame[0], frame[1]
        scene_idx = frame[2] if len(frame) > 2 else -1
        if _time.monotonic() - started > deadline_s:
            break  # 总时限到，放弃剩余帧
        try:
            raw = frame_path.read_bytes()
            if len(raw) > 10 * 1024 * 1024:  # 超过 10MB 跳过
                continue
            b64 = base64.b64encode(raw).decode("ascii")
            image_part = {
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
            }

            prompt = _FRAME_TRANSCRIBE_PROMPT
            if kept_notes:
                prompt += (
                    "\n\n【已保留的帧】(时间戳+画面内容)：\n"
                    + "\n".join(kept_notes)
                    + "\n本帧若与上面某帧是同一画面且无新增可读信息,按硬规则 c 判 low。"
                )
            chat = client.chat(
                [
                    {
                        "role": "user",
                        "content": [{"type": "text", "text": prompt}, image_part],
                    }
                ],
                temperature=0.0,
                max_tokens=get_settings().llm_max_output_tokens,
            )
            text_layer, desc, is_informative = _parse_frame_output(chat.content)
            if not is_informative:
                # 与知识无关的帧 → 丢弃（不嵌进笔记，也不存 blob）。
                # 低信息帧上的字幕文本=口播内容,whisper 早已转写,保留零增益
                # （2026-11-19 前旧规则「low 且无 text_layer 才丢」放过了一箭三连/主播字幕帧）。
                dropped += 1
                continue
            if not desc and not text_layer:
                # 格式没被遵守且没解析出内容 → 兜底重试纯描述
                chat2 = client.chat(
                    [
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": _FRAME_DESC_ONLY_PROMPT},
                                image_part,
                            ],
                        }
                    ],
                    temperature=0.0,
                    max_tokens=get_settings().llm_max_output_tokens,
                )
                desc = chat2.content.strip()[:300]
            media_key = store_media(raw, "")  # 只给留下的信息帧存字节
            fc = FrameContent(
                timestamp=timestamp,
                alt=desc or "画面截图",
                text_layer=text_layer,
                media_key=media_key,
                scene_idx=scene_idx,
            )
            sigs[id(fc)] = _image_hashes(raw)
            # 记忆条目带「画面文字」摘要:同 UI 不同状态(改参数/换提示词)靠它区分,
            # 否则判定只看到「工作流界面截图」这种粗描述,会把不同状态误判成重复
            tl_flat = " ".join((text_layer or "").split())
            tl_note = f"；画面文字:{tl_flat[:60]}" if tl_flat and tl_flat != "无" else ""
            kept_notes.append(f"- {_format_timestamp(timestamp)} {fc.alt}{tl_note}")
            kept += 1
            results.append(fc)
        except Exception:  # noqa: BLE001 —— 单帧判定失败只跳这一帧(理由与留痕口径见下行计数)
            failed += 1  # 单帧失败跳过（不丢其他帧）；计数留痕供全灭时定性

    # 同场景双候选都存活 → 只留时间靠后的一帧（后段画面更可能已稳定）。
    # scene_idx=-1（无场景信息/旧调用方）不参与分组,原样保留。
    judge_survivors = len(results)  # VLM 判 high 的张数（择优/去重前）
    grouped = [fc for fc in results if fc.scene_idx >= 0]
    if grouped:
        by_scene: dict[int, FrameContent] = {}
        for fc in grouped:
            prev = by_scene.get(fc.scene_idx)
            if prev is None or fc.timestamp > prev.timestamp:
                by_scene[fc.scene_idx] = fc
        if len(by_scene) != len(grouped):
            results = [fc for fc in results if fc.scene_idx < 0] + sorted(
                by_scene.values(), key=lambda f: f.timestamp
            )
            log.info("同场景双候选择优：%d → %d 帧", len(grouped), len(by_scene))

    # 跨帧内容去重兜底（2026-11-28）：记忆判定是主闸,双哈希+描述三信号收拾漏网
    results, dup_dropped = _dedupe_kept_frames(results, sigs)

    stats = FrameStats(
        candidates=len(frames),
        kept=len(results),  # 终态存活（经同场景择优+跨帧去重,真正进笔记的张数）
        dropped=dropped + (judge_survivors - len(results)),  # 判定筛除总数
        failed=failed,
        timed_out=max(len(frames) - judge_survivors - dropped - failed, 0),
    )
    if stats.dropped or stats.failed:
        log.info(
            "帧筛选/提取：保留 %d / 筛除 %d / 失败 %d / 超时截断 %d",
            stats.kept,
            stats.dropped,
            stats.failed,
            stats.timed_out,
        )
    return results, stats


def _extract_frames(
    video_path: Path | None, output_dir: Path, client
) -> tuple[list[FrameContent], int, FrameStats]:
    """公共帧逻辑：场景检测双候选抽帧 + dHash 去重 + 视觉转录 + store_media 真嵌图。

    douyin / B站兜底 / yt-dlp 三条路径共用。返回 ``(存活的帧, 候选帧数, 四去向计数)``
    ——候选数 + 计数供 worker 做「全部帧被筛除/失败」的显式且可定性的警告
    （6014 零图零警告教训：静默降级不可接受）。
    任何一步失败返回 ([], 0, 空统计)，不阻塞转写。
    """
    if video_path is None:
        return [], 0, FrameStats()
    try:
        scenes = detect_scenes(video_path)
        frames = extract_scene_frames(video_path, scenes, output_dir)
        if not frames:
            return [], 0, FrameStats()
        results, stats = transcribe_frames(frames, client=client)
        return results, len(frames), stats
    except Exception:  # noqa: BLE001 —— 帧提取失败不影响转写（与旧逻辑一致）
        return [], 0, FrameStats()


def _format_timestamp(seconds: float) -> str:
    """秒 → mm:ss 或 h:mm:ss。"""
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def build_video_markdown(
    *,
    title: str,
    description: str,
    owner_name: str,
    duration: int,
    transcript_segments: list[dict],
    frame_contents: list[FrameContent],
    url: str,
) -> str:
    """合并 whisper 转写 + 关键帧（嵌图标记 + 文字层）→ 富 markdown。

    关键帧按时间戳对齐到 transcript 段（最近前置时间戳）：在对应字幕前插入
    帧的文字层（逐字转录的代码）+ ``![alt](baleen-image:N)`` 图片标记。
    N 是帧序号，下游 G0/organizer 用 ``frame_images[N]`` 的 media_key 还原成 image 块。
    """
    parts: list[str] = [f"# {title}\n"]

    # 元数据
    meta = [f"作者: {owner_name}", f"时长: {_format_timestamp(duration)}"]
    parts.append(f"> {' · '.join(meta)} · [原链接]({url})\n")
    if description:
        parts.append(f"> {description[:200]}\n")

    # 关键帧按时间戳对齐（int 秒做匹配键，与旧逻辑同款「最近前置时间戳」）
    frame_by_time = {int(fc.timestamp): (i, fc) for i, fc in enumerate(frame_contents)}

    current_time = 0.0
    for seg in transcript_segments:
        seg_start = seg["start"]
        # 在这段字幕前插入对应时间的帧（文字层 + 嵌图标记）
        for frame_time in list(frame_by_time.keys()):
            if frame_time <= seg_start and frame_time >= current_time:
                idx, fc = frame_by_time.pop(frame_time)
                _emit_frame(parts, idx, fc)
        parts.append(seg["text"])

    # 剩余帧（字幕结束后的画面）
    for frame_time in sorted(frame_by_time.keys()):
        idx, fc = frame_by_time[frame_time]
        _emit_frame(parts, idx, fc)

    return "\n".join(parts)


def _emit_frame(parts: list[str], idx: int, fc: FrameContent) -> None:
    """把一个关键帧的文字层（逐字转录）+ 嵌图标记追加到 parts。

    alt 带时间戳前缀 ``[mm:ss]``，方便审样本时核对图文对齐；organizer 重写时 alt 可改，
    但 ``baleen-image:N`` 标记必须保留（视频专用 prompt 约束）。
    """
    ts = _format_timestamp(fc.timestamp)
    if fc.text_layer:
        parts.append(f"\n{fc.text_layer}\n")
    parts.append(f"\n![[{ts}] {fc.alt}](baleen-image:{idx})\n")


def _fetch_video_info(
    url: str, *, sessdata: str = "", cookies_str: str = "", cookies_file: str = ""
) -> dict:
    """用 yt-dlp 提取视频元信息（不下载，只取 JSON）。平台无关。

    返回 {title, duration, uploader, description, webpage_url}。
    """
    import json
    import sys

    output_dir = Path(tempfile.mkdtemp(prefix="video_info_"))
    cmd = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--dump-json",
        "--skip-download",
        "--no-playlist",
        "--quiet",
        "--socket-timeout",
        "30",
    ]
    cookie = _resolve_cookie_file(sessdata=sessdata, cookies_str=cookies_str, output_dir=output_dir)
    if cookie:
        cmd.extend(["--cookies", cookie])
    cmd.append(url)

    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        raise RuntimeError(f"yt-dlp 元信息提取失败: {result.stderr[-400:]}")

    info = json.loads(result.stdout)
    return {
        "title": info.get("title") or "video",
        "duration": int(info.get("duration") or 0),
        "uploader": info.get("uploader") or info.get("channel") or info.get("uploader_id") or "",
        "description": info.get("description") or "",
        "webpage_url": info.get("webpage_url") or url,
    }


def _content_from_media(
    *,
    title: str,
    description: str,
    owner_name: str,
    duration_s: int,
    audio_path: Path,
    video_path: Path | None,
    url: str,
    client=None,
    progress_cb=None,
    output_dir: Path,
    cover_key: str | None = None,
) -> VideoContent:
    """公共尾部：音频转写 + 场景抽帧 + 视觉转录 + 嵌图 markdown（douyin / B站兜底 / yt-dlp 共用）。

    调用方负责 output_dir 的创建与清理（finally rmtree）；帧字节已 ``store_media`` 持久化，
    output_dir 删除不影响已存的图片。
    """
    import shutil

    try:
        wav_path = extract_audio(audio_path, output_dir)
        if progress_cb:
            # est=视频时长是保守上限（faster-whisper 通常数倍于实时），前端据此插值画进度条
            progress_cb("whisper 转写中…", 30, est_seconds=duration_s)
        transcript_segments = transcribe_audio(wav_path)
        # LLM 自校正（2026-11-22 治本批）：转写后、画面识别前，盲修专名错听并留痕；
        # 内部任何失败都降级用原转写（不抛），留痕由 worker 写进 parse_meta
        transcript_segments, transcript_fix = correct_transcript_segments(
            transcript_segments, client, progress_cb
        )
        if progress_cb:
            progress_cb("识别画面中…", 72)

        frame_contents, frame_candidates, frame_stats = _extract_frames(
            video_path, output_dir, client
        )

        markdown = build_video_markdown(
            title=title,
            description=description,
            owner_name=owner_name,
            duration=duration_s,
            transcript_segments=transcript_segments,
            frame_contents=frame_contents,
            url=url,
        )
    finally:
        shutil.rmtree(output_dir, ignore_errors=True)

    return VideoContent(
        title=title,
        description=description,
        owner_name=owner_name,
        duration=duration_s,
        transcript_segments=transcript_segments,
        frame_contents=frame_contents,
        markdown=markdown,
        frame_candidates=frame_candidates,
        frame_stats=frame_stats,
        transcript_fix=transcript_fix,
        cover_key=cover_key,
        frame_images=[
            {
                "index": i,
                "media_key": fc.media_key,
                "alt": fc.alt,
                "text_layer": fc.text_layer,
                "timestamp": fc.timestamp,
            }
            for i, fc in enumerate(frame_contents)
        ],
    )


def _extract_douyin_content(
    url: str, *, client=None, progress_cb=None, cover_cb=None
) -> VideoContent:
    """抖音专用路径：Playwright 拦截详情接口拿元信息+视频，免 cookie（2026-11-14）。

    视频文件在手 → 帧提取必定可用（比 yt-dlp 路径的「视频下载经常失败」更稳）。
    """
    from app.service.douyin_extractor import fetch_douyin_video

    output_dir = Path(tempfile.mkdtemp(prefix="douyin_extract_"))
    dv = fetch_douyin_video(
        url,
        output_dir=output_dir,
        max_duration_s=5400,
        progress_cb=progress_cb,
        cover_cb=cover_cb,
    )

    return _content_from_media(
        title=dv.title,
        description=dv.description,
        owner_name=dv.author,
        duration_s=dv.duration_s,
        audio_path=dv.video_path,  # douyin 下载的是完整视频（含音轨），ffmpeg 直接抽
        video_path=dv.video_path,
        url=url,
        client=client,
        progress_cb=progress_cb,
        output_dir=output_dir,
        cover_key=getattr(dv, "cover_key", None),
    )


def _extract_generic_content(
    url: str,
    *,
    sessdata: str = "",
    cookies_str: str = "",
    cookies_file: str = "",
    client=None,
    progress_cb=None,
) -> VideoContent:
    """通用 yt-dlp 路径（B站/其他平台）：元信息 → 下载音频(+可选视频) → 公共尾部。

    复用 ``_content_from_media``（转写 + 场景抽帧 + 嵌图），与 douyin / B站兜底同构。
    """
    output_dir = Path(tempfile.mkdtemp(prefix="video_extract_"))

    # ① 获取视频元信息（yt-dlp --dump-json，平台无关）
    info = _fetch_video_info(
        url, sessdata=sessdata, cookies_str=cookies_str, cookies_file=cookies_file
    )
    title = info["title"]
    description = info["description"]
    owner_name = info["uploader"]
    duration = info["duration"]
    resolved_url = info["webpage_url"]

    # 时长检查：faster-whisper small GPU ~15x 实时后，瓶颈在下载——
    # 上限 90 分钟（worker timeout=7200（2 小时）够全程）。
    MAX_WHISPER_DURATION = 5400  # 90 分钟
    if duration > MAX_WHISPER_DURATION:
        minutes = duration // 60
        raise RuntimeError(
            f"视频时长 {minutes} 分钟，超过 whisper 模式 60 分钟上限。"
            "whisper 转写长视频需要较长时间，请选择较短的视频。"
        )

    # ② 下载音频（总是执行——小文件、可靠）
    audio_file = download_audio(
        resolved_url,
        sessdata=sessdata,
        cookies_str=cookies_str,
        cookies_file=cookies_file,
        output_dir=output_dir,
    )
    # ③ 尝试下载视频（可选，帧提取用；失败跳过，不影响转写）
    video_path = None
    if client is not None:
        try:
            video_path = download_video(
                resolved_url,
                sessdata=sessdata,
                cookies_str=cookies_str,
                cookies_file=cookies_file,
                output_dir=output_dir,
            )
        except Exception:  # noqa: BLE001 —— 链接解析路径顺带拿视频是加分项:下载失败不影响下面的音频转写主路
            pass  # 视频下载失败不影响音频转写

    # ④ 公共尾部：转写 + 场景抽帧 + 嵌图（finally rmtree output_dir）
    return _content_from_media(
        title=title,
        description=description,
        owner_name=owner_name,
        duration_s=duration,
        audio_path=audio_file,
        video_path=video_path,
        url=resolved_url,
        client=client,
        progress_cb=progress_cb,
        output_dir=output_dir,
    )


def extract_video_content(
    url: str,
    *,
    sessdata: str = "",
    cookies_str: str = "",
    client=None,
    progress_cb=None,
    bilibili_login_cb=None,
    cover_cb=None,
) -> VideoContent:
    """主入口：路由平台 → 提取 → whisper 转写 →（可选）帧 → markdown。

    - 抖音：Playwright 拦截详情接口，免 cookie（douyin_extractor.py）
    - B站/其他：yt-dlp；**B站风控(页面级 412)失败时自动兜底**——
      Playwright+SESSDATA 过一次挑战收获全套 cookie（bilibili_harvest.py），
      用收获的 cookie 重试 yt-dlp（wbi 签名 yt-dlp 自己算，管线零改动）

    sessdata 用于 B站（SESSDATA cookie）；cookies_str 用于抖音等需要 cookie 字符串的平台。
    progress_cb(stage, pct, est_seconds=None)：提取阶段进度回调（worker 写 DB 供前端进度条）。
    bilibili_login_cb：B站兜底缺登录态（未配置/SESSDATA 已过期）时调用的钩子，无参，
    返回扫码登录抓到的新 SESSDATA（worker 注入：弹窗+落库；API 手动入口不用）。
    钩子自己负责失败时抛翻译好的中文错误；None = 不半自动，直接报错指引。
    cover_cb(media_key)：拿到视频封面时**立即**回调（抖音路径）。前端据此尽早显示
    海报卡 —— 比等整个提取+转写结束再返回快十几分钟（40 分钟视频实测）。
    """
    # 用户可能粘贴整段分享文本（"8.48 复制打开抖音… https://v.douyin.com/xxx/ 复制此链接"），
    # 提取出真正的 URL 再交给提取器
    url = _extract_url(url)

    # 抖音走 Playwright 专用路径（免 cookie，2026-11-14）
    from app.service.douyin import detect_douyin

    if detect_douyin(url):
        return _extract_douyin_content(
            url, client=client, progress_cb=progress_cb, cover_cb=cover_cb
        )

    # B站链接：yt-dlp 失败（典型为页面级 412 风控）时走 cookie 收获兜底
    from app.service.bilibili import extract_bvid

    is_bilibili = extract_bvid(url) is not None

    first_err_msg: str | None = None
    try:
        return _extract_generic_content(
            url,
            sessdata=sessdata,
            cookies_str=cookies_str,
            client=client,
            progress_cb=progress_cb,
        )
    except Exception as exc:
        # 非 B站链接不兜底；时长超限是确定性错误，兜底重试也不会变。
        # ⚠️ except as xxx 的名字在块尾会被 Python 自动删除——要在块内先取出消息
        if not is_bilibili or "超过 whisper 模式" in str(exc):
            raise
        first_err_msg = f"{type(exc).__name__}: {exc}"

    # 风控兜底（2026-11-14 深夜）：Playwright + SESSDATA 过挑战，从页面里直接提取。
    # cookie 收获重试被否——B站对 TLS 指纹打分，浏览器 cookie 迁给 yt-dlp 仍概率性 412；
    # 浏览器内提取（INITIAL_STATE + __playinfo__ + CDN 直连）才是确定性的。
    from app.service.bilibili_extractor import BilibiliAuthRequired, fetch_bilibili_media

    try:
        media = fetch_bilibili_media(url, sessdata=sessdata)
    except BilibiliAuthRequired as auth_err:
        # ⚠️ except as 的名字块尾被 Python 自动删除——块内先取字符串
        auth_msg = str(auth_err)
        if bilibili_login_cb is None:
            raise RuntimeError(
                f"{first_err_msg}；{auth_msg}。"
                "请重新导入一次——会自动弹出 B 站扫码登录窗口"
                "（或提前到「视频笔记」页点「B站登录」扫码）"
            ) from auth_err
        # 扫码登录半自动获取（bilibili_login.py，2026-11-19）：弹真浏览器→扫码→落库，
        # 钩子返回新 SESSDATA → 原地重试兜底一次
        new_sessdata = bilibili_login_cb()
        try:
            media = fetch_bilibili_media(url, sessdata=new_sessdata)
        except Exception as retry_err:  # noqa: BLE001
            raise RuntimeError(
                f"{first_err_msg}；扫码登录后浏览器兜底仍未通过: {retry_err}。"
                "当前网络对 B 站的信誉可能已耗尽——换个网络（手机热点）或稍后再试；"
                "同主题视频换抖音链接导入通常最快"
            ) from retry_err
    except Exception as browser_err:
        raise RuntimeError(f"{first_err_msg}；浏览器兜底也失败: {browser_err}") from browser_err

    if media.duration_s > 3600:
        raise RuntimeError(
            f"视频时长 {media.duration_s // 60} 分钟，超过 whisper 模式 60 分钟上限。"
        )

    return _content_from_media(
        title=media.title,
        description=media.description,
        owner_name=media.author,
        duration_s=media.duration_s,
        audio_path=media.audio_path,
        video_path=media.video_path,
        url=url,
        client=client,
        progress_cb=progress_cb,
        output_dir=Path(tempfile.mkdtemp(prefix="bilibili_extract_")),
    )


__all__ = [
    "FrameContent",
    "VideoContent",
    "build_video_markdown",
    "detect_scenes",
    "download_audio",
    "download_video",
    "extract_audio",
    "extract_scene_frames",
    "extract_video_content",
    "transcribe_audio",
    "transcribe_frames",
]
