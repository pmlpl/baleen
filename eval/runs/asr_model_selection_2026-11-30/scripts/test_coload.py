"""Co-load VRAM test: Qwen3-ASR-0.6B + ForcedAligner-0.6B on a 6GB card.

Production-config dry run before wiring into video_extractor.py:
1. Load both models in one Qwen3ASRModel.from_pretrained call (forced_aligner=...).
2. Batch=16 transcribe with return_time_stamps=True on FLEURS clips.
3. Report VRAM (torch + nvidia-smi), speed, CER, and timestamp sanity.
"""
import json
import subprocess
import sys
import time

import numpy as np
import torch
from qwen_asr import Qwen3ASRModel

sys.path.insert(0, r"D:\asr_bench\scripts")
from bench import cer, load_refs

ASR_DIR = r"C:\Users\MOM\Desktop\学习项目\智能笔记库\models\Qwen3-ASR-0.6B"
ALIGN_DIR = r"C:\Users\MOM\Desktop\学习项目\智能笔记库\models\Qwen3-ForcedAligner-0.6B"
BS = int(sys.argv[1]) if len(sys.argv) > 1 else 16
OUT = rf"D:\asr_bench\out\coload_test_bs{BS}.json"


def smi_mem():
    """(used, free) MiB on GPU 0 via nvidia-smi (includes desktop + other processes)."""
    r = subprocess.run(
        ["nvidia-smi", "--query-gpu=memory.used,memory.free", "--format=csv,noheader,nounits"],
        capture_output=True, text=True, timeout=20,
    )
    u, f = r.stdout.strip().split("\n")[0].split(",")
    return int(u), int(f)


rows = load_refs()  # 40 FLEURS clips, refs + wav paths
audio_s = sum(r["dur"] for r in rows)
print(f"== coload: {len(rows)} clips, {audio_s:.1f}s ==", flush=True)
print(f"before load: used/free = {smi_mem()}", flush=True)

t0 = time.perf_counter()
m = Qwen3ASRModel.from_pretrained(
    ASR_DIR,
    forced_aligner=ALIGN_DIR,
    forced_aligner_kwargs={"dtype": torch.float16, "device_map": "cuda:0"},
    dtype=torch.float16,
    device_map="cuda:0",
    max_inference_batch_size=BS,
    max_new_tokens=1024,
)
load_s = time.perf_counter() - t0
torch_alloc = torch.cuda.memory_allocated() / 1024**2
print(f"load {load_s:.2f}s  torch_alloc {torch_alloc:.0f}MB  smi={smi_mem()}", flush=True)

# inference WITH timestamps (= worst-case production load)
torch.cuda.reset_peak_memory_stats()
t0 = time.perf_counter()
outs = []
for i in range(0, len(rows), BS):
    outs += m.transcribe(
        audio=[r["wav"] for r in rows[i:i + BS]],
        language=None,
        return_time_stamps=True,
    )
infer_s = time.perf_counter() - t0
peak_torch = torch.cuda.max_memory_allocated() / 1024**2
print(f"infer {infer_s:.2f}s  speed {audio_s/infer_s:.1f}x  peak_torch {peak_torch:.0f}MB  smi={smi_mem()}", flush=True)

# --- validation ---
scores, ts_ok, ts_bad, mono_bad = [], 0, [], []
for r, o in zip(rows, outs):
    c, _, _ = cer(r["text"], o.text)
    if c is not None:
        scores.append(c)
    ts = o.time_stamps
    items = list(ts) if ts is not None else []
    if not items:
        ts_bad.append(r["id"])
        continue
    # monotonic + in-range check
    prev_end = -1.0
    ok = True
    for it in items:
        if not (0 <= it.start_time <= it.end_time <= r["dur"] + 0.5):
            ok = False
        if it.start_time < prev_end - 0.01:
            ok = False
        prev_end = it.end_time
    if ok:
        ts_ok += 1
    else:
        mono_bad.append(r["id"])

print(f"\nCER mean {np.mean(scores)*100:.2f}%  clips_with_ts {ts_ok}/{len(rows)}  "
      f"empty_ts {ts_bad}  mono/range_bad {mono_bad}", flush=True)

# sample output: first 8 items of first clip + reconstructed text
first = outs[0]
sample = [(it.text, round(it.start_time, 2), round(it.end_time, 2)) for it in list(first.time_stamps)[:8]]
print(f"first clip dur {rows[0]['dur']:.1f}s  lang {first.language!r}", flush=True)
print("  ts sample:", json.dumps(sample, ensure_ascii=False), flush=True)
recon = "".join(it.text for it in first.time_stamps)
print(f"  ts-recon == text? {recon == first.text}  (recon {len(recon)} chars, text {len(first.text)} chars)", flush=True)

json.dump(
    {
        "model": "qwen3-asr-0.6b + forced-aligner-0.6b coload",
        "clips": len(rows), "audio_seconds": round(audio_s, 1),
        "load_seconds": round(load_s, 2), "infer_seconds": round(infer_s, 2),
        "speed_x_realtime": round(audio_s / infer_s, 2),
        "cer_mean": round(float(np.mean(scores)) * 100, 2),
        "peak_vram_torch_mb": round(peak_torch),
        "smi_after_infer": smi_mem(),
        "ts_ok": ts_ok, "ts_bad": ts_bad, "mono_bad": mono_bad,
    },
    open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1,
)
print(f"\nsaved {OUT}", flush=True)
