"""Automatic grading of a simulated call against the persona's ground truth."""
from voice_agent.flow.record import Outcome
from voice_agent.sim.personas import required_fields
from voice_agent.sim.runner import CallResult

OBJECTION_INTENTS = {"objection", "not_interested", "ask_family", "competitor"}
MAX_STAGE_REPEATS = 3
# the customer asked for it again, or said something the bot answered first (a question, a worry): re-asking afterwards is right
EXCUSES = ("repeat", "hold", "dont_know", "complaint", "question", "objection", "not_interested", "ask_family", "competitor")
SPOKEN_ASK = ("ask_", "close_offer", "intro", "greet_identity", "identity_again")


def _bot_replies(record) -> list[list]:
    """The bot's turns grouped by the customer turn they answer (the opening group comes first)."""
    groups, current = [], []
    for t in record.turns:
        if t.speaker == "customer":
            if current:
                groups.append(current)
            current = []
        else:
            current.append(t)
    if current:
        groups.append(current)
    return groups


def _pure_ask(group) -> bool:
    """A reply that is nothing but a question: no acknowledgement, no reaction, no answer."""
    ids = [t.line_id or "" for t in group]
    return bool(ids) and all(i.startswith(SPOKEN_ASK) for i in ids)


def questionnaire_score(record) -> float:
    """Of the bot's replies after the first, the share that is a bare ask right after another bare ask (1.0 = a pure questionnaire)."""
    groups = _bot_replies(record)
    pairs = list(zip(groups, groups[1:]))
    return round(sum(1 for a, b in pairs if _pure_ask(a) and _pure_ask(b)) / len(pairs), 3) if pairs else 0.0


def repeated_asks(record) -> list[str]:
    """Ask lines played again although nothing the customer said since the last time asked for it: no repeat request, no question or worry
    the bot answered in between, and not just a silence (the reprompt is the bot's own)."""
    last: dict[str, int] = {}
    repeats = []
    for i, t in enumerate(record.turns):
        line = t.line_id or ""
        if t.speaker != "bot" or not line.startswith(SPOKEN_ASK):
            continue
        if line in last:
            between = [u for u in record.turns[last[line]:i] if u.speaker == "customer"]
            if not any(u.intent in EXCUSES or u.text.startswith("<silence") for u in between):
                repeats.append(line)
        last[line] = i
    return repeats


def loops(stages: list[str]) -> list[str]:
    """Stages the call sat in for more than MAX_STAGE_REPEATS customer turns in a row."""
    found, run, last = [], 0, None
    for stage in stages:
        run = run + 1 if stage == last else 1
        last = stage
        if run == MAX_STAGE_REPEATS + 1 and stage not in found and stage not in ("ended", "close", "callback_time"):
            found.append(stage)
    return found


def handled(record) -> dict:
    """Objections and questions the customer raised (as the controller read them), and which got a rebuttal or an answer."""
    out = {"objections_raised": 0, "objections_handled": 0, "questions_raised": 0, "questions_handled": 0, "unhandled": []}
    turns = record.turns
    for i, t in enumerate(turns):
        if t.speaker != "customer" or not t.intent:
            continue
        reply = []
        for u in turns[i + 1:]:
            if u.speaker == "customer":
                break
            reply.append(u.line_id or "")
        if t.intent in OBJECTION_INTENTS:
            out["objections_raised"] += 1
            if any(x.startswith(("rebuttal_", "reassure_", "nq_close", "ask_callback_time", "callback", "steer")) for x in reply):
                out["objections_handled"] += 1
            else:
                out["unhandled"].append(f"objection {t.detected or t.intent}: {t.text}")
        elif t.intent == "question":
            out["questions_raised"] += 1
            if any(x.startswith(("faq_", "qa_")) or x == "question_noted" for x in reply):
                out["questions_handled"] += 1
            else:
                out["unhandled"].append(f"question {t.detected or ''}: {t.text}".replace("  ", " "))
    return out


def grade_call(persona: dict, result: CallResult) -> dict:
    record = result.record
    expect = persona["expect"]
    outcome = record.outcome.value if record.outcome else None
    outcome_ok = outcome == expect["outcome"] and (not expect.get("sub_outcome") or record.sub_outcome == expect["sub_outcome"])
    wanted = required_fields(persona)
    missing = [k for k in wanted if k not in record.fields]
    wrong = {k: {"expected": v, "got": record.fields[k]} for k, v in wanted.items() if k in record.fields and record.fields[k] != v}
    h = handled(record)
    booked_at = result.customer_turns if record.outcome == Outcome.QUALIFIED else None
    grade = {
        "persona": persona["id"], "outcome": outcome, "sub_outcome": record.sub_outcome, "expected_outcome": expect["outcome"],
        "outcome_ok": outcome_ok, "ended": result.ended, "error": result.error,
        "fields_missing": missing, "fields_wrong": wrong, "repeated_asks": repeated_asks(record), "loops": loops(result.stages),
        **h, "questionnaire_score": questionnaire_score(record), "customer_turns": result.customer_turns, "turns_to_booking": booked_at,
        "llm_calls": result.llm_calls, "cost_inr": result.cost_inr,
    }
    grade["severity"] = severity(grade)
    return grade


def severity(g: dict) -> float:
    """One number to rank calls by: the higher, the worse."""
    score = 0.0
    score += 0 if g["outcome_ok"] else 100
    score += 60 if g["error"] else 0
    score += 0 if g["ended"] else 40
    score += 20 * len(g["fields_wrong"]) + 10 * len(g["fields_missing"])
    score += 30 * len(g["loops"]) + 5 * len(g["repeated_asks"]) + 8 * len(g["unhandled"])
    score += 20 * g["questionnaire_score"] + max(0, g["customer_turns"] - 25)
    return round(score, 1)
