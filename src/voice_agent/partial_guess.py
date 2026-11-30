"""Guessing the next line while the customer is still speaking (TECH-91, behind the experimental-speed setting, off by default).

On every new STT partial (debounced) the session makes a best guess of the NEXT LINE: the customer's label (Samjho) and the line the chooser (Chuno) would pick among the
lines the controller could say next. The guess is only used to PREPARE: a recorded line's audio is read ahead, a live or personalised line is synthesised ahead (the
synthesis lands in the TTS cache the real turn then reads), and an objection that Likho will word can be started on the partial. At the final transcript the controller
decides exactly as it always does; if its label and line match the guess the prepared work is already there, otherwise the guess is dropped. A guess is never spoken.
Per customer turn the outcome is recorded: guess_hit and the milliseconds the preparation saved."""
import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

DEBOUNCE_S = 0.2
MIN_CHARS = 6  # a partial shorter than this is not worth a guess


@dataclass
class Guess:
    label: str
    line_id: str
    kind: str  # "recorded" (audio preloaded), "live" (synthesised ahead), "writer" (Likho started on the partial)
    partial: str
    made_at: float = field(default_factory=time.perf_counter)
    chars: int = 0  # the TTS characters this guess had synthesised ahead (0: a recorded line)
    prewarm_ms: int | None = None  # how long the preparation took (None: not finished)
    ready_at: float | None = None


class PartialGuesser:
    """`guess(text) -> Guess | None` (sync, may be slow: run in a thread). `prewarm(guess) -> awaitable` prepares it. Both are given by the session."""

    def __init__(self, guess: Callable[[str], "Guess | None"], prewarm: Callable[["Guess"], Awaitable[None]], debounce_s: float = DEBOUNCE_S):
        self._guess, self._prewarm, self.debounce_s = guess, prewarm, debounce_s
        self.current: Guess | None = None
        self.partials = 0
        self._task: asyncio.Task | None = None
        self._latest = ""
        self._prep: asyncio.Task | None = None

    def start_turn(self) -> None:
        """The customer started speaking: a new turn, so no guess from before counts."""
        self.discard()

    def on_partial(self, text: str) -> None:
        """Every new partial: remember it and (re)start the debounce. Never raises, never blocks."""
        text = (text or "").strip()
        if len(text) < MIN_CHARS or text == self._latest:
            return
        self._latest = text
        self.partials += 1
        if self._task is not None and not self._task.done():
            self._task.cancel()
        self._task = asyncio.ensure_future(self._after_debounce(text))

    async def _after_debounce(self, text: str) -> None:
        try:
            await asyncio.sleep(self.debounce_s)
            guess = await asyncio.get_running_loop().run_in_executor(None, self._guess, text)
            if guess is None or text != self._latest:
                return  # no guess, or a newer partial arrived while it was being made: that one has its own task
            if self.current is not None and (self.current.label, self.current.line_id) == (guess.label, guess.line_id):
                return  # the same guess as before: already prepared
            self.current = guess
            if self._prep is not None and not self._prep.done():
                self._prep.cancel()  # a changed guess: stop preparing the old one
            self._prep = asyncio.ensure_future(self._prepare(guess))
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 (a guess must never break a call)
            log.exception("partial guess failed (ignored)")

    async def _prepare(self, guess: Guess) -> None:
        t0 = time.perf_counter()
        try:
            await self._prewarm(guess)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("preparing the guess failed (ignored)")
            return
        guess.prewarm_ms = int(1000 * (time.perf_counter() - t0))
        guess.ready_at = time.perf_counter()

    def discard(self) -> None:
        for task in (self._task, self._prep):
            if task is not None and not task.done():
                task.cancel()
        self._task = self._prep = self.current = None
        self._latest, self.partials = "", 0

    def settle(self, label: str | None, line_id: str | None, final_at: float | None = None) -> dict | None:
        """The final transcript is in and the controller has decided: was the guess right? Returns what to record on the customer turn
        ({guess_hit, label, line_id, kind, partials, prewarm_ms, ms_saved}), or None when there was no guess. Then the guesser is reset for the next turn."""
        guess, partials = self.current, self.partials
        final_at = final_at or time.perf_counter()
        out = None
        if guess is not None:
            hit = guess.label == label and guess.line_id == line_id
            saved = 0
            if hit:  # the work that was already done (or under way) when the final arrived: what the real turn did not have to wait for
                saved = guess.prewarm_ms if guess.prewarm_ms is not None else max(0, int(1000 * (final_at - guess.made_at)))
            out = {"guess_hit": hit, "label": guess.label, "line_id": guess.line_id, "kind": guess.kind, "partials": partials, "prewarm_ms": guess.prewarm_ms,
                   "ms_saved": saved, "synth_chars": guess.chars, "actual_label": label, "actual_line_id": line_id}
        self.discard()
        return out
