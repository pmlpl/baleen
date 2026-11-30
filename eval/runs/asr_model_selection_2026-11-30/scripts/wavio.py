"""Minimal WAV reader supporting PCM16 and IEEE-float32 (format tag 3).

FLEURS ships 16kHz mono float32 WAVs; Python's stdlib `wave` refuses format 3.
"""
import struct

import numpy as np


def read_wav(path):
    with open(path, "rb") as f:
        raw = f.read()
    if raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise ValueError(f"not a RIFF/WAVE file: {path}")
    pos, fmt, data = 12, None, None
    while pos + 8 <= len(raw):
        cid = raw[pos : pos + 4]
        size = struct.unpack("<I", raw[pos + 4 : pos + 8])[0]
        body = raw[pos + 8 : pos + 8 + size]
        if cid == b"fmt ":
            tag, ch, sr, _, block_align, bits = struct.unpack("<HHIIHH", body[:16])
            fmt = dict(tag=tag, channels=ch, sample_rate=sr, bits=bits, block_align=block_align)
        elif cid == b"data":
            data = body
        pos += 8 + size + (size & 1)
    if fmt is None or data is None:
        raise ValueError(f"missing fmt/data chunk: {path}")

    bits, tag = fmt["bits"], fmt["tag"]
    if tag == 3 and bits == 32:
        audio = np.frombuffer(data, dtype="<f4").astype(np.float32)
    elif tag == 1 and bits == 16:
        audio = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0
    elif tag == 1 and bits == 32:
        audio = np.frombuffer(data, dtype="<i4").astype(np.float32) / 2147483648.0
    elif tag == 0xFFFE and bits == 32:  # WAVE_FORMAT_EXTENSIBLE float
        audio = np.frombuffer(data, dtype="<f4").astype(np.float32)
    else:
        raise ValueError(f"unsupported wav: tag={tag} bits={bits} ({path})")

    if fmt["channels"] > 1:
        audio = audio.reshape(-1, fmt["channels"]).mean(axis=1)
    return audio, fmt["sample_rate"], fmt
