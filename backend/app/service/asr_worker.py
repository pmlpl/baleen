"""Qwen3-ASR 转写子进程脚本(在 backend/.venv-asr 里运行,**不是** app venv)。

为什么独立进程:`qwen-asr` 钉死 `transformers==4.57.6`,项目主 venv 是 5.21.0
(5.21 虽有 Qwen3ASRForConditionalGeneration 类,但权重前缀 `thinker.` 不匹配,
**加载会静默全 MISSING 不报错**——实测踩坑,必须看 LOAD REPORT 才发现)。
所以转写走本脚本子进程:每视频一次,退出即释放全部显存(双模型加载仅 ~4s,不值得驻留)。

协议:`--audio <wav> --out <json>`;结果写 --out 指定的 UTF-8 JSON 文件(stdout 有
transformers 杂音,不用它传数据);失败非零退出、错误写 stderr。父进程见 asr_bridge.py。

⚠️ 本文件同时被 backend pytest 导入(测 build_segments 纯函数),因此:
- 顶部禁止 import qwen_asr / app.*(重依赖全部在 main() 内 import);
- nagisa stub 放 main():`import nagisa` 即加载 dynet 模型文件,而 dynet(C++)读不了
  含中文的安装路径(项目在「学习项目/智能笔记库」下)——SenseVoice sentencepiece
  同款坑。日文对齐才用 nagisa,stub 成逐字+拉丁连续段的朴素分词(时间戳仍有效,
  只是日文词界不保真;本库视频语料全中文:47 个 = B站15 + 抖音32 + YouTube 0)。

选型与显存依据(2026-11-30 换装批):eval/runs/asr_model_selection_2026-11-30/
——Qwen3-ASR-0.6B batch16 实测 49× 实时、CER 5.12%(turbo 6.98%);30s×bs4 共载
ForcedAligner 峰值 4150MB(6GB 卡 + embedding 常驻 1.2GB 的预算内),29.8× 实时;
180s 粒度单批峰值 7103MB 必炸,故 30s 预切 + bs4。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import unicodedata

# 句末标点(切段的依据之一;段文本保留它们)
_SENTENCE_FINAL = "。！？!?…；;"

# 段落上限:对齐 turbo 时代 whisper 自然分段的粒度(每段≈一句/一小簇)
MAX_CHARS_PER_SEGMENT = 50  # 段内保留字数上限(对齐器的字/拉丁词计)
MAX_GAP_S = 1.5  # 相邻词间隙超过此值切段(静音)
MAX_SPAN_S = 20.0  # 段时间跨度上限

# 每批音频秒数预算(30s×bs4 实测峰值 4150MB 换来):自适应批量按它反推块数
ASR_AUDIO_PER_BATCH_S = 120.0


def _is_cjk_char(ch: str) -> bool:
    """镜像 Qwen3ForceAlignProcessor.is_cjk_char——CJK 表意字符(含扩展A-F、兼容区)。"""
    code = ord(ch)
    return (
        0x4E00 <= code <= 0x9FFF
        or 0x3400 <= code <= 0x4DBF
        or 0x20000 <= code <= 0x2A6DF
        or 0x2A700 <= code <= 0x2B73F
        or 0x2B740 <= code <= 0x2B81F
        or 0x2B820 <= code <= 0x2CEAF
        or 0xF900 <= code <= 0xFAFF
    )


def _is_kept_char(ch: str) -> bool:
    """镜像 Qwen3ForceAlignProcessor.is_kept_char——字母/数字/撇号保留,标点空白丢弃。"""
    if ch == "'":
        return True
    cat = unicodedata.category(ch)
    return cat.startswith("L") or cat.startswith("N")


def _tokenize(text: str) -> list[tuple[str, int, int]]:
    """原文 → 对齐 token 序列 [(token, 原文起, 原文止)]。

    规则镜像 Qwen3ForceAlignProcessor.tokenize_chinese_mixed:CJK 逐字一个 token,
    非CJK的连续保留字(拉丁词/数字串)合成一个 token(内部清掉混入的非保留字),
    标点/空白是分隔符不产 token。带原文偏移量是为了把标点「缝」回段文本。
    """
    tokens: list[tuple[str, int, int]] = []
    latin: list[tuple[str, int]] = []  # [(ch, 原文下标)]

    def _flush(end: int) -> None:
        if latin:
            cleaned = "".join(ch for ch, _ in latin if _is_kept_char(ch))
            start = latin[0][1]
            if cleaned:
                tokens.append((cleaned, start, end))
            latin.clear()

    for i, ch in enumerate(text):
        if _is_cjk_char(ch):
            _flush(i)
            tokens.append((ch, i, i + 1))
        elif _is_kept_char(ch):
            latin.append((ch, i))
        else:
            _flush(i)
    _flush(len(text))
    return tokens


def build_segments(
    text: str,
    items: list[tuple[str, float, float]],
    *,
    max_chars: int = MAX_CHARS_PER_SEGMENT,
    max_gap_s: float = MAX_GAP_S,
    max_span_s: float = MAX_SPAN_S,
) -> list[dict]:
    """ASR 原文(带标点)+ 对齐器逐词时间戳 → [{start, end, text}] 段列表。

    下游 build_video_markdown 依赖此结构(每段一行)。切段依据:句末标点 /
    字数上限 / 相邻词间隙 / 段时间跨度;段文本取自**原文**(标点保留),
    时间取该段首末词的 start/end。

    对不上怎么办:token 序列与 items 数量/文本不一致(理论上不该发生——对齐器
    就是从同一文本 tokenize 的)→ 走降级路径:直接按 items 分组切段,段文本用
    对齐词拼接(丢标点但时间戳仍有效),绝不返回空。
    """
    if not items:
        return []
    units = _tokenize(text)
    matched = len(units) == len(items) and all(
        u[0] == w for u, (w, _, _) in zip(units, items, strict=False)
    )
    if not matched:
        return _fallback_segments(
            items, max_chars=max_chars, max_gap_s=max_gap_s, max_span_s=max_span_s
        )

    segments: list[dict] = []
    seg_start_char = 0  # 段文本在原文里的起点(上一刀之后)
    seg_first_start: float | None = None  # 段首词 start(首个词时置位)
    seg_last_end = 0.0
    seg_n_chars = 0

    def _flush(cut_char: int) -> None:
        nonlocal seg_start_char, seg_first_start, seg_n_chars
        seg_text = text[seg_start_char:cut_char].strip()
        if seg_text and seg_first_start is not None:
            segments.append({"start": seg_first_start, "end": seg_last_end, "text": seg_text})
        seg_start_char = cut_char
        seg_first_start = None
        seg_n_chars = 0

    for i, (unit, (word, start, end)) in enumerate(zip(units, items, strict=False)):
        _, raw_start, raw_end = unit
        # 切段判定①:与上一词的间隙超限(静音)→ 在本词前切
        if seg_first_start is not None and start - seg_last_end > max_gap_s:
            _flush(raw_start)
        if seg_first_start is None:
            seg_first_start = start
        seg_last_end = end
        seg_n_chars += len(word)

        is_last = i == len(items) - 1
        if is_last:
            _flush(len(text))
            break
        # 本词与下一词之间的原文尾巴(标点/空白):句末标点 → 标点之后切
        tail = text[raw_end : units[i + 1][1]]
        cut_at = next((raw_end + k + 1 for k, c in enumerate(tail) if c in _SENTENCE_FINAL), None)
        if cut_at is not None:
            _flush(cut_at)
        elif seg_n_chars >= max_chars or end - (seg_first_start or start) > max_span_s:
            _flush(raw_end)

    if seg_first_start is not None:  # 循环内没切完的尾巴(理论上只有 is_last 走到)
        _flush(len(text))
    return segments


def _fallback_segments(
    items: list[tuple[str, float, float]],
    *,
    max_chars: int,
    max_gap_s: float,
    max_span_s: float,
) -> list[dict]:
    """token 对不上时的降级:直接按对齐词分组切段(段文本=词拼接,无标点)。"""
    segments: list[dict] = []
    cur_words: list[str] = []
    cur_start = items[0][1]
    cur_end = items[0][2]
    n_chars = 0
    for word, start, end in items:
        if cur_words and (
            start - cur_end > max_gap_s or n_chars >= max_chars or end - cur_start > max_span_s
        ):
            segments.append({"start": cur_start, "end": cur_end, "text": "".join(cur_words)})
            cur_words, cur_start, n_chars = [], start, 0
        cur_words.append(word)
        cur_end = end
        n_chars += len(word)
    if cur_words:
        segments.append({"start": cur_start, "end": cur_end, "text": "".join(cur_words)})
    return segments


def _stub_nagisa() -> None:
    """nagisa → 朴素日文分词(见模块头注释:dynet 读不了中文安装路径,import 即炸)。"""
    import types

    def _naive_jp_tokens(text: str) -> list[str]:
        toks: list[str] = []
        latin: list[str] = []
        for ch in text:
            # 平假名/片假名/CJK 视作逐字 token;拉丁连续段合成一个
            if 0x3040 <= ord(ch) <= 0x30FF or ch == "\u30fc" or _is_cjk_char(ch):
                if latin:
                    toks.append("".join(latin))
                    latin = []
                toks.append(ch)
            elif _is_kept_char(ch):
                latin.append(ch)
            elif latin:
                toks.append("".join(latin))
                latin = []
        if latin:
            toks.append("".join(latin))
        return toks

    class _Tagging:
        def __init__(self, text: str) -> None:
            self._text = text

        @property
        def words(self) -> list[str]:
            return _naive_jp_tokens(self._text)

    stub = types.ModuleType("nagisa")
    stub.tagging = lambda text: _Tagging(text)  # type: ignore[attr-defined]
    sys.modules["nagisa"] = stub


def _run(
    *,
    asr_dir: str,
    aligner_dir: str,
    audio_path: str,
    batch: int,
    chunk_sec: float,
    device: str,
) -> dict:
    """加载双模型 + 转写 + 分段。

    device ladder:cuda/bs → cuda/半批 → cpu(旧 whisper 双重退避同款)。
    """
    import soundfile as sf

    attempts: list[tuple[str, int]] = []
    if device in ("auto", "cuda"):
        attempts.append(("cuda", batch))
        if batch > 1:
            attempts.append(("cuda", max(1, batch // 2)))
    if device in ("auto", "cpu"):
        attempts.append(("cpu", batch))
    if not attempts:
        raise SystemExit(f"未知 --device: {device}")

    wav, sr = sf.read(audio_path, dtype="float32", always_2d=False)
    if wav.ndim > 1:  # 立体声 → 单声道
        wav = wav.mean(axis=1)
    if sr != 16000:  # 上游 extract_audio 产 16k mono;这里兜底非标输入
        import librosa

        wav = librosa.resample(wav, orig_sr=sr, target_sr=16000)
        sr = 16000

    last_err: Exception | None = None
    for dev, bs in attempts:
        try:
            return _run_on_device(
                asr_dir=asr_dir,
                aligner_dir=aligner_dir,
                wav=wav,
                sr=sr,
                batch=bs,
                chunk_sec=chunk_sec,
                device=dev,
            )
        except Exception as exc:  # noqa: BLE001 —— 换设备/批量重试;全部失败才抛
            last_err = exc
            print(
                f"[asr_worker] device={dev} batch={bs} 失败: {type(exc).__name__}: {exc}",
                file=sys.stderr,
            )
            import gc

            import torch

            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
    raise RuntimeError(f"全部转写尝试失败(最后错误: {last_err})")


def _run_on_device(
    *, asr_dir: str, aligner_dir: str, wav, sr: int, batch: int, chunk_sec: float, device: str
) -> dict:
    import torch
    from qwen_asr import Qwen3ASRModel
    from qwen_asr.inference.utils import split_audio_into_chunks

    t0 = time.perf_counter()
    kwargs = {"dtype": torch.float16, "device_map": "cuda:0"} if device == "cuda" else {}
    align_kwargs = {"dtype": torch.float16, "device_map": "cuda:0"} if device == "cuda" else {}
    m = Qwen3ASRModel.from_pretrained(
        asr_dir,
        forced_aligner=aligner_dir,
        forced_aligner_kwargs=align_kwargs or None,
        max_inference_batch_size=batch,
        max_new_tokens=1024,
        **kwargs,
    )
    load_s = time.perf_counter() - t0
    print(f"[asr_worker] loaded on {device} in {load_s:.1f}s", file=sys.stderr)

    # 30s 预切(低能量边界,包内切分器保证无缝拼回):180s 粒度单批峰值 7103MB 必炸,
    # 显存驱动是**每批音频秒数**(~120s 上限)而非块数——按平均块长自适应批量:
    # 30s 块→bs4(基准配置,峰值 4150MB);静音密集的短块(如 11s)→bs10 同样吃满预算,
    # 否则 4×11s=44s/批白白浪费吞吐(拼接音频实测 7.5×→自适应后恢复 20×+)
    pieces = split_audio_into_chunks(wav, sr, max_chunk_sec=chunk_sec)
    total_audio_s = len(wav) / sr
    avg_piece_s = total_audio_s / len(pieces) if pieces else chunk_sec
    eff_batch = max(1, min(16, int(ASR_AUDIO_PER_BATCH_S / max(avg_piece_s, 1.0)), batch))
    if eff_batch != batch:
        print(
            f"[asr_worker] avg piece {avg_piece_s:.1f}s → adaptive batch {batch}->{eff_batch}",
            file=sys.stderr,
        )
        m.max_inference_batch_size = eff_batch
        batch = eff_batch

    if device == "cuda":
        torch.cuda.reset_peak_memory_stats()
    t0 = time.perf_counter()
    segments: list[dict] = []
    languages: list[str] = []
    for i in range(0, len(pieces), batch):
        pb = pieces[i : i + batch]
        outs = m.transcribe(
            audio=[(w, sr) for w, _ in pb],
            language=None,  # 自动检测(8093 教训:zh 强制对英文视频是灾难放大器)
            return_time_stamps=True,  # 时间戳经 ForcedAligner,生产 markdown 硬依赖
        )
        for (_piece_wav, offset), o in zip(pb, outs, strict=False):
            if o.language and o.language not in languages:
                languages.append(o.language)
            if not o.text.strip() or o.time_stamps is None:
                continue
            items = [(it.text, it.start_time, it.end_time) for it in o.time_stamps]
            for seg in build_segments(o.text, items):
                seg["start"] = round(seg["start"] + offset, 3)
                seg["end"] = round(seg["end"] + offset, 3)
                segments.append(seg)
    infer_s = time.perf_counter() - t0
    peak_mb = round(torch.cuda.max_memory_allocated() / 1024**2) if device == "cuda" else None
    print(
        f"[asr_worker] {total_audio_s:.0f}s audio → {len(segments)} segments in {infer_s:.1f}s "
        f"({total_audio_s / max(infer_s, 0.01):.1f}x) peak={peak_mb}MB lang={languages}",
        file=sys.stderr,
    )
    return {
        "ok": True,
        "device": device,
        "batch": batch,
        "language": ", ".join(languages),
        "audio_seconds": round(total_audio_s, 1),
        "load_seconds": round(load_s, 2),
        "infer_seconds": round(infer_s, 2),
        "peak_vram_mb": peak_mb,
        "segments": segments,
    }


def main() -> None:
    p = argparse.ArgumentParser(description="Qwen3-ASR 转写子进程(见 asr_bridge.py)")
    p.add_argument("--audio", required=True, help="16kHz mono WAV 路径")
    p.add_argument("--out", required=True, help="结果 JSON 输出路径(UTF-8)")
    p.add_argument("--asr-dir", required=True, help="Qwen3-ASR-0.6B 模型目录")
    p.add_argument("--aligner-dir", required=True, help="Qwen3-ForcedAligner-0.6B 模型目录")
    p.add_argument("--batch", type=int, default=4, help="批大小(默认 4:30s×4=120s/批)")
    p.add_argument("--chunk-sec", type=float, default=30.0, help="预切块长(默认 30s)")
    p.add_argument("--device", default="auto", choices=["auto", "cuda", "cpu"])
    args = p.parse_args()

    _stub_nagisa()
    try:
        result = _run(
            asr_dir=args.asr_dir,
            aligner_dir=args.aligner_dir,
            audio_path=args.audio,
            batch=args.batch,
            chunk_sec=args.chunk_sec,
            device=args.device,
        )
    except Exception as exc:  # noqa: BLE001 —— 把错误写进结果文件再退出,父进程拿得到全量信息
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    if not result.get("ok"):
        print(result["error"], file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
