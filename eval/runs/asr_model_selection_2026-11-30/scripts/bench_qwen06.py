"""Qwen3-ASR-0.6B sequential benchmark (GPU): CER + speed + VRAM."""
import json
import os
import sys
import time

import numpy as np
import torch
from qwen_asr import Qwen3ASRModel

sys.path.insert(0, r"D:\asr_bench\scripts")
from bench import cer, load_refs, dir_size_mb

MODEL_DIR = "D:/asr_bench/m2/Qwen3-ASR-0.6B"
OUT = r"D:\asr_bench\out\qwen06_cuda_seq.json"

rows = load_refs()
audio_s = sum(r["dur"] for r in rows)
print(f"== qwen0.6b: {len(rows)} clips, {audio_s:.1f}s ==", flush=True)

torch.cuda.reset_peak_memory_stats()
t0 = time.perf_counter()
m = Qwen3ASRModel.from_pretrained(
    MODEL_DIR, dtype=torch.float16, device_map="cuda:0", max_new_tokens=1024
)
load_s = time.perf_counter() - t0
print(f"load {load_s:.2f}s  vram {torch.cuda.memory_allocated()/1024**2:.0f}MB", flush=True)

hyps, t0 = [], time.perf_counter()
for r in rows:
    hyps.append(m.transcribe(audio=[r["wav"]], language=None)[0].text)
infer_s = time.perf_counter() - t0

scores, details = [], []
for r, hyp in zip(rows, hyps):
    c, ref_n, hyp_n = cer(r["text"], hyp)
    if c is not None:
        scores.append(c)
    details.append({"id": r["id"], "dur": r["dur"], "ref": ref_n, "hyp": hyp_n, "cer": c})

out = {
    "model": "qwen3-asr-0.6b-seq", "device": "cuda", "clips": len(rows),
    "audio_seconds": round(audio_s, 1), "load_seconds": round(load_s, 2),
    "infer_seconds": round(infer_s, 2), "rtf": round(infer_s / audio_s, 4),
    "speed_x_realtime": round(audio_s / infer_s, 2),
    "cer_mean": round(float(np.mean(scores)) * 100, 2),
    "cer_median": round(float(np.median(scores)) * 100, 2),
    "cer_p90": round(float(np.percentile(scores, 90)) * 100, 2),
    "peak_vram_mb": round(torch.cuda.max_memory_allocated() / 1024**2, 1),
    "disk_mb": round(dir_size_mb(MODEL_DIR), 1), "details": details,
}
print(json.dumps({k: v for k, v in out.items() if k != "details"}, ensure_ascii=False, indent=1))
json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
