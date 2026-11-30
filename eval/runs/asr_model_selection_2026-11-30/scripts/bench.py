"""Unified ASR benchmark: CER + wall time + peak VRAM/RAM + disk footprint.

Usage:
  python bench.py turbo            # faster-whisper large-v3-turbo (production baseline)
  python bench.py qwen             # Qwen3-ASR-1.7B via transformers
  python bench.py sensevoice --device cpu
  python bench.py sensevoice --device cuda

CER is computed char-level after removing whitespace/punctuation, which is the
standard Chinese ASR convention. FLEURS zh references are space-separated chars.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import unicodedata

import numpy as np
import torch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wavio

BENCH = r"D:\asr_bench"
AUDIO = os.path.join(BENCH, "audio")
REFS = os.path.join(AUDIO, "refs.json")
TURBO_DIR = r"C:\Users\MOM\Desktop\学习项目\智能笔记库\models\faster-whisper-large-v3-turbo"
QWEN_DIR = r"C:\Users\MOM\Desktop\学习项目\智能笔记库\models\Qwen3-ASR-1.7B"
SV_DIR = r"C:\Users\MOM\Desktop\学习项目\智能笔记库\models\SenseVoiceSmall"


def load_refs():
    with open(REFS, encoding="utf-8") as f:
        rows = json.load(f)
    for r in rows:
        audio, sr, _ = wavio.read_wav(r["wav"])
        r["audio"] = audio
        r["sr"] = sr
        r["dur"] = len(audio) / sr
    return rows


def normalize(text):
    """Strip whitespace + punctuation, keep CJK/alnum. FLEURS zh refs are char-spaced."""
    text = unicodedata.normalize("NFKC", text)
    out = []
    for ch in text:
        if ch.isspace():
            continue
        cat = unicodedata.category(ch)
        if cat.startswith("P") or cat.startswith("S"):
            continue
        out.append(ch)
    return "".join(out).lower()


def edit_distance(a, b):
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def cer(ref, hyp):
    r, h = normalize(ref), normalize(hyp)
    if not r:
        return None, r, h
    return edit_distance(r, h) / len(r), r, h


def gpu_mem_mb():
    if not torch.cuda.is_available():
        return None
    return torch.cuda.max_memory_allocated() / 1024**2


def dir_size_mb(path):
    total = 0
    for root, _, files in os.walk(path):
        for fn in files:
            try:
                total += os.path.getsize(os.path.join(root, fn))
            except OSError:
                pass
    return total / 1024**2


# ---------------------------------------------------------------- runners
def run_turbo(rows, device):
    from faster_whisper import WhisperModel

    t0 = time.perf_counter()
    model = WhisperModel(TURBO_DIR, device=device, compute_type="float16" if device == "cuda" else "int8")
    load_s = time.perf_counter() - t0
    print(f"[turbo] loaded in {load_s:.2f}s on {device}", flush=True)

    hyps = []
    t0 = time.perf_counter()
    for r in rows:
        segments, _info = model.transcribe(
            r["audio"], language="zh", beam_size=5, vad_filter=False
        )
        hyps.append("".join(s.text for s in segments))
    total_s = time.perf_counter() - t0
    return hyps, load_s, total_s


def build_qwen_inputs(processor, audio, sr):
    """Qwen3-ASR expects a chat-style prompt with the audio attached.

    The encoder requires mel frames to be a multiple of n_window*2 (=100).
    Mel frames = samples/160, so padding the waveform up to a whole second
    always lands on a 100 multiple -- that is what we do here.
    """
    if sr != 16000:
        raise ValueError("expected 16k audio")
    pad = int(np.ceil(len(audio) / sr) * sr) - len(audio)
    if pad:
        audio = np.pad(audio, (0, pad))
    msgs = [
        {
            "role": "user",
            "content": [
                {"type": "audio", "audio": audio, "sampling_rate": 16000},
                {"type": "text", "text": ""},
            ],
        }
    ]
    return processor.apply_chat_template(
        msgs, add_generation_prompt=True, tokenize=True, return_dict=True,
        return_tensors="pt", sampling_rate=16000,
    )


def run_qwen(rows, device):
    from transformers import AutoProcessor, Qwen3ASRForConditionalGeneration

    t0 = time.perf_counter()
    processor = AutoProcessor.from_pretrained(QWEN_DIR, local_files_only=True)
    dtype = torch.bfloat16 if device == "cuda" else torch.float32
    # NOTE: the checkpoint keys live under `thinker.`, so the concrete
    # Qwen3ASRForConditionalGeneration class is required -- AutoModelForMultimodalLM
    # silently loads with all weights MISSING.
    model = Qwen3ASRForConditionalGeneration.from_pretrained(
        QWEN_DIR, local_files_only=True, dtype=dtype
    ).to(device).eval()
    load_s = time.perf_counter() - t0
    print(f"[qwen] loaded in {load_s:.2f}s on {device}, "
          f"{sum(p.numel() for p in model.parameters())/1e6:.0f}M params", flush=True)

    hyps = []
    t0 = time.perf_counter()
    with torch.inference_mode():
        for r in rows:
            inputs = build_qwen_inputs(processor, r["audio"], r["sr"])
            inputs = {
                k: (v.to(device, dtype=dtype) if v.is_floating_point() else v.to(device))
                for k, v in inputs.items()
            }
            out = model.generate(**inputs, max_new_tokens=256)
            hyps.append(processor.batch_decode(out, skip_special_tokens=True)[0])
    total_s = time.perf_counter() - t0
    return hyps, load_s, total_s


def run_sensevoice(rows, device):
    from funasr import AutoModel

    t0 = time.perf_counter()
    model = AutoModel(
        model=SV_DIR,
        device=device,
        disable_update=True,
        disable_pbar=True,
        disable_log=True,
    )
    load_s = time.perf_counter() - t0
    print(f"[sensevoice] loaded in {load_s:.2f}s on {device}", flush=True)

    hyps = []
    t0 = time.perf_counter()
    for r in rows:
        res = model.generate(input=r["wav"], language="zh", use_itn=False, batch_size_s=60)
        text = res[0]["text"] if res else ""
        # SenseVoice prepends tags like <|zh|><|NEUTRAL|><|Speech|><|woitn|>
        text = re.sub(r"<\|[^|]*\|>", "", text)
        hyps.append(text)
    total_s = time.perf_counter() - t0
    return hyps, load_s, total_s


RUNNERS = {"turbo": run_turbo, "qwen": run_qwen, "sensevoice": run_sensevoice}
DIRS = {"turbo": TURBO_DIR, "qwen": QWEN_DIR, "sensevoice": SV_DIR}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model", choices=list(RUNNERS))
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    rows = load_refs()
    if args.limit:
        rows = rows[: args.limit]
    audio_s = sum(r["dur"] for r in rows)
    print(f"== {args.model} on {args.device}: {len(rows)} clips, {audio_s:.1f}s audio ==", flush=True)

    if torch.cuda.is_available() and args.device == "cuda":
        torch.cuda.reset_peak_memory_stats()

    hyps, load_s, total_s = RUNNERS[args.model](rows, args.device)

    scores, details = [], []
    for r, hyp in zip(rows, hyps):
        c, ref_n, hyp_n = cer(r["text"], hyp)
        if c is not None:
            scores.append(c)
        details.append({"id": r["id"], "dur": r["dur"], "ref": ref_n, "hyp": hyp_n, "cer": c})

    vram = gpu_mem_mb()
    result = {
        "model": args.model,
        "device": args.device,
        "clips": len(rows),
        "audio_seconds": round(audio_s, 1),
        "load_seconds": round(load_s, 2),
        "infer_seconds": round(total_s, 2),
        "rtf": round(total_s / audio_s, 4),
        "speed_x_realtime": round(audio_s / total_s, 2),
        "cer_mean": round(float(np.mean(scores)) * 100, 2),
        "cer_median": round(float(np.median(scores)) * 100, 2),
        "cer_p90": round(float(np.percentile(scores, 90)) * 100, 2),
        "peak_vram_mb": round(vram, 1) if vram else None,
        "disk_mb": round(dir_size_mb(DIRS[args.model]), 1),
        "details": details,
    }
    print(json.dumps({k: v for k, v in result.items() if k != "details"}, ensure_ascii=False, indent=1))
    out = os.path.join(BENCH, "out", f"{args.model}_{args.device}.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    print("saved", out)


if __name__ == "__main__":
    main()
