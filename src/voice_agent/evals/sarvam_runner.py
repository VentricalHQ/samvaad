"""Run the current third-party listener (Sarvam speech-to-text) over the scoreboard's turns and write the results file the scoreboard reads.

    python -m voice_agent.evals.sarvam_runner --manifest turns.jsonl --out sarvam.jsonl [--rate 8000]

manifest: one JSON per line {"id", "wav" (PCM16), "start" (s, optional), "end" (s, optional), "channel" (0 = left = the customer, default)}  (the same manifest scripts/suno_transcribe.py takes)
out:      one JSON per line {"id", "text", "ms", "engine": "sarvam", "audio_s"}

It sends each turn through `speech.fallback.sarvam_turn_text`, the call the agent itself makes (model, codemix mode, keyterms), so the scoreboard measures what the agent does. It needs SARVAM_API_KEY, sends the
audio to Sarvam and costs Sarvam's rate for those seconds: run it only on audio you may send there (consented and masked). `ms` is the time of that one request, network included. It is NOT comparable with the
streaming listener's time to final, and there is no first-partial number for it, so the scoreboard shows n/a for that column.
"""
import argparse
import asyncio
import json
import time
import wave

import numpy as np

RATE = 16000


def load_turn(row: dict, rate: int | None = None) -> bytes:
    """The turn's audio as PCM16 at 16 kHz (mono). `rate` 8000 squeezes it through a telephone line first, as the Suno runner does."""
    from scipy.signal import resample_poly

    with wave.open(row["wav"]) as w:
        sr, channels = w.getframerate(), w.getnchannels()
        raw = np.frombuffer(w.readframes(w.getnframes()), np.int16).reshape(-1, channels)[:, row.get("channel", 0)]
    a = raw[int(row.get("start", 0) * sr): int(row["end"] * sr) if row.get("end") else None].astype(np.float32) / 32768
    if sr != RATE:
        a = resample_poly(a, RATE, sr)
    if rate == 8000:
        a = resample_poly(resample_poly(a, 1, 2), 2, 1)
    return (np.clip(a, -1, 1) * 32767).astype(np.int16).tobytes()


async def run(rows: list[dict], settings, client=None, rate: int | None = None) -> list[dict]:
    from voice_agent.speech.fallback import sarvam_turn_text

    out = []
    for row in rows:
        pcm = load_turn(row, rate)
        t0 = time.perf_counter()
        text = await sarvam_turn_text(settings, pcm, client=client)
        out.append({"id": row["id"], "text": text or "", "ms": round((time.perf_counter() - t0) * 1000), "engine": "sarvam", "audio_s": round(len(pcm) / 2 / RATE, 2)})
    return out


def main(argv=None) -> int:
    from voice_agent.config import load_settings

    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--rate", type=int, choices=[8000, 16000], default=16000)
    args = ap.parse_args(argv)
    rows = [json.loads(line) for line in open(args.manifest, encoding="utf-8") if line.strip()]
    results = asyncio.run(run(rows, load_settings(), rate=args.rate))
    with open(args.out, "w", encoding="utf-8") as f:
        for r in results:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"{len(results)} turns -> {args.out} (engine sarvam)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
