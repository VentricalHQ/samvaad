"""The simulated customer: an LLM that plays a persona, or a scripted fake for offline runs."""
import json
import re

from voice_agent.nlu.interpreter import _extract_json

SILENCE = "<silence>"
HOLD = re.compile(r"^<hold (\d+)s>\s*(.*)$", re.S)

PROMPT = """You are playing a customer on a phone call with a solar company's calling agent (a bot named Pari). You are {name}, living in {city}.
Goal: {goal}
What you know about yourself (answer from this, do not invent other facts; if it is not here you do not know it): {profile}
How you behave: {style}
{behaviours}
Speak like a real Indian customer on a phone: Hinglish, mostly Hindi in Devanagari with English words the way a speech-to-text transcript shows them,
short (one or two sentences, often just a few words). Do not be helpful beyond what was asked. Never say you are playing a role.
You may reply "<silence>" if you say nothing. To ask the agent to wait while you look something up, reply "<hold 30s> ek minute dekh ke batata hoon"
(the number is how long you stay quiet). Reply ONLY with JSON: {{"reply": "<what you say>"}}"""


def split_reply(text: str) -> tuple[str, str, int]:
    """(kind, words, seconds): kind is "say", "silence" or "hold"."""
    text = (text or "").strip()
    if not text or text == SILENCE:
        return "silence", "", 0
    if m := HOLD.match(text):
        return "hold", m.group(2).strip(), int(m.group(1))
    return "say", text, 0


class ScriptedCustomer:
    """Says its script in order, then keeps quiet. For offline runs of the harness itself."""

    def __init__(self, script: list[str]):
        self.script = list(script)

    async def reply(self, history: list[tuple[str, str]], note: str | None = None) -> str:
        return self.script.pop(0) if self.script else SILENCE


class LLMCustomer:
    """Plays the persona with a chat model (JSON mode). It sees only what the bot said, never the bot's internals."""

    def __init__(self, chat, persona: dict):
        self.chat, self.persona = chat, persona

    def _system(self) -> str:
        p = self.persona
        behaviours = "Things you do during the call: " + "; ".join(p["behaviours"]) + "." if p.get("behaviours") else ""
        return PROMPT.format(name=p["name"], city=p.get("city", "Pune"), goal=p.get("goal", "find out what they want"),
                             profile=json.dumps(p.get("profile") or {}, ensure_ascii=False), style=p.get("style", "ordinary"),
                             behaviours=behaviours)

    async def reply(self, history: list[tuple[str, str]], note: str | None = None) -> str:
        import asyncio

        talk = "\n".join(f"{'Agent' if who == 'bot' else 'You'}: {text}" for who, text in history)
        user = f"The call so far:\n{talk}\n" + (f"({note})\n" if note else "") + "What do you say next? JSON only."
        try:
            raw = await asyncio.to_thread(self.chat, [{"role": "system", "content": self._system()}, {"role": "user", "content": user}])
            data = _extract_json(raw or "")
            return str(data.get("reply", "")) if isinstance(data, dict) else SILENCE
        except Exception:  # a failed customer turn is a silence, not a crash
            return SILENCE
