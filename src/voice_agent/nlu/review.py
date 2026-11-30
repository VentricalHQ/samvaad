"""After a call: an LLM reads the transcript next to what the system detected and flags what it got wrong.

The result is only ever a set of SUGGESTIONS for a human to approve in the console; nothing here changes how the
bot behaves. The model's answer is validated strictly: it can only point at real customer turns, can only use the
objection types we have, and its reasons are scrubbed of personal data.
"""
import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from voice_agent.nlu.interpreter import _extract_json
from voice_agent.nlu.types import FIELD_DOMAINS

log = logging.getLogger(__name__)

OBJECTION_TYPES = sorted(FIELD_DOMAINS["objection_type"])
# Things a customer says that are NOT objections but that the reviewer may still say the system took for the wrong thing
# (or missed): a suggested_type can be one of these as well as one of the nine objection types. The learning module maps them.
CATEGORIES = ["annoyance", "feedback", "hurry", "hold", "callback", "dont_know", "dnc", "wrong_person", "repeat"]  # the library's intent ids
SUGGESTION_TYPES = OBJECTION_TYPES + CATEGORIES
ALIASES = {"complaint": "annoyance", "repeat_request": "repeat", "wrong_number": "wrong_person", "busy": "callback"}  # what a reviewer may still say
REVIEW_MODEL = "sarvam-105b"  # the default reviewer; REVIEW_MODEL in the environment overrides it
REVIEW_TIMEOUT_S = 20.0       # it runs offline after the call, so it may take its time
REVIEW_MAX_TOKENS = 2500      # generous: up to 32 items with reasons
MAX_ITEMS = 8        # per list
MAX_REASON = 200
MAX_TEXT = 300
MAX_DRAFT = 280  # a draft answer for a new question (a person checks the facts and edits it before it can be spoken)
LISTS = ("missed", "mislabeled", "false_alarms", "unanswered_questions")

SYSTEM_PROMPT = """You review one finished sales-qualification phone call for SolarSquare (rooftop solar, Hindi/Hinglish)
and find where the bot's understanding of the CUSTOMER went wrong. You are given the numbered transcript and, for each
customer turn, what the system detected (an intent, and an objection type if it was an objection).

Objection types you may use: {types}.
An objection is a concern that could be answered (price, rain, upkeep, roof safety, wanting to think, asking family,
comparing providers, trust, a vague lack of interest). A flat refusal or a request not to be called is not an objection.
Things that are NOT objections, which you may also give as suggested_type: {categories}.
- annoyance: annoyance at the bot or its questions (for example "आप बहुत सवाल पूछ रहे हैं", "kitne sawal poochoge").
- feedback: a comment about how the bot speaks (pronunciation, pace, voice, style).
- hurry: agrees to talk but is short of time ("ठीक है बोलिए पर जल्दी").
- hold: asks the bot to wait while they look for something ("ek minute").
- callback: wants to be called at another time.
- dont_know: says they do not know the answer ("नहीं पता").
- dnc: does not want to be called again.
- wrong_person: the person is not the lead, or the number is wrong.
- repeat: asks to hear the question again, or did not understand.
Annoyance at the bot or its questions is annoyance; it is NOT think_later and not an objection about solar.

Return ONLY a JSON object with exactly these four lists (each may be empty):
{{"missed": [{{"turn_index": N, "suggested_type": "<type>", "reason": "<short>"}}],
 "mislabeled": [{{"turn_index": N, "suggested_type": "<type>", "reason": "<short>"}}],
 "false_alarms": [{{"turn_index": N, "reason": "<short>"}}],
 "unanswered_questions": [{{"turn_index": N, "topic": "<short_snake_case>", "reason": "<short>", "draft_answer": "<short answer or empty>"}}]}}
- missed: the customer raised an objection and the system did not detect one.
- mislabeled: the system detected an objection, but of a different type than the right one.
- false_alarms: the system detected an objection that the customer did not raise.
- unanswered_questions: the customer asked a real question that the bot did not answer. For each, "draft_answer" is a short answer (one or two sentences, Hindi/Hinglish as spoken
  on a phone call) written ONLY from these facts; if the facts do not cover the question, or it needs a figure, a price or a promise, leave it "" (an empty string):
{facts}
Go through EVERY customer turn one by one. For each, check it against the objection types above and against
"is this a real question the bot left unanswered?", even when "detected" says nothing or "answer". Read the bot turn
just before it: the customer was answering that question. Do not skip a turn because the system looked content.
Examples (the JSON shown is only the shape of a finding, not the customer's data):
- Customer "ye to bahut mehenga hoga", detected "answer" -> MISSED, suggested_type "price".
- Customer "bijli ka bill bahut aata hai", detected "objection:price" -> a false alarm: it complains about the
  electricity bill, not the cost of solar, so put it in false_alarms.
- Customer "panels ko saaf kaun karega", detected "question", and the next bot turn moved on -> unanswered_questions.
turn_index is the number in square brackets of a CUSTOMER turn. At most {cap} items per list; include only clear cases.
Reasons are one short sentence about the remark in general terms. NEVER put personal data in a reason: no names,
phone numbers, addresses, emails or exact amounts."""


def _get(turn: Any, key: str, default=None):
    return turn.get(key, default) if isinstance(turn, Mapping) else getattr(turn, key, default)


def _scrub(text: str, terms: Sequence[str] = ()) -> str:
    """Remove personal data: emails, long digit runs (phones, pincodes), and any given names."""
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "[email]", text)
    text = re.sub(r"\d[\d\s-]{4,}\d", "[number]", text)
    for term in terms:
        if term and len(term) >= 2:
            text = re.sub(re.escape(term), "[name]", text, flags=re.I)
    return " ".join(text.split())


def _detected_map(detected: Any) -> dict[int, str]:
    """{turn_index: label} from a dict, or from a list of (index, label) pairs / dicts with index and label."""
    out: dict[int, str] = {}
    items = detected.items() if isinstance(detected, Mapping) else (detected or [])
    for item in items:
        try:
            if isinstance(item, Mapping):
                index, label = item["turn_index"], item.get("label") or item.get("detected")
            else:
                index, label = item
            out[int(index)] = str(label)
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _snake(topic: Any) -> str | None:
    if not isinstance(topic, str):
        return None
    topic = re.sub(r"[^a-z0-9_]+", "_", topic.strip().lower()).strip("_")
    return topic if re.fullmatch(r"[a-z][a-z0-9_]{1,39}", topic) else None


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def empty_review() -> dict:
    return {name: [] for name in LISTS}


def _render(turns: Sequence, detected: dict[int, str]) -> str:
    """EVERY turn, in order, bot turns included with their line ids (consecutive bot turns, such as an
    acknowledgment followed by the question, each keep their own numbered line)."""
    customer = sum(1 for t in turns if _get(t, "speaker") == "customer")
    lines = [f"({len(turns)} turns: {customer} customer, {len(turns) - customer} bot)"]
    for i, turn in enumerate(turns):
        who = "customer" if _get(turn, "speaker") == "customer" else "bot"
        tag = f" ({_get(turn, 'line_id')})" if who == "bot" and _get(turn, "line_id") else ""
        lines.append(f"[{i}] {who}{tag}: {_get(turn, 'text', '')}")
        if who == "customer":
            lines.append(f"    detected: {detected.get(i, 'nothing')}")
    return "\n".join(lines)


def validate_review(data: Any, turns: Sequence, detected: dict[int, str], scrub_terms: Sequence[str] = ()) -> dict:
    """The model's reply as the four capped lists, with every malformed item dropped. Never raises."""
    result = empty_review()
    if not isinstance(data, Mapping):
        return result
    customer = {i: _get(t, "text", "") for i, t in enumerate(turns) if _get(t, "speaker") == "customer"}
    for name in LISTS:
        raw = data.get(name)
        seen: set[int] = set()
        for item in raw if isinstance(raw, list) else []:
            if len(result[name]) >= MAX_ITEMS:
                break
            if not isinstance(item, Mapping):
                continue
            index = _int(item.get("turn_index"))
            reason = item.get("reason")
            if index not in customer or index in seen or not isinstance(reason, str) or not reason.strip():
                continue
            entry = {"turn_index": index, "text": _scrub(str(customer[index]), scrub_terms)[:MAX_TEXT]}
            if name in ("missed", "mislabeled"):
                suggested = item.get("suggested_type")
                suggested = ALIASES.get(suggested, suggested) if isinstance(suggested, str) else suggested
                if suggested not in SUGGESTION_TYPES:
                    continue
                if name == "mislabeled":
                    entry["detected"] = detected.get(index) or str(item.get("detected") or "")
                    if not entry["detected"] or ALIASES.get(entry["detected"].split(":")[-1], entry["detected"].split(":")[-1]) == suggested:
                        continue  # nothing was detected, or it was already right
                entry["suggested_type"] = suggested
            elif name == "false_alarms":
                entry["detected"] = detected.get(index) or str(item.get("detected") or "")
                if not entry["detected"] or entry["detected"] == "nothing":
                    continue
            else:
                topic = _snake(item.get("topic"))
                if topic is None:
                    continue
                entry["topic"] = topic
                draft = item.get("draft_answer")
                if isinstance(draft, str) and draft.strip():
                    draft = _scrub(draft, scrub_terms)[:MAX_DRAFT]
                    from voice_agent.objections import claims_check

                    if claims_check(draft) is None:  # a draft with a figure, a promise or a banned claim is dropped, not "fixed"
                        entry["draft_answer"] = draft
            entry["reason"] = _scrub(reason, scrub_terms)[:MAX_REASON]
            seen.add(index)
            result[name].append(entry)
    return result


def make_review_chat(settings, model: str | None = None) -> Callable[[list[dict]], str]:
    """The default reviewer: sarvam in JSON mode at temperature 0.2 with a generous token budget. The model is
    `model`, else REVIEW_MODEL from the environment, else sarvam-105b. To use another provider, pass any other
    `chat(messages) -> str` callable to review_transcript; nothing else here changes."""
    from voice_agent.nlu.interpreter import sarvam_chat

    return sarvam_chat(settings, temperature=0.2, model=model or os.environ.get("REVIEW_MODEL") or REVIEW_MODEL,
                       max_tokens=REVIEW_MAX_TOKENS)


def model_name(chat: Callable) -> str:
    """Which model a chat callable talks to ("custom" if it does not say)."""
    return getattr(chat, "model_name", None) or "custom"


def _call_with_timeout(chat: Callable, messages: list[dict], timeout_s: float) -> str:
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        return pool.submit(chat, messages).result(timeout=timeout_s)
    finally:
        pool.shutdown(wait=False)  # a call that never returns must not hold up the analysis


def review_transcript(chat: Callable[[list[dict]], str], transcript_turns: Sequence, detected: Any,
                      scrub_terms: Sequence[str] = (), timeout_s: float = REVIEW_TIMEOUT_S) -> dict:
    """Ask the model what the system got wrong in this call. `chat` is the usual sync chat callable (JSON mode,
    temperature 0.2), injectable so another provider can be plugged in. Any failure, a timeout or junk JSON gives
    the empty result."""
    labels = _detected_map(detected)
    from voice_agent.nlu.responder import load_fact_sheet

    try:
        facts = "\n".join(f"- {f['text']}" for f in load_fact_sheet().get("facts", []))
    except Exception:  # no fact sheet: no drafts (the questions are still listed)
        facts = "- (no facts available: leave every draft_answer empty)"
    system = SYSTEM_PROMPT.format(types=", ".join(OBJECTION_TYPES), categories=", ".join(CATEGORIES), cap=MAX_ITEMS, facts=facts)
    user = "Transcript (turn numbers in brackets):\n" + _render(transcript_turns, labels)
    log.debug("call review prompt: %d turns rendered", len(transcript_turns))
    try:
        raw = _call_with_timeout(chat, [{"role": "system", "content": system}, {"role": "user", "content": user}], timeout_s)
        return validate_review(_extract_json(raw or ""), transcript_turns, labels, scrub_terms)
    except FutureTimeout:
        log.warning("call review timed out after %.0fs", timeout_s)
        return empty_review()
    except Exception as exc:
        log.warning("call review failed: %r", exc)
        return empty_review()


def run_review(chat: Callable[[list[dict]], str], transcript_turns: Sequence, detected: Any,
               scrub_terms: Sequence[str] = (), timeout_s: float = REVIEW_TIMEOUT_S) -> dict:
    """The analysis result to store: the review plus which model produced it, {"model": ..., "review": {...}}."""
    return {"model": model_name(chat),
            "review": review_transcript(chat, transcript_turns, detected, scrub_terms, timeout_s)}


def count_suggestions(review: Mapping) -> int:
    return sum(len(review.get(name, [])) for name in LISTS)
