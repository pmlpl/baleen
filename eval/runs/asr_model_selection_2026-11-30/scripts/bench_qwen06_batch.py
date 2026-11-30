"""Qwen3-ASR-0.6B batch inference speed/SRAM, CER via the SAME normalized 口径 as bench.py."""
import sys, time
import numpy as np, torch
from qwen_asr import Qwen3ASRModel
sys.path.insert(0, r"D:\asr_bench\scripts")
from bench import normalize, load_refs
from rescore_numerals import normalize_numerals
from rescore_numerals import edit_distance

MODEL = "C:/Users/MOM/Desktop/学习项目/智能笔记库/models/Qwen3-ASR-0.6B"
rows = load_refs(); audio_s = sum(r["dur"] for r in rows)

def cer_norm_clean(ref, hyp):
    """normalize() strips punctuation/space, then numerals unify -- matches bench.py."""
    r = normalize_numerals(normalize(ref))
    h = normalize_numerals(normalize(hyp))
    if not r: return None
    return edit_distance(r, h) / len(r)

m = Qwen3ASRModel.from_pretrained(MODEL, dtype=torch.float16, device_map="cuda:0",
                                  max_new_tokens=1024, max_inference_batch_size=16)
print("loaded", flush=True)
for bs in (16, 24, 32):
    hyps = []; torch.cuda.reset_peak_memory_stats(); t0 = time.perf_counter()
    for i in range(0, len(rows), bs):
        chunk = rows[i:i+bs]
        hyps += [o.text for o in m.transcribe(audio=[r["wav"] for r in chunk], language=None)]
    sp = time.perf_counter() - t0
    vals = [v for v in (cer_norm_clean(r["text"], h) for r, h in zip(rows, hyps)) if v is not None]
    print(f"batch={bs:2d}  {audio_s/sp:6.2f}x实时  归CER {np.mean(vals)*100:5.2f}%  中位 {np.median(vals)*100:5.2f}%  峰值 {torch.cuda.max_memory_allocated()/1024**2:.0f}MB", flush=True)
