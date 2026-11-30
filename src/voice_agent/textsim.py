"""Text-mode call simulator: run the real controller and line library without audio or STT."""
import argparse
import asyncio
import re
import time
from collections.abc import Awaitable, Callable

from voice_agent.flow.controller import Controller, Reply
from voice_agent.flow.record import CallRecord, Turn
from voice_agent.lines import LineLibrary, assets_dir, content_path
from voice_agent.nlu.types import Intent, Interpretation

Interpret = Callable[[str, CallRecord], Awaitable[Interpretation]]


async def offline_interpret(text: str, record: CallRecord) -> Interpretation:
    return Interpretation(Intent.OTHER, {})


def load_lines() -> LineLibrary:
    return LineLibrary.load(content_path(), voice_key="text", assets_dir=assets_dir())


class TextCall:
    """One simulated call. Keeps the record's turns up to date like the real session does."""

    def __init__(self, name: str, lines: LineLibrary, interpret: Interpret, agent_name: str = "Pari", objections=None, now=None,
                 rng=None):
        self.record = CallRecord(call_id="textsim", lead_name=name, started_at=time.time())
        self.controller = Controller(self.record, lines, interpret, agent_name, rng=rng, now=now, objections=objections)

    def start(self) -> Reply:
        return self._note(self.controller.start())

    async def say(self, text: str) -> Reply:
        if tick := re.fullmatch(r"<tick (\d)>", text):  # a persona line standing for "the customer stayed quiet for a while" during a hold
            return self._note(self.controller.on_hold_tick(int(tick.group(1))) or Reply([]))
        self.record.turns.append(Turn("customer", text, time.time()))
        return self._note(await self.controller.on_customer(text))

    def tick(self, level: int) -> Reply:
        """The customer stayed quiet for a while during a hold."""
        return self._note(self.controller.on_hold_tick(level) or Reply([]))

    def silence(self) -> Reply:
        return self._note(self.controller.on_silence())

    def _note(self, reply: Reply) -> Reply:
        for u in reply.utterances:
            self.record.turns.append(Turn("bot", u.text, time.time(), line_id=u.line_id))
        return reply

    @property
    def ended(self) -> bool:
        return self.record.stage == "ended"


async def run_script(name: str, customer_lines: list[str], lines: LineLibrary, interpret: Interpret) -> tuple[CallRecord, int]:
    """Feed scripted customer lines until the call ends. Returns the record and how many lines were used."""
    call = TextCall(name, lines, interpret)
    call.start()
    used = 0
    for text in customer_lines:
        if call.ended:
            break
        await call.say(text)
        used += 1
    return call.record, used


async def _interactive(name: str, offline: bool) -> None:
    lines = load_lines()
    if offline:
        interpret: Interpret = offline_interpret
    else:
        from voice_agent.config import load_settings
        from voice_agent.nlu.interpreter import Interpreter, sarvam_chat

        interpret = Interpreter(sarvam_chat(load_settings()), lines.faq_index())
    call = TextCall(name, lines, interpret)

    def show(reply: Reply) -> None:
        for u in reply.utterances:
            print(f"bot: {u.text}")
        r = call.record
        print(f"     [stage={r.stage} fields={r.fields} flags={r.flags} outcome={r.outcome} {r.sub_outcome or ''}]")

    show(call.start())
    while not call.ended:
        try:
            text = input("you: ").strip()
        except EOFError:
            break
        if text:
            show(await call.say(text))


def main() -> None:
    ap = argparse.ArgumentParser(description="Text-mode call simulator")
    ap.add_argument("--name", default="Pankaj")
    ap.add_argument("--offline", action="store_true", help="parsers only, no LLM")
    args = ap.parse_args()
    asyncio.run(_interactive(args.name, args.offline))


if __name__ == "__main__":
    main()
