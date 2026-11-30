"""Natural mode: an LLM writes ONE spoken reply that conveys the controller's moves.

The controller stays the brain (it extracts answers, applies the gates and picks the moves). The responder
only phrases those moves. Whatever it writes goes through `guardrail()`; if anything fails, `write()` returns
None and the session plays the scripted utterances for that turn instead.
"""
import asyncio
import json
import logging
import re
import time
from collections import Counter
from collections.abc import Callable
from typing import Any

import yaml

from voice_agent.nlu.interpreter import _extract_json

log = logging.getLogger(__name__)

MAX_WORDS = 30        # the prompt asks for about 18
MAX_SENTENCES = 3     # the prompt asks for 2
HISTORY_TURNS = 8

BANNED = [
    r"₹", r"%", r"\brs\.?\s*\d", r"rupee", r"rupaye", r"रुपये", r"रुपए", r"रुपया", r"प्रतिशत", r"percent",
    r"guarantee", r"गारंटी", r"free installation", r"(मुफ़्त|मुफ्त|फ्री)\s+installation", r"installation\s+(free|फ्री|मुफ़्त)",
    r"discount", r"डिस्काउंट", r"छूट", r"insurance", r"बीमा", r"confirmed", r"कन्फर्म",
    r"confirm\s+(हो\s+(गया|गई)|कर\s+(दिया|लिया|दी))", r"limited", r"सीमित", r"बचत", r"\bsavings?\b", r"सस्ता",
    r"\bcheap", r"zero\s+bill", r"ज़ीरो\s+bill", r"(बिल|bill)\s+(बहुत\s+)?कम\s+(हो|होगा|हो\s+जाएगा)",
]
HUMAN_CLAIMS = [
    r"इंसान", r"insaan", r"\bhuman\b", r"असली", r"real person", r"मैं भी (एक )?(आम|साधारण)", r"मेरा\s+(घर|परिवार|बेटा|बेटी|पति)",
    r"मेरी\s+(family|बेटी|माँ|मां)", r"मेरे\s+(घर|परिवार|बच्चे)",
]
AI_WORDS = r"\bAI\b|\brobot\b|रोबोट|\bbot\b"
# Common Hindi words written in Latin letters; the voice engine reads those badly. (English words are fine.)
ROMAN_HINDI = {
    "hai", "hain", "hoon", "hu", "ho", "tha", "thi", "ka", "ki", "ke", "ko", "se", "mein", "aap",
    "aapka", "aapki", "aapke", "ji", "theek", "thik", "achha", "accha", "acha", "bahut", "bohot", "kya", "nahi",
    "nahin", "haan", "han", "hum", "hume", "humare", "aur", "par", "pe", "kab", "kaise", "kitna", "kitni", "kitne",
    "abhi", "phir", "fir", "sab", "kuch", "bata", "batao", "batayiye", "boliye", "bolo", "karo", "kijiye", "kijie",
    "dijiye", "liye", "wala", "wali", "wale", "lagta", "lagti", "samajh", "samjha", "chahiye", "chahte", "chahta",
    "ghar", "chhat", "bijli", "paisa", "paise", "tab", "jab", "toh", "lekin", "magar", "agar", "isliye",
    "tumhara", "mera", "meri", "mere", "unka", "yeh", "ye", "woh", "wo", "zaroor", "bilkul", "sahi",
}
def _digits(text: str) -> str:
    """ASCII digits, no thousands commas, so 3,000 and ३००० compare equal to 3000."""
    text = text.translate(str.maketrans("०१२३४५६७८९", "0123456789"))
    return re.sub(r"(?<=\d),(?=\d)", "", text)


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?::\d+)?", _digits(text)))


def has_roman_hindi(text: str) -> bool:
    """True if the reply has a common Hindi word written in Latin letters. (Words that are also English,
    such as "to", "the", "main" and "mat", are not in the list.)"""
    return any(w.lower() in ROMAN_HINDI for w in re.findall(r"[A-Za-z]+", text))


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.?!।])\s+", text.strip()) if s.strip()]


def guardrail(text: str, record: Any, moves: list, fact_sheet: dict | None = None) -> tuple[bool, str]:
    """(ok, reason). `reason` is "" when ok, otherwise a short machine-readable failure."""
    text = (text or "").strip()
    if not text:
        return False, "empty"
    if "{" in text or "}" in text or "```" in text:
        return False, "markup"
    if len(text.split()) > MAX_WORDS:
        return False, "too_long_words"
    if len(_sentences(text)) > MAX_SENTENCES:
        return False, "too_long_sentences"
    for pattern in BANNED:
        if re.search(pattern, text, re.I):
            return False, f"banned:{pattern}"
    for pattern in HUMAN_CLAIMS:
        if re.search(pattern, text, re.I):
            return False, "human_claim"
    if re.search(AI_WORDS, text, re.I) and not any(getattr(m, "line_id", "") == "faq_are_you_ai" for m in moves):
        return False, "mentions_ai"
    if has_roman_hindi(text):
        return False, "romanised_hindi"
    allowed = set()
    for turn in getattr(record, "turns", []):
        if turn.speaker == "customer":
            allowed |= _numbers(turn.text)
    for value in getattr(record, "fields", {}).values():
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            allowed |= _numbers(str(int(value)))
        elif isinstance(value, str):
            allowed |= _numbers(value)
    for slot in (fact_sheet or {}).get("slots", []):
        allowed |= set(slot.get("digits", []))
    invented = _numbers(text) - allowed
    if invented:
        return False, f"invented_number:{sorted(invented)[0]}"
    if any("?" in getattr(m, "text", "") for m in moves) and not text.rstrip().endswith("?"):
        return False, "missing_question"
    return True, ""


KNOWN_LABELS = {
    "bill_amount": "monthly electricity bill", "bill_over_1500": "bill is above 1500", "meter_status": "meter",
    "roof_type": "roof type", "roof_area_sqft": "roof area in sq ft", "property_type": "property type",
    "noc_ok": "can get NOC", "name_match": "house and meter are in the name of", "discom": "electricity company",
    "city": "city", "pincode": "pincode", "timeline": "wants solar by", "loan_interest": "interested in a loan",
    "subsidy_interest": "interested in subsidy",
}


def known_facts(fields: dict) -> str:
    """The call's known fields as plain 'label: value' lines, never a JSON or dict dump the model could echo."""
    lines = []
    for key, label in KNOWN_LABELS.items():
        value = fields.get(key)
        if value is None or value == "":
            continue
        if isinstance(value, bool):
            value = "yes" if value else "no"
        lines.append(f"- {label}: {value}")
    return "\n".join(lines) or "- nothing yet"


def load_persona(path=None) -> dict:
    from voice_agent.lines import content_file

    return yaml.safe_load(open(path or content_file("personas/pari.yaml"), encoding="utf-8"))  # (a persona's own file is passed by the call: personas.load_persona(id).style)


def load_fact_sheet(path=None) -> dict:
    from voice_agent.lines import content_file

    return yaml.safe_load(open(path or content_file("fact_sheet.yaml"), encoding="utf-8"))


class Responder:
    def __init__(self, chat: Callable[[list[dict]], str], persona: dict | None = None, fact_sheet: dict | None = None,
                 timeout_s: float = 2.5):
        self.chat = chat
        self.persona = persona if persona is not None else load_persona()
        self.fact_sheet = fact_sheet if fact_sheet is not None else load_fact_sheet()
        self.timeout_s = timeout_s
        self.stats: Counter = Counter()  # "generated" and "fallback:<reason>"
        self.last_failure: str | None = None

    # ---- prompt ---------------------------------------------------------------------------------
    def _system(self) -> str:
        p, f = self.persona, self.fact_sheet
        good = "\n".join(f'- Customer: {e["customer"]}\n  Moves: {e["moves"]}\n  Reply: {e["reply"]}'
                         for e in p.get("good_examples", []))
        bad = "\n".join(f'- "{e["reply"]}"  (wrong: {e["why"]})' for e in p.get("bad_examples", []))
        facts = "\n".join(f"- {x['text']}" for x in f.get("facts", []))
        slots = "; ".join(f"{s['label']} {s['spoken']}" for s in f.get("slots", []))
        never = "\n".join(f"- {x}" for x in f.get("never", []))
        style = "\n".join(f"- {x}" for x in p.get("style", []))
        return (
            f"{p['voice'].strip()}\n\nStyle:\n{style}\n\n"
            f"FACT SHEET: these are the only facts about {p.get('company', 'SolarSquare')} you may state. "
            f"Never add any other claim, number or promise.\n{facts}\nSlot times (tomorrow): {slots}\n\n"
            f"Never say:\n{never}\n\nGood replies:\n{good}\n\nBad replies:\n{bad}\n\n"
            'OUTPUT FORMAT: return ONLY a JSON object with exactly one key, {"reply": "<what you say aloud>"}. '
            "No other keys, and never any customer details (names, phone numbers, addresses, fields). "
            "The moves in the user message are what the call needs to convey this turn, written as scripted "
            "text. Say them in your own natural words, in the same order, and if a move is a question, END "
            "your reply with that question."
        )

    def _user(self, moves: list, record: Any, history: list, topic: str | None = None) -> str:
        talk = "\n".join(f"{'Pari' if t.speaker == 'bot' else 'Customer'}: {t.text}" for t in history)
        known = known_facts(getattr(record, "fields", {}))
        wanted = "\n".join(f"- [{m.line_id}] {m.text}" for m in moves)
        about = (f"\nThe customer's last remark was about: {topic}. You may open by responding to it in about 6 to 10 "
                 "words, then ask ONLY the question in the moves. Do not add any other question.\n") if topic else ""
        return (f"What you already know about the customer:\n{known}\n\n"
                f"Conversation so far:\n{talk or '(just started)'}\n{about}\nMoves to convey:\n{wanted}")

    def messages(self, moves: list, record: Any, history: list | None = None, topic: str | None = None) -> list[dict]:
        history = history if history is not None else list(getattr(record, "turns", []))[-HISTORY_TURNS:]
        return [{"role": "system", "content": self._system()},
                {"role": "user", "content": self._user(moves, record, history, topic)}]

    # ---- writing --------------------------------------------------------------------------------
    def _fail(self, reason: str, text: str = "") -> None:
        self.last_failure = reason
        self.stats[f"fallback:{reason}"] += 1
        log.warning("responder fell back to the script (%s): %r", reason, text[:200])

    async def write(self, moves: list, record: Any, history: list | None = None, topic: str | None = None) -> str | None:
        """The generated reply, or None if it failed or broke a guardrail (the caller then plays the script).
        One retry on a reply that is not the expected JSON, if the time budget allows."""
        self.last_failure = None
        deadline = time.monotonic() + self.timeout_s
        text = None
        for attempt in (1, 2):
            messages = self.messages(moves, record, history, topic)
            if attempt == 2:
                messages[-1] = {"role": "user", "content": messages[-1]["content"]
                                + '\n\nReminder: answer with ONLY {"reply": "..."} and nothing else.'}
            try:
                raw = await asyncio.wait_for(asyncio.to_thread(self.chat, messages),
                                             max(deadline - time.monotonic(), 0.01))
            except asyncio.TimeoutError:
                self._fail("timeout")
                return None
            except Exception as exc:
                self._fail(f"error:{type(exc).__name__}")
                return None
            meta = getattr(self.chat, "last_meta", None)
            if meta and meta.get("finish_reason") == "length":
                self._fail("cut_off", raw or "")
                return None
            try:
                data = _extract_json(raw or "")
                text = data.get("reply")
                if not isinstance(text, str):
                    raise ValueError("no reply")
                break
            except (ValueError, TypeError):
                if attempt == 1 and deadline - time.monotonic() > 0.4:
                    self.stats["retry"] += 1
                    log.info("responder reply was not the expected JSON, retrying: %r", (raw or "")[:160])
                    continue
                self._fail("invalid_json", raw or "")
                return None
        text = text.strip()
        ok, reason = guardrail(text, record, moves, self.fact_sheet)
        if not ok:
            self._fail(reason, text)
            return None
        self.stats["generated"] += 1
        return text
