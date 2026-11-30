"""Samvaad Suno: the listener of the voice agent, on this Mac (TECH-91). A streaming speech-to-text server around Whisper large-v3-turbo (mlx-whisper, Apple GPU): ₹0, and the
customer's audio never leaves the laptop. Run it with scripts/suno_serve.sh (its own venv: .venv-suno); the voice agent (voice_agent/speech/suno.py) connects to ws://127.0.0.1:8095.

Protocol (one websocket per call; audio is PCM16 mono 16 kHz, like the Sarvam stream):
    server -> client  {"type": "ready", "model": ..., "version": "0.1.0"}                     right after connecting (the agent's availability check)
    client -> server  {"type": "start", "silence_ms": 500, "language": "hi", "prompt": "..."}   optional, first
    client -> server  binary audio chunks;  {"type": "end"}  at the end of the call
    server -> client  {"event": "speech_start"} {"event": "partial", "text"} {"event": "speech_end"} {"event": "final", "text", "ms", "audio_s"} {"event": "error", "message"}

Endpointing is an energy VAD with an adaptive noise floor: speech starts after 120 ms of loud frames, and ends after `silence_ms` (default 500, as the Sarvam stream) of quiet ones. A partial is
a re-transcription of the utterance so far (after the first 2 s, every ~1.5 s, skipped while the GPU is busy or once the utterance has ended); the final is one transcription of the whole utterance. Whisper runs one job at a time.
"""
import argparse
import asyncio
import json
import os
import re
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor

import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import suno_text  # noqa: E402  (the text clean-up, next to this file)

ENGINE = os.environ.get("SUNO_ENGINE", "indic")  # "indic" (IndicConformer, the base of suno 0.2.0, CPU) or "whisper" (Whisper large-v3-turbo, suno 0.1.0, Apple GPU): the server flag, for comparison
MODELS = {"indic": "OpenVoiceOS/ai4bharat-indicconformer-hi-onnx", "whisper": os.environ.get("SUNO_MODEL", "mlx-community/whisper-large-v3-turbo")}
VERSIONS = {"indic": "0.2.0", "whisper": "0.1.0"}
MODEL = MODELS[ENGINE]
VERSION = VERSIONS[ENGINE]
RATE = 16000
FRAME = RATE // 50  # 20 ms
START_FRAMES = 6  # 120 ms of loud frames starts an utterance
MIN_VOICED_S = 0.25  # a shorter burst is noise: no final
PREROLL_FRAMES = 15  # 300 ms kept from before the speech start
TENTATIVE_FRAMES = 8  # 160 ms of quiet after speech: start the final decode now, before the 500 ms endpoint is confirmed (a decode takes ~1 s; the endpoint wait is pure silence)
KEEP_TAIL_S = 0.2  # of the closing silence, kept in the audio
PARTIAL_WINDOW_S = float(os.environ.get("SUNO_PARTIAL_WINDOW_S", "8"))  # partials decode the LAST 8 s of a long turn, not all of it: the cost stays flat on a 10-30 s monologue (the final still decodes it all)
PARTIAL_FIRST_S = 2.0 if ENGINE == "whisper" else float(os.environ.get("SUNO_PARTIAL_FIRST_S", "0.5"))  # whisper: no partial for a short utterance: it would only make its final wait behind it (a turn is usually shorter than this)
PARTIAL_EVERY_S = 1.5 if ENGINE == "whisper" else float(os.environ.get("SUNO_PARTIAL_EVERY_S", "0.3"))  # (IndicConformer re-decodes the growing buffer in ~0.1 s, so partials are cheap)
MIN_RMS = 120.0
NOISE_MULT = 3.0
NO_SPEECH_DROP = 0.6  # whisper's own "this is not speech" probability, averaged over the segments

_pool = ThreadPoolExecutor(max_workers=1)  # one Whisper job at a time on the GPU
_busy = False


def collapse_loops(text: str) -> str:
    """Whisper on noise can loop on one word ("उजाओ उजाओ उजाओ ..."): three or more repeats in a row become one."""
    return re.sub(r"(\S+)(?:\s+\1){2,}", r"\1", text)


_indic_model = _indic_model_ts = None


def transcribe_indic(audio: np.ndarray) -> tuple[str, float, dict | None]:
    """IndicConformer (onnx-asr, the Hindi hybrid model's CTC head) on the CPU: ~0.1 s for a short utterance, no hallucination on noise; then the text clean-up (suno_text)."""
    global _indic_model, _indic_model_ts
    t0 = time.perf_counter()
    if _indic_model is None:
        import onnx_asr

        _indic_model = onnx_asr.load_model(MODELS["indic"], quantization=None, providers=["CPUExecutionProvider"])  # (CoreML is slower for this model)
        _indic_model_ts = _indic_model.with_timestamps()  # the same model, with per-token log-probabilities
    result = _indic_model_ts.recognize(audio.astype(np.float32), sample_rate=RATE)
    lp = np.asarray(result.logprobs if result.logprobs is not None else [], dtype=np.float64)
    conf = {"mean": round(float(np.exp(lp.mean())), 3), "min": round(float(np.exp(lp.min())), 3), "tokens": int(len(lp))} if len(lp) else None  # CTC: the geometric mean and the weakest token's probability
    return suno_text.clean(result.text), 1000 * (time.perf_counter() - t0), conf


def transcribe(audio: np.ndarray, prompt: str | None, language: str, wanted=None) -> tuple[str | None, float, dict | None]:
    """(text, ms, confidence) of one utterance (float32 mono 16 kHz); (None, 0) when `wanted()` says, as the job's turn comes, that nobody needs it any more (a partial of an utterance that has ended)."""
    if wanted is not None and not wanted():
        return None, 0.0, None
    if ENGINE == "indic":
        return transcribe_indic(audio)
    import mlx_whisper

    t0 = time.perf_counter()
    r = mlx_whisper.transcribe(audio, path_or_hf_repo=MODEL, language=language, fp16=True, temperature=(0.0, 0.2), condition_on_previous_text=False,
                               compression_ratio_threshold=2.0, initial_prompt=prompt or None, verbose=None, sample_len=128)  # (a repeated-word loop is retried hotter, and capped)
    segs = r.get("segments") or []
    if segs and float(np.mean([s.get("no_speech_prob", 0.0) for s in segs])) > NO_SPEECH_DROP:
        text = ""  # whisper invents "Thank you" on noise
    else:
        text = collapse_loops((r.get("text") or "").strip())
    return text, 1000 * (time.perf_counter() - t0), None  # (no confidence from Whisper)


async def run_whisper(audio: np.ndarray, prompt: str | None, language: str, wanted=None) -> tuple[str | None, float, dict | None]:
    global _busy
    _busy = True
    try:
        return await asyncio.get_running_loop().run_in_executor(_pool, transcribe, audio, prompt, language, wanted)
    finally:
        _busy = False


def upsample_8k(data: bytes, prev: int) -> tuple[bytes, int]:
    """8 kHz PCM16 -> 16 kHz by linear interpolation (each new sample is the mean of its neighbours); `prev` is the last sample of the previous chunk, returned for the next."""
    x = np.frombuffer(data, dtype=np.int16).astype(np.int32)
    if len(x) == 0:
        return b"", prev
    before = np.concatenate([[prev], x[:-1]])
    out = np.empty(2 * len(x), dtype=np.int16)
    out[0::2] = ((before + x) // 2).astype(np.int16)
    out[1::2] = x.astype(np.int16)
    return out.tobytes(), int(x[-1])


class Listener:
    """One call's endpointing state."""

    def __init__(self, silence_ms: int = 500):
        self.silence_frames = max(1, silence_ms // 20)
        self.floor = deque(maxlen=150)
        self.buf = bytearray()
        self.pre = deque(maxlen=PREROLL_FRAMES)
        self.loud = 0
        self.quiet = 0
        self.speaking = False
        self.utt: list[np.ndarray] = []
        self.voiced = 0
        self.last_partial = 0.0
        self.resumed = False  # speech came back after the tentative event: its decode is stale

    def feed(self, data: bytes):
        """Yield ("start",), ("tentative", audio), ("partial_due",), ("end", audio, tentative_still_good) as the audio comes in."""
        self.buf += data
        n = FRAME * 2
        while len(self.buf) >= n:
            frame = np.frombuffer(bytes(self.buf[:n]), dtype=np.int16)
            del self.buf[:n]
            rms = float(np.sqrt(np.mean(frame.astype(np.float32) ** 2)))
            self.floor.append(rms)
            threshold = max(MIN_RMS, NOISE_MULT * float(np.percentile(self.floor, 20)))
            loud = rms > threshold
            if not self.speaking:
                self.pre.append(frame)
                self.loud = self.loud + 1 if loud else 0
                if self.loud >= START_FRAMES:
                    self.speaking, self.quiet, self.voiced = True, 0, self.loud
                    self.utt = list(self.pre)
                    self.last_partial = time.perf_counter() + PARTIAL_FIRST_S - PARTIAL_EVERY_S
                    yield ("start",)
                continue
            self.utt.append(frame)
            if loud:
                self.quiet, self.voiced = 0, self.voiced + 1
                self.resumed = True
            else:
                self.quiet += 1
            if self.quiet == TENTATIVE_FRAMES and self.voiced / 50 >= MIN_VOICED_S and self.quiet < self.silence_frames:
                self.resumed = False
                yield ("tentative", np.concatenate(self.utt).astype(np.float32) / 32768)
            if self.quiet >= self.silence_frames:
                keep = len(self.utt) - self.quiet + int(KEEP_TAIL_S * 50)
                audio = np.concatenate(self.utt[:max(keep, 1)]).astype(np.float32) / 32768
                voiced_s, self.speaking, self.utt, self.loud = self.voiced / 50, False, [], 0
                self.pre.clear()
                yield ("end", audio if voiced_s >= MIN_VOICED_S else None, not self.resumed)  # (the last item: the tentative decode, if any, is still good)
            elif time.perf_counter() - self.last_partial >= PARTIAL_EVERY_S:
                self.last_partial = time.perf_counter()
                yield ("partial_due",)

    def so_far(self, window_s: float | None = None) -> np.ndarray:
        """The utterance so far; with `window_s` only its last seconds (a partial of a long turn must cost the same at 10 s as at 30 s)."""
        frames = self.utt[-int(window_s * 50):] if window_s else self.utt
        return np.concatenate(frames).astype(np.float32) / 32768 if frames else np.zeros(0, np.float32)

    def flush(self):
        """The call ended mid-speech: the utterance so far."""
        if self.speaking and self.voiced / 50 >= MIN_VOICED_S:
            audio = self.so_far()
            self.speaking, self.utt = False, []
            return audio
        return None


async def handle(ws) -> None:
    await ws.send(json.dumps({"type": "ready", "model": MODEL, "version": VERSION, "engine": ENGINE}))
    listener, prompt, language, src_rate, carry = Listener(), None, "hi", RATE, [0]
    pending: set[asyncio.Task] = set()
    spec: dict = {"task": None, "alive": False}  # the tentative decode of the utterance that may be ending

    async def send(obj: dict) -> None:
        try:
            await ws.send(json.dumps(obj, ensure_ascii=False))
        except Exception:
            pass

    async def final(audio: np.ndarray) -> None:
        text, ms, conf = await run_whisper(audio, prompt, language)
        await send({"event": "final", "text": text, "ms": round(ms), "audio_s": round(len(audio) / RATE, 2), "confidence": conf})

    async def final_from(task: asyncio.Task, audio_s: float) -> None:
        text, ms, conf = await task
        await send({"event": "final", "text": text or "", "ms": round(ms), "audio_s": audio_s, "tentative": True, "confidence": conf})

    async def partial() -> None:
        if _busy:
            return  # the GPU is on another job: a partial is optional
        audio = listener.so_far(PARTIAL_WINDOW_S)
        text, ms, _ = await run_whisper(audio, prompt, language, wanted=lambda: listener.speaking)
        if text and listener.speaking:
            await send({"event": "partial", "text": text, "ms": round(ms), "audio_s": round(len(audio) / RATE, 2), "windowed": len(listener.utt) / 50 > PARTIAL_WINDOW_S})

    try:
        async for msg in ws:
            if isinstance(msg, str):
                m = json.loads(msg)
                if m.get("type") == "start":
                    listener = Listener(int(m.get("silence_ms") or 500))
                    prompt, language = m.get("prompt") or None, m.get("language") or "hi"
                    src_rate = int(m.get("rate") or RATE)  # 16000 (the default) or 8000 (a phone line): 8 kHz audio is upsampled here, the rest of the server is 16 kHz
                elif m.get("type") == "end":
                    audio = listener.flush()
                    if audio is not None:
                        await final(audio)
                    break
                continue
            if src_rate == 8000:
                msg, carry[0] = upsample_8k(msg, carry[0])
            for ev in listener.feed(msg):
                if ev[0] == "start":
                    spec["alive"] = False
                    await send({"event": "speech_start"})
                elif ev[0] == "tentative":
                    spec["alive"] = True
                    spec["task"] = asyncio.create_task(run_whisper(ev[1], prompt, language, wanted=lambda: spec["alive"]))
                    spec["audio_s"] = round(len(ev[1]) / RATE, 2)
                elif ev[0] == "partial_due":
                    t = asyncio.create_task(partial())
                    pending.add(t)
                    t.add_done_callback(pending.discard)
                else:
                    await send({"event": "speech_end"})
                    if ev[1] is not None and ev[2] and spec["alive"] and spec["task"] is not None:
                        t = asyncio.create_task(final_from(spec["task"], spec["audio_s"]))
                        pending.add(t)
                        t.add_done_callback(pending.discard)
                    elif ev[1] is not None:
                        spec["alive"] = False  # (a decode that has not started yet is dropped)
                        t = asyncio.create_task(final(ev[1]))
                        pending.add(t)
                        t.add_done_callback(pending.discard)
    finally:
        if pending:
            await asyncio.wait(pending, timeout=10)


async def main(host: str, port: int) -> None:
    import websockets

    print(f"warming up {ENGINE} (the first call loads the model) ...", flush=True)
    t0 = time.perf_counter()
    t = np.arange(RATE * 3) / RATE  # a speech-like signal (a voiced buzz with a syllable rhythm): silence takes whisper's no-speech shortcut and warms nothing
    buzz = sum(np.sin(2 * np.pi * 140 * k * t) / k for k in range(1, 9)) * (np.sin(2 * np.pi * 3.5 * t) ** 2) * 0.1
    for _ in range(3):
        await run_whisper(buzz.astype(np.float32), None, "hi")
    print(f"warm in {time.perf_counter() - t0:.1f} s; listening on ws://{host}:{port}", flush=True)
    async with websockets.serve(handle, host, port, max_size=2**22):
        await asyncio.Future()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", choices=["indic", "whisper"], help="indic (default; IndicConformer, suno 0.2.0) or whisper (Whisper large-v3-turbo, suno 0.1.0); SUNO_ENGINE also sets it")
    ap.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8095")))
    args = ap.parse_args()
    if args.engine and args.engine != ENGINE:  # the engine fixes the module's constants (partial timing, model, version): start again with SUNO_ENGINE set
        os.environ["SUNO_ENGINE"] = args.engine
        os.execv(sys.executable, [sys.executable, os.path.abspath(__file__), *sys.argv[1:]])
    asyncio.run(main(args.host, args.port))
