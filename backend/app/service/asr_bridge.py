"""转写桥:派 .venv-asr 子进程跑 Qwen3-ASR,把 [{start, end, text}] 段列表带回来。

引擎换装(2026-11-30,faster-whisper-large-v3-turbo → Qwen3-ASR-0.6B):
- **为什么独立 venv**:`qwen-asr` 钉死 `transformers==4.57.6`,项目主 venv 是 5.21.0,
  且 5.21 加载该模型权重会静默全 MISSING(见 asr_worker.py 头注释)。子进程退出即
  释放全部显存,与 arq worker 常驻的 embedding 模型(1.2GB)天然错峰。
- **选型证据**:eval/runs/asr_model_selection_2026-11-30/——CER 5.12% vs turbo 6.98%
  (40 条 FLEURS,逐条赢 14/输 1/平 25),30s×bs4 带 ForcedAligner 峰值 4150MB、
  29.8× 实时(turbo 24.5×)。
- **时间戳**:生产 markdown 硬依赖 {start,end,text};Qwen3-ASR 出字级时间戳必须配
  ForcedAligner-0.6B(同仓库 models/ 下),句段化在 asr_worker.build_segments。
- **显存预算**:6GB 卡 - embedding 常驻 1.2GB - 桌面 ≈ 4.2GB 上限;30s×bs4 实测
  4150MB 贴上限但可行(bs2 降级档 3707MB 由子进程内部自动重试)。
"""

from __future__ import annotations

import json
import logging
import subprocess
import tempfile
from pathlib import Path

from app.core.config import get_settings

log = logging.getLogger(__name__)

# backend/app/service/asr_bridge.py → parents: [service, app, backend, baleen, 智能笔记库]
_BACKEND_DIR = Path(__file__).resolve().parents[2]
_WORKER_PATH = Path(__file__).resolve().parent / "asr_worker.py"
# 仓库根外 models/(与 turbo/embedding 同一预置位;AGENTS.md:模型不入库,.env 可覆盖)
_MODELS_ROOT = Path(__file__).resolve().parents[4] / "models"

# 30s×bs4:峰值 4150MB / 29.8× 实时(实测定档,180s 粒度会 7103MB 必炸——见模块头)
ASR_BATCH = 4
ASR_CHUNK_SEC = 30.0
# 90 分钟视频 GPU ~3 分钟;CPU 兜底按 ~1.5× 实时估 100 分钟
# (超时让导入失败,在 arq 2h 总时限内留出帧提取+整理的预算)
SUBPROCESS_TIMEOUT_S = 5400


def _resolve_python() -> str:
    """转写 venv 的 python:settings.asr_python > backend/.venv-asr(默认派生)。"""
    configured = get_settings().asr_python
    if configured:
        if Path(configured).exists():
            return configured
        raise RuntimeError(f"ASR_PYTHON={configured} 不存在,请修正 backend/.env")
    default = _BACKEND_DIR / ".venv-asr" / "Scripts" / "python.exe"
    if default.exists():
        return str(default)
    raise RuntimeError(
        "找不到转写 venv(backend/.venv-asr/Scripts/python.exe 不存在)。"
        "创建方式——注意 venv 必须放纯英文路径(qwen-asr 依赖 nagisa/dynet C++ 层"
        "打不开非 ASCII 路径,放中文目录里 import 即崩): "
        "uv venv <英文路径>\\venvs\\baleen-asr --python 3.13 && "
        "uv pip install --python <英文路径>\\venvs\\baleen-asr\\Scripts\\python.exe "
        "--extra-index-url https://download.pytorch.org/whl/cu126 'torch==2.14.1+cu126' qwen-asr, "
        "并在 .env 设 ASR_PYTHON=<那个 python.exe 的绝对路径>(setup.ps1 会自动做)"
    )


def _resolve_dir(configured: str, default_name: str) -> str:
    """模型目录:settings 值 > 仓库根外 models/<default_name>;都不存在给指引。"""
    if configured:
        if Path(configured).exists():
            return configured
        raise RuntimeError(f"模型目录 {configured} 不存在,请修正配置")
    default = _MODELS_ROOT / default_name
    if default.exists():
        return str(default)
    raise RuntimeError(
        f"模型目录不存在:{default}。请从 hf-mirror.com/Qwen/{default_name} 下载,"
        "或用 .env 的 ASR_MODEL_DIR/ASR_ALIGNER_DIR 指到已有位置"
    )


def transcribe_audio(audio_path: Path) -> list[dict]:
    """子进程转写,返回 [{start, end, text}](下游拼 markdown 依赖此结构)。

    一次调用一次进程(加载 ~4s):显存干净释放,不与 worker 常驻模型抢预算。
    失败(非零退出/超时/结果 ok=false)抛 RuntimeError,由上游决定导入失败。
    """
    audio = Path(audio_path)
    if not audio.exists():
        raise RuntimeError(f"音频文件不存在: {audio}")

    cmd = [
        _resolve_python(),
        "-X",
        "utf8",
        str(_WORKER_PATH),
        "--audio",
        str(audio),
        "--asr-dir",
        _resolve_dir(get_settings().asr_model_dir, "Qwen3-ASR-0.6B"),
        "--aligner-dir",
        _resolve_dir(get_settings().asr_aligner_dir, "Qwen3-ForcedAligner-0.6B"),
        "--batch",
        str(ASR_BATCH),
        "--chunk-sec",
        str(ASR_CHUNK_SEC),
    ]
    with tempfile.TemporaryDirectory(prefix="asr_bridge_") as tmp:
        out_path = Path(tmp) / "result.json"
        cmd += ["--out", str(out_path)]
        log.info("转写子进程启动: %s", " ".join(cmd[1:]))
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=SUBPROCESS_TIMEOUT_S,
        )
        # 失败详情优先取结果文件(worker 任何异常都写 ok=false 的 JSON 后退出),
        # 文件缺失/损坏再兜底 rc+stderr
        try:
            data = json.loads(out_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise RuntimeError(
                f"转写子进程失败(rc={proc.returncode})且结果文件不可读: {exc}; "
                f"stderr: {proc.stderr[-300:]}"
            ) from None
        if proc.returncode != 0 and not data.get("ok"):
            raise RuntimeError(f"转写失败: {str(data.get('error'))[:500]}")
        if proc.returncode != 0:
            raise RuntimeError(f"转写子进程异常退出(rc={proc.returncode}): {proc.stderr[-500:]}")

    if not data.get("ok"):
        raise RuntimeError(f"转写失败: {str(data.get('error'))[:500]}")
    segments = data.get("segments") or []
    if not segments:
        log.warning("转写结果为空段列表(audio=%s, lang=%s)", audio, data.get("language"))
    audio_s = float(data.get("audio_seconds") or 0)
    infer_s = float(data.get("infer_seconds") or 0)
    speed = audio_s / infer_s if infer_s > 0 else 0.0
    log.info(
        "Qwen3-ASR 转写完成:%s 音频 %.0fs 用时 %.1fs(%.1f×),%d 段,峰值 %sMB,语言 %s",
        data.get("device"),
        audio_s,
        infer_s,
        speed,
        len(segments),
        data.get("peak_vram_mb"),
        data.get("language"),
    )
    return segments
