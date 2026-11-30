"""Lead score (rule-based, 0-100) and the post-call LLM summary."""
import asyncio
import json
import re
from collections.abc import Callable

from voice_agent.flow.record import CallRecord, Outcome
from voice_agent.nlu.parsers import normalize

_ZERO_OUTCOMES = {Outcome.NOT_QUALIFIED, Outcome.WRONG_NUMBER, Outcome.DO_NOT_CALL, Outcome.CALL_NOT_CONNECTED}
_MONTH = r"(mahine|mahina|month|महीने|महीना)"
# English variants too: the interpreter sometimes translates the customer's words
_SOON = re.compile(rf"\b(abhi|turant|immediately|asap|right\s+now|(is|this)\s+{_MONTH})\b|अभी|तुरंत|इस\s+{_MONTH}"
                   rf"|(?<!\d)(1|ek|एक|one)\s*{_MONTH}")
_THREE_MONTHS = re.compile(rf"(?<!\d)(3|teen|तीन|three)\s*{_MONTH}")


def _bill_points(fields: dict, flags: list[str]) -> int:
    bill = fields.get("bill_amount")
    if bill is None:
        return 10 if fields.get("bill_over_1500") is True or "bill_estimated" in flags else 0
    for floor, pts in ((8000, 30), (4000, 25), (2500, 20), (1500, 12)):
        if bill >= floor:
            return pts
    return 0


def _timeline_points(timeline: str | None) -> int:
    if not timeline:
        return 0
    t = normalize(timeline)
    if _SOON.search(t):
        return 15
    return 10 if _THREE_MONTHS.search(t) else 5


def lead_score(record: CallRecord) -> int:
    if record.outcome in _ZERO_OUTCOMES:
        return 0
    f = record.fields
    if record.outcome == Outcome.HANDOVER and "bill_amount" not in f and "bill_over_1500" not in f:
        return 0  # nothing was learned about the lead; the defaults below must not make it look warm
    area = f.get("roof_area_sqft")
    score = _bill_points(f, record.flags)
    score += {"rcc": 15, "tin_square": 10}.get(f.get("roof_type"), 0)
    score += 5 if area is None else 15 if area >= 500 else 10 if area >= 250 else 0
    score += _timeline_points(f.get("timeline"))
    score += 5 if f.get("loan_interest") or f.get("subsidy_interest") else 0
    score += 20 if f.get("slot") else 0
    if sum(1 for t in record.turns if t.sentiment == "irritated") >= 2:
        score -= 10
    return max(0, min(100, score))


SUMMARY_KEYS = {"interested", "objections", "summary"}
MAX_SUMMARY_WORDS = 100


async def summarize(record: CallRecord, chat: Callable[[list[dict]], str]) -> str:
    transcript = "\n".join(f"{t.speaker}: {t.text}" for t in record.turns)
    messages = [
        {"role": "system", "content": "You summarise a SolarSquare lead-qualification phone call for the sales team. "
                                      "Say the customer's interest level, any objections, and overall sentiment. "
                                      "Use only what was said. Maximum 60 words, plain English."},
        {"role": "user", "content": f"Collected fields: {record.fields}\n\nTranscript:\n{transcript}"},
    ]
    try:
        reply = (await asyncio.to_thread(chat, messages)).strip()
    except Exception:  # the LLM being down must not leave the call without a summary
        return _template_summary(record)
    return _valid_summary(reply) or _template_summary(record)


def _valid_summary(reply: str) -> str | None:
    """The reply as a readable summary, or None when it is empty, malformed, someone else's JSON, or too long."""
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", reply).strip()
    if not text:
        return None
    if "{" in text or text.startswith("["):  # JSON, or something that tried to be
        try:
            data = json.loads(text)
        except ValueError:
            return None
        if not isinstance(data, dict) or not SUMMARY_KEYS & set(data):
            return None
        text = _readable(text)
    return text if len(text.split()) <= MAX_SUMMARY_WORDS else None


def _template_summary(record: CallRecord) -> str:
    f, flags = record.fields, record.flags
    interested = f.get("interested")
    if interested is None:
        interested = False if "not_interested" in (f.get("objections") or []) or record.sub_outcome == "Not Interested" else None
    outcome = record.outcome.value if record.outcome else "unknown"
    parts = [f"Interested: {'yes' if interested else 'no' if interested is False else 'unclear'}.",
             f"Outcome: {outcome}" + (f" ({record.sub_outcome})" if record.sub_outcome else "") + "."]
    roof = {"rcc": "RCC roof", "tin_round": "tin roof (round pipe)", "tin_square": "tin roof (square pipe)"}.get(f.get("roof_type"), None)
    facts = [x for x in (f"bill about ₹{f['bill_amount']}" if f.get("bill_amount") else None, roof,
                         f"{f['roof_area_sqft']} sq ft" if f.get("roof_area_sqft") else None, f.get("city"), f.get("discom")) if x]
    if facts:
        parts.append("Customer: " + ", ".join(facts) + ".")
    if f.get("slot_label") or f.get("visit_date"):
        parts.append("Visit: " + " on ".join(x for x in (f.get("slot_label"), f.get("visit_date")) if x) + ".")
    if f.get("callback_label"):
        parts.append(f"Callback: {f['callback_label']}.")
    if f.get("objections"):
        parts.append("Objections raised: " + ", ".join(f["objections"]).replace("_", " ") + ".")
    if f.get("questions"):
        parts.append("Questions asked: " + "; ".join(f["questions"]) + ".")
    unknown = [flag.removesuffix("_unknown").removesuffix("_estimated").replace("_", " ")
               for flag in flags if flag.endswith(("_unknown", "_estimated"))]
    if unknown:
        parts.append("To verify at the visit: " + ", ".join(dict.fromkeys(unknown)) + ".")
    return " ".join(parts)


def _readable(reply: str) -> str:
    """The chat runs in JSON mode, so a summary may come back as '{"interested": true, ...}'. Render that as English."""
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", reply).strip()
    try:
        data = json.loads(text)
    except ValueError:
        return reply
    if not isinstance(data, dict):
        return reply
    parts = []
    for key, value in data.items():
        if value is None or value == "" or value == [] or value == {}:
            continue
        shown = ("yes" if value else "no") if isinstance(value, bool) else \
            "; ".join(map(str, value)) if isinstance(value, list) else str(value)
        parts.append(shown.rstrip(".") + "." if key == "summary" else f"{key.replace('_', ' ').capitalize()}: {shown.rstrip('.')}.")
    parts.sort(key=lambda p: 0 if not (": " in p[:40]) else 1)  # a free-text summary leads
    return " ".join(parts) if parts else reply
