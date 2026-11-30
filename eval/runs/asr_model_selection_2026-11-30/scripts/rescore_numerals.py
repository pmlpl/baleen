"""Re-score existing benchmark details with Chinese-numeral normalization on BOTH sides.

Rationale: Paraformer/SenseVoice emit spoken-form numerals (二零一一年, 十五米)
while FLEURS references use digits (2011年, 15米). That is a formatting
convention mismatch, not a recognition error, so we normalise both sides
before computing CER. turbo already emits digits, so it is unaffected.
"""
import json
import re

DIGITS = "零一二三四五六七八九"
UNITS = {"十": 10, "百": 100, "千": 1000, "万": 10000, "亿": 100000000}


def cn_to_arabic(s):
    """Convert a Chinese numeral string (e.g. 二零一一 / 十五 / 三万) to digits."""

    # Pure digit-by-digit form: 二零一一 -> 2011
    if all(ch in DIGITS for ch in s):
        return "".join(str(DIGITS.index(ch)) for ch in s)

    total, section, num = 0, 0, 0
    for ch in s:
        if ch in DIGITS:
            num = DIGITS.index(ch)
        elif ch in UNITS:
            unit = UNITS[ch]
            if unit >= 10000:
                section = (section + num) * unit
                total += section
                section, num = 0, 0
            else:
                section += (num if num else 1) * unit
                num = 0
        else:
            return s  # not a pure numeral
    return str(total + section + num)


CN_NUM_RE = re.compile(r"[零一二三四五六七八九十百千万亿]+")


def normalize_numerals(text):
    """Replace Chinese numeral runs with Arabic digits (skip bare 十/百 ambiguity)."""
    def repl(m):
        run = m.group(0)
        if len(run) == 1 and run in "十百千万亿":
            return run
        conv = cn_to_arabic(run)
        return conv if conv.isdigit() else run

    return CN_NUM_RE.sub(repl, text)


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


def cer_norm(ref, hyp):
    r, h = normalize_numerals(ref), normalize_numerals(hyp)
    if not r:
        return None
    return edit_distance(r, h) / len(r)


if __name__ == "__main__":
    import glob
    import statistics

    print(f"{'模型':<22}{'原CER':>8}{'数字归CER':>10}{'改善':>8}")
    print("-" * 48)
    for f in sorted(glob.glob(r"D:\asr_bench\out\*.json")):
        d = json.load(open(f, encoding="utf-8"))
        if "details" not in d:
            continue
        old = d["cer_mean"]
        vals = [cer_norm(x["ref"], x["hyp"]) for x in d["details"]]
        vals = [v for v in vals if v is not None]
        new = statistics.mean(vals) * 100
        print(f"{d['model']:<22}{old:>7.2f}%{new:>9.2f}%{old-new:>7.2f}")
