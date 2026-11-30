"""Reading a human tele-caller's recorded call: who is the agent, what happened, and how the human's replies compare with the
lines the bot is approved to say. Uses the reviewer chat (nlu.review.make_review_chat).

Like nlu.review, the model's answer is only a set of pointers: every text in the result is taken from the real transcript (never
from the model), types and topics are checked, and everything is scrubbed of personal data. Nothing here changes how the bot behaves.
"""
import logging
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Any

from voice_agent.nlu.interpreter import _extract_json
from voice_agent.nlu.review import (MAX_TEXT, OBJECTION_TYPES, REVIEW_TIMEOUT_S, _call_with_timeout, _int, _scrub, _snake)
from voice_agent.objections import ObjectionLibrary

log = logging.getLogger(__name__)

OUTCOMES = ("meeting_booked", "callback", "not_interested", "no_decision", "other", "unclear")
VERDICTS = ("human_better", "bot_better", "similar")
RECOVERY = ("recovered", "lost")
MAX_FLOW, MAX_RAPPORT, MAX_MOMENTS, MAX_PHRASE = 12, 8, 20, 120

ROLES_PROMPT = """You read part of a recorded phone call between a SolarSquare tele-caller (rooftop solar, Hindi/Hinglish) and a
customer. The speakers are labelled by number. Decide which speaker is the SolarSquare caller (the agent) and which is the customer.
The agent introduces themselves from SolarSquare, asks the questions, explains the process and offers the visit; the customer answers,
asks and objects. Return ONLY JSON: {"roles": {"<speaker>": "agent" | "customer", ...}} with every speaker listed."""

ANALYSIS_PROMPT = """You analyse one finished sales phone call made by a human SolarSquare tele-caller (rooftop solar, Hindi/Hinglish),
so a voice bot can learn from them. The transcript is numbered; turn_index is the number in square brackets.

Objection types you may use, and no others: {types}.
An objection is a concern that could be answered (price, rain, upkeep, roof safety, wanting to think, asking family, other providers,
trust, a vague lack of interest). A flat refusal is not an objection. A question is a real question about solar or the process; a customer stating their own
situation (their bill, roof or city) or agreeing is NOT a question.

Return ONLY a JSON object:
{{"flow": ["<stage>", ...],
 "objections": [{{"turn_index": N, "type": "<type>", "outcome_after": "recovered" | "lost"}}],
 "questions": [{{"turn_index": N, "topic": "<short_snake_case>"}}],
 "rapport_phrases": ["<a short phrase the AGENT said word for word that built trust>"],
 "outcome": "meeting_booked" | "callback" | "not_interested" | "no_decision" | "other"}}
- flow: the stages of the call in order, a few words each (for example "greeting", "interest check", "bill", "roof", "slot").
- objections / questions: customer turns only (turn_index of a CUSTOMER turn). outcome_after: did the customer move on after the
  agent's reply (recovered) or drop the point and the call (lost).
- rapport_phrases: copy exact words the agent said; at most {cap}.
At most {cap} objections and {cap} questions; include only clear cases. NEVER put personal data (names, phone numbers, addresses,
emails, exact amounts) in any field."""

COMPARE_PROMPT = """You judge how a human SolarSquare tele-caller answered a customer, set beside the line our voice bot is approved to
say for the same moment (Hindi/Hinglish). For each numbered moment decide whether the human's reply was better (human_better), the
bot's approved line was better (bot_better) or they are about as good (similar). Better means clearer, warmer, more convincing and
free of promises, figures and prices. Return ONLY JSON:
{"comparisons": [{"turn_index": N, "verdict": "human_better" | "bot_better" | "similar"}]}"""


class AnalysisError(RuntimeError):
    """The model gave no usable analysis."""


def _why(exc: Exception) -> str:
    """What went wrong, for the log and the call's error. An SDK ApiError has an empty repr; its status and body say what happened."""
    status = getattr(exc, "status_code", None)
    if status is not None:
        return f"{type(exc).__name__} {status}: {getattr(exc, 'body', None)}"[:200]
    return f"{type(exc).__name__}: {exc}"[:200]


def _ask(chat: Callable, system: str, user: str, timeout_s: float) -> dict:
    raw = _call_with_timeout(chat, [{"role": "system", "content": system}, {"role": "user", "content": user}], timeout_s)
    return _extract_json(raw or "")


def _render_segments(segments: Sequence[dict], limit: int = 40) -> str:
    return "\n".join(f"speaker {s['speaker']}: {s['text']}" for s in segments[:limit])


def default_roles(segments: Sequence[dict]) -> dict[str, str]:
    """The caller speaks first on an outbound call: the first speaker is the agent, everyone else a customer."""
    speakers = list(dict.fromkeys(s["speaker"] for s in segments))
    return {sp: ("agent" if i == 0 else "customer") for i, sp in enumerate(speakers)}


def assign_roles(chat: Callable, segments: Sequence[dict], timeout_s: float = REVIEW_TIMEOUT_S) -> dict[str, str]:
    """{speaker: "agent" | "customer"}. A model answer that does not name exactly the speakers heard, or does not give both roles, is
    ignored for the default (see default_roles); the recording is not worth failing over."""
    fallback = default_roles(segments)
    try:
        roles = _ask(chat, ROLES_PROMPT, "Start of the call:\n" + _render_segments(segments), timeout_s).get("roles")
        wanted = {"agent", "customer"} if len(fallback) > 1 else {"agent"}  # a one-voice recording has no customer
        if isinstance(roles, Mapping) and set(roles) == set(fallback) and set(roles.values()) <= {"agent", "customer"} \
                and (set(roles.values()) == wanted or len(fallback) == 1):
            return dict(roles)
    except FutureTimeout:
        log.warning("human call roles timed out")
    except Exception as exc:
        log.warning("human call roles failed: %s", _why(exc))
    return fallback


def build_turns(segments: Sequence[dict], roles: Mapping[str, str]) -> list[dict]:
    """Segments as turns {speaker: agent|customer, text, start_s}: consecutive segments of one role are one turn."""
    turns: list[dict] = []
    for seg in segments:
        who = roles.get(seg["speaker"], "customer")
        if turns and turns[-1]["speaker"] == who:
            turns[-1]["text"] += " " + seg["text"]
        else:
            turns.append({"speaker": who, "text": seg["text"], "start_s": seg["start_s"]})
    return turns


def _render_turns(turns: Sequence[dict]) -> str:
    return "\n".join(f"[{i}] {t['speaker']}: {t['text']}" for i, t in enumerate(turns))


def _reply_after(turns: Sequence[dict], i: int) -> str | None:
    return next((t["text"] for t in turns[i + 1:] if t["speaker"] == "agent"), None)


def _clean(text: str, terms: Sequence[str], cap: int = MAX_TEXT) -> str:
    return _scrub(text, terms)[:cap]


def _validate(data: Mapping, turns: Sequence[dict], terms: Sequence[str], topics: Sequence[str] | None = None) -> dict:
    customer = {i for i, t in enumerate(turns) if t["speaker"] == "customer"}
    agent_text = " ".join(t["text"].lower() for t in turns if t["speaker"] == "agent")
    out: dict[str, Any] = {"flow": [], "objections": [], "questions": [], "rapport_phrases": [], "outcome": "unclear"}
    flow = data.get("flow")
    out["flow"] = [_clean(s, terms, 60) for s in flow if isinstance(s, str) and s.strip()][:MAX_FLOW] if isinstance(flow, list) else []
    seen: set[int] = set()
    for item in data.get("objections") if isinstance(data.get("objections"), list) else []:
        if len(out["objections"]) >= MAX_MOMENTS or not isinstance(item, Mapping):
            continue
        i = _int(item.get("turn_index"))
        if i not in customer or i in seen or item.get("type") not in OBJECTION_TYPES or item.get("outcome_after") not in RECOVERY:
            continue
        seen.add(i)
        reply = _reply_after(turns, i)
        out["objections"].append({"turn_index": i, "customer_text": _clean(turns[i]["text"], terms), "type": item["type"],
                                  "agent_response_text": _clean(reply, terms) if reply else None, "outcome_after": item["outcome_after"]})
    seen = set()
    for item in data.get("questions") if isinstance(data.get("questions"), list) else []:
        if len(out["questions"]) >= MAX_MOMENTS or not isinstance(item, Mapping):
            continue
        i, topic = _int(item.get("turn_index")), _snake(item.get("topic"))
        if i not in customer or i in seen or topic is None or (topics is not None and topic not in topics):
            continue
        seen.add(i)
        reply = _reply_after(turns, i)
        out["questions"].append({"turn_index": i, "text": _clean(turns[i]["text"], terms), "topic": topic,
                                 "agent_answer_text": _clean(reply, terms) if reply else None})
    phrases = data.get("rapport_phrases")
    for p in phrases if isinstance(phrases, list) else []:
        if isinstance(p, str) and 2 <= len(p.strip()) <= MAX_PHRASE and p.strip().lower() in agent_text:
            clean = _clean(p.strip(), terms, MAX_PHRASE)
            if clean not in out["rapport_phrases"] and len(out["rapport_phrases"]) < MAX_RAPPORT:
                out["rapport_phrases"].append(clean)
    out["outcome"] = data["outcome"] if data.get("outcome") in OUTCOMES else "unclear"
    return out


def _bot_line(library: ObjectionLibrary, kind: str, type_: str) -> str | None:
    if kind == "objection":
        rows = library.items(type=type_, kind="rebuttal", status="approved")
        return rows[0]["text"] if rows else None
    answer = library.qa_answer(type_)
    return answer["answer_text"] if answer else None


def _moments(analysis: Mapping, library: ObjectionLibrary) -> list[dict]:
    """The objection and question moments the human answered and the library has an approved line for."""
    rows = [("objection", o["turn_index"], o["type"], o["agent_response_text"]) for o in analysis["objections"]]
    rows += [("question", q["turn_index"], q["topic"], q["agent_answer_text"]) for q in analysis["questions"]]
    out = []
    for kind, i, type_, human in rows:
        bot = _bot_line(library, kind, type_)
        if human and bot:
            out.append({"turn_index": i, "kind": kind, "type": type_, "human_line": human, "bot_line": bot})
    return out


def compare(chat: Callable, moments: Sequence[dict], turns: Sequence[dict], timeout_s: float = REVIEW_TIMEOUT_S) -> list[dict]:
    """The moments with the model's verdict added; a moment without a valid verdict is left out. Never raises."""
    if not moments:
        return []
    user = "\n\n".join(f"Moment [{m['turn_index']}] ({m['type']})\nCustomer: {turns[m['turn_index']]['text']}\n"
                       f"Human caller: {m['human_line']}\nBot's approved line: {m['bot_line']}" for m in moments)
    try:
        raw = _ask(chat, COMPARE_PROMPT, user, timeout_s).get("comparisons")
    except Exception as exc:  # the analysis is still worth keeping
        log.warning("human call comparison failed: %s", _why(exc))
        return []
    verdicts: dict[int, str] = {}
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, Mapping) and item.get("verdict") in VERDICTS and _int(item.get("turn_index")) is not None:
            verdicts.setdefault(item["turn_index"], item["verdict"])
    return [{**m, "verdict": verdicts[m["turn_index"]]} for m in moments if m["turn_index"] in verdicts]


def analyse(chat: Callable, turns: Sequence[dict], library: ObjectionLibrary, scrub_terms: Sequence[str] = (),
            timeout_s: float = REVIEW_TIMEOUT_S, topics: Sequence[str] | None = None, with_comparison: bool = True) -> dict:
    """{flow, objections, questions, rapport_phrases, outcome, bot_comparison} for the call's turns (agent/customer).
    Raises AnalysisError if the model gives nothing usable; a failed comparison only leaves bot_comparison empty.
    `with_comparison=False` skips the second chat call (the comparison with the bot's lines).
    `topics`: when given, a question's topic must be one of these ids (the Q&A bank's), and the model is told so."""
    system = ANALYSIS_PROMPT.format(types=", ".join(OBJECTION_TYPES), cap=MAX_RAPPORT)
    if topics is not None:
        system += "\nA question's topic must be exactly one of these ids, and a question that fits none of them is left out: " + ", ".join(topics) + "."
    try:
        data = _ask(chat, system, "Transcript (turn numbers in brackets):\n" + _render_turns(turns), timeout_s)
    except FutureTimeout as exc:
        raise AnalysisError("the analysis timed out") from exc
    except Exception as exc:
        raise AnalysisError(f"no usable analysis: {_why(exc)}") from exc
    result = _validate(data, turns, scrub_terms, topics)
    moments = _moments(result, library) if with_comparison else []
    for m in moments:
        m["human_line"] = _clean(m["human_line"], scrub_terms)
    result["bot_comparison"] = compare(chat, moments, turns, timeout_s)
    return result
