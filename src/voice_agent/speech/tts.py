import asyncio
import base64
import hashlib
import io
import logging
import os
import re
import threading
import time
import wave
from pathlib import Path

import numpy as np
from sarvamai import SarvamAI

from voice_agent.config import Settings

log = logging.getLogger(__name__)

DEFAULT_CACHE_MAX_FILES = 2000

TONES: dict[str, dict] = {
    "warm": {"pace": 1.0, "temperature": 0.7, "pitch": 0.0},
    "enthusiastic": {"pace": 1.05, "temperature": 0.85, "pitch": 0.05},
    "empathetic": {"pace": 0.92, "temperature": 0.6, "pitch": -0.05},
    "calm": {"pace": 0.95, "temperature": 0.5, "pitch": 0.0},
    "brisk": {"pace": 1.1, "temperature": 0.6, "pitch": 0.0},
}


# A cloned voice (a persona's own voice) must sound the same for the whole call: one delivery for every line whatever its mood, one loudness, one voice.
CLONE_TONE = "clone"  # the only "tone" a cloned voice has: its cache keys and recordings do not depend on the line's mood
CLONE_RETRIES = 3  # a failed clone synth is retried with the clone, never replaced by the stock voice for that one line
CLONE_BACKOFF_S = (0.3, 0.8)
LOUDNESS_TARGET_DBFS = -20.0  # RMS of the speech in a cloned voice's audio, recorded or live
LOUDNESS_PEAK = 0.95
LOUDNESS_GATE_DBFS = -45.0  # samples quieter than this are pauses and do not count towards the level
LOUDNESS_MAX_GAIN = 8.0


def normalise_loudness(pcm: np.ndarray) -> np.ndarray:
    """The same audio at the target speech level (never clipped, silence untouched). int16 in, int16 out."""
    x = pcm.astype(np.float64) / 32768
    voiced = x[np.abs(x) > 10 ** (LOUDNESS_GATE_DBFS / 20)]
    if voiced.size == 0:
        return pcm
    gain = min((10 ** (LOUDNESS_TARGET_DBFS / 20)) / float(np.sqrt(np.mean(voiced ** 2))), LOUDNESS_MAX_GAIN)
    peak = float(np.abs(x).max())
    if peak * gain > LOUDNESS_PEAK:
        gain = LOUDNESS_PEAK / peak
    return np.clip(np.round(x * gain * 32768), -32768, 32767).astype(np.int16)


def _decode_wav(b64: str) -> tuple[np.ndarray, int]:
    with wave.open(io.BytesIO(base64.b64decode(b64)), "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError(f"expected 16-bit wav, got {8 * w.getsampwidth()}-bit")
        frames = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
        if w.getnchannels() > 1:
            frames = frames.reshape(-1, w.getnchannels())[:, 0]
        return frames.copy(), w.getframerate()


# How the voice reads words: "bill" in Latin letters is read badly, Devanagari "बिल" well (Ashwin listened). "solar"
# stays in Latin letters (that sounded right). Applied to every text that is synthesised, so lines written either way
# and text from the LLM, the Q&A bank or operator-edited rebuttals all sound the same.
SPOKEN_NAMES = ((re.compile(r"\bPari\b"), "परी"), (re.compile(r"\bRohit\b"), "रोहित"))  # the agents' names
PRONUNCIATION_FIXES = ((re.compile(r"\bbills?\b", re.I), "बिल"), *SPOKEN_NAMES)  # the agent's name: Latin "Pari" can come out as "Paari"; the Devanagari spelling is unambiguous. Only what is SPOKEN changes; the text on screen stays "Pari"


def localize_for_tts(text: str) -> str:
    for pattern, replacement in PRONUNCIATION_FIXES:
        text = pattern.sub(replacement, text)
    return text


# Audio synthesised BEFORE a call exists (the opening line, once the lead's name is known). Memory only, short-lived and used once, so it never
# outlives the call it was made for and text that speaks the lead's name never reaches the disk.
PREWARM_TTL_S = 180.0
_PREWARM: dict[tuple, tuple[float, tuple]] = {}
_PREWARM_LOCK = threading.Lock()


def prewarm_put(voice_key: str, tone: str, text: str, dict_id, result: tuple) -> None:
    with _PREWARM_LOCK:
        now = time.monotonic()
        for k in [k for k, (t, _) in _PREWARM.items() if now - t > PREWARM_TTL_S]:
            _PREWARM.pop(k, None)
        _PREWARM[(voice_key, tone, localize_for_tts(text), dict_id)] = (now, result)


def prewarm_take(key: tuple):
    """The prewarmed audio for (voice_key, tone, text, dict_id), once; None if there is none or it is stale."""
    with _PREWARM_LOCK:
        hit = _PREWARM.pop(key, None)
    return hit[1] if hit and time.monotonic() - hit[0] <= PREWARM_TTL_S else None


def prewarm_has(voice_key: str, tone: str, text: str, dict_id) -> bool:
    with _PREWARM_LOCK:
        hit = _PREWARM.get((voice_key, tone, localize_for_tts(text), dict_id))
    return bool(hit and time.monotonic() - hit[0] <= PREWARM_TTL_S)


def default_cache_root() -> Path:
    """ASSETS_DIR/cache: repeated live text (Q&A answers, rebuttals, summaries) is kept here between calls.
    Set TTS_CACHE=off to turn the disk cache off."""
    from voice_agent.lines import assets_dir

    return assets_dir() / "cache"


def _write_wav(path: Path, pcm: np.ndarray, rate: int) -> None:
    tmp = path.with_name(f".tmp-{os.getpid()}-{threading.get_ident()}-{path.name}")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.astype(np.int16, copy=False).tobytes())
    os.replace(tmp, path)  # atomic: a reader never sees a half-written file


def _read_wav(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2 or w.getnchannels() != 1:
            raise ValueError("not a 16-bit mono wav")
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).copy(), w.getframerate()


class Tts:
    def __init__(self, settings: Settings, client=None, cache_root: Path | str | None = None,
                 cache_max_files: int | None = None):
        self.settings = settings
        self.client = client or SarvamAI(api_subscription_key=settings.sarvam_api_key)
        self._cache: dict[tuple, tuple[np.ndarray, int]] = {}
        # on-disk cache: <cache_root>/<voice_key>/<sha1(tone|text)>.wav; None means no disk cache
        if os.environ.get("TTS_CACHE", "on").strip().lower() in ("off", "false", "0", "no"):
            cache_root = None
        self._dir = Path(cache_root) / self.voice_key if cache_root else None
        self.cache_max_files = cache_max_files or int(os.environ.get("TTS_CACHE_MAX") or DEFAULT_CACHE_MAX_FILES)
        self._lock = threading.Lock()
        # an optional Sarvam pronunciation dictionary (bulbul:v3 / v4-flash only): TTS_DICT_ID or settings.tts_dict_id
        self.dict_id: str | None = getattr(settings, "tts_dict_id", None) or os.environ.get("TTS_DICT_ID") or None
        self.private_terms: set[str] = set()  # text containing any of these is never written to disk
        self.disk_hits = 0
        self.disk_writes = 0

    @property
    def voice_key(self) -> str:
        if self.settings.voice_id:
            return self.settings.voice_id  # a clone takes no pace, pitch or temperature
        s = self.settings
        tuned = (s.tts_pace, s.tts_pitch, s.tts_temperature) != (1.0, 0.0, None)
        return s.tts_speaker + (f"@{s.tts_pace:g}_{s.tts_pitch:g}_{s.tts_temperature:g}" if tuned and s.tts_temperature is not None else f"@{s.tts_pace:g}_{s.tts_pitch:g}" if tuned else "")  # (other settings, other audio: its own cache and recordings)

    def _params(self, tone: str, temperature: float | None = None) -> dict:
        """The Sarvam request parameters of a tone, with the persona's pace, pitch and temperature on top."""
        base = TONES[tone]
        s = self.settings
        params = {"pace": round(base["pace"] * s.tts_pace, 3), "pitch": round(base["pitch"] + s.tts_pitch, 3), "temperature": s.tts_temperature if s.tts_temperature is not None else base["temperature"]}
        if temperature is not None:
            params["temperature"] = temperature
        return params

    @property
    def is_clone(self) -> bool:
        return bool(self.settings.voice_id)

    def _tone(self, tone: str) -> str:
        return CLONE_TONE if self.is_clone else tone

    def clone_available(self) -> bool:
        """Is this call's cloned voice there (a free read of the voice, asked once)? False for a stock voice. Checked at call start: the whole call is then in
        the clone, or (when it is not there) the whole call is in the stock voice. Never decided line by line."""
        if not self.is_clone:
            return False
        if not hasattr(self, "_clone_ok"):
            try:
                self.client.voice_cloning.get_voice(self.settings.voice_id)
                self._clone_ok = True
            except Exception as exc:
                log.warning("cloned voice %s is not available (%s: %s)", self.settings.voice_id, type(exc).__name__, exc)
                self._clone_ok = False
        return self._clone_ok

    def _clone_convert(self, text: str):
        """The same request for every line: voice, text, language, nothing else (no pace, temperature or pitch). A failure is retried, then raised."""
        last: Exception | None = None
        for attempt in range(CLONE_RETRIES):
            try:
                return self.client.voice_cloning.convert(voice_id=self.settings.voice_id, text=text, language_code="hi-IN")
            except Exception as exc:
                last = exc
                log.warning("cloned voice synth failed (attempt %d of %d): %s", attempt + 1, CLONE_RETRIES, exc)
                if attempt < CLONE_RETRIES - 1:
                    time.sleep(CLONE_BACKOFF_S[min(attempt, len(CLONE_BACKOFF_S) - 1)])
        raise last

    def add_private_terms(self, name: str | None) -> None:
        """The lead's name (whole, and each word of 3+ letters): text that speaks it stays out of the disk cache."""
        if not name:
            return
        for term in [name, *name.split()]:
            if len(term.strip()) >= 3 or term == name:
                self.private_terms.add(term.strip().lower())

    # ---- disk cache -----------------------------------------------------------------------------
    def _is_private(self, text: str) -> bool:
        low = text.lower()
        return any(term and term in low for term in self.private_terms)

    def _disk_path(self, tone: str, text: str) -> Path | None:
        if self._dir is None or self._is_private(text):
            return None
        key = f"{self._tone(tone)}|{text}" + (f"|dict:{self.dict_id}" if self.dict_id else "")  # another dictionary, another audio
        return self._dir / (hashlib.sha1(key.encode("utf-8")).hexdigest() + ".wav")

    def _disk_get(self, path: Path | None):
        if path is None or not path.exists():
            return None
        try:
            result = _read_wav(path)
            os.utime(path)  # most recently used: the oldest files are the ones evicted
            self.disk_hits += 1
            return result
        except Exception as exc:  # a corrupt or half-deleted file: ignore it, it will be regenerated
            log.warning("tts cache file unreadable (%s): %r", path.name, exc)
            return None

    def _disk_put(self, path: Path | None, result: tuple[np.ndarray, int]) -> None:
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            _write_wav(path, *result)
            self.disk_writes += 1
            self._evict(path.parent)
        except Exception as exc:  # the cache is an optimisation: a full or read-only disk must not break a call
            log.warning("tts cache write failed: %r", exc)

    def _evict(self, directory: Path) -> None:
        with self._lock:
            files = [(f.stat().st_mtime, f) for f in directory.glob("*.wav") if f.is_file()]
            excess = len(files) - self.cache_max_files
            if excess > 0:
                for _, f in sorted(files, key=lambda p: p[0])[:excess]:
                    f.unlink(missing_ok=True)

    # ---- synthesis ------------------------------------------------------------------------------
    def synth(self, text: str, tone: str = "warm", temperature: float | None = None) -> tuple[np.ndarray, int]:
        """`temperature` overrides the tone's (used by the line audit to draw a different sample of a clipped line)."""
        text = localize_for_tts(text)
        tone = self._tone(tone)
        key = (self.voice_key, tone, text, self.dict_id, temperature)
        if key in self._cache:
            return self._cache[key]
        if temperature is None and (warm := prewarm_take(key[:4])) is not None:  # made ahead of the call (the opening line)
            self._cache[key] = warm
            return warm
        path = self._disk_path(tone, text) if temperature is None else None  # a one-off sample is never cached on disk
        if (cached := self._disk_get(path)) is not None:
            self._cache[key] = cached
            return cached
        if self.settings.voice_id:
            resp = self._clone_convert(text)
            b64 = resp.audio_b64 or resp.audio
        else:
            resp = self.client.text_to_speech.convert(
                text=text,
                language_code="hi-IN",
                model="bulbul:v4-flash",
                speaker=self.settings.tts_speaker,
                speech_sample_rate=24000,
                **({"dict_id": self.dict_id} if self.dict_id else {}),
                **self._params(tone, temperature),
            )
            b64 = resp.audios[0]
        result = _decode_wav(b64)
        if self.is_clone:
            result = (normalise_loudness(result[0]), result[1])  # recorded lines and live chunks are all made here, so they all have this level
        self._cache[key] = result
        self._disk_put(path, result)
        return result

    def prewarm(self, text: str, tone: str = "warm") -> int:
        """Synthesise `text` before the call that will say it exists (memory only, used once, gone after PREWARM_TTL_S). Call add_private_terms with the
        lead's name first, so that text never reaches the disk cache. Returns the characters synthesised (0 if it was already waiting)."""
        tone = self._tone(tone)
        key = (self.voice_key, tone, localize_for_tts(text), self.dict_id)
        if prewarm_has(*key):
            return 0
        result = self.synth(text, tone)
        self._cache.pop(key + (None,), None)  # (this instance is thrown away: the audio waits in the shared store for the call)
        prewarm_put(self.voice_key, tone, text, self.dict_id, result)
        return len(text)

    async def synth_async(self, text: str, tone: str = "warm") -> tuple[np.ndarray, int]:
        return await asyncio.to_thread(self.synth, text, tone)


def choose_call_voice(settings: Settings, client=None) -> Settings:
    """The voice settings for ONE call, decided once at call start: the persona's cloned voice when it is there, otherwise the whole call in its stock
    speaker (voice_id dropped). A call never changes voice afterwards."""
    if not settings.voice_id:
        return settings
    from dataclasses import replace

    if Tts(settings, client=client).clone_available():
        return settings
    log.warning("call voice: the cloned voice is not available, this call uses %s throughout", settings.tts_speaker)
    return replace(settings, voice_id=None)


def recording_voice(settings: Settings, content: dict | None, client=None) -> Settings:
    """The voice settings the recording job uses for a script: its persona's own (name, speaker, clone), exactly as a call of that persona has them.
    A persona with a cloned voice is only ever recorded in that clone: when it is not available this raises and nothing is recorded (never pari's or the
    stock voice's recordings under its name)."""
    from dataclasses import replace

    from voice_agent.personas import DEFAULT, load_persona, script_persona

    who = load_persona(script_persona(content))
    if who.id == DEFAULT:
        return settings
    voice = replace(settings, agent_name=who.name, tts_speaker=who.tts_speaker or settings.tts_speaker, voice_id=who.voice_id, tts_pace=who.pace, tts_pitch=who.pitch,
                    tts_temperature=who.temperature)  # (recorded in the delivery the call will have)
    if voice.voice_id and not Tts(voice, client=client).clone_available():
        raise RuntimeError(f"the cloned voice of persona {who.id} is not available: nothing is recorded in another voice")
    return voice
