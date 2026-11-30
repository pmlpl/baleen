"""Fun-ASR-Nano benchmark: CER + speed + VRAM."""
import json, os, re, sys, time
import numpy as np, torch
sys.path.insert(0, r"D:\asr_bench\scripts")
from bench import cer, load_refs, dir_size_mb

MODEL = r"D:\asr_bench\m2\fun"
rows = load_refs(); audio_s = sum(r["dur"] for r in rows)
print(f"== fun-asr-nano: {len(rows)} clips, {audio_s:.1f}s ==", flush=True)

from funasr import AutoModel
torch.cuda.reset_peak_memory_stats()
t0 = time.perf_counter()
m = AutoModel(model=MODEL, hub="hf", trust_remote_code=True, device="cuda:0",
              disable_update=True, disable_pbar=True, disable_log=True)
load_s = time.perf_counter() - t0
print(f"loaded {load_s:.2f}s vram {torch.cuda.memory_allocated()/1024**2:.0f}MB", flush=True)

hyps, t0 = [], time.perf_counter()
for r in rows:
    res = m.generate(input=[r["wav"]], cache={}, batch_size=1, language="中文", itn=True)
    hyps.append(re.sub(r"<\|[^|]*\|>", "", res[0]["text"] if res else ""))
infer_s = time.perf_counter() - t0

scores, details = [], []
for r, hyp in zip(rows, hyps):
    c, ref_n, hyp_n = cer(r["text"], hyp)
    if c is not None: scores.append(c)
    details.append({"id": r["id"], "dur": r["dur"], "ref": ref_n, "hyp": hyp_n, "cer": c})
out = {"model":"fun-asr-nano","device":"cuda","clips":len(rows),
 "audio_seconds":round(audio_s,1),"load_seconds":round(load_s,2),
 "infer_seconds":round(infer_s,2),"rtf":round(infer_s/audio_s,4),
 "speed_x_realtime":round(audio_s/infer_s,2),
 "cer_mean":round(float(np.mean(scores))*100,2),
 "cer_median":round(float(np.median(scores))*100,2),
 "cer_p90":round(float(np.percentile(scores,90))*100,2),
 "peak_vram_mb":round(torch.cuda.max_memory_allocated()/1024**2,1),
 "disk_mb":round(dir_size_mb(MODEL),1),"details":details}
print(json.dumps({k:v for k,v in out.items() if k!="details"},ensure_ascii=False,indent=1))
json.dump(out,open(r"D:\asr_bench\out\fun_cuda.json","w",encoding="utf-8"),ensure_ascii=False,indent=1)
