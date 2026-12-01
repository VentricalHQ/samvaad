"""Labs (ITT-109): try one model at a time, or several side by side, without touching a call.

    GET  /api/labs          the labs, and which engines of each can answer right now
    POST /api/labs/listen   multipart: file (a PCM16 WAV), engines (comma list), channel, start, end, allow_paid

Nothing here writes to a call record, the training corpus, the model registry or the script: a lab only reads and runs. A listener that costs money (Sarvam) is
refused unless the request says allow_paid, and refused outright above the rupee cap, before any audio is sent.
"""
import asyncio
import io
import json
import os
import time
import wave
from collections.abc import Awaitable, Callable

import numpy as np
from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from voice_agent.evals.sarvam_runner import INR_PER_MIN

RATE = 16000
MAX_AUDIO_S = 60.0  # one lab run is one short clip, not a call
MAX_UPLOAD_BYTES = 12_000_000
ENGINE_TIMEOUT_S = 45.0
DEFAULT_MAX_INR = 5.0

Engine = Callable[[bytes], Awaitable[dict]]  # PCM16 16 kHz mono -> {"text", "final_ms", ...}


def decode_wav(data: bytes, channel: int = 0, start: float = 0.0, end: float | None = None) -> bytes:
    """A PCM16 WAV as PCM16 16 kHz mono bytes, one channel, optionally cut to [start, end] seconds. Raises ValueError for anything else."""
    from scipy.signal import resample_poly

    try:
        with wave.open(io.BytesIO(data)) as w:
            sr, channels, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
            frames = w.readframes(w.getnframes())
    except (wave.Error, EOFError) as exc:
        raise ValueError("not a readable WAV file") from exc
    if width != 2:
        raise ValueError("the WAV must be 16-bit PCM")
    if not 0 <= channel < channels:
        raise ValueError(f"channel {channel} does not exist: the file has {channels}")
    a = np.frombuffer(frames, np.int16).reshape(-1, channels)[:, channel].astype(np.float32) / 32768
    a = a[int(max(start, 0) * sr): int(end * sr) if end else None]
    if sr != RATE:
        a = resample_poly(a, RATE, sr)
    return (np.clip(a, -1, 1) * 32767).astype(np.int16).tobytes()


def suno_engine(settings, url: str | None = None) -> Engine:
    """A listener that speaks Suno's WebSocket protocol (Suno itself, or another engine such as Whisper behind the same server)."""

    async def run(pcm: bytes) -> dict:
        from voice_agent.speech.stt import Final, Partial, SttError
        from voice_agent.speech.suno import SunoSession

        async def audio():
            step = RATE * 2 // 5  # 200 ms chunks, sent as fast as the server takes them: the times below are the engine's, not real time
            for i in range(0, len(pcm), step):
                yield pcm[i: i + step]

        t0 = time.perf_counter()
        ms = lambda: round((time.perf_counter() - t0) * 1000)  # noqa: E731
        partials: list[str] = []
        finals: list[str] = []
        conf: list[dict] = []
        first = last = None
        errors: list[str] = []
        async for ev in SunoSession(settings, url=url).run(audio()):
            if isinstance(ev, Partial):
                partials.append(ev.text)
                first = ms() if first is None else first
            elif isinstance(ev, Final):
                finals.append(ev.text)
                last = ms()
                if ev.confidence:
                    conf.append(ev.confidence)
            elif isinstance(ev, SttError):
                errors.append(ev.message)
                if ev.fatal:
                    break
        if errors and not finals:
            raise RuntimeError(errors[-1])
        out = {"text": " ".join(t for t in finals if t).strip(), "partials": partials[-12:], "first_partial_ms": first, "final_ms": last}
        if conf:
            out["confidence"] = {"mean": round(sum(c.get("mean", 0) for c in conf) / len(conf), 3), "min": round(min(c.get("min", 0) for c in conf), 3)}
        return out

    return run


def sarvam_engine(settings, text_fn=None) -> Engine:
    """Sarvam's speech-to-text, the call the agent itself makes. The time is one request, network included: it is not comparable with a streaming listener's."""

    async def run(pcm: bytes) -> dict:
        fn = text_fn
        if fn is None:
            from voice_agent.speech.fallback import sarvam_turn_text as fn  # noqa: PLC0415
        t0 = time.perf_counter()
        text = await fn(settings, pcm)
        return {"text": text or "", "partials": [], "first_partial_ms": None, "final_ms": round((time.perf_counter() - t0) * 1000)}

    return run


def default_listeners(settings) -> tuple[dict[str, tuple[str, Engine]], set[str], dict[str, str | None]]:
    """({engine id: (label, engine)}, the ids that cost money, {engine id: websocket url or None}). LABS_LISTEN_URLS adds more Suno-protocol servers, e.g. {"whisper": "ws://127.0.0.1:8096"}."""
    from voice_agent.speech.suno import suno_url

    listeners: dict[str, tuple[str, Engine]] = {"suno": ("Samvaad Suno", suno_engine(settings))}
    urls: dict[str, str | None] = {"suno": suno_url()}
    try:
        extra = json.loads(os.environ.get("LABS_LISTEN_URLS") or "{}")
    except ValueError:
        extra = {}
    for name, url in (extra.items() if isinstance(extra, dict) else []):
        if isinstance(name, str) and isinstance(url, str) and name not in ("suno", "sarvam"):
            listeners[name] = (name.capitalize(), suno_engine(settings, url))
            urls[name] = url
    listeners["sarvam"] = ("Sarvam", sarvam_engine(settings))
    urls["sarvam"] = None
    return listeners, {"sarvam"}, urls


def create_router(settings, listeners=None, paid=None, urls=None, max_inr: float | None = None, reachable=None) -> APIRouter:
    """`listeners` {id: (label, engine)}, `paid` the ids that cost money, `urls` {id: websocket url or None}; `reachable(url)` is an async check. All default from `settings` and the environment."""
    if listeners is None:
        listeners, paid_default, urls_default = default_listeners(settings)
        paid = paid_default if paid is None else paid
        urls = urls_default if urls is None else urls
    paid = set(paid or ())
    urls = urls or {}
    cap = max_inr if max_inr is not None else float(os.environ.get("LABS_MAX_INR") or DEFAULT_MAX_INR)
    router = APIRouter(prefix="/api/labs")

    async def is_up(engine_id: str) -> bool:
        url = urls.get(engine_id)
        if engine_id in paid:
            return bool(getattr(settings, "sarvam_api_key", ""))
        if url is None:
            return True
        check = reachable
        if check is None:
            from voice_agent.speech.suno import _available as check  # noqa: PLC0415
        try:
            return bool(await check(url, 1.0))
        except Exception:  # noqa: BLE001
            return False

    @router.get("")
    async def listing():
        up = await asyncio.gather(*(is_up(i) for i in listeners))
        engines = [{"id": i, "label": listeners[i][0], "available": ok, "paid": i in paid} for i, ok in zip(listeners, up)]
        return {"max_inr": cap, "labs": [
            {"id": "listen", "title": "Listen", "component": "Samvaad Suno", "status": "ready", "engines": engines},
            {"id": "understand", "title": "Understand", "component": "Samvaad Samjho", "status": "planned"},
            {"id": "choose", "title": "Choose", "component": "Samvaad Chuno", "status": "planned"},
            {"id": "write", "title": "Write", "component": "Samvaad Likho", "status": "planned"},
            {"id": "speak", "title": "Speak", "component": "Samvaad Bolo", "status": "planned"},
            {"id": "pipeline", "title": "Pipeline", "component": "All", "status": "planned"},
        ]}

    @router.post("/listen")
    async def listen(file: UploadFile = File(...), engines: str = Form(...), channel: int = Form(0), start: float = Form(0.0),
                     end: float | None = Form(None), allow_paid: bool = Form(False)):
        ids = [e.strip() for e in engines.split(",") if e.strip()]
        if not ids:
            raise HTTPException(422, "pick at least one engine")
        unknown = [i for i in ids if i not in listeners]
        if unknown:
            raise HTTPException(422, f"unknown engine: {', '.join(unknown)}")
        raw = await file.read(MAX_UPLOAD_BYTES + 1)
        if len(raw) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "the file is too large for a lab run")
        try:
            pcm = decode_wav(raw, channel, start, end)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        audio_s = len(pcm) / 2 / RATE
        if audio_s < 0.2:
            raise HTTPException(422, "the clip is empty")
        if audio_s > MAX_AUDIO_S:
            raise HTTPException(422, f"the clip is {audio_s:.0f} s; a lab run takes at most {MAX_AUDIO_S:.0f} s")
        cost = round(audio_s / 60 * INR_PER_MIN, 2) if any(i in paid for i in ids) else 0.0
        if cost > cap:
            raise HTTPException(422, f"this run would cost about Rs {cost:.2f}, over the Rs {cap:g} cap: nothing was sent")
        if cost and not allow_paid:
            raise HTTPException(409, f"this run costs about Rs {cost:.2f} (Sarvam): send allow_paid to confirm")

        async def one(engine_id: str) -> dict:
            label, engine = listeners[engine_id]
            base = {"engine": engine_id, "label": label, "paid": engine_id in paid}
            try:
                out = await asyncio.wait_for(engine(pcm), ENGINE_TIMEOUT_S)
                return {**base, "ok": True, **out}
            except Exception as exc:  # noqa: BLE001 (one engine failing must not hide the others)
                return {**base, "ok": False, "error": str(exc) or type(exc).__name__}

        results = await asyncio.gather(*(one(i) for i in ids))
        return {"audio_s": round(audio_s, 2), "cost_inr": cost, "results": results}

    return router
