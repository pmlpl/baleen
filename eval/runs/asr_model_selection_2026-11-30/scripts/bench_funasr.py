"""Benchmark Paraformer-zh and SenseVoice-Small via funasr. Usage: bench_funasr.py para|sv [cpu|cuda]"""
import json, os, re, sys, time
import numpy as np, torch
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench import cer, load_refs, dir_size_mb

which = sys.argv[1]; device = sys.argv[2] if len(sys.argv) > 2 else "cuda"
DIRS = {"para": r"D:\asr_bench\para",
        "sv": r"D:\asr_bench\sv"}
MODEL_DIR = DIRS[which]

rows = load_refs(); audio_s = sum(r["dur"] for r in rows)
print(f"== {which} {device}: {len(rows)} clips, {audio_s:.1f}s ==", flush=True)

from funasr import AutoModel
if device == "cuda": torch.cuda.reset_peak_memory_stats()
t0 = time.perf_counter()
m = AutoModel(model=MODEL_DIR, device=device, disable_update=True, disable_pbar=True, disable_log=True)
load_s = time.perf_counter() - t0
print(f"loaded {load_s:.2f}s", flush=True)

hyps, t0 = [], time.perf_counter()
for r in rows:
    res = m.generate(input=r["wav"], language="zh", use_itn=True, batch_size_s=60)
    txt = res[0]["text"] if res else ""
    hyps.append(re.sub(r"<\|[^|]*\|>", "", txt))
infer_s = time.perf_counter() - t0

scores, details = [], []
for r, hyp in zip(rows, hyps):
    c, ref_n, hyp_n = cer(r["text"], hyp)
    if c is not None: scores.append(c)
    details.append({"id": r["id"], "dur": r["dur"], "ref": ref_n, "hyp": hyp_n, "cer": c})

vram = round(torch.cuda.max_memory_allocated()/1024**2, 1) if device=="cuda" else None
out = {"model": f"{which}-{device}", "device": device, "clips": len(rows),
 "audio_seconds": round(audio_s,1), "load_seconds": round(load_s,2),
 "infer_seconds": round(infer_s,2), "rtf": round(infer_s/audio_s,4),
 "speed_x_realtime": round(audio_s/infer_s,2),
 "cer_mean": round(float(np.mean(scores))*100,2),
 "cer_median": round(float(np.median(scores))*100,2),
 "cer_p90": round(float(np.percentile(scores,90))*100,2),
 "peak_vram_mb": vram, "disk_mb": round(dir_size_mb(MODEL_DIR),1), "details": details}
print(json.dumps({k:v for k,v in out.items() if k!="details"}, ensure_ascii=False, indent=1))
json.dump(out, open(rf"D:\asr_bench\out\{which}_{device}.json","w",encoding="utf-8"), ensure_ascii=False, indent=1)
