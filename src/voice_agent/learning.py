"""Learning from every call. When a call ends: the customer turns that were objections, questions, "I don't know" or not understood become
instances; a reviewing LLM (one call per call) finds what the parsers missed or mislabelled; its findings become SUGGESTED library entries
(never approved, never rebuttal text) for the operator to approve in the Objections page; and per-rebuttal stats are kept up to date.

Files under DATA_DIR/learning: instances.jsonl, runs.jsonl, stats.json."""
import asyncio
import hashlib
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from voice_agent.flow.record import CallRecord, Outcome
from voice_agent.nlu.parsers import normalize
from voice_agent.objections import INTENT_TYPE_OF_VALUE, INTENT_TYPES, TYPES, ObjectionLibrary, effect_for

log = logging.getLogger(__name__)

INTERESTING = {"objection", "not_interested", "ask_family", "competitor", "question", "dont_know", "other"}
INBOX_TOPIC = "questions"  # where a question nobody has a topic for yet is collected
LEARN_COST_IN, LEARN_COST_OUT, CHARS_PER_TOKEN = 10 / 1_000_000, 25 / 1_000_000, 3  # the call session's cost model (₹ per token)
ENDED_BADLY = (Outcome.NOT_QUALIFIED, Outcome.DO_NOT_CALL, Outcome.WRONG_NUMBER)


@dataclass
class AnalysisResult:
    call_id: str
    instances: int = 0
    suggestions: list[dict] = field(default_factory=list)
    cost_inr: float = 0.0
    status: str = "ok"  # ok | error
    error: str | None = None
    model: str | None = None  # which model wrote the review
    shadow: dict | None = None  # how often the shadow classifier agreed with the live reading: {n, agree, pct, top_disagreements}
    chooser: dict | None = None  # how often the shadow reply chooser ranked the controller's own move first: {n, agree, pct, by_branch, by_label, top_disagreements}


def _dir(data_dir) -> Path:
    d = Path(data_dir) / "learning"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _after(record: CallRecord, i: int, speaker: str) -> list[int]:
    return [j for j in range(i + 1, len(record.turns)) if record.turns[j].speaker == speaker]


def _how_it_ended(record: CallRecord) -> str:
    return {Outcome.QUALIFIED: "booked", Outcome.CALLBACK: "callback", Outcome.HANDOVER: "handover"}.get(record.outcome, "ended")


_BY_LINE = {"question_noted": ("question", None), "ask_callback_time": ("callback", None), "callback_confirm": ("callback", None),
            "dnc_close": ("dnc", None), "wrong_number_close": ("wrong_number", None), "apology_short": ("complaint", None),
            "hold_ok": ("hold", None), "issue_ack": ("issue", None)}


def _inferred(record: CallRecord, i: int) -> tuple[str, str | None] | None:
    """What an older call's customer turn (one without intent and detected) was taken for, read off what the bot said next."""
    nxt = [t for t in record.turns[i + 1:next((j for j in range(i + 1, len(record.turns)) if record.turns[j].speaker == "customer"),
                                              len(record.turns))] if t.speaker == "bot" and t.line_id]
    before = next((t.line_id for t in reversed(record.turns[:i]) if t.speaker == "bot" and t.line_id), None)
    if nxt and before and nxt[0].line_id == before and (before.startswith("ask_") or before in ("intro", "close_offer", "greet_identity")):
        return "other", None  # the same ask again: it was not understood
    for line_id in (t.line_id for t in nxt):
        if line_id.startswith(("rebuttal_", "reassure_")):
            return "objection", line_id.split("_", 1)[1]
        if line_id.startswith("qa:") or line_id.startswith("qa_"):
            return "question", line_id[3:]
        if line_id.startswith("faq_") and line_id != "faq_again_prefix":
            return "question", line_id[4:]
        if line_id in _BY_LINE:
            return _BY_LINE[line_id]
    return None


def _read(record: CallRecord, i: int) -> tuple[str | None, str | None, str | None]:
    """(intent, detected type, source) of customer turn i: as the controller recorded it, else inferred from the next bot line."""
    turn = record.turns[i]
    if turn.intent:
        return turn.intent, turn.detected, turn.source
    guess = _inferred(record, i)
    return (guess[0], guess[1], "inferred") if guess else (None, None, None)


def instances_for(record: CallRecord) -> list[dict]:
    """One row per customer turn that was an objection, a question, "I don't know" or not understood."""
    rows = []
    for i, turn in enumerate(record.turns):
        if turn.speaker != "customer":
            continue
        intent, detected, source = _read(record, i)
        if intent not in INTERESTING:
            continue
        reply = next((record.turns[j] for j in _after(record, i, "bot")), None)
        later_customer = _after(record, i, "customer")
        rows.append({"call_id": record.call_id, "turn_index": i, "text": turn.text,
                     "detected": {"intent": intent, "type": detected}, "source": source,
                     "response_line_id": reply.line_id if reply else None, "response_text": reply.text if reply else None,
                     "next": "continued" if later_customer else _how_it_ended(record)})
    return rows


def _store_instances(record: CallRecord, rows: list[dict], data_dir) -> None:
    path = _dir(data_dir) / "instances.jsonl"
    kept = [x for x in path.read_text(encoding="utf-8").splitlines() if x.strip() and json.loads(x)["call_id"] != record.call_id] \
        if path.exists() else []
    path.write_text("".join(x + "\n" for x in kept + [json.dumps(r, ensure_ascii=False) for r in rows]), encoding="utf-8")


# ---------------------------------------------------------------- per-rebuttal stats

def variant_id(library: ObjectionLibrary, line_id: str, text: str) -> str:
    kind = "reassure" if line_id.startswith("reassure_") else "rebuttal"
    kind_type = line_id.split("_", 1)[1]
    for item in library.items(type=kind_type, kind=kind):
        if normalize(item["text"]) == normalize(text):
            return item["id"]
    return f"{line_id}:{hashlib.sha1(normalize(text).encode()).hexdigest()[:8]}"


def _call_stats(record: CallRecord, library: ObjectionLibrary) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for i, turn in enumerate(record.turns):
        if turn.speaker != "bot" or not (turn.line_id or "").startswith(("rebuttal_", "reassure_")):
            continue
        later = _after(record, i, "customer")
        recovered = bool(later) and not (len(later) == 1 and record.outcome in ENDED_BADLY and later[0] == max(
            (j for j, t in enumerate(record.turns) if t.speaker == "customer"), default=-1))
        row = out.setdefault(variant_id(library, turn.line_id, turn.text), {"shown": 0, "recovered": 0, "booked": 0})
        row["shown"] += 1
        row["recovered"] += recovered
        row["booked"] += record.outcome == Outcome.QUALIFIED
    return out


def _store_stats(record: CallRecord, library: ObjectionLibrary, data_dir) -> None:
    path = _dir(data_dir) / "stats.json"
    by_call = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    by_call[record.call_id] = _call_stats(record, library)  # per call, so analysing a call again replaces it instead of adding
    path.write_text(json.dumps(by_call, ensure_ascii=False), encoding="utf-8")


def stats(data_dir) -> dict:
    """{variants: [{id, shown, recovered, booked}]} summed over all analysed calls."""
    path = _dir(data_dir) / "stats.json"
    totals: dict[str, dict] = {}
    for per_call in (json.loads(path.read_text(encoding="utf-8")).values() if path.exists() else []):
        for vid, row in per_call.items():
            t = totals.setdefault(vid, {"id": vid, "shown": 0, "recovered": 0, "booked": 0})
            for key in ("shown", "recovered", "booked"):
                t[key] += row[key]
    return {"variants": sorted(totals.values(), key=lambda v: -v["shown"])}


# ---------------------------------------------------------------- the review

def estimate_inr(record: CallRecord) -> float:
    chars_in = sum(len(t.text) for t in record.turns) + 1500  # the transcript and the instructions
    chars_out = 600
    return round(chars_in / CHARS_PER_TOKEN * LEARN_COST_IN + chars_out / CHARS_PER_TOKEN * LEARN_COST_OUT, 4)


def _suggest(record: CallRecord, library: ObjectionLibrary, review: dict, detected: dict[int, dict]) -> list[dict]:
    """The review's findings (nlu.review's four lists) -> suggested entries. A missed or mislabelled objection is an example of the right
    type, a false alarm is a negative of the type it was taken for, an unanswered question is an example of its bank topic (or of the
    inbox when the topic is new)."""
    topics = set(library.topics())
    labels = labels_for(record)
    wanted: list[tuple[str | None, str, dict, str]] = []  # (type, kind, finding, what the review called it)
    for f in review.get("missed") or []:
        wanted.append((f.get("suggested_type"), "example", f, "missed"))
    for f in review.get("mislabeled") or []:
        wanted.append((f.get("suggested_type"), "example", f, "mislabeled"))
    for f in review.get("false_alarms") or []:
        taken_for = (f.get("detected") or detected.get(f.get("turn_index"), {}).get("type") or "").split(":")[-1]
        taken_for = INTENT_TYPE_OF_VALUE.get(taken_for, taken_for)  # the intents the controller records ("complaint") are library types ("annoyance")
        wanted.append((taken_for, "negative", f, "false_alarm"))
    for f in review.get("unanswered_questions") or []:
        wanted.append((f.get("topic") if f.get("topic") in topics else INBOX_TOPIC, "example", f, "unanswered_question"))
    covered = {f.get("turn_index") for f in review.get("unanswered_questions") or []}
    from voice_agent.nlu.review import _scrub

    for i, t in enumerate(record.turns):  # a question the bot noted for the expert is a NEW QUESTION, whether or not the review listed it
        nxt = next((u for u in record.turns[i + 1:i + 3] if u.speaker == "bot"), None)
        if t.speaker == "customer" and i not in covered and nxt is not None and nxt.line_id == "question_noted" and t.text.strip():
            wanted.append((INBOX_TOPIC, "example", {"turn_index": i, "text": _scrub(t.text, (record.lead_name,))[:300], "reason": "The bot noted this question for the expert."},
                           "unanswered_question"))
    made = []
    for type_, kind, f, finding in wanted:
        i = f.get("turn_index")
        text = (f.get("text") or (record.turns[i].text if isinstance(i, int) and 0 <= i < len(record.turns) else "")).strip()
        if not text or (type_ not in TYPES and type_ not in INTENT_TYPES and type_ not in topics and type_ != INBOX_TOPIC) or library.has_near(text, kind):
            continue
        before = next((record.turns[j].text for j in range(i - 1, -1, -1) if record.turns[j].speaker == "bot"), None) \
            if isinstance(i, int) and 0 < i < len(record.turns) else None
        new_question = finding == "unanswered_question" and type_ == INBOX_TOPIC  # a topic nobody has yet: Ashwin approves an answer for it
        try:
            made.append(library.add(type_, kind, text, status="suggested", created_by="new_question" if new_question else "real_call", reason=f.get("reason"),
                                    call_id=record.call_id, turn_index=i if isinstance(i, int) else None,
                                    context={"before": before, "line": text}, finding=finding,
                                    detected=labels.get(i) or f.get("detected") or "nothing", effect=effect_for(type_, kind),
                                    draft_answer=f.get("draft_answer") if new_question else None))
        except ValueError:  # a duplicate or a rejected one: not suggested again
            continue
    return made


def labels_for(record: CallRecord) -> dict[int, str]:
    """What the system took each customer turn for, as the reviewer reads it: the objection type or question id, else the intent."""
    out = {}
    for i, t in enumerate(record.turns):
        if t.speaker == "customer":
            intent, detected, _ = _read(record, i)
            out[i] = detected or intent or "nothing"
    return out


def analyze_call_sync(record: CallRecord, library: ObjectionLibrary, chat, review=None, data_dir="data") -> AnalysisResult:
    """The whole pass for one call (blocking: run it off the call's thread). `chat` None: only the deterministic part. `review` is
    nlu.review.run_review(chat, turns, detected, scrub_terms=...) -> {"model", "review": {missed, mislabeled, false_alarms,
    unanswered_questions}}."""
    result = AnalysisResult(record.call_id)
    rows = instances_for(record)
    _store_instances(record, rows, data_dir)
    _store_stats(record, library, data_dir)
    result.instances = len(rows)
    try:
        from voice_agent.train.shadow import turns_agreement

        agreement = turns_agreement(record.turns)
        result.shadow = agreement if agreement and agreement.get("n") else None
    except Exception:  # the shadow comparison is a bonus: it never costs the analysis
        log.exception("shadow agreement failed for call %s", record.call_id)
    try:
        from voice_agent.train.chooser import chooser_report

        result.chooser = chooser_report(record.turns)
    except Exception:  # a bonus as well
        log.exception("reply chooser report failed for call %s", record.call_id)
    if chat is not None:
        try:
            if review is None:
                from voice_agent.nlu.review import run_review as review
            ran = review(chat, record.turns, labels_for(record), scrub_terms=(record.lead_name,))
            result.model = ran.get("model")
            findings = ran.get("review") or {}
            result.cost_inr = round((sum(len(t.text) for t in record.turns) + 1500) / CHARS_PER_TOKEN * LEARN_COST_IN
                                    + len(json.dumps(findings, ensure_ascii=False)) / CHARS_PER_TOKEN * LEARN_COST_OUT, 4)
            result.suggestions = _suggest(record, library, findings, {r["turn_index"]: r["detected"] for r in rows})
            record.cost_inr = round(record.cost_inr + result.cost_inr, 4)
        except Exception as exc:  # the review failing must not lose the instances and the stats
            result.status, result.error = "error", f"{type(exc).__name__}: {exc}"[:200]
    elif library is not None:  # no review model: the questions the bot noted are still listed (without a draft answer)
        try:
            result.suggestions = _suggest(record, library, {}, {r["turn_index"]: r["detected"] for r in rows})
        except Exception:
            log.exception("new questions could not be listed for call %s", record.call_id)
    _store_run(record, result, data_dir)
    return result


async def analyze_call(record: CallRecord, *, chat, library: ObjectionLibrary, settings) -> int:
    """What the call session runs after a call: the pass off the event loop, the record saved with the review's cost. Returns how many
    suggestions were stored."""
    result = await asyncio.to_thread(analyze_call_sync, record, library, chat, None, settings.data_dir)
    if result.cost_inr:
        from voice_agent.store import CallStore

        CallStore(settings.data_dir).save(record)  # the review's cost is part of the call's cost
    if result.error:
        raise RuntimeError(result.error)  # the session logs it
    return len(result.suggestions)


def _outcome_bucket(record: CallRecord) -> str:
    if (record.sub_outcome or "").startswith("Meeting Scheduled"):
        return "meeting"
    if record.sub_outcome == "Not Interested":
        return "not_interested"
    return {Outcome.CALLBACK: "callback", Outcome.NOT_QUALIFIED: "nq"}.get(record.outcome, "other")


def call_metrics(record: CallRecord) -> dict:
    """What one call says about its script, kept in the run row: the outcome, the customer's questions, asks heard again, questions
    the bot could only note (FAQ misses), the length, and the turns where the customer was annoyed or asked for a repeat."""
    seen: set[str] = set()
    repeated = 0
    for t in record.turns:
        if t.speaker == "bot" and (t.line_id or "").startswith("ask_"):
            repeated += t.line_id in seen
            seen.add(t.line_id)
    end = record.ended_at if record.ended_at is not None else (record.turns[-1].at if record.turns else record.started_at)
    return {"outcome": _outcome_bucket(record),
            "questions": sum(t.speaker == "customer" and t.intent == "question" for t in record.turns),
            "repeated_asks": repeated,
            "faq_misses": sum(t.speaker == "bot" and t.line_id == "question_noted" for t in record.turns),
            "call_s": round(max(0.0, end - record.started_at), 1),
            "annoyed_or_repeat": sum(t.speaker == "customer" and t.intent in ("complaint", "repeat") for t in record.turns)}


def by_version(data_dir) -> dict[str, dict]:
    """Per script version, over the analysed calls (a call analysed again counts once): the outcome mix, average questions asked,
    repeated asks, FAQ misses, average call length and annoyed/repeat turns. For comparing a new script with the old on real calls."""
    latest: dict[str, dict] = {}
    for row in reversed(runs(data_dir, limit=10 ** 9)):  # oldest first, so the newest analysis of a call wins
        if row.get("metrics"):
            latest[row["call_id"]] = row
    out: dict[str, dict] = {}
    for row in latest.values():
        m = row["metrics"]
        v = out.setdefault(row.get("script_version") or "unversioned",
                           {"calls": 0, "outcomes": {}, "avg_questions": 0, "repeated_asks": 0, "faq_misses": 0, "avg_call_s": 0,
                            "annoyed_or_repeat": 0, "_q": 0, "_s": 0.0})
        v["calls"] += 1
        v["outcomes"][m["outcome"]] = v["outcomes"].get(m["outcome"], 0) + 1
        v["_q"] += m["questions"]
        v["_s"] += m["call_s"]
        for key in ("repeated_asks", "faq_misses", "annoyed_or_repeat"):
            v[key] += m[key]
    for v in out.values():
        v["avg_questions"], v["avg_call_s"] = round(v.pop("_q") / v["calls"], 2), round(v.pop("_s") / v["calls"], 1)
    return out


def _store_run(record: CallRecord, result: AnalysisResult, data_dir) -> None:
    script = record.script or {}
    row = {"id": uuid.uuid4().hex[:10], "call_id": record.call_id, "lead_name": record.lead_name,
           "script_version": script.get("version"), "script_hash": script.get("hash"), "metrics": call_metrics(record),
           "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "suggestions": len(result.suggestions), "status": result.status,
           "cost_inr": result.cost_inr, "model": result.model, "shadow": result.shadow, "chooser": result.chooser}
    if result.error:
        row["error"] = result.error
    with (_dir(data_dir) / "runs.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def runs(data_dir, limit: int = 50) -> list[dict]:
    """Recent analyses, newest first."""
    path = _dir(data_dir) / "runs.jsonl"
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()] if path.exists() else []
    return rows[::-1][:limit]
