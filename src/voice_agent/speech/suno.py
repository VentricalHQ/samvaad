"""Samvaad Suno, the voice agent's side: the listener that runs on this Mac (scripts/suno_server.py, Whisper large-v3-turbo) instead of Sarvam's STT. Same shape as SttSession:
`SunoSession(...).run(audio)` yields the same events (SpeechStarted, Partial, SpeechEnded, Final, SttError). A call chooses its listener when it starts (listener: sarvam | suno): if Suno is
not answering at that moment the call uses Sarvam's STT and says so on the record; a call never switches listener in the middle."""
import asyncio
import json
import logging
import os
from collections.abc import AsyncIterator

from voice_agent.speech.keyterms import correct_keyterms
from voice_agent.speech.stt import Final, Partial, SpeechEnded, SpeechStarted, SttError, SttEvent, load_keyterms

log = logging.getLogger(__name__)

DEFAULT_URL = "ws://127.0.0.1:8095"
SUNO_VERSION = "0.2.0"  # (what the agent assumes until the server says otherwise)
MAX_DROPS = 3
DROP_WINDOW_S = 10.0


def suno_url() -> str:
    return (os.environ.get("SUNO_URL") or DEFAULT_URL).strip()


_ready: dict = {}  # the server's last "ready" message: {model, version, engine}


def last_ready() -> dict:
    """What the Suno server said about itself when it was last probed (version 0.2.0 = IndicConformer, 0.1.0 = Whisper); {} before any probe."""
    return dict(_ready)


async def _available(url: str, timeout_s: float) -> bool:
    import websockets

    try:
        async with websockets.connect(url, open_timeout=timeout_s, max_size=2**20) as ws:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout_s))
            if msg.get("type") == "ready":
                _ready.clear()
                _ready.update({k: msg.get(k) for k in ("model", "version", "engine")})
            return msg.get("type") == "ready"
    except Exception:
        return False


def available(url: str | None = None, timeout_s: float = 1.0) -> bool:
    """Is the Suno server answering (it sends "ready" when a connection opens)? Checked when a call starts (from any thread, or from inside a running loop)."""
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=1) as pool:  # (its own loop in a thread: the caller may itself be inside a running loop, as the call-start request is)
        return pool.submit(lambda: asyncio.run(_available(url or suno_url(), timeout_s))).result()


class SunoSession:
    def __init__(self, settings, url: str | None = None, keyterms: list[str] | None = None):
        self.url = url or suno_url()
        self.silence_ms = int(getattr(settings, "stt_silence_ms", 500) or 500)
        terms = load_keyterms() if keyterms is None else keyterms
        self.prompt = ", ".join(terms)[:400] if terms else None  # whisper's initial prompt: the words it should spell the way the business does

    async def run(self, audio: AsyncIterator[bytes]) -> AsyncIterator[SttEvent]:
        import websockets

        ait = audio.__aiter__()
        queue: asyncio.Queue = asyncio.Queue(maxsize=400)

        async def pump():
            try:
                async for chunk in ait:
                    if queue.full():
                        queue.get_nowait()
                    queue.put_nowait(chunk)
            finally:
                if queue.full():
                    queue.get_nowait()
                queue.put_nowait(None)

        pump_task = asyncio.create_task(pump())
        done = False
        drops: list[float] = []
        loop = asyncio.get_running_loop()
        try:
            while True:
                error = None
                try:
                    async with websockets.connect(self.url, max_size=2**22, open_timeout=3) as ws:
                        await ws.recv()  # ready
                        await ws.send(json.dumps({"type": "start", "silence_ms": self.silence_ms, "language": "hi", "prompt": self.prompt}))

                        async def send():
                            nonlocal done
                            while True:
                                chunk = await queue.get()
                                if chunk is None:
                                    done = True
                                    queue.put_nowait(None)
                                    await ws.send(json.dumps({"type": "end"}))
                                    return
                                await ws.send(chunk)

                        sender = asyncio.create_task(send())
                        try:
                            async for raw in ws:
                                m = json.loads(raw)
                                ev = m.get("event")
                                if ev == "speech_start":
                                    yield SpeechStarted()
                                elif ev == "speech_end":
                                    yield SpeechEnded()
                                elif ev == "partial":
                                    yield Partial(m.get("text", ""))
                                elif ev == "final":
                                    text, changes = correct_keyterms(m.get("text", ""))  # (close misses of a DISCOM, the company or a city are put right; every change is logged on the turn)
                                    yield Final(text, m.get("confidence"), changes or None)
                                elif ev == "error":
                                    yield SttError(m.get("message", "suno error"), fatal=False)
                        finally:
                            sender.cancel()
                except Exception as exc:
                    error = str(exc) or type(exc).__name__
                    log.warning("suno connection error: %r", exc)
                if done or pump_task.done() and queue.empty():
                    return
                now = loop.time()
                drops = [t for t in drops if now - t < DROP_WINDOW_S] + [now]
                if len(drops) > MAX_DROPS:  # never a switch to Sarvam in the middle of a call: the call ends with a technical issue
                    yield SttError(error or "suno connection dropped repeatedly", fatal=True)
                    return
                yield SttError("suno connection dropped, reconnecting", fatal=False)
                await asyncio.sleep(0.3 * len(drops))
        finally:
            pump_task.cancel()
