"""Browser-side audio: the console captures the mic and plays the bot over a WebSocket.

The WebSocket handler (Track C) calls connect()/feed_mic()/disconnect(); CallSession uses
mic_factory() and player, which implement audio.protocols.MicStream / Player.

Wire format to the browser: JSON {"type":"format","rate":N} (sent when the playback rate changes),
binary int16 mono PCM chunks of 100 ms, and JSON {"type":"stop"} to cut playback.
From the browser: binary int16 16 kHz mono chunks of 3,200 bytes.
"""
import asyncio
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from math import gcd

import numpy as np
from scipy.signal import resample_poly

log = logging.getLogger(__name__)

CHUNK_S = 0.1
LEAD_S = 0.2          # how far ahead of real time we may send audio
MIC_RATE = 16000
PLAY_GAIN = 0.7       # about -3 dB of headroom: TTS peaks at full scale and clipped in the recording
MIC_QUEUE_MAX = 200   # 20 s of audio; the oldest chunk is dropped when nobody is consuming


class _MicStream:
    def __init__(self, hub: "AudioHub"):
        self._hub = hub
        self._queue: asyncio.Queue = asyncio.Queue(maxsize=MIC_QUEUE_MAX)
        self._closed = not hub.connected

    def put(self, chunk: bytes | None) -> None:
        if self._queue.full():
            self._queue.get_nowait()
        self._queue.put_nowait(chunk)

    async def chunks(self) -> AsyncIterator[bytes]:
        while not self._closed:
            chunk = await self._queue.get()
            if chunk is None:
                return
            yield chunk

    def close(self) -> None:
        self._closed = True
        self.put(None)
        if self._hub._mic is self:
            self._hub._mic = None


class _Player:
    def __init__(self, hub: "AudioHub"):
        self._hub = hub
        self.is_playing = False
        self.gain = PLAY_GAIN
        self.on_chunk: Callable[[np.ndarray], None] | None = None
        self._stop: asyncio.Event | None = None
        self._tasks: set[asyncio.Task] = set()

    async def _wait(self, delay: float, stop: asyncio.Event) -> None:
        """Sleep `delay` seconds, returning early if stop is set."""
        if delay <= 0 or stop.is_set():
            return
        sleeper = asyncio.ensure_future(self._hub._sleep(delay))
        stopper = asyncio.ensure_future(stop.wait())
        _, pending = await asyncio.wait({sleeper, stopper}, return_when=asyncio.FIRST_COMPLETED)
        for p in pending:
            p.cancel()

    supports_lead_next = True

    async def play(self, pcm: np.ndarray, rate: int, lead_next: float = 0.0) -> float:
        """`lead_next`: when another line follows, return this long BEFORE the audio ends, so the next line's first chunk reaches the browser before its queue runs dry (no gap)."""
        hub = self._hub
        if not hub.connected or len(pcm) == 0:
            return 0.0
        pcm = np.clip(np.round(pcm.astype(np.float32) * self.gain), -32768, 32767).astype(np.int16)
        stop = self._stop = asyncio.Event()
        self.is_playing = True
        try:
            if rate != hub._rate:
                await hub._send_json({"type": "format", "rate": rate})
                hub._rate = rate
            step = max(1, int(rate * CHUNK_S))
            total = len(pcm)
            pcm16 = pcm if rate == MIC_RATE else resample_poly(pcm, MIC_RATE // gcd(MIC_RATE, rate),
                                                               rate // gcd(MIC_RATE, rate)).astype(np.int16)
            step16 = int(MIC_RATE * CHUNK_S)
            start = hub._clock()
            for k, i in enumerate(range(0, total, step)):
                await self._wait(start + k * CHUNK_S - LEAD_S - hub._clock(), stop)
                if stop.is_set():
                    break
                await hub._send_bytes(pcm[i:i + step].astype(np.int16, copy=False).tobytes())
                if self.on_chunk:
                    self.on_chunk(pcm16[k * step16:(k + 1) * step16])
            else:
                await self._wait(start + total / rate - max(lead_next, 0.0) - hub._clock(), stop)
                if not stop.is_set():
                    return 1.0
            if not hub.connected:
                return 0.0
            played = min(max(hub._clock() - start, 0.0) * rate, total)
            return played / total
        except _SendFailed:
            return 0.0
        finally:
            self.is_playing = False
            self._stop = None

    def stop(self) -> None:
        if self._stop is None:
            return
        self._stop.set()
        if self._hub.connected and self.is_playing:
            task = asyncio.ensure_future(self._send_stop())
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def _send_stop(self) -> None:
        try:
            await self._hub._send_json({"type": "stop"})
        except _SendFailed:
            pass


class _SendFailed(Exception):
    pass


class AudioHub:
    def __init__(self, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], Awaitable] = asyncio.sleep):
        self._clock, self._sleep = clock, sleep
        self.connected = False
        self._bytes_fn: Callable[[bytes], Awaitable] | None = None
        self._json_fn: Callable[[dict], Awaitable] | None = None
        self._rate: int | None = None
        self._mic: _MicStream | None = None
        self.player = _Player(self)

    # ---- called by the WebSocket handler -------------------------------------------------------
    def connect(self, send_bytes: Callable[[bytes], Awaitable], send_json: Callable[[dict], Awaitable]) -> None:
        self._bytes_fn, self._json_fn = send_bytes, send_json
        self._rate = None  # new browser: it has not been told a format yet
        self.connected = True

    def disconnect(self) -> None:
        """Browser went away: end the mic stream and make any play() return 0.0."""
        self.connected = False
        if self._mic:
            self._mic.put(None)
        if self.player._stop:
            self.player._stop.set()

    def feed_mic(self, chunk: bytes) -> None:
        if self._mic and self.connected:
            self._mic.put(chunk)

    # ---- called by CallSession -----------------------------------------------------------------
    def mic_factory(self) -> _MicStream:
        """A fresh mic stream; audio queued before this call is dropped."""
        if self._mic:
            self._mic.put(None)
        self._mic = _MicStream(self)
        return self._mic

    # ---- internals -----------------------------------------------------------------------------
    async def _send_bytes(self, data: bytes) -> None:
        try:
            await self._bytes_fn(data)
        except Exception as exc:
            log.warning("browser audio send failed: %r", exc)
            self.disconnect()
            raise _SendFailed from exc

    async def _send_json(self, msg: dict) -> None:
        try:
            await self._json_fn(msg)
        except Exception as exc:
            log.warning("browser control send failed: %r", exc)
            self.disconnect()
            raise _SendFailed from exc
