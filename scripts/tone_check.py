"""Compare groups of WAV files for loudness and pitch (no TTS call, numpy only): `python scripts/tone_check.py "recorded=/data/assets/lines/ritu_hi_customer_warm/*.wav" "cache=/data/assets/lines/cache/ritu_hi_customer_warm/*.wav"`.
Per group: RMS over voiced frames (dBFS: median, p10, p90) and median F0 (autocorrelation, 70-400 Hz). A group more than 3 dB away from the recorded lines is a jump."""
import glob
import statistics as st
import sys
import wave

import numpy as np


def load(path):
    with wave.open(path) as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float64) / 32768, w.getframerate()


def rms_db(x):
    fr = x[: len(x) // 480 * 480].reshape(-1, 480)
    r = np.sqrt((fr ** 2).mean(1))
    v = r[r > 10 ** (-45 / 20)]
    return 20 * np.log10(np.sqrt((v ** 2).mean())) if len(v) else None


def f0(x, sr):
    out = []
    for i in range(0, len(x) - int(.04 * sr), int(.02 * sr)):
        s = x[i:i + int(.04 * sr)]
        if np.sqrt((s ** 2).mean()) < 10 ** (-40 / 20):
            continue
        s = s - s.mean()
        ac = np.correlate(s, s, "full")[len(s) - 1:]
        lo, hi = int(sr / 400), int(sr / 70)
        if hi >= len(ac):
            continue
        k = lo + int(np.argmax(ac[lo:hi]))
        if ac[k] > 0.3 * ac[0]:
            out.append(sr / k)
    return st.median(out) if out else None


def main(args):
    base = None
    for arg in args:
        name, pattern = arg.split("=", 1)
        paths = sorted(glob.glob(pattern))
        if not paths:
            print(f"{name}: no files")
            continue
        r, f = [], []
        for p in paths:
            x, sr = load(p)
            if (d := rms_db(x)) is not None:
                r.append(d)
            if (h := f0(x, sr)):
                f.append(h)
        med = st.median(r)
        base = med if base is None else base
        print(f"{name:30} n={len(paths):4} RMS {med:6.1f} dBFS (p10 {np.percentile(r, 10):6.1f}, p90 {np.percentile(r, 90):6.1f}) F0 {st.median(f):6.1f} Hz  vs first group {med - base:+.1f} dB" + ("  <-- JUMP" if abs(med - base) > 3 else ""))


if __name__ == "__main__":
    main(sys.argv[1:])
