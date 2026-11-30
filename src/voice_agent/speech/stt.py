import asyncio
import base64
import json
import logging
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass

import yaml
from sarvamai import AsyncSarvamAI
from sarvamai.types import RealtimeAudioInput, RealtimeEnd

from voice_agent.config import Settings

log = logging.getLogger(__name__)

# VAD tuning: stricter than the server default so background noise is not heard as speech.
# Env overrides (Track A may later move these into Settings, which then take precedence).
DEFAULT_VAD_THRESHOLD = 0.6  # 0.0-1.0, higher = needs louder/clearer speech
DEFAULT_MIN_SPEECH_MS = 250

# keyterms limits from the SDK docs (saaras:v4 only): a JSON array of up to 50 terms, 64 characters each.
MAX_KEYTERMS = 50
MAX_KEYTERM_CHARS = 64
STT_MODEL = "saaras:v4"  # the documented default; keyterms are only supported on it


def load_keyterms(path=None) -> list[str]:
    """Domain vocabulary for biasing recognition. Missing or broken file means no keyterms, not a failure."""
    from voice_agent.lines import vocabulary_path

    path = path or vocabulary_path()
    try:
        data = yaml.safe_load(open(path, encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        log.warning("no STT vocabulary (%s): %s", path, exc)
        return []
    terms: list[str] = []
    for group in data.values():
        for term in group if isinstance(group, list) else []:
            term = str(term).strip()
            if not term or term in terms:
                continue
            if len(term) > MAX_KEYTERM_CHARS:
                log.warning("keyterm too long, skipped: %r", term)
                continue
            terms.append(term)
    if len(terms) > MAX_KEYTERMS:
        log.warning("%d keyterms, using the first %d", len(terms), MAX_KEYTERMS)
        terms = terms[:MAX_KEYTERMS]
    return terms


# Reconnecting: the server (or the network) may drop the socket during a call. Up to MAX_DROPS drops inside
# DROP_WINDOW_S are survived with a short backoff; only a connection that keeps failing ends the call. (Before, ANY
# second drop in the whole call was fatal, and a call could end as a "technical issue" after one blip.)
MAX_DROPS = 3
PUMP_QUEUE_CHUNKS = 30  # about 3 s of audio kept while a connection is being re-established
DROP_WINDOW_S = 60.0
RECONNECT_BACKOFF_S = 0.3

# After we send "end" the server finalises but (observed live) may keep the socket open;
# stop waiting for it after this long.
END_GRACE_S = 2.0


@dataclass
class SpeechStarted:
    pass


@dataclass
class SpeechEnded:
    pass


@dataclass
class Partial:
    text: str


@dataclass
class Final:
    text: str
    confidence: dict | None = None  # Suno only: {mean, min, tokens}: the CTC probabilities (geometric mean over the tokens, the weakest token); Sarvam gives none
    corrections: list | None = None  # Suno only: the keyterm corrections made to the text [{from, to, score, kind}] (speech/keyterms.py)


@dataclass
class SttError:
    message: str
    fatal: bool


SttEvent = SpeechStarted | SpeechEnded | Partial | Final | SttError


_END = object()


async def _next(it):
    try:
        return await it.__anext__()
    except StopAsyncIteration:
        return _END


def _map(msg) -> SttEvent | None:
    ev = getattr(msg, "event", None)
    if ev == "vad.speech_start":
        return SpeechStarted()
    if ev == "vad.speech_end":
        return SpeechEnded()
    if ev == "transcript.partial":
        return Partial(msg.text)
    if ev == "transcript.final":
        return Final(msg.text)
    if ev == "error":
        return SttError(msg.message, bool(msg.is_fatal))
    return None


class SttSession:
    def __init__(self, settings: Settings, client=None, keyterms: list[str] | None = None):
        self.settings = settings
        self.keyterms = load_keyterms() if keyterms is None else keyterms
        self.client = client or AsyncSarvamAI(api_subscription_key=settings.sarvam_api_key)

    def _vad(self) -> tuple[str, str]:
        threshold = getattr(self.settings, "stt_vad_threshold", None)
        if threshold is None:
            threshold = float(os.environ.get("STT_VAD_THRESHOLD") or DEFAULT_VAD_THRESHOLD)
        min_ms = getattr(self.settings, "stt_min_speech_ms", None)
        if min_ms is None:
            min_ms = int(os.environ.get("STT_MIN_SPEECH_MS") or DEFAULT_MIN_SPEECH_MS)
        return str(threshold), str(min_ms)

    def _connect(self):
        threshold, min_ms = self._vad()
        extra = {}
        if self.keyterms:  # JSON-encoded array, saaras:v4 only; `prompt` stays unset (docs: final transcript only)
            extra = {"model": STT_MODEL, "keyterms": json.dumps(self.keyterms, ensure_ascii=False)}
        return self.client.speech_to_text_realtime_streaming.connect(
            language_code="hi-IN",
            mode="codemix",
            sample_rate="16000",
            encoding="linear16",
            endpointing="vad",
            silence_duration_ms=str(self.settings.stt_silence_ms),
            threshold=threshold,
            min_speech_duration_ms=min_ms,
            **extra,
            stream_type="fast",
        )

    async def run(self, audio: AsyncIterator[bytes]) -> AsyncIterator[SttEvent]:
        """Yield STT events for `audio`. Reconnects after a drop (see MAX_DROPS)."""
        audio_done = False
        drops: list[float] = []
        ait = audio.__aiter__()
        # One pump reads the mic for the whole call; each connection's sender reads from the queue. A sender that is
        # cancelled by a dropped connection must NOT cancel the mic iterator (an async generator dies when a
        # CancelledError is thrown into it, and the next connection would then see "no more audio").
        queue: asyncio.Queue = asyncio.Queue(maxsize=PUMP_QUEUE_CHUNKS)

        async def pump():
            try:
                async for chunk in ait:
                    if queue.full():
                        queue.get_nowait()  # an outage: drop the oldest audio rather than replay it all later
                    queue.put_nowait(chunk)
            finally:
                if queue.full():
                    queue.get_nowait()
                queue.put_nowait(None)  # end of audio

        pump_task = asyncio.create_task(pump())

        async def send(ws):
            nonlocal audio_done
            while True:
                chunk = await queue.get()
                if chunk is None:
                    audio_done = True
                    queue.put_nowait(None)  # keep the marker, in case this connection drops before it is used
                    await ws.send_realtime_end(RealtimeEnd())
                    return
                await ws.send_realtime_audio_input(RealtimeAudioInput(audio=base64.b64encode(chunk).decode()))

        try:
            while True:
                fatal = False
                try:
                    async with self._connect() as ws:
                        sender = asyncio.create_task(send(ws))
                        nxt = None
                        try:
                            incoming = ws.__aiter__()
                            deadline = None
                            while True:
                                if nxt is None:
                                    nxt = asyncio.ensure_future(_next(incoming))
                                try:
                                    msg = await asyncio.wait_for(asyncio.shield(nxt), 0.1)
                                except asyncio.TimeoutError:
                                    if audio_done:  # "end" was sent: stop waiting once the server goes quiet
                                        loop_now = asyncio.get_running_loop().time()
                                        deadline = deadline or loop_now + END_GRACE_S
                                        if loop_now >= deadline:
                                            break
                                    continue
                                nxt, deadline = None, None
                                if msg is _END:
                                    break
                                event = _map(msg)
                                if event is None:
                                    continue
                                yield event
                                if isinstance(event, SttError) and event.fatal:
                                    fatal = True
                                    break
                        finally:
                            sender.cancel()
                            if nxt:
                                nxt.cancel()
                except Exception as exc:  # network drop, handshake failure
                    log.warning("stt connection error: %r", exc)
                    last_error = str(exc) or type(exc).__name__
                else:
                    last_error = None
                if fatal or audio_done or pump_task.done():
                    return  # the call's audio is over: there is nothing left to reconnect for
                now = asyncio.get_running_loop().time()
                drops = [t for t in drops if now - t < DROP_WINDOW_S] + [now]
                if len(drops) > MAX_DROPS:
                    yield SttError(last_error or "stt connection dropped repeatedly", fatal=True)
                    return
                yield SttError("stt connection dropped, reconnecting", fatal=False)
                await asyncio.sleep(RECONNECT_BACKOFF_S * min(len(drops), 3))
        finally:
            pump_task.cancel()
