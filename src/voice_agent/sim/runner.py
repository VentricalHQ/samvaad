"""One simulated call: the REAL controller, line library and objections library on the bot side, a simulated customer on the other."""
import random
from dataclasses import dataclass, field
from datetime import datetime

from voice_agent.flow.days import IST
from voice_agent.flow.record import CallRecord, Turn
from voice_agent.learning import CHARS_PER_TOKEN, LEARN_COST_IN, LEARN_COST_OUT
from voice_agent.sim.customer import split_reply
from voice_agent.textsim import TextCall

MAX_TURNS = 40
HOLD_TICKS = ((1, 25), (2, 50), (3, 90))  # (level, seconds of silence): the session's hold check-ins
SIM_NOW = datetime(2026, 11, 26, 10, 0, tzinfo=IST)  # a Thursday morning: "Saturday evening" means the same thing in every run


def cost_inr(chars_in: int, chars_out: int) -> float:
    return round(chars_in / CHARS_PER_TOKEN * LEARN_COST_IN + chars_out / CHARS_PER_TOKEN * LEARN_COST_OUT, 4)


class Meter:
    """Counts the calls and characters of a chat callable, for the cost estimate."""

    def __init__(self, chat):
        self.chat, self.calls, self.chars_in, self.chars_out = chat, 0, 0, 0

    def __call__(self, messages):
        out = self.chat(messages)
        self.calls += 1
        self.chars_in += sum(len(m["content"]) for m in messages)
        self.chars_out += len(out or "")
        return out


class CountingInterpret:
    """Wraps the controller's interpret function: how many times the LLM was needed and what it cost (the real Interpreter keeps
    its own character counts)."""

    def __init__(self, inner):
        self.inner, self.calls = inner, 0

    async def __call__(self, text, record):
        self.calls += 1
        return await self.inner(text, record)

    @property
    def chars(self) -> tuple[int, int]:
        return getattr(self.inner, "chars_in", 0), getattr(self.inner, "chars_out", 0)


@dataclass
class CallResult:
    persona_id: str
    record: CallRecord
    stages: list[str] = field(default_factory=list)  # the stage after each customer turn
    customer_turns: int = 0
    ended: bool = False
    llm_calls: int = 0  # interpreter + customer
    cost_inr: float = 0.0
    error: str | None = None


def _history(record: CallRecord) -> list[tuple[str, str]]:
    return [(t.speaker, t.text) for t in record.turns]


async def run_persona(persona: dict, customer, lines, interpret, library=None, max_turns: int = MAX_TURNS, customer_meter: Meter | None = None
                      ) -> CallResult:
    counted = CountingInterpret(interpret)
    chars_before = counted.chars
    call = TextCall(persona["name"], lines, counted, objections=library, now=lambda: SIM_NOW, rng=random.Random(1))
    call.record.call_id = f"sim-{persona['id']}"
    result = CallResult(persona["id"], call.record)
    try:
        call.start()
        note = None
        while not call.ended and result.customer_turns < max_turns:
            kind, words, secs = split_reply(await customer.reply(_history(call.record), note))
            note = None
            result.customer_turns += 1
            if kind == "silence":
                call.record.turns.append(Turn("customer", "<silence>", 0.0))
                call.silence()
            else:
                await call.say(words or "ek minute")
                if kind == "hold" and call.record.hold:
                    for level, at in HOLD_TICKS:
                        if at <= secs and call.record.hold and not call.ended:
                            call.tick(level)
                    note = f"{secs} seconds passed while you looked; you are back on the line now"
            result.stages.append(call.record.stage)
        result.ended = call.ended
    except Exception as exc:  # one broken persona must not stop the run: the failure is the finding
        result.error = f"{type(exc).__name__}: {exc}"[:300]
    chars_after = counted.chars
    chars_in = chars_after[0] - chars_before[0] + (customer_meter.chars_in if customer_meter else 0)
    chars_out = chars_after[1] - chars_before[1] + (customer_meter.chars_out if customer_meter else 0)
    result.llm_calls = (counted.calls if getattr(interpret, "chars_in", None) is not None else 0) + (customer_meter.calls if customer_meter else 0)
    result.cost_inr = cost_inr(chars_in, chars_out)
    return result
