"""Live Sarvam smoke test (needs SARVAM_API_KEY in .env). No audio devices:
TTS is written to a wav file, STT reads a 16 kHz mono wav file.

    python scripts/smoke_sarvam.py [--stt-wav path/to/16k_mono.wav]
"""
import argparse
import asyncio
import json
import time
import wave

from sarvamai import SarvamAI

from voice_agent.config import load_settings
from voice_agent.speech.stt import SttSession
from voice_agent.speech.tts import Tts


async def wav_chunks(path: str):
    with wave.open(path, "rb") as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1, "need 16 kHz mono wav"
        while data := w.readframes(1600):  # 100 ms
            yield data.ljust(3200, b"\x00")
            await asyncio.sleep(0.1)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stt-wav")
    ap.add_argument("--out", default="smoke_tts.wav")
    args = ap.parse_args()
    s = load_settings()

    t = time.perf_counter()
    pcm, rate = Tts(s).synth("नमस्ते, मैं परी बोल रही हूँ")
    print(f"TTS ok: {len(pcm)/rate:.1f}s audio in {1000*(time.perf_counter()-t):.0f} ms")
    with wave.open(args.out, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    print("wrote", args.out)

    if args.stt_wav:
        t = time.perf_counter()
        async for e in SttSession(s).run(wav_chunks(args.stt_wav)):
            print(f"STT +{1000*(time.perf_counter()-t):.0f} ms", e)

    t = time.perf_counter()
    r = SarvamAI(api_subscription_key=s.sarvam_api_key).chat.completions(
        model="sarvam-105b",
        messages=[{"role": "user", "content": 'Return JSON {"bill": 3000} only.'}],
        reasoning_effort=None, response_format={"type": "json_object"},
        temperature=0.2, max_tokens=300,
    )
    print(f"LLM {1000*(time.perf_counter()-t):.0f} ms:", json.dumps(r.choices[0].message.content))


asyncio.run(main())
