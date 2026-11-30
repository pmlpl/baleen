"""Qwen3-ASR 换装批测试(2026-11-30):子进程桥 + 段构造纯函数。

换装依据与显存实测:eval/runs/asr_model_selection_2026-11-30/
(CER 5.12% vs turbo 6.98%;30s×bs4 共载峰值 4150MB、29.8× 实时)。
子进程 CLI 协议本身由真实视频端到端验证(装模型的机器才有 .venv-asr,CI 不跑)。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.service import asr_bridge, asr_worker

# ---------------------------------------------------------------- 段构造(纯函数)


def _per_char_items(text: str, start: float = 0.0, step: float = 0.2) -> list[tuple]:
    """按镜像分词规则把原文转成对齐 items(CJK 逐字;拉丁连续段一个词)。"""
    units = asr_worker._tokenize(text)
    items = []
    t = start
    for token, _, _ in units:
        items.append((token, round(t, 3), round(t + step, 3)))
        t += step + 0.05
    return items


def test_segments_cut_at_sentence_punct() -> None:
    """句末标点切段,且标点保留在段文本里(下游每段一行拼 markdown)。"""
    text = "你好。世界！"
    items = _per_char_items(text)
    segs = asr_worker.build_segments(text, items)
    assert [s["text"] for s in segs] == ["你好。", "世界！"]
    assert segs[0]["start"] == items[0][1] and segs[0]["end"] == items[1][2]
    assert segs[1]["start"] == items[2][1]  # "世"(items[2])的 start


def test_segments_keep_interior_punct() -> None:
    """句中标点不切段,留在段内(逗号/顿号/冒号都不是句末)。"""
    text = "盐、酸和碱，都是化学品。"
    items = _per_char_items(text)
    segs = asr_worker.build_segments(text, items)
    assert len(segs) == 1
    assert segs[0]["text"] == "盐、酸和碱，都是化学品。"


def test_segments_latin_word_is_one_item() -> None:
    """拉丁连续段(代码/专名)算一个 token,与对齐器一一对应。"""
    text = "用 Claude Code 写代码，很快。"
    items = _per_char_items(text)
    assert asr_worker._tokenize(text)[1] == ("Claude", 2, 8)  # token[0] 是"用"
    segs = asr_worker.build_segments(text, items)
    assert segs[0]["text"] == "用 Claude Code 写代码，很快。"


def test_segments_gap_cuts() -> None:
    """相邻词间隙 > max_gap_s(静音)→ 切段,后段起点是新词 start。"""
    text = "前半句没有停顿后半句隔了很久"
    items = _per_char_items(text)
    # "顿"是 items[6](前半句没有停=5 字):整体推后 3 秒 → 停 与 顿 之间出现大间隙
    word, s, e = items[6]
    items[6] = (word, s + 3.0, e + 3.0)
    segs = asr_worker.build_segments(text, items, max_gap_s=1.5)
    assert len(segs) == 2
    assert segs[0]["text"] == "前半句没有停"
    assert segs[1]["text"] == "顿后半句隔了很久"
    assert segs[1]["start"] == items[6][1]


def test_segments_length_cap() -> None:
    """无标点长文按字数上限切段(对齐 turbo 时代 whisper 自然分段粒度)。"""
    text = "整" * 120
    items = _per_char_items(text)
    segs = asr_worker.build_segments(text, items)
    assert len(segs) >= 2
    assert all(len(s["text"]) <= 50 for s in segs)


def test_segments_empty_items() -> None:
    """空转写(静音视频)→ 空段列表,不炸。"""
    assert asr_worker.build_segments("。", []) == []


def test_segments_fallback_on_token_mismatch() -> None:
    """items 与分词对不上(理论上不发生)→ 降级用 items 直接分组,绝不返回空。"""
    text = "你好世界"
    items = [("你", 0.0, 0.2), ("好", 0.25, 0.4)]  # 缺"世界"两个词
    segs = asr_worker.build_segments(text, items)
    assert len(segs) >= 1
    assert segs[0]["text"] == "你好"  # 段文本退化为词拼接(丢标点但时间戳有效)


def test_segments_monotonic_and_bounded() -> None:
    """段序列 start 单调不减、每段 start<=end(下游帧对齐依赖此性质)。"""
    text = "第一句。第二句比较长一些，有逗号。第三句！"
    items = _per_char_items(text)
    segs = asr_worker.build_segments(text, items)
    prev_end = -1.0
    for s in segs:
        assert 0 <= s["start"] <= s["end"]
        assert s["start"] >= prev_end - 1e-9
        prev_end = s["end"]


# ---------------------------------------------------------------- 桥(父进程侧)


class _FakeRun:
    """捕获 subprocess.run 的命令:把结果写进 --out 文件、按脚本造 rc/stderr。"""

    def __init__(self, result: dict, rc: int = 0) -> None:
        self.result, self.rc = result, rc
        self.captured: list[list[str]] = []

    def __call__(self, cmd, **kwargs):
        self.captured.append(list(cmd))
        out_idx = cmd.index("--out")
        with open(cmd[out_idx + 1], "w", encoding="utf-8") as f:
            json.dump(self.result, f, ensure_ascii=False)
        return type("P", (), {"returncode": self.rc, "stderr": "boom"})()


@pytest.fixture
def fake_dirs(monkeypatch, tmp_path):
    """settings 三项全指到 tmp 下真实存在的目录/文件,绕开默认派生。

    venv 布局刻意与生产一致(backend/.venv-asr/Scripts/python.exe),
    供默认派生测试复用。
    """
    asr = tmp_path / "Qwen3-ASR-0.6B"
    aligner = tmp_path / "Qwen3-ForcedAligner-0.6B"
    py = tmp_path / ".venv-asr" / "Scripts" / "python.exe"
    asr.mkdir()
    aligner.mkdir()
    py.parent.mkdir(parents=True)
    py.write_bytes(b"")
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "asr_model_dir", str(asr))
    monkeypatch.setattr(get_settings(), "asr_aligner_dir", str(aligner))
    monkeypatch.setattr(get_settings(), "asr_python", str(py))
    return {"asr": asr, "aligner": aligner, "python": py, "backend": tmp_path}


def test_bridge_builds_command_and_parses_result(monkeypatch, fake_dirs, tmp_path) -> None:
    """命令=venv python + worker + 模型目录 + 30s×bs4;结果取回段列表。"""
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"RIFF")
    result = {
        "ok": True,
        "device": "cuda",
        "audio_seconds": 10.0,
        "infer_seconds": 0.3,
        "language": "Chinese",
        "peak_vram_mb": 4150,
        "segments": [{"start": 0.0, "end": 2.0, "text": "你好。"}],
    }
    fake = _FakeRun(result)
    monkeypatch.setattr(asr_bridge.subprocess, "run", fake)
    segs = asr_bridge.transcribe_audio(wav)
    assert segs == result["segments"]
    cmd = fake.captured[0]
    assert cmd[0] == str(fake_dirs["python"])
    assert cmd[1:3] == ["-X", "utf8"]
    assert cmd[3].endswith("asr_worker.py")
    assert cmd[cmd.index("--asr-dir") + 1] == str(fake_dirs["asr"])
    assert cmd[cmd.index("--aligner-dir") + 1] == str(fake_dirs["aligner"])
    assert cmd[cmd.index("--batch") + 1] == "4"
    assert cmd[cmd.index("--chunk-sec") + 1] == "30.0"
    assert cmd[cmd.index("--audio") + 1] == str(wav)


def test_bridge_defaults_derive_from_repo_layout(monkeypatch, fake_dirs) -> None:
    """settings 留空 → 派生 仓库根外 models/<名> 与 backend/.venv-asr(存在即用)。"""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "asr_model_dir", "")
    monkeypatch.setattr(get_settings(), "asr_aligner_dir", "")
    monkeypatch.setattr(get_settings(), "asr_python", "")
    models_root = fake_dirs["backend"] / "models"
    (models_root / "Qwen3-ASR-0.6B").mkdir(parents=True)
    (models_root / "Qwen3-ForcedAligner-0.6B").mkdir(parents=True)
    monkeypatch.setattr(asr_bridge, "_MODELS_ROOT", models_root)
    monkeypatch.setattr(asr_bridge, "_BACKEND_DIR", fake_dirs["backend"])
    assert asr_bridge._resolve_python() == str(fake_dirs["python"])
    assert asr_bridge._resolve_dir("", "Qwen3-ASR-0.6B") == str(models_root / "Qwen3-ASR-0.6B")
    assert asr_bridge._resolve_dir("", "Qwen3-ForcedAligner-0.6B") == str(
        models_root / "Qwen3-ForcedAligner-0.6B"
    )


def test_bridge_raises_on_missing_models(monkeypatch, fake_dirs, tmp_path) -> None:
    """模型目录不存在 → 报错给下载指引,不许静默在线下载。"""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "asr_model_dir", str(tmp_path / "不存在"))
    with pytest.raises(RuntimeError, match="不存在"):
        asr_bridge._resolve_dir(str(tmp_path / "不存在"), "Qwen3-ASR-0.6B")
    monkeypatch.setattr(asr_bridge, "_MODELS_ROOT", tmp_path / "空根")
    with pytest.raises(RuntimeError, match="下载"):
        asr_bridge._resolve_dir("", "Qwen3-ASR-0.6B")


def test_bridge_raises_on_missing_venv(monkeypatch, fake_dirs) -> None:
    """venv 缺失 → 报错给创建命令(spike 实测在线下载 63min 的教训:环境必须显式)。"""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "asr_python", "")
    monkeypatch.setattr(asr_bridge, "_BACKEND_DIR", fake_dirs["backend"] / "无此目录")
    with pytest.raises(RuntimeError, match="venv"):
        asr_bridge._resolve_python()


def test_bridge_raises_on_worker_failure(monkeypatch, fake_dirs, tmp_path) -> None:
    """子进程非零退出 / ok=false → RuntimeError 带错误尾巴,导入链显式失败。"""
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"RIFF")
    monkeypatch.setattr(
        asr_bridge.subprocess,
        "run",
        _FakeRun({"ok": False, "error": "RuntimeError: 全部转写尝试失败"}, rc=1),
    )
    with pytest.raises(RuntimeError, match="全部转写尝试失败"):
        asr_bridge.transcribe_audio(wav)


def test_bridge_missing_audio_raises(tmp_path) -> None:
    with pytest.raises(RuntimeError, match="音频文件不存在"):
        asr_bridge.transcribe_audio(tmp_path / "nope.wav")


def test_video_extractor_delegates_to_bridge(monkeypatch, fake_dirs, tmp_path) -> None:
    """生产入口 transcribe_audio 走桥(签名不变,下游 markdown 结构不变)。"""
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"RIFF")
    called: list[Path] = []

    def _fake(path: Path):
        called.append(Path(path))
        return [{"start": 0.0, "end": 1.0, "text": "盐"}]

    monkeypatch.setattr(asr_bridge, "transcribe_audio", _fake)
    from app.service.video_extractor import transcribe_audio

    out = transcribe_audio(wav)
    assert out == [{"start": 0.0, "end": 1.0, "text": "盐"}]
    assert called == [wav]
