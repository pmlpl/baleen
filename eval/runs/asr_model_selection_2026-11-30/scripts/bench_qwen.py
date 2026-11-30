"""Full 40-clip benchmark for Qwen3-ASR via the official qwen-asr package (GPU).

Mirrors bench.py's CER definition so results are directly comparable.
"""
import json
import os
import sys
import time

import numpy as np
import torch
from qwen_asr import Qwen3ASRModel

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench import cer, load_refs, dir_size_mb

MODEL_DIR = r"C:\Users\MOM\Desktop\学习项目\智能笔记库\models\Qwen3-ASR-1.7B"
OUT = r"D:\asr_bench\out\qwen_cuda.json"

rows = load_refs()
audio_s = sum(r["dur"] for r in rows)
print(f"== qwen cuda: {len(rows)} clips, {audio_s:.1f}s ==", flush=True)

torch.cuda.reset_peak_memory_stats()
t0 = time.perf_counter()
model = Qwen3ASRModel.from_pretrained(
    MODEL_DIR, dtype=torch.float16, device_map="cuda:0", max_new_tokens=1024
)
load_s = time.perf_counter() - t0
print(f"loaded {load_s:.2f}s", flush=True)

t0 = time.perf_counter()
results = model.transcribe(audio=[r["wav"] for r in rows], language=None)
infer_s = time.perf_counter() - t0

hyps = [r.text for r in results]
scores, details = [], []
for r, hyp in zip(rows, hyps):
    c, ref_n, hyp_n = cer(r["text"], hyp)
    if c is not None:
        scores.append(c)
    details.append({"id": r["id"], "dur": r["dur"], "ref": ref_n, "hyp": hyp_n, "cer": c})

out = {
    "model": "qwen3-asr-1.7b",
    "device": "cuda",
    "clips": len(rows),
    "audio_seconds": round(audio_s, 1),
    "load_seconds": round(load_s, 2),
    "infer_seconds": round(infer_s, 2),
    "rtf": round(infer_s / audio_s, 4),
    "speed_x_realtime": round(audio_s / infer_s, 2),
    "cer_mean": round(float(np.mean(scores)) * 100, 2),
    "cer_median": round(float(np.median(scores)) * 100, 2),
    "cer_p90": round(float(np.percentile(scores, 90)) * 100, 2),
    "peak_vram_mb": round(torch.cuda.max_memory_allocated() / 1024**2, 1),
    "disk_mb": round(dir_size_mb(MODEL_DIR), 1),
    "details": details,
}
print(json.dumps({k: v for k, v in out.items() if k != "details"}, ensure_ascii=False, indent=1))
with open(OUT, "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=1)
print("saved", OUT)
