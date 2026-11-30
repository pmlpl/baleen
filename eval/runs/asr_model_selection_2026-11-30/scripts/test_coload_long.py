"""Long-audio co-load test: production-realistic VRAM/speed for 180s chunks.

FLEURS clips are ~10s, but production videos chunk at 180s
(MAX_FORCE_ALIGN_INPUT_SECONDS). Activation memory scales with total audio
seconds per batch, so short-clip numbers understate real usage. Build long
chunks by cycling the 40 clips, then sweep batch sizes.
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
from wavio import read_wav

ASR_DIR = r"C:\Users\MOM\Desktop\学习项目\智能笔记库\models\Qwen3-ASR-0.6B"
ALIGN_DIR = r"C:\Users\MOM\Desktop\学习项目\智能笔记库\models\Qwen3-ForcedAligner-0.6B"
BS = int(sys.argv[1]) if len(sys.argv) > 1 else 4
CHUNK_SEC = float(sys.argv[3]) if len(sys.argv) > 3 else 180.0
N_CHUNKS = int(sys.argv[2]) if len(sys.argv) > 2 else BS  # chunks per transcribe call



def smi_mem():
    r = subprocess.run(
        ["nvidia-smi", "--query-gpu=memory.used,memory.free", "--format=csv,noheader,nounits"],
        capture_output=True, text=True, timeout=20,
    )
    u, f = r.stdout.strip().split("\n")[0].split(",")
    return int(u), int(f)


def build_long_chunks(n_chunks: int) -> list[np.ndarray]:
    """Cycle the 40 clips into n_chunks waveforms of ~CHUNK_SEC seconds (16k mono f32)."""
    waves = [read_wav(r["wav"])[0] for r in load_refs()]
    sr = 16000
    target = int(CHUNK_SEC * sr)
    chunks, i = [], 0
    for _ in range(n_chunks):
        buf = []
        filled = 0
        while filled < target:
            w = waves[i % len(waves)]
            i += 1
            need = target - filled
            buf.append(w[:need])
            filled += len(w[:need])
        chunks.append(np.concatenate(buf)[:target])
    return chunks


chunks = build_long_chunks(N_CHUNKS)
audio_s = sum(len(c) for c in chunks) / 16000
print(f"== coload LONG: {len(chunks)} chunks x {CHUNK_SEC:.0f}s = {audio_s:.0f}s audio, bs={BS} ==", flush=True)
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
print(f"load {load_s:.2f}s  torch_alloc {torch.cuda.memory_allocated()/1024**2:.0f}MB  smi={smi_mem()}", flush=True)

torch.cuda.reset_peak_memory_stats()
t0 = time.perf_counter()
outs = m.transcribe(audio=[(c, 16000) for c in chunks], language=None, return_time_stamps=True)
infer_s = time.perf_counter() - t0
peak = torch.cuda.max_memory_allocated() / 1024**2
print(f"infer {infer_s:.2f}s  speed {audio_s/infer_s:.1f}x  peak_torch {peak:.0f}MB  smi={smi_mem()}", flush=True)

# sanity: timestamps present & monotonic on every chunk
ok = 0
for c, o in zip(chunks, outs):
    items = list(o.time_stamps) if o.time_stamps is not None else []
    if not items:
        continue
    dur = len(c) / 16000
    prev, good = -1.0, True
    for it in items:
        if not (0 <= it.start_time <= it.end_time <= dur + 1.0 and it.start_time >= prev - 0.01):
            good = False
            break
        prev = it.end_time
    ok += good
print(f"ts sanity {ok}/{len(chunks)}  first text: {outs[0].text[:40]!r}", flush=True)

json.dump(
    {
        "model": "qwen3-asr-0.6b + aligner coload LONG",
        "chunks": len(chunks), "chunk_sec": CHUNK_SEC, "batch": BS,
        "audio_seconds": round(audio_s, 1),
        "infer_seconds": round(infer_s, 2),
        "speed_x_realtime": round(audio_s / infer_s, 2),
        "peak_vram_torch_mb": round(peak),
        "smi_after_infer": smi_mem(),
    },
    open(rf"D:\asr_bench\out\coload_long_bs{BS}x{N_CHUNKS}c{int(CHUNK_SEC)}.json", "w", encoding="utf-8"),
    ensure_ascii=False, indent=1,
)
