"""Run Samvaad Suno's listener over audio files, offline, for evaluation (platform-de's "indicconformer" column; ₹0, local; the audio never leaves this machine).

    .venv-suno/bin/python scripts/suno_transcribe.py --engine indic --manifest turns.jsonl --out suno_indic.jsonl [--rate 8000]

manifest: one JSON per line {"id": ..., "wav": path[, "start": seconds, "end": seconds, "channel": 0]}  (wav: PCM16; channel 0 = left = the customer in our call recordings)
out:      one JSON per line {"id", "text_raw", "text", "ms", "confidence": {mean, min, tokens}, "engine", "version", "audio_s"}
          text_raw = the model's own words; text = after Suno's clean-up (digits, loanwords, no stray अः), the one the agent would use.
Latency is the engine's time for the utterance (the endpoint wait is the same for every engine). --engine whisper runs Whisper large-v3-turbo (suno 0.1.0) the same way.
"""
import argparse
import json
import os
import sys
import time
import wave

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", choices=["indic", "whisper"], default="indic")
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--rate", type=int, default=16000, help="simulate a phone line: band-limit to 8000 and back (0 = as recorded)")
    args = ap.parse_args()
    os.environ["SUNO_ENGINE"] = args.engine
    sys.path.insert(0, HERE)
    import suno_server as srv  # noqa: PLC0415
    from scipy.signal import resample_poly  # noqa: PLC0415

    rows = [json.loads(line) for line in open(args.manifest, encoding="utf-8") if line.strip()]
    srv.transcribe(np.zeros(16000, np.float32), None, "hi")  # warm (the first call loads the model)
    with open(args.out, "w", encoding="utf-8") as out:
        for r in rows:
            w = wave.open(r["wav"])
            raw = np.frombuffer(w.readframes(w.getnframes()), np.int16).reshape(-1, w.getnchannels())[:, r.get("channel", 0)]
            sr = w.getframerate()
            a = raw[int(r.get("start", 0) * sr): int(r["end"] * sr) if r.get("end") else None].astype(np.float32) / 32768
            if sr != 16000:
                a = resample_poly(a, 16000, sr)
            if args.rate == 8000:
                a = resample_poly(resample_poly(a, 1, 2), 2, 1)
            if args.engine == "indic":
                text, ms, conf = srv.transcribe(a, None, "hi")  # (cleaned text, time, confidence)
                raw_text = srv._indic_model.recognize(a.astype(np.float32), sample_rate=16000)
            else:
                text, ms, conf = srv.transcribe(a, None, "hi")
                raw_text = text
            out.write(json.dumps({"id": r["id"], "text_raw": raw_text, "text": text, "ms": round(ms), "confidence": conf, "engine": args.engine, "version": srv.VERSION, "audio_s": round(len(a) / 16000, 2)}, ensure_ascii=False) + "\n")
    print(f"{len(rows)} turns -> {args.out} (engine {args.engine}, suno {srv.VERSION})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
