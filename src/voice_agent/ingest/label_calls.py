"""Label every customer turn of the imported calls (one LLM call per chunk of a call's turns) and write turn_labels.

    python -m voice_agent.ingest.label_calls [--limit N] [--call-ids a,b] [--budget-inr 10] [--show N]

Per customer turn exactly one label, the agent's previous line given as context:
  answer[:slot]  | objection:<type> | question:<topic> | intent:<id> | other
stored as (label_kind, label): ('answer', slot or 'unspecified'), ('objection', type), ('question', topic), ('intent', id), ('other', 'other').
Ids are the objections library's, so nothing needs mapping. A turn the model labels invalidly is left without a row.

Calls from Hot leads, or with a pitch SOP score of 70+, are also mined for candidate replies (the human's reply where the customer
moved on), into candidate_replies; nothing is pushed to the Review inbox. Resumable: a call with a call_analyses row is skipped.
Cost is estimated from the token counts the API reports; the run stops when the budget is reached.
"""
import argparse
import json
import logging
import re
import time
import tempfile
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path

from voice_agent.ingest import mask
from voice_agent.nlu import human_call
from voice_agent.nlu.interpreter import _extract_json
from voice_agent.nlu.review import CATEGORIES, OBJECTION_TYPES, _call_with_timeout
from voice_agent.objections import ObjectionLibrary

log = logging.getLogger(__name__)

SLOTS = ("bill", "meter", "roof", "area", "property", "noc", "location", "timeline", "name", "consent")
INTENTS = (*CATEGORIES, "language")
CHUNK = 50                 # customer turns per chat call
CONTEXT_CHARS = 150        # of the agent's previous line
TURN_CHARS = 300
AGENT_CHUNK = 100          # agent turns per chat call (the act list in the prompt is long, so fewer, bigger calls)
LABEL_TIMEOUT_S = 120.0
RETRY_SLEEP_S = 10.0       # wait before asking again after a network error or a rate limit
NETWORK_ATTEMPTS = 6       # a network blip is waited out (about a minute); a model hiccup gets 2 attempts
IN_INR_PER_M, OUT_INR_PER_M = 10.0, 25.0   # an estimate per million input / output tokens (the bill is the source of truth)
GOOD_SOP = 70.0
MAX_ANALYSIS_TURNS = 200   # a very long call is mined on its first turns only

LABEL_PROMPT = """You label what the CUSTOMER says on a SolarSquare rooftop-solar sales phone call (Hindi/Hinglish). Each numbered item
shows the agent's previous line (context) and the customer's reply. Give every item exactly one label:
- answer:<slot>   the customer answers what the agent asked (even with a short "haan" or "ji"). The slot is what the agent asked about:
  bill = monthly electricity bill; meter = number or type of meters; roof = roof type or condition; area = roof size or free space;
  property = owned or rented house; noc = permission or NOC from the owner or society; location = address, city, pincode or landmark;
  timeline = when to install or visit, a time slot, a date; name = the customer's name; consent = agrees or refuses to continue, to
  talk now or to a visit. Use plain "answer" only when none of these fits (a bare acknowledgement of something the agent explained).
- objection:<type>   a concern that could be answered. type is one of: {objections}.
- question:<topic>   a real question. topic is one of: {topics}. If it fits none of them, label it other.
- intent:<id>   not an answer or objection. id is one of: {intents} (annoyance = annoyed at the calls or questions; feedback = a comment on
  how the caller speaks; hurry = short of time; hold = asks to wait; callback = asks to be called later; dont_know = does not know;
  dnc = do not call again; wrong_person = not the lead or wrong number; repeat = asks to hear again or did not understand;
  language = asks for or speaks another language).
- other   anything else (filler, greetings, noise, unclear). Prefer a specific label to other.
Examples: "हैं?" or "क्या बोला?" -> intent:repeat. "मेरे पास पैसे नहीं हैं", "बहुत महंगा है" -> objection:price. "अभी टाइम नहीं है" -> intent:hurry.
"हां जी" after the agent asks for the roof type -> answer:roof. "[inaudible]" -> other.
Return ONLY a compact JSON object mapping each item number to its label, for example {{"3": "answer:bill", "5": "other", "8": "objection:price"}}.
Use the numbers in square brackets exactly as shown (they are not 0, 1, 2 ...) and include every item."""


STAGE_ACTS = ("greet", "identity_check", "self_intro", "enquiry_hook", "permission", "pitch_visit", "pitch_subsidy", "pitch_finance", "pitch_expert",
              "pitch_other", "echo_ack", "return_to_thread", "slot_offer", "slot_confirm", "callback_set", "close", "small_talk", "other")
ASK_SLOTS = tuple(x for x in SLOTS if x not in ("consent",))
ACTS = STAGE_ACTS + tuple(f"ask_{x}" for x in ASK_SLOTS)

AGENT_PROMPT = """You label what the SolarSquare TELE-CALLER (the agent) does with each of their turns on a rooftop-solar sales phone call
(Hindi/Hinglish). Each numbered item shows the customer's previous line (context) and the agent's turn. Give every item exactly one act:
- greet (hello, namaste), identity_check (asks if this is the right person), self_intro (says who they are and from SolarSquare),
  enquiry_hook (mentions the customer's enquiry or why they are calling), permission (asks for a minute or leave to continue)
- pitch_visit (free engineering visit), pitch_subsidy (government subsidy, net metering, savings), pitch_finance (loan, EMI, zero upfront),
  pitch_expert (the expert or company, trust, how solar works), pitch_other (any other selling point)
- ask_<slot>: asks the customer for a fact; slot is one of: {ask_slots} (bill = monthly bill, meter, roof = type, area = size, property = owned or
  rented, noc = permission, location = address or pincode, timeline = when, name)
- echo_ack (repeats or acknowledges what the customer said: "ji", "okay", "samajh gaya")
- answer_question:<topic> (answers a real question; topic is one of: {topics})
- rebuttal:<type> (answers an objection; type is one of: {objections})
- return_to_thread (steers back to the main flow after a detour), slot_offer (offers a visit date or time slot), slot_confirm (confirms the slot or the
  address), callback_set (agrees a callback time), close (ends the call, thanks), small_talk (chit-chat), other (anything else, noise).
Return ONLY a compact JSON object mapping each item number to its act, for example {{"0": "greet", "2": "ask_bill", "4": "rebuttal:price"}}. Use the numbers in square brackets exactly as shown (they are not 0, 1, 2 ...) and include every item."""


def parse_act(raw, topics: Sequence[str]):
    """The valid act for a model label (answer_question:<topic>, rebuttal:<type>, ask_<slot> ...), or None."""
    if not isinstance(raw, str):
        return None
    text = raw.strip().lower().replace(" ", "")
    head, _, rest = text.partition(":")
    if head == "ask" and rest:
        head, rest = f"ask_{rest}", ""
    if head in ACTS and not rest:
        return head
    if head == "answer_question":
        return "answer_question" if not rest else f"answer_question:{rest}" if rest in topics else None
    if head == "rebuttal":
        return "rebuttal" if not rest else f"rebuttal:{rest}" if rest in OBJECTION_TYPES else None
    return None


def parse_label(raw, topics: Sequence[str]):
    """(label_kind, label) for a model label like "answer:bill", or None when it is not valid."""
    if not isinstance(raw, str):
        return None
    kind, _, rest = raw.strip().lower().replace(" ", "").partition(":")
    if kind == "other" and not rest:
        return "other", "other"
    if kind == "answer":
        return "answer", rest if rest in SLOTS else "unspecified"
    if kind == "objection" and rest in OBJECTION_TYPES:
        return "objection", rest
    if kind == "question" and rest in topics:
        return "question", rest
    if kind == "intent" and rest in INTENTS:
        return "intent", rest
    return None


def _clip(text: str, n: int) -> str:
    return text if len(text) <= n else text[:n] + "…"


def _render(chunk: list[tuple[int, str | None, str]], before: str = "agent", turn: str = "customer") -> str:
    return "\n".join(f"[{idx}] {before}: {_clip(prev, CONTEXT_CHARS) if prev else '(none)'}\n    {turn}: {_clip(text, TURN_CHARS)}" for idx, prev, text in chunk)


def _pairs(data) -> list[tuple[int, object]]:
    """(turn idx, label) pairs from the model's answer: {"3": "answer:bill", ...}, or {"labels": [{"i": 3, "label": ...}]}. Raises on anything else."""
    found = data.get("labels", data) if isinstance(data, dict) else None
    if isinstance(found, dict):
        pairs = [(k, v) for k, v in found.items()]
    elif isinstance(found, list):
        pairs = [(it.get("i"), it.get("label")) for it in found if isinstance(it, dict)]
    else:
        raise ValueError("no labels")
    out = []
    for k, v in pairs:
        try:
            out.append((int(k), v))
        except (TypeError, ValueError):
            continue
    return out


def _salvage(raw: str) -> list[tuple[int, object]]:
    """The "idx": "label" pairs readable in a malformed (usually truncated) answer."""
    return [(int(k), v) for k, v in re.findall(r'"(\d+)"\s*:\s*"([^"]*)"', raw)]


def label_turns(chat: Callable, turns: Sequence[dict], topics: Sequence[str], *, side: str = "customer") -> tuple[dict[int, tuple[str, str]], dict]:
    """({turn idx: (label_kind, label)}, stats) for the customer turns of one call (side="agent": the agent turns, as acts). `turns` = [{idx, role, text}]
    in order. The turn before, from the other side, is the context."""
    mine, other = ("agent", "customer") if side == "agent" else ("customer", "agent")
    items, prev = [], None
    for t in turns:
        if t["role"] == other:
            prev = t["text"]
        elif t["role"] == mine:
            items.append((t["idx"], prev, t["text"]))
    if side == "agent":
        system = AGENT_PROMPT.format(ask_slots=", ".join(ASK_SLOTS), topics=", ".join(topics), objections=", ".join(OBJECTION_TYPES))
        size, parse = AGENT_CHUNK, lambda raw: (("agent_act", a) if (a := parse_act(raw, topics)) else None)
    else:
        system = LABEL_PROMPT.format(slots=", ".join(SLOTS), objections=", ".join(OBJECTION_TYPES), topics=", ".join(topics), intents=", ".join(INTENTS))
        size, parse = CHUNK, lambda raw: parse_label(raw, topics)
    labels: dict[int, tuple[str, str]] = {}
    stats = {"chat_calls": 0, "invalid": 0, "failed_chunks": 0, "chunks": 0, "tokens_in": 0, "tokens_out": 0, "masking_blocked": 0}
    for k in range(0, len(items), size):
        chunk = items[k:k + size]
        wanted = {idx for idx, _, _ in chunk}
        stats["chunks"] += 1
        user = _render(chunk, other, mine)
        try:                                   # nothing identifying may leave the machine: a chunk with a digit run, an email or spoken digits is not sent
            mask.assert_masked(user)
        except mask.MaskingError as exc:
            log.warning("chunk not sent, not masked: %s", exc)
            stats["failed_chunks"] += 1
            stats["masking_blocked"] += 1
            continue
        found = None
        attempt = 0
        while attempt < NETWORK_ATTEMPTS:  # a garbled answer is asked for once more; a network error or rate limit is waited out
            attempt += 1
            try:
                stats["chat_calls"] += 1
                raw = _call_with_timeout(chat, [{"role": "system", "content": system}, {"role": "user", "content": user}], LABEL_TIMEOUT_S)
                meta = getattr(chat, "last_meta", None) or {}
                stats["tokens_in"] += meta.get("prompt_tokens") or 0
                stats["tokens_out"] += meta.get("completion_tokens") or 0
                try:
                    found = _pairs(_extract_json(raw or ""))
                except Exception:
                    found = _salvage(raw or "")  # cut off mid-answer: keep what it got to, if that is more than half
                    if len(found) * 2 <= len(wanted):
                        raise
                break
            except Exception as exc:
                log.warning("labelling chunk failed: %s: %s", type(exc).__name__, exc)
                transient = _transient(exc)
                if not transient and attempt >= 2:
                    break
                time.sleep(RETRY_SLEEP_S * attempt if transient else 0)  # waits grow: a rate limit or an outage gets time to pass
        if found is None:
            stats["failed_chunks"] += 1
            continue
        for i, label in found:
            if i not in wanted or i in labels:
                continue
            parsed = parse(label)
            if parsed is None:
                stats["invalid"] += 1
            else:
                labels[i] = parsed
    return labels, stats


def _transient(exc: Exception) -> bool:
    """A network error, a rate limit (429) or a server error (5xx): worth waiting out, not a bad answer."""
    code = getattr(exc, "status_code", None)
    return (type(exc).__name__ in ("ConnectError", "ConnectTimeout", "ReadTimeout", "TooManyRequestsError", "RemoteProtocolError")
            or code == 429 or (isinstance(code, int) and code >= 500))


def cost_inr(tokens_in: int, tokens_out: int) -> float:
    return tokens_in / 1e6 * IN_INR_PER_M + tokens_out / 1e6 * OUT_INR_PER_M


def _candidates(chat: Callable, turns: list[dict], data_dir, topics) -> tuple[list[dict], str | None, dict]:
    """(candidate replies, outcome, token use) from the objection analysis of a good call; recovered objections only."""
    usable = [t for t in turns if t["role"] in ("agent", "customer")][:MAX_ANALYSIS_TURNS]
    analysis_turns = [{"speaker": t["role"], "text": t["text"]} for t in usable]
    before = {"tokens_in": 0, "tokens_out": 0}
    try:
        analysis = human_call.analyse(chat, analysis_turns, ObjectionLibrary(data_dir), topics=topics, with_comparison=False, timeout_s=LABEL_TIMEOUT_S)
    except Exception as exc:
        log.warning("candidate analysis failed: %s", exc)
        return [], None, before
    meta = getattr(chat, "last_meta", None) or {}
    before = {"tokens_in": meta.get("prompt_tokens") or 0, "tokens_out": meta.get("completion_tokens") or 0}
    out = []
    for o in analysis["objections"]:
        ti = o["turn_index"]
        reply = next((t for t in usable[ti + 1:] if t["role"] == "agent"), None)
        if o["outcome_after"] == "recovered" and reply:
            out.append({"idx": usable[ti]["idx"], "type": o["type"], "reply_idx": reply["idx"], "reply_text": o["agent_response_text"]})
    return out, analysis["outcome"], before


def _write(conn, call_id: str, labels, candidates, outcome, model: str, cost: float) -> None:
    with conn.transaction():
        for idx, (kind, label) in labels.items():
            conn.execute("INSERT INTO turn_labels (call_id, idx, label, label_kind, source, model) VALUES (%s, %s, %s, %s, 'llm', %s) "
                         "ON CONFLICT (call_id, idx, label_kind, source) DO UPDATE SET label = EXCLUDED.label, model = EXCLUDED.model, created_at = now()",
                         (call_id, idx, label, kind, model))
        for c in candidates:
            conn.execute("INSERT INTO candidate_replies (call_id, idx, kind, type, reply_idx, reply_text, outcome_after, model) "
                         "VALUES (%s, %s, 'objection', %s, %s, %s, 'recovered', %s) ON CONFLICT (call_id, idx, kind) DO NOTHING",
                         (call_id, c["idx"], c["type"], c["reply_idx"], c["reply_text"], model))
        conn.execute("INSERT INTO call_analyses (call_id, outcome, model, cost_inr) VALUES (%s, %s, %s, %s) "
                     "ON CONFLICT (call_id) DO UPDATE SET outcome = EXCLUDED.outcome, model = EXCLUDED.model, cost_inr = EXCLUDED.cost_inr, created_at = now()",
                     (call_id, outcome, model, round(cost, 4)))


def run(conn, chat: Callable, topics: Sequence[str], *, data_dir, call_ids: Sequence[str] | None = None, limit: int | None = None,
        budget_inr: float = 10.0) -> dict:
    """Label the calls not yet analysed (those named by call_ids, if given), up to `limit`, stopping once `budget_inr` is spent."""
    rows = conn.execute(
        "SELECT s.call_id, s.lead_classification, s.pitch_sop_score FROM source_calls s "
        "WHERE EXISTS (SELECT 1 FROM call_turns t WHERE t.call_id = s.call_id AND t.role = 'customer') "
        "AND NOT EXISTS (SELECT 1 FROM call_analyses a WHERE a.call_id = s.call_id) AND (%s::text[] IS NULL OR s.call_id = ANY(%s)) "
        "AND COALESCE(s.call_kind, '') NOT IN ('in_person', 'non_sales', 'unknown') AND COALESCE(s.language, 'hi') = 'hi' "
        "ORDER BY s.call_id", (list(call_ids) if call_ids else None, list(call_ids) if call_ids else None)).fetchall()
    model = getattr(chat, "model_name", None) or "custom"
    out = {"calls": 0, "labels": 0, "failed_calls": 0, "invalid": 0, "candidates": 0, "chat_calls": 0, "tokens_in": 0, "tokens_out": 0,
           "cost_inr": 0.0, "stopped": None, "by_kind": Counter()}
    for call_id, classification, sop in rows[:limit] if limit else rows:
        if out["cost_inr"] >= budget_inr:
            out["stopped"] = "budget"
            break
        turns = [{"idx": i, "role": r, "text": t} for i, r, t in conn.execute(
            "SELECT idx, role, text FROM call_turns WHERE call_id = %s AND role IN ('agent', 'customer') ORDER BY idx", (call_id,))]
        labels, stats = label_turns(chat, turns, topics)
        out["chat_calls"] += stats["chat_calls"]
        out["invalid"] += stats["invalid"]
        used_in, used_out = stats["tokens_in"], stats["tokens_out"]
        if stats["chunks"] and stats["failed_chunks"] == stats["chunks"]:
            out["failed_calls"] += 1  # nothing was labelled: leave the call for another run
            out["cost_inr"] += cost_inr(used_in, used_out)
            continue
        candidates, outcome = [], None
        if classification == "Hot" or (sop is not None and float(sop) >= GOOD_SOP):
            candidates, outcome, extra = _candidates(chat, turns, data_dir, topics)
            used_in, used_out = used_in + extra["tokens_in"], used_out + extra["tokens_out"]
            out["chat_calls"] += 1
        spent = cost_inr(used_in, used_out)
        _write(conn, call_id, labels, candidates, outcome, model, spent)
        out["calls"] += 1
        out["labels"] += len(labels)
        out["candidates"] += len(candidates)
        out["tokens_in"] += used_in
        out["tokens_out"] += used_out
        out["cost_inr"] += spent
        out["by_kind"].update(kind for kind, _ in labels.values())
    out["by_kind"] = dict(out["by_kind"])
    return out


def fill(conn, chat: Callable, topics: Sequence[str], *, call_ids: Sequence[str] | None = None, budget_inr: float = 2.5) -> dict:
    """A second pass over calls already analysed: label the customer turns that still have no llm label (the model skipped them, or a chunk
    failed). Only those turns are asked about; the agent's lines stay as context. Stops at `budget_inr`; the cost is added to the call's."""
    model = getattr(chat, "model_name", None) or "custom"
    rows = conn.execute(
        "SELECT DISTINCT t.call_id FROM call_turns t WHERE t.role = 'customer' AND EXISTS (SELECT 1 FROM call_analyses a WHERE a.call_id = t.call_id) "
        "AND NOT EXISTS (SELECT 1 FROM turn_labels l WHERE l.call_id = t.call_id AND l.idx = t.idx AND l.source = 'llm') "
        "AND (%s::text[] IS NULL OR t.call_id = ANY(%s)) ORDER BY t.call_id", (list(call_ids) if call_ids else None, list(call_ids) if call_ids else None)).fetchall()
    out = {"calls": 0, "turns": 0, "labels": 0, "invalid": 0, "cost_inr": 0.0, "stopped": None, "by_kind": Counter()}
    for (call_id,) in rows:
        if out["cost_inr"] >= budget_inr:
            out["stopped"] = "budget"
            break
        labelled = {r[0] for r in conn.execute("SELECT idx FROM turn_labels WHERE call_id = %s AND source = 'llm'", (call_id,))}
        turns = [{"idx": i, "role": r, "text": t} for i, r, t in conn.execute(
            "SELECT idx, role, text FROM call_turns WHERE call_id = %s AND role IN ('agent', 'customer') ORDER BY idx", (call_id,))
            if not (r == "customer" and i in labelled)]
        labels, stats = label_turns(chat, turns, topics)
        spent = cost_inr(stats["tokens_in"], stats["tokens_out"])
        with conn.transaction():
            for idx, (kind, label) in labels.items():
                conn.execute("INSERT INTO turn_labels (call_id, idx, label, label_kind, source, model) VALUES (%s, %s, %s, %s, 'llm', %s) "
                             "ON CONFLICT (call_id, idx, label_kind, source) DO NOTHING", (call_id, idx, label, kind, model))
            conn.execute("UPDATE call_analyses SET cost_inr = COALESCE(cost_inr, 0) + %s WHERE call_id = %s", (round(spent, 4), call_id))
        out["calls"] += 1
        out["turns"] += sum(t["role"] == "customer" for t in turns)
        out["labels"] += len(labels)
        out["invalid"] += stats["invalid"]
        out["cost_inr"] += spent
        out["by_kind"].update(kind for kind, _ in labels.values())
    out["by_kind"] = dict(out["by_kind"])
    return out


def worked_flag(next_kinds: Sequence[str | None]) -> bool | None:
    """Did the customer move on positively? Looks at the labels of their next turns (up to two): the first clear one decides. An answer or a question
    is positive; an objection or an intent (hurry, callback, repeat, dnc ...) is not; other/unlabelled is skipped; nothing clear -> None."""
    for kind in list(next_kinds)[:2]:
        if kind in ("answer", "question"):
            return True
        if kind in ("objection", "intent"):
            return False
    return None


def set_worked(conn) -> int:
    """Compute `worked` for every agent_act label from the customer labels that follow it. Returns how many were judged."""
    judged = 0
    for (call_id,) in conn.execute("SELECT DISTINCT call_id FROM turn_labels WHERE label_kind = 'agent_act'").fetchall():
        customers = conn.execute(
            "SELECT t.idx, (SELECT l.label_kind FROM turn_labels l WHERE l.call_id = t.call_id AND l.idx = t.idx AND l.source = 'llm' "
            "AND l.label_kind <> 'agent_act' LIMIT 1) FROM call_turns t WHERE t.call_id = %s AND t.role = 'customer' ORDER BY t.idx", (call_id,)).fetchall()
        for (idx,) in conn.execute("SELECT idx FROM turn_labels WHERE call_id = %s AND label_kind = 'agent_act' ORDER BY idx", (call_id,)).fetchall():
            flag = worked_flag([k for i, k in customers if i > idx][:2])
            judged += flag is not None
            conn.execute("UPDATE turn_labels SET worked = %s WHERE call_id = %s AND idx = %s AND label_kind = 'agent_act'", (flag, call_id, idx))
    return judged


def act_report(conn) -> list[dict]:
    """Per act: how many turns, how many were judged, how many worked, and the rate."""
    rows = conn.execute("SELECT label, count(*), count(worked), count(*) FILTER (WHERE worked) FROM turn_labels WHERE label_kind = 'agent_act' "
                        "GROUP BY label ORDER BY count(*) DESC, label").fetchall()
    return [{"act": a, "n": n, "judged": j, "worked": w, "rate": (w / j if j else None)} for a, n, j, w in rows]


def run_agent(conn, chat: Callable, topics: Sequence[str], *, call_ids: Sequence[str] | None = None, budget_inr: float = 14.0, limit: int | None = None) -> dict:
    """Label the agent turns that have no agent_act yet (so a second run fills the gaps), stopping at `budget_inr`; then set `worked`.
    Only calls the customer pass has analysed, unless `call_ids` names others (calls imported later are not labelled by accident)."""
    model = getattr(chat, "model_name", None) or "custom"
    rows = conn.execute(
        "SELECT DISTINCT t.call_id FROM call_turns t WHERE t.role = 'agent' AND NOT EXISTS (SELECT 1 FROM turn_labels l WHERE l.call_id = t.call_id "
        "AND l.idx = t.idx AND l.label_kind = 'agent_act') "
        "AND NOT EXISTS (SELECT 1 FROM source_calls k WHERE k.call_id = t.call_id AND (k.call_kind IN ('in_person', 'non_sales', 'unknown') OR k.language IN ('mr', 'mixed-mr'))) "
        "AND (CASE WHEN %s::text[] IS NULL THEN EXISTS (SELECT 1 FROM call_analyses a WHERE a.call_id = t.call_id) ELSE t.call_id = ANY(%s) END) "
        "ORDER BY t.call_id", (list(call_ids) if call_ids else None, list(call_ids) if call_ids else None)).fetchall()
    out = {"calls": 0, "turns": 0, "labels": 0, "invalid": 0, "failed_chunks": 0, "chat_calls": 0, "tokens_in": 0, "tokens_out": 0, "cost_inr": 0.0,
           "stopped": None, "by_act": Counter()}
    for (call_id,) in rows[:limit] if limit else rows:
        if out["cost_inr"] >= budget_inr:
            out["stopped"] = "budget"
            break
        done = {r[0] for r in conn.execute("SELECT idx FROM turn_labels WHERE call_id = %s AND label_kind = 'agent_act'", (call_id,))}
        turns = [{"idx": i, "role": r, "text": t} for i, r, t in conn.execute(
            "SELECT idx, role, text FROM call_turns WHERE call_id = %s AND role IN ('agent', 'customer') ORDER BY idx", (call_id,))
            if not (r == "agent" and i in done)]
        labels, stats = label_turns(chat, turns, topics, side="agent")
        spent = cost_inr(stats["tokens_in"], stats["tokens_out"])
        with conn.transaction():
            for idx, (kind, label) in labels.items():
                conn.execute("INSERT INTO turn_labels (call_id, idx, label, label_kind, source, model) VALUES (%s, %s, %s, 'agent_act', 'llm', %s) "
                             "ON CONFLICT (call_id, idx, label_kind, source) DO NOTHING", (call_id, idx, label, model))
        out["calls"] += 1
        out["turns"] += sum(t["role"] == "agent" for t in turns)
        out["labels"] += len(labels)
        for key in ("invalid", "failed_chunks", "chat_calls", "tokens_in", "tokens_out"):
            out[key] += stats[key]
        out["cost_inr"] += spent
        out["by_act"].update(label for _, label in labels.values())
    set_worked(conn)
    out["by_act"] = dict(out["by_act"].most_common(12))
    return out


def show(conn, call_ids: Sequence[str], n: int) -> None:
    """n labelled customer turns (scrubbed text) from these calls, with the agent's line before."""
    rows = conn.execute(
        "SELECT l.call_id, l.idx, l.label_kind, l.label, t.text, (SELECT p.text FROM call_turns p WHERE p.call_id = t.call_id AND p.idx < t.idx "
        "AND p.role = 'agent' ORDER BY p.idx DESC LIMIT 1) FROM turn_labels l JOIN call_turns t USING (call_id, idx) "
        "WHERE l.call_id = ANY(%s) AND l.source = 'llm' AND l.label_kind <> 'agent_act' ORDER BY md5(l.call_id || l.idx::text) LIMIT %s", (list(call_ids), n)).fetchall()
    for _, _, kind, label, text, prev in rows:
        print(f"agent:    {_clip(prev or '(none)', 110)}\ncustomer: {_clip(text, 110)}\nlabel:    {kind}:{label}\n")


def main(argv=None) -> None:
    import dataclasses
    import os

    import psycopg
    from dotenv import load_dotenv

    from voice_agent.config import load_settings
    from voice_agent.nlu.review import make_review_chat
    from voice_agent.objections import open_library

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--limit", type=int)
    ap.add_argument("--call-ids", help="comma-separated call_ids")
    ap.add_argument("--budget-inr", type=float, default=10.0)
    ap.add_argument("--all-calls", action="store_true", help="customer pass on EVERY call not yet analysed (needs a budget approved for that many calls)")
    ap.add_argument("--agent", action="store_true", help="label the AGENT turns with acts (resumable; run again to fill gaps)")
    ap.add_argument("--worked", action="store_true", help="recompute the worked flag and print the act report (no model calls)")
    ap.add_argument("--fill", action="store_true", help="second pass: label the customer turns still missing a label")
    ap.add_argument("--show", type=int, default=0, help="print N labelled turns from the calls just done")
    args = ap.parse_args(argv)
    if not (args.agent or args.fill or args.worked or args.call_ids or args.limit or args.all_calls):
        ap.error("the customer pass needs --call-ids, --limit or --all-calls (the corpus holds many unlabelled calls; each costs real money)")
    load_dotenv()
    with tempfile.TemporaryDirectory() as tmp:  # the library is only read here: a scratch copy keeps any data dir untouched
        settings = dataclasses.replace(load_settings(), data_dir=Path(tmp))
        topics = open_library(settings).topics()
        chat = make_review_chat(settings)
        with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
            ids = [c for c in (args.call_ids or "").split(",") if c] or None
            before = {r[0] for r in conn.execute("SELECT call_id FROM call_analyses")}
            if args.worked:
                print("judged:", set_worked(conn))
                for r in act_report(conn):
                    print(f"{r['act']:28s} n={r['n']:5d} judged={r['judged']:5d} worked={'-' if r['rate'] is None else format(r['rate'], '.0%')}")
                return
            if args.agent:
                result = run_agent(conn, chat, topics, call_ids=ids, budget_inr=args.budget_inr, limit=args.limit)
            elif args.fill:
                result = fill(conn, chat, topics, budget_inr=args.budget_inr)
            else:
                result = run(conn, chat, topics, data_dir=tmp, call_ids=ids, limit=args.limit, budget_inr=args.budget_inr)
            for k, v in result.items():
                print(f"{k}: {round(v, 4) if isinstance(v, float) else v}")
            if args.show:
                done = [r[0] for r in conn.execute("SELECT call_id FROM call_analyses") if r[0] not in before]
                show(conn, done, args.show)


if __name__ == "__main__":
    main()
