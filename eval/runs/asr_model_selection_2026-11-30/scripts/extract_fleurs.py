"""Extract FLEURS zh_cn test set into 16k mono wav files + reference transcripts.

Run with the standalone bench venv (has pyarrow). Audio bytes in FLEURS parquet are
already 16kHz 16-bit PCM WAV, so we write them out verbatim -- no decoder needed.
"""
import json
import os
import sys

import pyarrow.parquet as pq

PARQUET = r"D:\asr_bench\fleurs_zh_test.parquet"
OUT_DIR = r"D:\asr_bench\audio"
LIMIT = int(sys.argv[1]) if len(sys.argv) > 1 else 40

os.makedirs(OUT_DIR, exist_ok=True)
tbl = pq.read_table(PARQUET)
cols = tbl.column_names
print("columns:", cols)

audio_col = "audio"
text_col = "transcription" if "transcription" in cols else "raw_transcription"

written = []
for i in range(min(LIMIT, tbl.num_rows)):
    row = tbl.slice(i, 1).to_pylist()[0]
    a = row[audio_col]
    path = os.path.join(OUT_DIR, f"zh_{i:03d}.wav")
    with open(path, "wb") as f:
        f.write(a["bytes"])
    written.append(
        {
            "id": f"zh_{i:03d}",
            "wav": path,
            "text": row[text_col],
            "num_samples": a.get("num_samples"),
            "duration": (a.get("num_samples") or 0) / 16000.0,
        }
    )

with open(os.path.join(OUT_DIR, "refs.json"), "w", encoding="utf-8") as f:
    json.dump(written, f, ensure_ascii=False, indent=1)

total = sum(w["duration"] for w in written)
print(f"wrote {len(written)} clips, total audio {total:.1f}s ({total/60:.1f} min)")
print("mean duration", total / len(written))
print("sample:", written[0]["text"][:80])
