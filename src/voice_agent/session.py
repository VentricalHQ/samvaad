import asyncio
import collections
import dataclasses
from datetime import timedelta
import logging
import os
import random
import re
import time
import unicodedata
import uuid
import wave
from pathlib import Path

import numpy as np

from voice_agent.audio.recorder import Recorder
from voice_agent.flow.controller import STAGES, Reply
from voice_agent.flow.record import CallRecord, Outcome, Turn
from voice_agent.train.shadow import load_chooser_for_call, load_for_call, resolve_call_models, shadow_predict
from voice_agent.train.summary import call_summary, summary_tokens
from voice_agent.speech.stt import (
    Final, Partial, SpeechEnded, SpeechStarted, SttError,
)

log = logging.getLogger(__name__)
SUNO_FALLBACK_AUDIO_S = 20.0  # the last seconds of the customer's audio kept (Suno calls only) so a distrusted turn can be sent to Sarvam
LOW_CONFIDENCE_REASK_S = 1.0  # a Suno turn below the confidence floor: the bot asks again this long after, not after the 8 s no-input wait

# cost model (₹): STT per second, live TTS per character, LLM per token
STT_PER_S = 0.49 / 60
TTS_PER_CHAR = 2 / 1000
LLM_IN_PER_TOKEN = 10 / 1_000_000
LLM_OUT_PER_TOKEN = 25 / 1_000_000
CHARS_PER_TOKEN = 3  # rough; Devanagari tokenises worse than English


# Moves that must stay verbatim even in Natural mode. Track A's controller sets Reply.locked for these;
# this local copy is a safety net for a reply that arrives without the flag.
LOCKED_EXACT = {"greet_identity", "identity_again", "intro", "recording_note", "close_whatsapp", "enquiry_denied_close", "dnc_close", "wrong_number_close", "faq_are_you_ai", "noisy_line_close",
                "handover", "nq_close", "routed_close", "callback_close", "goodbye", "callback_confirm",
                "ask_callback_clarify",
                "summary_before_slots"}
LOCKED_PREFIXES = ("confirm_", "close_recap")


def _locked_id(line_id: str) -> bool:
    return line_id in LOCKED_EXACT or line_id.startswith(LOCKED_PREFIXES)


def reply_is_locked(reply) -> bool:
    return bool(getattr(reply, "locked", False)) or any(_locked_id(u.line_id) for u in reply.utterances)


async def _resolved(value):
    return value


def split_sentences(text: str) -> list[str]:
    return [p for p in re.split(r"(?<=[.?!।])\s+", text.strip()) if p.strip()]


# Sounds people make that are not an answer (and so must not cut the bot off).
FILLERS = {"hm", "hmm", "hmmm", "mm", "mmm", "um", "umm", "uh", "uhh", "ah", "aah", "oh", "er",
           "अं", "अह", "हम", "हम्म", "हम्मम", "ऊं", "ऊँ", "हूँ", "हूं", "आ", "ओ"}


def is_real_speech(text: str) -> bool:
    """True if a partial transcript is worth interrupting the bot for: at least two letters or digits
    once punctuation and filler sounds are removed."""
    return sum(len(w) for w in real_words(text)) >= 2


# Words that do not mean "I am answering" while a sticky line plays: acknowledgments and discourse particles.
STICKY_FILLERS = FILLERS | {"ये", "तो", "वो", "जी", "हाँ", "हां", "हाँजी", "अच्छा", "ठीक", "ओके", "मतलब", "haan", "ji", "ok",
                            "okay", "achha", "accha", "theek", "ye", "to", "toh", "wo", "matlab"}


def real_words(text: str, fillers=FILLERS) -> list[str]:
    words = []
    for token in text.lower().split():
        token = "".join(ch for ch in token if unicodedata.category(ch)[0] in "LMN")
        if token and token not in fillers:
            words.append(token)
    return words


def _sticky_id(line_id: str | None) -> bool:
    """Informational lines the customer should be able to hear to the end (summary, recaps, confirmations,
    the slot offer): a stray "ye to" must not cut them off."""
    return bool(line_id) and (line_id == "summary_before_slots" or line_id.startswith(("confirm_", "close_recap", "close_offer", "offer_slots_day", "hold_")))


def speech_chunks(text: str, long_words: int = 10) -> list[str]:
    """Sentences, and a sentence longer than `long_words` words is cut at its first comma, so the first audio
    chunk is short and playback can start early."""
    chunks = []
    for sentence in split_sentences(text) or [text]:
        words = sentence.split()
        cut = next((i for i, w in enumerate(words) if w.endswith(",") and 3 <= i + 1 < len(words) - 1), None)
        if len(words) > long_words and cut is not None:
            chunks += [" ".join(words[:cut + 1]), " ".join(words[cut + 1:])]
        else:
            chunks.append(sentence)
    return chunks


def _read_wav(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16), w.getframerate()


def _backchannel_mode(settings) -> str:
    """"off", "on" (a soft sound at every lull, 6 s apart) or "sparse" (at most one "हम्म"/"जी" in a customer turn that has run past ~5 s)."""
    value = getattr(settings, "backchannel", None)
    if value is None:
        value = os.environ.get("BACKCHANNEL", "off")
    value = str(value).strip().lower()
    return "sparse" if value == "sparse" else "on" if value in ("on", "true", "1", "yes") else "off"


def _backchannel_enabled(settings) -> bool:
    return _backchannel_mode(settings) != "off"


def _barge_mode(settings) -> str:
    """"normal" (the recogniser's events decide) or "smart" (also the microphone level, and a bare "haan ji" resumes the line). Off unless BARGE_IN=smart."""
    value = getattr(settings, "barge_in", None)
    if value is None:
        value = os.environ.get("BARGE_IN", "normal")
    return "smart" if str(value).strip().lower() == "smart" else "normal"


ACK_WORDS = STICKY_FILLERS | {"है", "हैं", "सही", "बिल्कुल", "hai", "sahi", "bilkul"}


def is_ack(text: str) -> bool:
    """A bare acknowledgement ("हाँ", "जी", "हाँ जी", "ठीक है", "hmm"): it says "go on", it is not an answer."""
    words = text.split()
    return 0 < len(words) <= 3 and not real_words(text, ACK_WORDS)


def resume_point(pcm: np.ndarray, rate: int, cut: int, look_back_s: float = 0.6, frame_s: float = 0.02) -> int:
    """Where to restart a line that was cut at sample `cut`: the quietest 20 ms in the 0.6 s before the cut (a pause between words), never after it."""
    cut = min(max(cut, 0), len(pcm))
    frame = max(1, int(rate * frame_s))
    lo = max(0, cut - int(rate * look_back_s))
    best, best_rms = lo, None
    for i in range(lo, max(lo, cut - frame) + 1, frame):
        window = pcm[i:i + frame].astype(np.float32)
        rms = float(np.sqrt(np.mean(window ** 2))) if len(window) else 0.0
        if best_rms is None or rms < best_rms:
            best, best_rms = i, rms
    return best if cut > 0 else 0


def chooser_script_table(controller) -> int:
    """Which act table ranks this call's candidates: script 5's for a 5.x script, else script 2's for any later major (no table of its own yet), else 1's."""
    if not getattr(controller, "_v2", False):
        return 1
    return 5 if getattr(controller, "_major", 2) >= 5 else 2


class _Resume:
    """A bot line the customer cut off: what is left of it, for the case that they only said "haan ji"."""
    def __init__(self, reply, rest, pcm, rate, cut, line_id):
        self.reply, self.rest, self.pcm, self.rate, self.cut, self.line_id = reply, rest, pcm, rate, cut, line_id
        self.at = time.perf_counter()


SPARSE_BC_IDS = ("bc_1", "bc_4")  # "जी" and "हम्म": listening sounds that do not agree or comment


# fire-and-forget tasks must be referenced somewhere, or the loop may garbage-collect them mid-run
_BACKGROUND: set = set()
MIN_LEARNING_TURNS = 3  # customer turns a call needs before it is worth analysing


def _learning_enabled(settings) -> bool:
    from voice_agent.nlu.interpreter import llm_enabled

    value = getattr(settings, "learning", None)
    if value is None:
        value = os.environ.get("LEARNING", "on")
    return str(value).strip().lower() not in ("off", "false", "0", "no") and llm_enabled()  # (the post-call review is a Sarvam chat call)


class CallSession:
    BARGE_GRACE_S = 0.6   # no barge-in during the first moments of a bot line (turn-boundary overlap)
    BARGE_SPEECH_S = 0.4  # speech this long (no transcript needed) counts as the customer talking
    # experimental backchannel ("जी", "हाँ जी") while the customer talks at length; off by default
    NATURAL_CAP_S = 1.8          # no generated audio ready this long after the customer stops: play the script
    BARGE_STICKY_WORDS = 2       # real words needed to cut off a sticky (informational) line...
    BARGE_STICKY_SPEECH_S = 0.7  # ...or this much continuous speech
    HOLD_CHECKIN_S = 25.0   # the customer asked us to wait: after this long with no speech, the controller checks in
    HOLD_OFFER_S = 50.0     # ...and after this long it offers to carry on without it
    HOLD_CALLBACK_S = 90.0  # ...and after this long it offers a callback
    HOLD_TICK_S = 0.5
    FILLER_DELAY_S = 1.2   # a thinking filler only covers a genuinely slow interpreter turn
    FILLER_EVERY_N_TURNS = 3  # at most one filler per this many bot turns
    BC_AFTER_S = 6.0   # customer has been speaking this long
    BC_LULL_S = 0.4    # and the transcript has been quiet this long
    BC_GAP_S = 6.0     # at most one backchannel per this many seconds
    BC_GAIN = 0.6
    BARGE_RMS = 1200        # smart barge-in: a 100 ms microphone chunk this loud (int16 RMS) counts as the customer speaking...
    BARGE_LOUD_CHUNKS = 2   # ...and this many in a row (about 200 ms) stop the bot
    RESUME_WINDOW_S = 6.0   # a bare "haan ji" resumes the cut line only if it comes within this long of the cut
    BC_SPARSE_AFTER_S = 5.0  # sparse mode: only a customer turn that has run this long gets a sound
    BC_TICK_S = 0.05

    def __init__(self, settings, bus, store, lines, interpreter, tts, mic_factory, player, stt_factory,
                 *, lead_name: str | None = None, controller_factory=None, score_fn=None, summarize_fn=None,
                 mode: str = "script", responder=None, objections=None, learning_fn=None, review_chat=None, shadow=None, chooser=None, models_info=None, samvad_led: bool = False, persona_id: str | None = None, writer=None, voice=None):
        self.models_info = models_info  # {bundle, intent, chooser}: recorded on the call
        self.persona_id = persona_id
        if writer is not None:
            self.NATURAL_CAP_S = max(self.NATURAL_CAP_S, writer.timeout_s + 0.6)  # the writer's own time limit, plus the voice for its first words
        self.writer = writer  # Samvaad writes replies (TECH-91): per-call toggle, default off; the controller still decides the state and the move
        self._writer_meta: dict | None = None
        self.voice = voice  # how an instruction-led call's words reach the customer (voice.py): text only now, Samvaad Bolo later; None for scripted calls
        self.samvad_led = bool(samvad_led and chooser is not None)  # Samvaad-led: the chooser's pick replaces the controller's question (guardrails stay in the controller)
        self.chooser = chooser  # the reply chooser (CHOOSER_MODEL): ranks the controller's candidates in shadow, never decides
        self.shadow = shadow  # the shadow intent classifier (SHADOW_MODEL), or None: records a prediction, never changes behaviour
        self.lead_name = lead_name
        self.objections = objections  # the objections library (approved rebuttals), or None
        self.learning = _learning_enabled(settings)
        self._learning_fn = learning_fn  # async (record, *, chat, library, settings) -> suggestion count
        self.review_chat = review_chat  # the reviewer's chat callable; None builds the default (sarvam, REVIEW_MODEL)
        self._learning_task: asyncio.Task | None = None
        self._shadow_tasks: set[asyncio.Task] = set()
        self.mode, self.responder = mode, responder
        self.settings, self.bus, self.store = settings, bus, store
        self.lines, self.interpreter, self.tts = lines, interpreter, tts
        self.mic_factory, self.player, self.stt_factory = mic_factory, player, stt_factory
        self.listener_info: dict | None = None  # {requested, used, reason}: set by build_session; recorded on the call
        self._stt_billed = True  # Sarvam hears the call (False on a Suno call: ₹0 for the listening)
        self._keep_audio = False  # Suno calls with the per-turn Sarvam fallback on keep the last seconds of audio
        self._recent: collections.deque = collections.deque()
        # injectable so tests (and Track A's modules) do not have to exist at import time
        self._controller_factory = controller_factory
        self._score_fn, self._summarize_fn = score_fn, summarize_fn
        self._done = asyncio.Event()
        self._override: tuple[Outcome, str] | None = None
        self._barged = False
        self.barge_grace_s, self.barge_speech_s = self.BARGE_GRACE_S, self.BARGE_SPEECH_S
        self._line_started = 0.0
        self.bc_after_s, self.bc_lull_s, self.bc_gap_s = self.BC_AFTER_S, self.BC_LULL_S, self.BC_GAP_S
        self.bc_tick_s = self.BC_TICK_S
        if _backchannel_mode(settings) == "sparse":
            self.bc_after_s = self.BC_SPARSE_AFTER_S
        self.filler_delay_s = self.FILLER_DELAY_S
        self.natural_cap_s = self.NATURAL_CAP_S
        self.barge_sticky_words, self.barge_sticky_speech_s = self.BARGE_STICKY_WORDS, self.BARGE_STICKY_SPEECH_S
        self._playing_id: str | None = None
        self._interp_ms: int | None = None
        self.hold_checkin_s, self.hold_offer_s, self.hold_tick_s = self.HOLD_CHECKIN_S, self.HOLD_OFFER_S, self.HOLD_TICK_S
        self.hold_callback_s = self.HOLD_CALLBACK_S
        self._hold_task: asyncio.Task | None = None
        self._hold_started = 0.0
        self._last_activity = 0.0
        self._bot_since_filler = 99  # bot turns since the last filler (large: the first one is allowed)
        self.backchannel = _backchannel_enabled(settings)
        self.backchannel_mode = _backchannel_mode(settings)
        self.barge_mode = _barge_mode(settings)
        self.barge_rms, self.barge_loud_chunks, self.resume_window_s = self.BARGE_RMS, self.BARGE_LOUD_CHUNKS, self.RESUME_WINDOW_S
        self._resume: _Resume | None = None
        self._loud_chunks = 0
        self._bc_in_turn = 0  # sparse mode: sounds made in the customer turn that is going on
        self._bc_task: asyncio.Task | None = None
        self._bc_playing = False
        self._last_bc = float("-inf")
        self._last_bc_id: str | None = None
        self._speech_started_at = 0.0
        self._last_partial_at = 0.0
        self._last_partial_text = ""
        self._last_filler: str | None = None
        self._filler_played = False
        self._turn_origin = 0.0
        self._speech_task: asyncio.Task | None = None
        self._silence_task: asyncio.Task | None = None
        self._speak_task: asyncio.Task | None = None
        self._turn_lock = asyncio.Lock()
        self._speech_end_at: float | None = None
        self._live_tts_chars = 0
        self._speculative_chars = 0  # live TTS started ahead of need (paid for even when the guess was not used)
        self._guess_chars = self._guess_hit_chars = 0  # the part of it made for the partial guesses, and the part that a right guess then really used
        self._speculated: set[tuple] = set()
        self._spec_tasks: set[asyncio.Task] = set()
        self._spec_sem = asyncio.Semaphore(2)
        self._stt_bytes = 0
        self._stage: str | None = None
        self._last_fields: tuple | None = None
        self.record: CallRecord | None = None

    # ---- public -------------------------------------------------------------------------------
    def stop(self) -> None:
        """Operator ends the call."""
        self.player.stop()
        self._done.set()

    def take_over(self) -> None:
        """Operator takes the call from the bot: stop speaking and listening, mark handover."""
        self._override = (Outcome.HANDOVER, "Operator takeover")
        self.bus.publish("handover", {})
        self.stop()

    async def run(self, lead_name: str | None = None) -> CallRecord:
        lead_name = lead_name or self.lead_name or "Customer"
        now = time.time()
        record = self.record = CallRecord(call_id=f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}",
                                          lead_name=lead_name, started_at=now)
        record.mode = self.mode  # "script" or "natural"
        record.persona, record.agent_name = self.persona_id, self.settings.agent_name  # who is speaking on this call
        record.listener = dict(self.listener_info) if self.listener_info else None
        record.models = dict(self.models_info) if self.models_info else None  # the Samvaad bundle and component versions this call ran with
        record.turn_taking = {"stt_silence_ms": self.settings.stt_silence_ms, "backchannel": self.backchannel_mode}
        add_private = getattr(self.tts, "add_private_terms", None)
        if add_private:
            add_private(lead_name)  # text that speaks the lead's name never goes into the on-disk TTS cache
        factory = self._controller_factory or self._default_controller
        controller = self.controller = factory(record)
        self.recorder = Recorder(self.store.recording_path(record.call_id))
        self.player.on_chunk = self.recorder.add_bot
        llm_in0, llm_out0 = getattr(self.interpreter, "chars_in", 0), getattr(self.interpreter, "chars_out", 0)

        self.bus.publish("call.started", {"call_id": record.call_id, "lead_name": lead_name, "mode": self.mode})
        mic = self.mic_factory()
        consume = None
        try:
            first = getattr(controller, "astart", None)  # an instruction-led controller opens with a blocking model call: awaited, so the loop is never frozen
            self._apply(await first() if first else controller.start(), latency_from=None)
            events = self.stt_factory().run(self._tap(mic))
            consume = asyncio.create_task(self._consume(events))
            done = asyncio.create_task(self._done.wait())
            await asyncio.wait({consume, done}, return_when=asyncio.FIRST_COMPLETED)
            if consume.done() and not consume.cancelled() and consume.exception():
                raise consume.exception()
            if consume.done() and not self._done.is_set():
                # the audio/STT stream ended by itself: the browser tab closed, the phone line dropped or the
                # customer hung up. Not a software failure, so it gets its own label.
                self.bus.publish("error", {"message": "audio stream ended unexpectedly"})
                self._fail("Audio link dropped", "audio_dropped")
        except Exception as exc:
            log.exception("call failed")
            self.bus.publish("error", {"message": str(exc)})
            self._fail(f"Technical issue: {type(exc).__name__}", f"session_error:{type(exc).__name__}: {str(exc)[:60]}")
        finally:
            await self._shutdown(consume, mic)
        await self._finish(llm_in0, llm_out0)
        return record

    # ---- internals ----------------------------------------------------------------------------
    def _fail(self, sub_outcome: str, flag: str) -> None:
        """The call ended without the controller finishing it: hand over, saying WHY in the sub-outcome and a flag."""
        self._override = self._override or (Outcome.HANDOVER, sub_outcome)
        if self.record is not None and flag not in self.record.flags:
            self.record.flags.append(flag)

    def _default_controller(self, record):
        from voice_agent.flow.controller import Controller

        controller = Controller(record, self.lines, self.interpret_with_filler, self.settings.agent_name,
                                objections=self.objections)
        import os

        controller.live_transfer = os.environ.get("LIVE_TRANSFER", "").strip().lower() in ("1", "true", "on", "yes")  # off: no live transfer exists yet
        if self.samvad_led:
            controller.decider = self._samvad_reading
            controller.assist = self._samvad_assist
            from voice_agent.train import samvad as _samvad

            controller.decide_threshold = float(os.environ.get("SAMVAD_THRESHOLD", _samvad.DEFAULT_THRESHOLD))  # of the score normalised over the candidates
        return controller

    def _samvad_reading(self, reply) -> dict | None:
        """The chooser's reading of the controller's candidates for the reply being decided now (on the critical path: a few milliseconds). Also logged
        on the customer turn, with what the controller would have said."""
        from voice_agent.train import samvad
        from voice_agent.train.chooser import reading
        from voice_agent.train.shadow import live_label

        idx = max((i for i, t in enumerate(self.record.turns) if t.speaker == "customer"), default=None)
        if idx is None:
            return None
        turn = self.record.turns[idx]
        table = chooser_script_table(self.controller)  # (the act table for this script: 5.x has invite_question and the owner lines)
        label, summary = live_label(turn.intent, turn.detected), self._shadow_context().get("summary") or ""
        try:
            result = reading(self.chooser, candidates=list(reply.candidates), utterance_ids=[u.line_id for u in reply.utterances], label=label, summary=summary,
                             prev_line=self._prev_bot_line(idx), branch=reply.branch or None, script_version=table)
            if not result:
                return None
            d = samvad.decide(self.chooser, list(reply.candidates), {"label": label, "summary": summary, "prev_line": self._prev_bot_line(idx)},
                              self.controller.decide_threshold, table,
                              float(os.environ.get("SAMVAD_MARGIN", samvad.DEFAULT_MARGIN)))  # Track B's rule: the chooser's own tie, guess and threshold handling
        except Exception:
            return None
        decision = {**result, "guess": d["guess"], "reason": d["reason"], "ranked": d["ranked"], "decided": d["id"]}  # (the controller applies it within its guardrails)
        turn.chooser = {**decision, "ranked": d["ranked"][:3]}
        return decision

    def _samvad_assist(self, text: str, stage: str):
        """Samvaad's reading of a remark the rules and the language model left as OTHER: an Interpretation, or None. Never a stop request, wrong number, language
        change or question (those must come from the rules or the model), only a label that makes sense at this stage and above SAMVAD_INTENT_MIN."""
        import os

        from voice_agent.nlu.types import Intent, Interpretation, Sentiment
        from voice_agent.train import samvad

        if self.shadow is None:
            return None
        if not hasattr(self, "_thresholds"):  # the per-label thresholds of the intent model (precision-first): OFF unless SAMVAD_CLARIFY=on (88% of readings are unsure with the calibrated file)
            self._thresholds = None
            try:
                if os.environ.get("SAMVAD_CLARIFY", "").strip().lower() not in ("1", "on", "true", "yes"):
                    raise LookupError("clarifying questions are off")
                from voice_agent.train.shadow import models_directory

                self._thresholds = samvad.load_thresholds(models_directory(), (self.models_info or {}).get("intent") or getattr(self.shadow, "meta", {}).get("version") or "")
            except Exception:
                self._thresholds = None
        out = samvad.assist(self.shadow, text, self._shadow_context(), stage, float(os.environ.get("SAMVAD_INTENT_MIN", "0.6")), thresholds=self._thresholds)
        if out and out.get("unsure"):
            from voice_agent.flow.controller import Unsure

            return Unsure(out.get("candidates") or [])  # the controller decides whether one clarifying question is allowed here
        if not out or out["intent"] in ("dnc", "wrong_number", "language", "question"):
            return None
        try:
            intent = Intent(out["intent"])
        except ValueError:
            return None
        fields = {"objection_type": out["detected"]} if intent == Intent.OBJECTION and out["detected"] else {}
        return Interpretation(intent, fields, sentiment=Sentiment.IRRITATED if intent == Intent.COMPLAINT else Sentiment.NEUTRAL, source="llm")

    async def _tap(self, mic):
        async for chunk in mic.chunks():
            if self._stt_billed:
                self._stt_bytes += len(chunk)  # Sarvam's STT is billed by the audio it hears; Suno is free (only a turn sent to Sarvam is billed, see _sarvam_second_opinion)
            if self._keep_audio:
                now = time.perf_counter()
                self._recent.append((now, chunk))
                while self._recent and now - self._recent[0][0] > SUNO_FALLBACK_AUDIO_S:
                    self._recent.popleft()
            if self.barge_mode == "smart":
                self._listen_for_barge(chunk)
            self.recorder.add_customer(chunk)
            yield chunk

    def _listen_for_barge(self, chunk: bytes) -> None:
        """Smart barge-in: the microphone level alone stops the bot after ~200 ms, without waiting for the recogniser to hear a word."""
        if not self.player.is_playing or self._bc_playing or _sticky_id(self._playing_id):  # sticky lines keep the recogniser's stricter rule
            self._loud_chunks = 0
            return
        samples = np.frombuffer(chunk, dtype=np.int16).astype(np.float32)
        loud = len(samples) > 0 and float(np.sqrt(np.mean(samples ** 2))) >= self.barge_rms
        self._loud_chunks = self._loud_chunks + 1 if loud else 0
        if self._loud_chunks >= self.barge_loud_chunks:
            self._loud_chunks = 0
            self._barge_in()

    async def _consume(self, events):
        async for ev in events:
            if self._done.is_set():
                return
            if isinstance(ev, (SpeechStarted, Partial, Final)):
                self._last_activity = time.perf_counter()
            if isinstance(ev, SpeechStarted):
                self._cancel_silence()
                self._cancel_speech_timer()
                # not a barge-in yet: noise also triggers VAD. Only sustained speech or real words count.
                self._speech_task = asyncio.create_task(self._sustained_speech())
                now = time.perf_counter()
                self._speech_started_at = self._last_partial_at = now
                self._last_partial_text = ""
                if self.partial_guesser is not None:
                    self.partial_guesser.start_turn()
                if self.backchannel:
                    self._cancel_bc()
                    self._bc_task = asyncio.create_task(self._backchannel_watch())
            elif isinstance(ev, SpeechEnded):
                self._speech_end_at = time.perf_counter()
                self._cancel_speech_timer()
                self._cancel_bc()
                if not self._speaking() and not self._done.is_set():
                    self._arm_silence()  # it may have been noise: no Final will follow
            elif isinstance(ev, Partial):
                self.bus.publish("partial", {"text": ev.text})
                self._last_partial_at, self._last_partial_text = time.perf_counter(), ev.text
                if is_real_speech(ev.text):
                    self._barge_in(ev.text)
                if self.partial_guesser is not None and not self._speaking():
                    self.partial_guesser.on_partial(ev.text)
            elif isinstance(ev, Final):
                await self._on_final(ev.text, getattr(ev, "confidence", None), getattr(ev, "corrections", None))
            elif isinstance(ev, SttError):
                self.bus.publish("error", {"message": ev.message})
                if ev.fatal:
                    self._fail("Technical issue: speech recognition", f"stt:{ev.message[:60]}")
                    self._done.set()
                    return

    def _speaking(self) -> bool:
        return bool(self._speak_task and not self._speak_task.done())

    def _cancel_speech_timer(self) -> None:
        if self._speech_task and not self._speech_task.done():
            self._speech_task.cancel()
        self._speech_task = None

    async def _sustained_speech(self) -> None:
        """Customer has been making sound for barge_speech_s without SpeechEnded: treat as talking."""
        await asyncio.sleep(self.barge_speech_s)
        if _sticky_id(self._playing_id):  # a summary, recap or confirmation needs longer speech to be cut off
            await asyncio.sleep(max(self.barge_sticky_speech_s - self.barge_speech_s, 0))
        left = self.barge_grace_s - (time.perf_counter() - self._line_started)
        if left > 0:  # still inside the grace period: judge again when it ends
            await asyncio.sleep(left)
        self._barge_in()

    def _barge_in(self, partial: str | None = None) -> None:
        """Stop the bot if it is playing and past its grace period. While a sticky line plays, a partial
        transcript must have enough real words (not just "ye to" or "haan ji")."""
        if not self.player.is_playing or self._bc_playing or self._done.is_set():
            return
        if time.perf_counter() - self._line_started < self.barge_grace_s:
            return
        if (partial is not None and _sticky_id(self._playing_id)
                and len(real_words(partial, STICKY_FILLERS)) < self.barge_sticky_words):
            return
        self._barged = True
        self.player.stop()

    def _shadow_context(self) -> dict:
        """What the shadow model may use besides the remark, from the call so far (cheap, no model: built before the reply)."""
        summary = call_summary(self.controller, self.record)
        return {"prev": summary["last_bot"], "prev_customer": summary["prev_customer"], "stage": summary["stage"],
                "topic": summary["current_topic"], "summary": summary_tokens(summary)}

    async def _shadow(self, index: int, text: str, context: dict) -> None:
        """Predict off the critical path, in a thread, and attach the reading to the turn when it is done."""
        try:
            prediction = await asyncio.get_running_loop().run_in_executor(None, shadow_predict, self.shadow, text, context)
        except Exception:
            return
        if prediction:
            self.record.turns[index].shadow = prediction  # {label, confidence, ms}; compared with the live decision afterwards
            self._publish_turn(index)

    # ---- speculative synthesis: a personalised line is made while the customer is still thinking ------------------
    def _speculative_lines(self) -> list:
        """Personalised lines the call is likely to say soon, built exactly as the controller will build them (LineLibrary.peek: no variant is taken).
        Now: once the customer has named a visit day that is not tomorrow, the slot offer for that day and the recap for each of the three slots."""
        fields = self.record.fields
        day, date_ = fields.get("visit_day_label"), fields.get("visit_date")
        today = getattr(self.controller, "today", None)
        if not (day and date_ and today and hasattr(self.lines, "peek")) or "slot" in fields:
            return []
        if date_ == (today + timedelta(days=1)).isoformat():
            return []  # tomorrow uses the pre-recorded lines
        from voice_agent.flow.days import SLOT_SPOKEN

        values = {"name": self.record.lead_name, "agent": self.settings.agent_name}
        wanted = [self.lines.peek("offer_slots_day", "normal", day=day, **values)] if self.record.stage != "close" else []
        wanted += [self.lines.peek("close_recap_day", "normal", day=day, slot=SLOT_SPOKEN[n], **values) for n in (1, 2, 3)]
        return [u for u in wanted if u is not None and not u.audio_path]

    def _speculate(self) -> None:
        """Start the live TTS of those lines in the background. It never waits for them and never raises: a wrong guess costs a few characters, no time."""
        try:
            for utt in self._speculative_lines():
                key = (utt.text, utt.tone)
                if key in self._speculated or self._done.is_set():
                    continue
                self._speculated.add(key)
                self._speculative_chars += len(utt.text)
                task = asyncio.create_task(self._speculate_one(utt))
                self._spec_tasks.add(task)
                task.add_done_callback(self._spec_tasks.discard)
        except Exception:
            log.exception("speculation failed (ignored)")

    async def _speculate_one(self, utt) -> None:
        async with self._spec_sem:  # at most two at a time: a real turn's own synthesis is never queued behind them for long
            try:
                await asyncio.wait_for(self.tts.synth_async(utt.text, utt.tone), 20)
            except Exception:
                pass

    async def _chooser_shadow(self, index: int, reply, context: dict) -> None:
        """Rank the controller's candidates with the reply chooser and log it next to what the controller picked; off the critical path."""
        from voice_agent.train.chooser import reading
        from voice_agent.train.shadow import live_label

        turn = self.record.turns[index]
        version = chooser_script_table(self.controller)
        try:
            result = await asyncio.get_running_loop().run_in_executor(None, lambda: reading(
                self.chooser, candidates=list(getattr(reply, "candidates", None) or []), utterance_ids=[u.line_id for u in reply.utterances],
                label=live_label(turn.intent, turn.detected), summary=context.get("summary") or "", prev_line=self._prev_bot_line(index),
                branch=getattr(reply, "branch", None) or None, script_version=version))
        except Exception:
            return
        if result:
            turn.chooser = result
            self._publish_turn(index)

    def _prev_bot_line(self, index: int) -> str | None:
        return next((t.line_id for t in reversed(self.record.turns[:index]) if t.speaker == "bot" and t.line_id), None)

    async def _sarvam_second_opinion(self, suno_text: str, confidence: dict | None, reason: str) -> dict | None:
        """Send the audio of this turn to Sarvam's STT. {text, reason, suno_text, suno_confidence, audio_s, ms} or None (nothing to send, an error, a timeout, an empty answer)."""
        from voice_agent.speech import fallback as fb

        start = self._speech_started_at or 0.0
        end = self._speech_end_at or time.perf_counter()
        chunks = [c for t, c in self._recent if t >= start - 0.4 and t <= end + 0.4] if start else []
        chunks = chunks or [c for t, c in self._recent if t >= end - 5.0]  # (no speech-start seen: the last 5 s)
        pcm = b"".join(chunks)
        if len(pcm) < 3200:  # under 0.1 s
            return None
        t0 = time.perf_counter()
        try:
            alt = await asyncio.wait_for(fb.sarvam_turn_text(self.settings, pcm, "unknown" if reason == "language" else "hi-IN"), fb.TIMEOUT_S)
        except Exception as exc:
            log.warning("sarvam fallback for a suno turn failed: %r", exc)
            return None
        seconds = len(pcm) / 32000
        self._stt_bytes += len(pcm)  # (billed at Sarvam's STT rate: only this turn)
        if not alt:
            return None
        return {"text": alt, "reason": reason, "suno_text": suno_text, "suno_confidence": confidence, "audio_s": round(seconds, 2), "ms": int(1000 * (time.perf_counter() - t0))}

    async def _on_final(self, text: str, confidence: dict | None = None, corrections: list | None = None) -> None:
        text = text.strip()
        if not text or self._done.is_set():
            return
        self._bc_in_turn = 0  # the customer turn is over: the next one may get a sound again
        origin = self._turn_origin = self._speech_end_at or time.perf_counter()
        self._filler_played = False
        self._interp_ms = None
        self._cancel_silence()
        if self._speak_task:
            await self._speak_task  # let an interrupted line finish unwinding first
        self._cancel_silence()  # that line may have armed a timer when it finished
        record = self.record
        st, self._resume = self._resume, None
        if (st is not None and self.barge_mode == "smart" and is_ack(text)
                and time.perf_counter() - st.at <= self.resume_window_s):
            record.turns.append(Turn("customer", text, time.time(), intent="backchannel"))  # shown in the transcript; it is not an answer
            self._publish_turn(len(record.turns) - 1)
            self._speak_task = asyncio.create_task(self._speak_resume(st))
            return
        context = self._shadow_context() if self.shadow is not None else None
        heard = (self.listener_info or {}).get("used")
        stt_ms = int(1000 * (time.perf_counter() - self._speech_end_at)) if self._speech_end_at else None
        floor = float(os.environ.get("SUNO_MIN_CONFIDENCE") or 0.6)  # below it Suno's reading is not trusted (CTC mean probability; median CER 0.04 at 0.8 and above)
        fallback = None
        distrust = None
        if heard == "suno":
            from voice_agent.speech.fallback import language_looks_wrong

            if confidence and confidence.get("mean", 1.0) < floor:
                distrust = "low_confidence"
            elif language_looks_wrong(text):
                distrust = "language"
        if distrust and self._keep_audio:  # the per-turn Sarvam fallback (SUNO_SARVAM_FALLBACK=on): this turn is heard by Sarvam instead of being asked again
            fallback = await self._sarvam_second_opinion(text, confidence, distrust)
            if fallback is not None:
                text, heard = fallback["text"], "sarvam"
        if distrust == "low_confidence" and fallback is None:  # (no fallback, or it failed) the bot asks again instead of guessing
            record.turns.append(Turn("customer", text, time.time(), intent="low_confidence", listener=heard, stt_ms=stt_ms, stt_confidence=confidence))
            self._publish_turn(len(record.turns) - 1)
            self._arm_silence(delay=LOW_CONFIDENCE_REASK_S)  # as if nothing clear was heard: the existing "reprompt" + the question again (the silence path, no new line)
            return
        record.turns.append(Turn("customer", text, time.time(), listener=heard, stt_ms=stt_ms, stt_confidence=confidence, stt_fallback=fallback, stt_corrections=None if fallback else corrections))
        idx = len(record.turns) - 1
        self._publish_turn(idx)
        async with self._turn_lock:
            reply = await self.controller.on_customer(text)
        self._publish_turn(idx)  # the controller may have set sentiment on it
        sentiment = record.turns[idx].sentiment
        if sentiment:
            self.bus.publish("sentiment", {"sentiment": sentiment})
        # if a thinking filler already answered quickly, its turn carries the latency measurement
        self._apply(reply, latency_from=None if self._filler_played else origin)
        self._settle_guess(idx, reply)
        if context is not None:  # after the reply has started, so the model never delays it
            task = asyncio.create_task(self._shadow(idx, text, context))
            self._shadow_tasks.add(task)
            task.add_done_callback(self._shadow_tasks.discard)
        self._speculate()
        if self.chooser is not None and not self.samvad_led:  # (led: the reading was taken before the reply, on the turn)
            task = asyncio.create_task(self._chooser_shadow(idx, reply, context or self._shadow_context()))
            self._shadow_tasks.add(task)
            task.add_done_callback(self._shadow_tasks.discard)

    def _apply(self, reply: Reply, latency_from: float | None) -> None:
        record = self.record
        self._resume = None  # a new reply replaces whatever was left of the cut line
        self._publish_state()
        self._sync_hold()
        if reply.handover:
            self.bus.publish("handover", {})
        if self._filler_played and len(reply.utterances) > 1:
            # never a filler AND an ack in the same turn: the filler already played, so the ack goes
            reply.utterances = [u for u in reply.utterances if not u.line_id.startswith("ack_")] or reply.utterances
        previous = self._speak_task
        if self.mode == "agent":
            self._speak_task = asyncio.create_task(self._speak_agent(reply, latency_from, after=previous))
        elif self._natural_eligible(reply):
            self._speak_task = asyncio.create_task(self._speak_natural(reply, latency_from, after=previous))
        else:
            self._speak_task = asyncio.create_task(self._speak(reply, latency_from, after=previous))

    def _sync_hold(self) -> None:
        """Start the hold watcher when record.hold turns on, stop it when it turns off."""
        if self._on_hold():
            if self._hold_task is None or self._hold_task.done():
                self._hold_started = self._last_activity = time.perf_counter()
                self._hold_task = asyncio.create_task(self._hold_watch())
        elif self._hold_task is not None:
            self._hold_task.cancel()
            self._hold_task = None

    async def _hold_watch(self) -> None:
        """While on hold, fire the controller's callbacks after hold_checkin_s, hold_offer_s and hold_callback_s
        of customer silence (any speech from the customer restarts the count)."""
        level = 0
        seen_activity = self._last_activity
        while self._on_hold() and not self._done.is_set():
            await asyncio.sleep(self.hold_tick_s)
            if self._last_activity != seen_activity:  # the customer spoke: start counting again
                seen_activity, level = self._last_activity, 0
            idle = time.perf_counter() - max(self._hold_started, self._last_activity)
            due = (3 if idle >= self.hold_callback_s else 2 if idle >= self.hold_offer_s
                   else 1 if idle >= self.hold_checkin_s else 0)
            if due > level and not self._speaking():
                level = due
                tick = getattr(self.controller, "on_hold_tick", None)
                if tick is None:
                    continue
                async with self._turn_lock:
                    reply = tick(level)
                if reply is not None and reply.utterances:
                    self._apply(reply, latency_from=None)

    def _publish_state(self) -> None:
        record = self.record
        fields_key = (repr(record.fields), tuple(record.flags))
        if fields_key != self._last_fields:
            self._last_fields = fields_key
            self.bus.publish("fields", {"fields": dict(record.fields), "flags": list(record.flags)})
        new, old = record.stage, self._stage
        if new == old:
            return
        if old is not None:
            order = {s: i for i, s in enumerate(STAGES)}
            failed = new == "ended" and record.outcome == Outcome.NOT_QUALIFIED
            self.bus.publish("stage", {"stage": old, "status": "failed" if failed else "passed"})
            for s in STAGES[order[old] + 1: order[new]]:
                self.bus.publish("stage", {"stage": s, "status": "skipped"})
        if new != "ended":
            self.bus.publish("stage", {"stage": new, "status": "pending"})
        self._stage = new

    async def _speak(self, reply: Reply, latency_from: float | None, after: asyncio.Task | None = None,
                     arm: bool = True, fallback: bool = False) -> None:
        if after is not None and not after.done():
            try:
                await after  # e.g. a thinking filler still playing: do not overlap it
            except (asyncio.CancelledError, Exception):
                pass
        self._barged = False
        first = True
        # prepare every utterance up front (live TTS runs in parallel), so the next line is ready the
        # moment the previous one ends
        prepared = [asyncio.create_task(self._prepare(u)) for u in reply.utterances]
        prep_started = time.perf_counter()
        try:
            for k, (utt, job) in enumerate(zip(reply.utterances, prepared)):
                if self._barged or self._done.is_set():
                    break
                pcm, rate = await job
                if self._barged or self._done.is_set():
                    break
                turn = Turn("bot", utt.text, time.time(), line_id=utt.line_id)
                if first:
                    turn.candidates, turn.branch = list(getattr(reply, "candidates", None) or []) or None, getattr(reply, "branch", None) or None
                    turn.decided_by = getattr(reply, "decided_by", "script")
                    turn.timings = {"interpreter_ms": self._interp_ms, "responder_ms": None,
                                    "tts_ms": int(1000 * (time.perf_counter() - prep_started)), "total_ms": None}
                if fallback:
                    turn.fallback = True  # Natural mode fell back to the script for this turn
                    if first and self.writer is not None:
                        turn.writer, self._writer_meta = self._writer_meta, None
                if first and latency_from is not None:
                    turn.latency_ms = int(1000 * (time.perf_counter() - latency_from))
                    if getattr(turn, "timings", None):
                        turn.timings["total_ms"] = turn.latency_ms
                self.record.turns.append(turn)
                self._bot_since_filler = 0 if utt.line_id.startswith("filler_") else self._bot_since_filler + 1
                idx = len(self.record.turns) - 1
                self._publish_turn(idx)
                if turn.latency_ms is not None:
                    self.bus.publish("latency", {"turn_index": idx, "ms": turn.latency_ms})
                    self._log_timings(idx)
                first = False
                self._line_started = time.perf_counter()
                self._playing_id = utt.line_id
                more = k < len(reply.utterances) - 1
                pcm, lead = self._joined(pcm, rate, utt.line_id, first=(k == 0), more=more)
                try:
                    fraction = await self.player.play(pcm, rate, **lead)
                finally:
                    self._playing_id = None
                if fraction < 1.0 and self._barged:
                    turn.interrupted = True
                    self._publish_turn(idx)
                    if self.barge_mode == "smart":  # if all the customer says next is "haan ji", the rest of the line is still owed
                        self._resume = _Resume(reply, reply.utterances[k + 1:], pcm, rate, int(fraction * len(pcm)), utt.line_id)
                    break
                if fraction < 1.0:  # stopped by the operator or a dead audio link, not by the customer
                    break
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("speaking failed")
            self.bus.publish("error", {"message": f"speech failed: {exc}"})
        finally:
            for job in prepared:
                job.cancel()
        self._finish_speaking(reply, arm)

    def _joined(self, pcm: np.ndarray, rate: int, line_id: str | None, *, first: bool, more: bool) -> tuple[np.ndarray, dict]:
        """The utterance (or chunk) trimmed for a smooth join with its neighbours in the same turn, and the player's early-return option when another follows. The greeting, the intro and
        the pitch are never touched. A player without the option (a fake, another audio path) gets the audio as it is."""
        from voice_agent.audio.tidy import HANDOVER_S, tidy, untouched

        if untouched(line_id) or (first and not more) or not getattr(self.player, "supports_lead_next", False):
            return pcm, {}
        return tidy(pcm, rate, trim_lead=not first, trim_tail=more), ({"lead_next": HANDOVER_S} if more else {})

    async def _speak_resume(self, st: "_Resume") -> None:
        """The customer only said "haan ji" over the line: finish it from the last pause before the cut, then the sentences that had not started."""
        self._barged = False
        try:
            if st.pcm is not None and len(st.pcm):
                self._line_started, self._playing_id = time.perf_counter(), st.line_id
                try:
                    fraction = await self.player.play(st.pcm[resume_point(st.pcm, st.rate, st.cut):], st.rate)
                finally:
                    self._playing_id = None
                if fraction < 1.0:
                    st.rest = []  # cut again (or stopped): do not pile more on
            if st.rest and not self._done.is_set():
                await self._speak(dataclasses.replace(st.reply, utterances=st.rest), None)
                return
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("resuming failed")
            self.bus.publish("error", {"message": f"speech failed: {exc}"})
        self._finish_speaking(st.reply, True)

    async def _speak_agent(self, reply: Reply, latency_from: float | None, after: asyncio.Task | None = None) -> None:
        """An instruction-led reply: its words go into the transcript, and are voiced only if the call's Voice speaks (Samvaad Bolo, later).
        No scripted line and no text-to-speech here."""
        if after is not None and not after.done():
            try:
                await after
            except (asyncio.CancelledError, Exception):
                pass
        self._barged = False
        first = True
        for utt in reply.utterances:
            if self._done.is_set():
                break
            turn = Turn("bot", utt.text, time.time(), line_id=utt.line_id)
            turn.branch, turn.decided_by = "agent", "agent"
            if first and latency_from is not None:
                turn.latency_ms = int(1000 * (time.perf_counter() - latency_from))
            first = False
            self.record.turns.append(turn)
            self._publish_turn(len(self.record.turns) - 1)
            if self.voice is not None and self.voice.speaks:
                pcm, rate = await self.voice.synth(utt.text, utt.tone)
                if self._barged or self._done.is_set():
                    turn.interrupted = self._barged
                    break
                await self.player.play(pcm, rate)
        self._finish_speaking(reply, True)

    def _finish_speaking(self, reply: Reply, arm: bool) -> None:
        if reply.end_call or self.record.stage == "ended":
            self._done.set()
        elif arm and not self._done.is_set():
            self._arm_silence()

    # ---- Natural mode: the responder phrases the controller's moves ----------------------------------

    def _natural_eligible(self, reply: Reply) -> bool:
        if self.writer is not None:  # Samvaad writes the words of an answer to the customer; everything else (booking, gates, endings) is the script's own line
            from voice_agent.samvad_writer import writable

            return writable(reply)  # (a locked line after the answer is kept as it is; the worded part is checked for locks inside)
        return (self.mode == "natural" and self.responder is not None and bool(reply.utterances)
                and not reply.end_call and not reply.handover and not reply_is_locked(reply))

    def _count(self, name: str) -> None:
        setattr(self.record, name, getattr(self.record, name, 0) + 1)

    async def _speak_natural(self, reply: Reply, latency_from: float | None, after: asyncio.Task | None) -> None:
        if after is not None and not after.done():
            try:
                await after
            except (asyncio.CancelledError, Exception):
                pass
        self._barged = False
        origin = latency_from if latency_from is not None else time.perf_counter()
        cap = max(self.natural_cap_s, self.writer.timeout_s + 0.6) if self.writer is not None else self.natural_cap_s  # (the writer's own time limit, plus the voice for its first words)
        deadline = origin + cap  # the hard cap, counted from the end of the customer's speech
        job = asyncio.ensure_future(self._generate(reply))
        filler_task = None
        if self.writer is not None:  # the writer's chat takes a moment: a short "हम्म…" covers it, so the customer never hears silence
            from voice_agent.samvad_writer import FILLER_AFTER_S

            done, _ = await asyncio.wait({job}, timeout=min(FILLER_AFTER_S, max(deadline - time.perf_counter(), 0.0)))
            if not done and not self._barged and not self._done.is_set() and (filler_id := self._pick("filler_", self._last_filler)) is not None:
                self._last_filler, self._filler_played = filler_id, True  # (not _start_filler: this task IS the speak task, a filler queued behind it would play after the words)
                filler_task = asyncio.create_task(self._speak(Reply([self.lines.line(filler_id)]), origin, after=None, arm=False))
        result = None
        reason = None
        try:
            # no separate filler here: the generated text carries its own acknowledgment, and the cap bounds the wait
            try:
                result = await asyncio.wait_for(asyncio.shield(job), max(deadline - time.perf_counter(), 0.0))
            except asyncio.TimeoutError:
                reason = "slow"
        except asyncio.CancelledError:
            job.cancel()
            raise
        except Exception:
            log.exception("responder failed")
        finally:
            if not job.done():
                job.cancel()  # a late generation is discarded
        if filler_task is not None and not filler_task.done():
            try:
                await asyncio.wait_for(asyncio.shield(filler_task), 1.0)  # the filler finishes before the words that follow it
            except (asyncio.TimeoutError, asyncio.CancelledError, Exception):
                pass
        if self._barged or self._done.is_set():
            return  # the customer started talking while we were thinking: say nothing, listen
        if result is None:
            if reason == "slow":
                stats = getattr(self.responder, "stats", None)
                if stats is not None:
                    stats["fallback:slow"] += 1
                log.warning("natural reply not ready %.1fs after the customer stopped: playing the script", self.natural_cap_s)
            self._count("fallback_turns")
            await self._speak(reply, latency_from, arm=True, fallback=True)  # the scripted utterances for this turn
            return
        self._count("generated_turns")
        await self._say_generated(reply, result, latency_from)

    def _topic_of(self, reply: Reply) -> str | None:
        """What the customer's last remark was about, if the controller says so (Reply.topic or record.last_topic)."""
        return getattr(reply, "topic", None) or getattr(self.record, "last_topic", None)

    async def _generate(self, reply: Reply) -> dict | None:
        """The responder's text plus the audio for its FIRST chunk (the rest is synthesised while it plays)."""
        t0 = time.perf_counter()
        wording = self.writer or self.responder
        head, tail = reply.utterances, []
        if self.writer is not None:
            from voice_agent.samvad_writer import split_reply

            head, tail = split_reply(reply) or (reply.utterances, [])  # the answer part is worded; a protected line after it (intro, pitch) is said as the script has it
        prepared: dict = {}
        if self.writer is not None and "first_sentence" in getattr(self.writer, "speed", ()):  # speed: the first sentence is turned into audio while the rest is still being written
            tone_ = reply.utterances[-1].tone
            self.writer.on_first_sentence = lambda s: prepared.setdefault("job", (s, asyncio.ensure_future(self._prepare_text(s, tone_))))
        try:
            text = await wording.write(head, self.record, topic=self._topic_of(reply))
        finally:
            if self.writer is not None:
                self.writer.on_first_sentence = None
        if text is not None and tail:
            text = " ".join([text, *(u.text for u in tail)])
        if self.writer is not None:
            self._writer_meta = getattr(self.writer, "last_meta", None)  # written or fallback, why, which examples, how long: on the turn
            if self._writer_meta:
                spent = float(self._writer_meta.get("cost_inr") or 0.0)
                self.record.writer_turns += 1
                used = self._writer_meta.get("backend_used") or "script"
                self.record.writer_used[used] = self.record.writer_used.get(used, 0) + 1  # the call summary: how many turns Samvaad wrote, Sarvam wrote, the script said
                self.record.writer_cost_inr = round(self.record.writer_cost_inr + spent, 5)
                self.record.cost_inr = round(self.record.cost_inr + spent, 5)  # what the call cost, the writer's calls included
        if text is None:
            return None
        responder_ms = int(1000 * (time.perf_counter() - t0))
        chunks = speech_chunks(text)
        tone = reply.utterances[-1].tone
        t1 = time.perf_counter()
        reused = False
        if "job" in prepared and prepared["job"][0].strip() == chunks[0].strip():
            first = await prepared["job"][1]  # the audio of the first sentence is already (being) made
            reused = True
        else:
            if "job" in prepared:
                prepared["job"][1].cancel()
            first = await self._prepare_text(chunks[0], tone)
        return {"text": text, "chunks": chunks, "tone": tone, "first": first, "first_sentence_reused": reused,
                "responder_ms": responder_ms, "tts_ms": int(1000 * (time.perf_counter() - t1))}

    partial_guesser = None  # PartialGuesser when the experimental-speed flag is on (TECH-91)
    _preloaded: dict = {}
    _OBJECTION_LABELS = {"price", "think_later", "trust", "roof_safety", "monsoon", "maintenance", "competitor", "ask_family"}

    def enable_partial_guess(self) -> None:
        """Guess the next line from the STT partials and prepare it (see voice_agent/partial_guess.py). Needs the intent model and the chooser: without them it stays off."""
        from voice_agent.partial_guess import PartialGuesser

        if self.shadow is None or self.chooser is None:
            log.info("experimental speed: no intent model or chooser on this machine, partial guesses stay off")
            return
        self._preloaded = {}
        self.partial_guesser = PartialGuesser(self._make_guess, self._prewarm_guess)

    def _make_guess(self, partial: str):
        """(in a thread) The customer's label by Samjho and the line Chuno picks among the lines the controller could say next. Those are the pending question lines of the
        last bot turn (its candidates without the line it said): after an answer the controller moves on to one of them. None when either part is unsure."""
        from voice_agent.partial_guess import Guess
        from voice_agent.train import samvad

        prev = next((t for t in reversed(self.record.turns) if t.speaker == "bot" and t.candidates), None)
        if prev is None:
            return None
        said = prev.line_id.split("+")[-1] if prev.line_id else None
        candidates = [c for c in prev.candidates if c != said]
        context = self._shadow_context()
        reading = shadow_predict(self.shadow, partial, context)
        label = reading.get("label") if reading else None
        if not label or not candidates:
            return None
        decision = samvad.decide(self.chooser, candidates, {"label": label, "summary": context.get("summary") or "", "prev_line": said},
                                 getattr(self.controller, "decide_threshold", samvad.DEFAULT_THRESHOLD), chooser_script_table(self.controller),
                                 float(os.environ.get("SAMVAD_MARGIN", samvad.DEFAULT_MARGIN)))
        line_id = decision.get("id") if decision else None
        if not line_id or not hasattr(self.lines, "peek"):
            return None
        utt = self.lines.peek(line_id, "normal", name=self.record.lead_name, agent=self.settings.agent_name)
        if utt is None:
            return None
        guess = Guess(label=label, line_id=line_id, kind="recorded" if utt.audio_path else "live", partial=partial)
        guess.utt = utt  # (what to prepare)
        return guess

    async def _prewarm_guess(self, guess) -> None:
        """Prepare the guessed line: read a recorded line's audio ahead, synthesise a live one ahead (into the TTS cache the real turn reads)."""
        utt = guess.utt
        if utt.audio_path:
            self._preloaded[str(utt.audio_path)] = await asyncio.to_thread(_read_wav, utt.audio_path)
        else:
            self._speculative_chars += len(utt.text)  # paid for even when the guess is wrong
            self._guess_chars += len(utt.text)
            guess.chars = len(utt.text)
            await self.tts.synth_async(utt.text, utt.tone)
        starter = getattr(self.writer, "prestart", None)  # Likho: start wording an objection on the partial (Track B implements prestart; absent: nothing to start)
        if starter is not None and guess.label in self._OBJECTION_LABELS:
            await asyncio.to_thread(starter, guess.label, guess.partial, self.record, guess.utt.text)  # (the pending line Chuno guessed: Likho's prompt ends with it)

    def _settle_guess(self, idx: int, reply) -> None:
        """The controller has decided: record on the customer turn whether the guess was right and what it saved."""
        guesser = self.partial_guesser
        if guesser is None:
            return
        from voice_agent.train.shadow import live_label

        turn = self.record.turns[idx]
        spoken = [u.line_id for u in reply.utterances if not u.line_id.startswith("ack_")]
        out = guesser.settle(live_label(turn.intent, turn.detected), spoken[-1] if spoken else None)
        if out is not None:
            turn.guess = out
            if out["guess_hit"] and out.get("synth_chars"):
                self._guess_hit_chars += out["synth_chars"]
                self._live_tts_chars -= out["synth_chars"]  # the real turn reads the cached audio: those characters were paid once, as speculative ones
            self._publish_turn(idx)
    candidate_sink = None  # set by the server: a callable that keeps a spoken writer reply for review (TECH-91)

    def _keep_for_review(self, turn: Turn, idx: int) -> None:
        """A reply the WRITER worded (Likho or Sarvam, not the approved script line) is kept as a candidate for a person to approve or reject. Never breaks the call."""
        meta = getattr(turn, "writer", None) or {}
        if self.candidate_sink is None or meta.get("source") == "fallback" or meta.get("backend_used") not in ("samvad", "sarvam"):
            return
        try:
            heard = next((t.text for t in reversed(self.record.turns[:idx]) if t.speaker == "customer"), None)
            self.candidate_sink(call_id=self.record.call_id, turn_index=idx, persona=self.persona_id, label=meta.get("label"), customer_text=heard, reply_text=turn.text,
                                writer="likho" if meta["backend_used"] == "samvad" else "sarvam")
        except Exception:  # noqa: BLE001
            log.exception("could not keep the reply for review")

    async def _say_generated(self, reply: Reply, gen: dict, latency_from: float | None) -> None:
        text, chunks = gen["text"], gen["chunks"]
        turn = Turn("bot", text, time.time(), line_id="gen:" + "+".join(u.line_id for u in reply.utterances))
        turn.generated = True
        if self.writer is not None:
            turn.writer, self._writer_meta = self._writer_meta, None
        turn.candidates, turn.branch = list(getattr(reply, "candidates", None) or []) or None, getattr(reply, "branch", None) or None
        turn.decided_by = getattr(reply, "decided_by", "script")
        turn.timings = {"interpreter_ms": self._interp_ms, "responder_ms": gen["responder_ms"],
                        "tts_ms": gen["tts_ms"], "total_ms": None, **({"first_sentence_reused": True} if gen.get("first_sentence_reused") else {})}
        if latency_from is not None:
            turn.latency_ms = int(1000 * (time.perf_counter() - latency_from))
            turn.timings["total_ms"] = turn.latency_ms
        self.record.turns.append(turn)
        self._bot_since_filler += 1
        idx = len(self.record.turns) - 1
        self._keep_for_review(turn, idx)
        self._publish_turn(idx)
        if turn.latency_ms is not None:
            self.bus.publish("latency", {"turn_index": idx, "ms": turn.latency_ms})
            self._log_timings(idx)
        # the first chunk is ready; synthesise the others in parallel while it plays
        jobs = [asyncio.ensure_future(_resolved(gen["first"]))]
        jobs += [asyncio.create_task(self._prepare_text(c, gen["tone"])) for c in chunks[1:]]
        try:
            for job in jobs:
                if self._barged or self._done.is_set():
                    break
                pcm, rate = await job
                if self._barged or self._done.is_set():
                    break
                self._line_started = time.perf_counter()
                n = jobs.index(job)
                pcm, lead = self._joined(pcm, rate, None, first=(n == 0), more=(n < len(jobs) - 1))  # the chunks of one live line: no seam
                fraction = await self.player.play(pcm, rate, **lead)
                if fraction < 1.0 and self._barged:
                    turn.interrupted = True
                    self._publish_turn(idx)
                    break
                if fraction < 1.0:
                    break
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("speaking generated reply failed")
            self.bus.publish("error", {"message": f"speech failed: {exc}"})
        finally:
            for job in jobs:
                job.cancel()
        self._finish_speaking(reply, True)

    def _log_timings(self, idx: int) -> None:
        t = self.record.turns[idx]
        timings = getattr(t, "timings", None) or {}
        log.info("turn %d timings: interpreter=%sms responder=%sms tts=%sms total=%sms generated=%s fallback=%s",
                 idx, timings.get("interpreter_ms"), timings.get("responder_ms"), timings.get("tts_ms"),
                 timings.get("total_ms"), bool(getattr(t, "generated", False)), bool(getattr(t, "fallback", False)))

    async def _prepare_text(self, text: str, tone: str) -> tuple[np.ndarray, int]:
        self._live_tts_chars += len(text)
        return await self.tts.synth_async(text, tone)

    async def interpret_with_filler(self, text: str, record):
        """The interpreter as the controller sees it. It is only called when the parsers could not handle
        the turn. A thinking filler ("हम्म…") plays only if the interpreter is still working after
        filler_delay_s; a fast answer goes out without one."""
        started = time.perf_counter()
        task = asyncio.ensure_future(self.interpreter(text, record))
        try:
            done, _ = await asyncio.wait({task}, timeout=self.filler_delay_s)
            if not done:
                self._start_filler(force=getattr(record, "stage", None) == "close")
            return await task
        finally:
            self._interp_ms = int(1000 * (time.perf_counter() - started))
            if not task.done():
                task.cancel()

    def _bc_pool(self) -> list[str]:
        pool = getattr(self.lines, "pool", None)
        ids = pool("bc_") if pool else []
        return [i for i in ids if i in SPARSE_BC_IDS] if self.backchannel_mode == "sparse" else list(ids)

    def _pick(self, prefix: str, last: str | None, ids: list[str] | None = None) -> str | None:
        if ids is None:
            pool = getattr(self.lines, "pool", None)
            ids = pool(prefix) if pool else []
        choices = [i for i in ids if i != last] or ids
        return random.choice(choices) if choices else None

    def _start_filler(self, force: bool = False) -> None:
        """`force`: at the end of the call (questions at the close) a slow answer always gets one, whatever the spacing."""
        if self._bot_since_filler < self.FILLER_EVERY_N_TURNS and not force:
            return  # too soon after the last one
        line_id = self._pick("filler_", self._last_filler)
        if line_id is None or self._done.is_set():
            return
        self._last_filler = line_id
        self._filler_played = True
        reply = Reply([self.lines.line(line_id)])
        previous = self._speak_task
        self._speak_task = asyncio.create_task(
            self._speak(reply, self._turn_origin, after=previous, arm=False))

    def _cancel_bc(self) -> None:
        if self._bc_task and not self._bc_task.done():
            self._bc_task.cancel()
        self._bc_task = None

    async def _backchannel_watch(self) -> None:
        """While the customer talks at length, drop in one soft "जी" during a lull in the transcript.
        Not a bot turn, never counted as barge-in, never right after a finished sentence."""
        while True:
            await asyncio.sleep(self.bc_tick_s)
            now = time.perf_counter()
            if self.backchannel_mode == "sparse" and self._bc_in_turn >= 1:
                return  # one sound in this customer turn is all it gets
            if (now - self._speech_started_at < self.bc_after_s
                    or now - self._last_partial_at < self.bc_lull_s
                    or now - self._last_bc < self.bc_gap_s
                    or self.player.is_playing or self._speaking() or self._done.is_set()):
                continue
            if self._last_partial_text.rstrip().endswith(("।", ".", "?", "!")):
                continue  # sentence just ended: the turn is probably about to end
            line_id = self._pick("bc_", self._last_bc_id, self._bc_pool())
            if line_id is None:
                return
            self._last_bc_id = line_id
            self._last_bc = now
            self._bc_in_turn += 1
            pcm, rate = await self._prepare(self.lines.line(line_id))
            quiet = (pcm.astype(np.float32) * self.BC_GAIN).astype(np.int16)
            self._bc_playing = True
            try:
                await self.player.play(quiet, rate)
            finally:
                self._bc_playing = False

    async def _prepare(self, utt) -> tuple[np.ndarray, int]:
        if utt.audio_path:
            return self._preloaded.pop(str(utt.audio_path), None) or _read_wav(utt.audio_path)  # (read ahead when the guess was right)
        self._live_tts_chars += len(utt.text)
        return await self.tts.synth_async(utt.text, utt.tone)  # (a guessed line was synthesised ahead: the TTS cache answers at once)

    def _on_hold(self) -> bool:
        return bool(getattr(self.record, "hold", None))

    def _arm_silence(self, delay: float | None = None) -> None:
        self._cancel_silence()
        if self._on_hold():
            return  # waiting for the customer to find something: no "are you there?" re-prompt
        self._silence_task = asyncio.create_task(self._silence_timer(delay))

    def _cancel_silence(self) -> None:
        if self._silence_task and not self._silence_task.done():
            self._silence_task.cancel()
        self._silence_task = None

    async def _silence_timer(self, delay: float | None = None) -> None:
        await asyncio.sleep(self.settings.no_input_timeout_s if delay is None else delay)
        if self._on_hold():
            return
        async with self._turn_lock:
            reply = self.controller.on_silence()
        self._apply(reply, latency_from=None)

    def _publish_turn(self, index: int) -> None:
        t = self.record.turns[index]
        self.bus.publish("turn", {
            "index": index, "speaker": t.speaker, "text": t.text, "at": t.at, "sentiment": t.sentiment,
            "interrupted": t.interrupted, "latency_ms": t.latency_ms, "line_id": t.line_id,
            "generated": bool(getattr(t, "generated", False)),
            "fallback": bool(getattr(t, "fallback", False)),
            "writer": getattr(t, "writer", None),  # who wrote the reply: {source, backend_used: samvad|sarvam|script, attempts: [{backend, reason}], reason, ms, label, example_ids}
            "timings": getattr(t, "timings", None),
        })

    async def _shutdown(self, consume, mic) -> None:
        self._cancel_silence()
        self._cancel_speech_timer()
        self._cancel_bc()
        spec = list(self._spec_tasks)
        for task in spec:
            task.cancel()
        if spec:
            await asyncio.gather(*spec, return_exceptions=True)  # cancelled, so this returns at once; none outlives the call
        if self._hold_task is not None:
            self._hold_task.cancel()
        self.player.stop()
        if self._speak_task and not self._speak_task.done():
            # a line that is mid-flight should not outlive the call
            self._speak_task.cancel()
        for task in (self._speak_task, consume):
            if task:
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass
        try:
            mic.close()
        finally:
            self.recorder.close()

    async def _finish(self, llm_in0: int, llm_out0: int) -> None:
        record = self.record
        if record.outcome is None:
            if self._override:
                record.outcome, record.sub_outcome = self._override
            elif any(t.speaker == "customer" for t in record.turns):
                record.outcome, record.sub_outcome = Outcome.HANDOVER, "Ended by operator"
            else:
                record.outcome, record.sub_outcome = Outcome.CALL_NOT_CONNECTED, "Call Not Connected"
        record.ended_at = record.ended_at or time.time()
        llm_in = getattr(self.interpreter, "chars_in", 0) - llm_in0
        llm_out = getattr(self.interpreter, "chars_out", 0) - llm_out0
        record.cost_inr = round(
            self._stt_bytes / 32000 * STT_PER_S + (self._live_tts_chars + self._speculative_chars) * TTS_PER_CHAR
            + llm_in / CHARS_PER_TOKEN * LLM_IN_PER_TOKEN + llm_out / CHARS_PER_TOKEN * LLM_OUT_PER_TOKEN, 4)
        record.cost_inr = round(record.cost_inr + float(getattr(self.controller, "extra_cost_inr", lambda: 0.0)()), 4)  # an instruction-led call's language model
        wasted = max(0, self._guess_chars - self._guess_hit_chars)  # the guesses that were not the line said: Sarvam TTS paid for nothing
        record.speculative = {"chars": self._speculative_chars, "cost_inr": round(self._speculative_chars * TTS_PER_CHAR, 4),
                              "guess_chars": self._guess_chars, "guess_cost_inr": round(self._guess_chars * TTS_PER_CHAR, 4),
                              "wasted_guess_chars": wasted, "wasted_guess_cost_inr": round(wasted * TTS_PER_CHAR, 4)}  # (all of it is part of cost_inr)
        self._publish_state()
        score_fn, summarize_fn = self._score_fn, self._summarize_fn
        if score_fn is None or summarize_fn is None:
            from voice_agent import scoring

            score_fn, summarize_fn = score_fn or scoring.lead_score, summarize_fn or scoring.summarize
        try:
            record.lead_score = score_fn(record)
        except Exception:
            log.exception("scoring failed")
        try:
            record.summary = await summarize_fn(record, self.interpreter.chat)
        except Exception:
            log.exception("summary failed")
        if self._shadow_tasks:  # readings still in flight go on the record before it is saved
            await asyncio.wait(set(self._shadow_tasks), timeout=1.0)
        self.store.save(record)
        self._make_leads(record)
        self.bus.publish("outcome", {
            "outcome": record.outcome.value, "sub_outcome": record.sub_outcome,
            "lead_score": record.lead_score, "summary": record.summary, "cost_inr": record.cost_inr,
            "generated_turns": getattr(record, "generated_turns", 0),
            "fallback_turns": getattr(record, "fallback_turns", 0),
            "callback_label": getattr(record, "callback_label", None) or record.fields.get("callback_label"),
            "callback_at": getattr(record, "callback_at", None) or record.fields.get("callback_at"),
        })
        self.bus.publish("call.ended", {"call_id": record.call_id})
        self._schedule_learning(record)

    def _make_leads(self, record) -> None:
        """A tenant who gave the owner's name or number makes a referral lead (operational data, kept out of the transcript). Never delays or breaks the ending."""
        if not (record.fields.get("owner_name") or record.fields.get("owner_phone")):
            return
        try:
            from voice_agent.leads import after_call, open_leads

            after_call(record, open_leads(self.settings))
        except Exception:
            log.exception("owner referral lead failed for call %s", getattr(record, "call_id", "?"))

    def _schedule_learning(self, record) -> None:
        """After the call is saved and announced: analyse it in the background. It never delays the call ending
        or the next call, and an error is only logged."""
        customer_turns = sum(1 for t in record.turns if t.speaker == "customer")
        if not self.learning or customer_turns < MIN_LEARNING_TURNS:
            return
        task = asyncio.create_task(self._learn(record))
        self._learning_task = task
        _BACKGROUND.add(task)
        task.add_done_callback(_BACKGROUND.discard)

    async def _learn(self, record) -> None:
        try:
            analyze = self._learning_fn
            if analyze is None:
                from voice_agent.learning import analyze_call as analyze

            chat = self.review_chat
            if chat is None:
                from voice_agent.nlu.review import make_review_chat

                chat = self.review_chat = make_review_chat(self.settings)
            count = await analyze(record, chat=chat, library=self.objections, settings=self.settings)
            self.bus.publish("learning", {"call_id": record.call_id, "lead_name": record.lead_name,
                                          "suggestions": int(count or 0)})
        except Exception:
            log.exception("learning analysis failed for call %s", getattr(record, "call_id", "?"))


def build_agent_session(settings, bus, store, lead_name: str, *, mic_factory, player, instruction: str | None = None, stt_silence_ms: int | None = None) -> CallSession:
    """An instruction-led call: the agent follows a written instruction and answers from approved facts, with no script. It LISTENS with Suno only (never Sarvam's listener)
    and SPEAKS as text only (Samvaad Bolo does not exist yet): no text-to-speech client is built, so none can be used. The language model is Sarvam's for now."""
    import dataclasses

    from voice_agent.agent import AgentSession
    from voice_agent.agent_controller import AgentController
    from voice_agent.lines import LineLibrary, assets_dir, content_path
    from voice_agent.nlu.interpreter import Interpreter, disabled_chat, llm_enabled, sarvam_chat
    from voice_agent.nlu.responder import load_fact_sheet
    from voice_agent.speech import suno
    from voice_agent.turn_taking import call_settings
    from voice_agent.voice import NoTts, TextVoice

    if not (llm_enabled() and getattr(settings, "sarvam_api_key", "")):
        raise ValueError("an instruction-led call needs Sarvam's language model (SARVAM_API_KEY, and SARVAM_LLM on)")
    if not suno.available():
        raise ValueError("an instruction-led call listens with Suno, and Suno is not running")
    settings = call_settings(settings, stt_silence_ms)
    # nobody hears the agent yet, so the customer reads the transcript: the "are you there?" silence must wait much longer than on a spoken call
    settings = dataclasses.replace(settings, no_input_timeout_s=float(os.environ.get("AGENT_NO_INPUT_TIMEOUT_S") or 45))
    facts = load_fact_sheet()
    agent = AgentSession(sarvam_chat(settings, temperature=0.3, max_tokens=400, json_mode=True), instruction, facts["facts"], facts["never"], lead_name=lead_name)
    lines = LineLibrary.load(content_path(), "text", assets_dir(), agent_name=settings.agent_name)  # (the session expects a library; nothing is spoken from it)
    interpreter = Interpreter(disabled_chat(), lines.faq_index())  # (no Sarvam chat for the post-call summary either: the template summary is used)
    session = CallSession(settings, bus, store, lines, interpreter, NoTts(), mic_factory, player, lambda: suno.SunoSession(settings), lead_name=lead_name, mode="agent",
                          controller_factory=lambda record: AgentController(agent, record), voice=TextVoice())
    session.listener_info = {"requested": "suno", "used": "suno", "reason": None, "version": suno.last_ready().get("version") or suno.SUNO_VERSION}
    session._stt_billed = False  # Suno listens for ₹0
    session._keep_audio = False  # and never hands a turn to Sarvam
    session.learning = False  # the post-call review is a Sarvam chat call too
    return session


def build_session(settings, bus, store, lead_name: str, *, mic_factory, player, mode: str | None = None,
                  objections=None, script=None, script_version: str | None = None, model_version: str | None = None,
                  stt_silence_ms: int | None = None, samvad_led: bool = False, persona: str | None = None, samvad_writes: bool = False,
                  writer_backend: str | None = None, writer_version: str | None = None, listener: str | None = None, speed: list[str] | None = None, experimental_speed: bool = False, instruction: str | None = None) -> CallSession:
    """Wire the real components for one call. Audio comes from the caller (the console's AudioHub). `script` (script_store.LiveScript) gives
    the lines of the version that is live now; without it the packaged yaml is used."""
    if (mode or getattr(settings, "conversation_mode", "script") or "script") == "agent":
        return build_agent_session(settings, bus, store, lead_name, mic_factory=mic_factory, player=player, instruction=instruction, stt_silence_ms=stt_silence_ms)
    from voice_agent.lines import LineLibrary, assets_dir, content_path
    from voice_agent.nlu.interpreter import Interpreter, llm_enabled, sarvam_chat
    from voice_agent.speech.stt import SttSession
    from voice_agent.speech.tts import Tts

    from voice_agent.speech.tts import default_cache_root

    from voice_agent.turn_taking import call_settings

    from dataclasses import replace

    from voice_agent.personas import DEFAULT, load_persona

    who = load_persona(persona)  # who speaks on this call: its name, its voice, its live script (nothing is a server-wide setting any more)
    settings = call_settings(settings, stt_silence_ms)  # this call's own copy: the end-of-turn silence can be A/B tested per call
    if who.id != DEFAULT:  # (pari keeps the server's AGENT_NAME and voice settings; another persona has its own, never pari's cloned voice)
        settings = replace(settings, agent_name=who.name, tts_speaker=who.tts_speaker or settings.tts_speaker, voice_id=who.voice_id)
    elif who.version not in ("yaml", "1.0.0"):  # pari edited in the Bots tab: its new name and voice are used (the seed 1.0.0 is the yaml's own, which the server's settings override)
        settings = replace(settings, agent_name=who.name, tts_speaker=who.tts_speaker or settings.tts_speaker, voice_id=who.voice_id)
    settings = replace(settings, tts_pace=who.pace, tts_pitch=who.pitch, tts_temperature=who.temperature)  # the persona's own Sarvam delivery (defaults change nothing)
    from voice_agent.speech.tts import choose_call_voice

    settings = choose_call_voice(settings)  # ONE voice for the whole call, decided here: the persona's clone if it is there, else its stock speaker throughout
    tts = Tts(settings, cache_root=default_cache_root())
    if script is not None:
        lines = script.library(tts.voice_key, assets_dir(), settings.agent_name, script_version, persona=who.id)  # a running call keeps this version whatever goes live later
    elif who.id == DEFAULT:
        lines = LineLibrary.load(content_path(), tts.voice_key, assets_dir(), agent_name=settings.agent_name)
    else:
        raise ValueError(f"persona {who.id} needs a script store with a live script of its own")
    if objections is None:
        from voice_agent.objections import open_library

        objections = open_library(settings)  # approved rebuttals from the UI are used live
    if hasattr(objections, "for_persona") and who.id != DEFAULT:
        objections = objections.for_persona(who.id)  # only the replies that are shared or written for this persona
    models = resolve_call_models(model_version)  # a Samvaad bundle names both models; a plain intent version names just the intent
    own_brain = bool(samvad_writes) and (writer_backend or os.environ.get("WRITER_BACKEND") or "sarvam").strip().lower() == "samvad"  # "brain: samvad": Samvaad end to end
    from voice_agent.nlu.interpreter import disabled_chat

    interpreter = Interpreter(disabled_chat() if own_brain else sarvam_chat(settings), lines.faq_index(), library=objections)  # (the Samvaad brain reads the customer with the parsers and Samvaad's models: no Sarvam chat call)
    mode = mode or getattr(settings, "conversation_mode", "script") or "script"
    responder = None
    if mode == "natural" and llm_enabled():
        from voice_agent.nlu.responder import Responder

        responder = Responder(sarvam_chat(settings, temperature=0.45), persona=who.style, timeout_s=1.7)
    writer = None
    if samvad_writes:  # per call, default off: Samvaad words the answers (the controller still decides the state and the move); live Sarvam use is the operator's choice
        from voice_agent.nlu.responder import load_fact_sheet
        from voice_agent.samvad_writer import SamvadWriter, load_index

        index = load_index(settings.data_dir)
        backend = (writer_backend or os.environ.get("WRITER_BACKEND") or "sarvam").strip().lower()  # per call, else the server's default: "sarvam" (the chat API) or "samvad" (its own model, local, ₹0)
        chat = backup = None
        pre: list[dict] = []
        sarvam = sarvam_chat(settings, temperature=0.3, max_tokens=110) if llm_enabled() else None  # JSON mode stays on: it is what stops sarvam-105b from thinking aloud
        if backend == "samvad":  # the chain per turn: Samvaad's own model, then Sarvam as its backup (full prompt, same turn), then the approved script line
            from voice_agent.reply_writer.local_chat import available, local_chat, writer_url

            url = writer_url(writer_version) if writer_version else None  # this call's adapter version (A/B): its own server; None for the default one
            if writer_version and not url:  # a version nobody configured: as a down server, Sarvam writes and the script follows
                chat, pre = sarvam, [{"backend": "samvad", "reason": f"unknown_version:{writer_version}"}]
            elif available(url):
                from voice_agent.reply_writer.local_chat import warm_up

                warm_up(url)  # (background: the first request after idle is slow; the call's first turn must not be it)
                chat, backup = local_chat(url, max_tokens=60, temperature=0.0, version=writer_version), sarvam  # greedy, as in the evaluation  # (shorter replies, faster; no backup when SARVAM_LLM is off: Samvaad alone, then the script line)
            else:  # the local server is not answering at call start: Sarvam writes every turn (and each turn's record says so)
                chat, pre = sarvam, [{"backend": "samvad", "reason": "unavailable" + (f":{writer_version}" if writer_version else "")}]
        else:
            chat = sarvam
        if index is not None and chat is not None:  # (without its data files or any model the writer is unavailable: the call uses the script)
            approved = None
            if backend == "samvad" and os.environ.get("SAMVAD_WRITER_RAG", "on").strip().lower() not in ("off", "0", "false", "no"):  # 0.3.0+ adapters are trained with the approved replies in the prompt; serve a 0.2.0 adapter with SAMVAD_WRITER_RAG=off
                from voice_agent.reply_writer.approved import ApprovedPool

                approved = ApprovedPool.shared()
            writer = SamvadWriter(chat, who, load_fact_sheet(), index=index, backup_chat=backup, pre_attempts=pre, approved=approved)
            if getattr(chat, "writer_version", None):  # the call record names the adapter version and server that wrote on this call
                models = {**(models or {}), "writer_version": chat.writer_version, "writer_url": chat.writer_url}
            from voice_agent.samvad_writer import SPEED_FLAGS

            unknown = [f for f in (speed or []) if f not in SPEED_FLAGS]
            if unknown:
                raise ValueError(f"unknown speed switch {unknown}: choose from {list(SPEED_FLAGS)}")
            writer.speed = set(speed or [])  # "experimental speed": each switch is its own, OFF unless the call asks for it
            if "cache" in writer.speed and getattr(chat, "backend", None) == "samvad":
                from voice_agent.reply_writer.speed import prime_cache
                from voice_agent.samvad_writer import SAMVAD_LABELS

                prime_cache(chat, who.style, who.gender, writer.fact_sheet, sorted(SAMVAD_LABELS))  # (background: the system messages of Likho's labels are read once, before the first customer turn)
    if models.get("writer") and not (writer is not None and getattr(writer.chat, "backend", None) == "samvad"):
        models = {**models, "writer": None}  # the call record names a writer version only when Samvaad's own model was the writer on this call
    requested = (listener or os.environ.get("LISTENER") or "sarvam").strip().lower()
    if requested not in ("sarvam", "suno"):
        raise ValueError(f"listener must be sarvam or suno, got {listener!r}")
    stt_factory, listener_info = (lambda: SttSession(settings)), {"requested": requested, "used": "sarvam", "reason": None}
    if requested == "suno":  # decided once, here: a call never changes listener in the middle
        from voice_agent.speech import suno

        if suno.available():
            stt_factory, listener_info = (lambda: suno.SunoSession(settings)), {"requested": "suno", "used": "suno", "reason": None, "version": suno.last_ready().get("version") or suno.SUNO_VERSION, "engine": suno.last_ready().get("engine")}
        else:
            listener_info["reason"] = "suno_unavailable"  # the Suno server is not answering at call start: Sarvam's STT hears this call
    shadow, chooser = load_for_call(models["intent"] if model_version else None), load_chooser_for_call(models["chooser"] if model_version else None)
    from voice_agent.train import samvad  # noqa: PLC0415

    samvad.warm(chooser, shadow)  # the first prediction of a loaded model costs ~100 ms: not on a customer's turn
    session = CallSession(settings, bus, store, lines, interpreter, tts, mic_factory, player,
                          stt_factory, lead_name=lead_name, mode=mode, responder=responder,
                          objections=objections, shadow=shadow, chooser=chooser,
                          models_info=models, samvad_led=samvad_led, persona_id=who.id, writer=writer)
    if experimental_speed:
        session.enable_partial_guess()  # TECH-91, off by default: guesses the next line on the STT partials and prepares it
    session.listener_info = listener_info
    if listener_info["used"] == "suno":
        session._stt_billed = False  # Suno listens for ₹0
        session._keep_audio = (os.environ.get("SUNO_SARVAM_FALLBACK") or "off").strip().lower() in ("on", "1", "true", "yes")  # per-turn fallback to Sarvam: off unless asked for
    if models.get("suno") and listener_info["used"] != "suno":
        session.models_info = {**models, "suno": None}  # the call record names a Suno version only when Suno heard this call
    if getattr(session, "record", None) is not None:
        session.record.persona_version = who.version  # which live version of the bot spoke on this call ("yaml": the file)
    if own_brain:
        session.learning = False  # the post-call review is a Sarvam chat call too: the only Sarvam chat in a Samvaad-brain call is the writer's backup
    return session
