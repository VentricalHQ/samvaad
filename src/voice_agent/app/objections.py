"""/api/objections: the console's objections library (list, edit, approve, AI suggestions, eval).
Mounted with `app.include_router(create_router(library, chat=..., interpret=...))`."""
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

import logging

from voice_agent import learning
from voice_agent.evals.run import (DEFAULT_CASES, _approx_inr, _expected_objection, load_cases, predicted_objection,
                                   run_eval, solve_offline)
from voice_agent.nlu.types import Intent, Interpretation
from voice_agent.nlu.rewrite import dropped_terms, rewrite_for_bot
from voice_agent.objections import (SPOKEN, DISPLAY_ORDER, FLOWS, INTENT_TYPES, KINDS, LABELS, TYPES, ClaimError, DuplicateError, InvalidType,
                                    ObjectionLibrary)

log = logging.getLogger(__name__)
SUGGEST_MAX = 20
EST_PER_SUGGESTION_INR = 0.03  # rough: one chat call with the fact sheet, plus the text of each suggestion
EST_PER_LLM_CASE_INR = 0.01  # measured: 176 live cases cost about ₹1.4


class NewEntry(BaseModel):
    type: str
    kind: str
    text: str
    flows: list[str] | None = None
    status: Literal["approved", "suggested"] = "approved"  # "suggested": a proposal for the Objections tab to approve
    persona: str | None = None  # whose first person a written answer is put into (None = pari)


class EntryPatch(BaseModel):  # status may be "approved", "suggested" or "rejected"; type and kind move the entry
    type: str | None = None
    kind: str | None = None
    text: str | None = None
    flows: list[str] | None = None
    status: str | None = None


class ApproveQuestion(BaseModel):
    """Approve a NEW QUESTION as a Q&A topic: `topic` is an existing topic or a new snake_case id; `answer` may be in any language (it is put into the bot's Hindi);
    empty = take the review's draft; `defer` marks an answer that only defers to the expert; `script` tags the answer for the script of that major version (None: all)."""
    topic: str = Field(min_length=2, max_length=40, pattern=r"^[a-z][a-z0-9_]+$")
    answer: str = ""
    defer: bool = False
    script: int | None = None
    persona: str | None = None  # whose first person the answer is put into (None = pari)


class Suggest(BaseModel):
    type: str
    kind: str
    n: int = Field(ge=1, le=SUGGEST_MAX)
    dry_run: bool = False


class EvalRun(BaseModel):
    dry_run: bool = False


def _problem(exc: ValueError) -> HTTPException:
    code, field = (("claim_check", "text") if isinstance(exc, ClaimError) else ("invalid_type", "type") if isinstance(exc, InvalidType)
                   else ("duplicate", "text") if isinstance(exc, DuplicateError) else ("invalid", "text"))
    return HTTPException(422, {"code": code, "field": field, "reason": str(exc)})


def _prompt(kind: str, type_: str, n: int) -> list[dict]:
    from voice_agent.nlu.responder import load_fact_sheet

    facts = "\n".join(f"- {f['text']}" for f in load_fact_sheet().get("facts", []))
    what = {"example": "things a customer might say to raise this concern", "negative": "things a customer might say that sound like it but "
            "are NOT this concern (for example a high electricity bill that is why they are interested)",
            "rebuttal": "short, warm replies the agent can say to this concern", "reassure": "even shorter second reassurances, said when "
            "the customer raises this concern a second time"}[kind]
    rules = ("Hindi/Hinglish as spoken on a phone call. No numbers, prices, percentages, savings, discounts, guarantees or promises. "
             "Never say anything is confirmed. Use only these facts if you need one:\n" + facts) if kind in ("rebuttal", "reassure") else \
        "Hinglish as customers really speak, short, varied."
    return [{"role": "system", "content": "You write material for a solar sales phone agent. Reply with JSON only: {\"items\": [\"...\"]}."},
            {"role": "user", "content": f"Write {n} {what}. Concern type: {type_}. {rules}"}]


def create_router(library: ObjectionLibrary, chat=None, interpret=None, cases=None, data_dir=None, store=None, review=None, review_chat=None,
                  rewrite_chat=None) -> APIRouter:
    """`chat(messages) -> str` writes suggestions (None: suggestions are unavailable); `interpret` is the real Interpreter for a
    live eval (None: the eval runs on the parsers alone and costs nothing). `store` is the CallStore (call context and re-running the
    learning pass); `review_chat` is the model that reviews a call (default: `chat`); `review` overrides nlu.review.run_review. `rewrite_chat` puts
    proposed answers into the bot's Hindi (default: `review_chat`, then `chat`)."""
    router = APIRouter()
    base = Path(data_dir or library.dir)
    last_path = base / "objections_eval.json"

    def eval_cases():
        return cases if cases is not None else load_cases(DEFAULT_CASES.parent / "objections.jsonl")

    @router.get("/api/objections")
    def list_items(type: str | None = None, kind: str | None = None, status: str | None = None, source: str | None = None,
                   call_id: str | None = None):
        library.refresh()  # (a call may have added suggestions since the page last read: a no-op for the JSON file)
        topics = library.topics()
        labels = {**LABELS, "questions": "Questions inbox", **{t: t.replace("_", " ").capitalize() for t in topics}}
        return {"types": DISPLAY_ORDER + INTENT_TYPES + topics, "groups": library.groups(), "labels": labels, "flows": FLOWS,
                "items": library.items(type, kind, status, source, call_id)}

    @router.get("/api/objections/reviewed")
    def reviewed():
        library.refresh()
        return {"items": library.reviewed()}

    async def in_the_bots_words(kind: str, text: str, reason: str | None = None, persona: str | None = None) -> tuple[str, dict]:
        """What a person wrote for the bot to SAY, put into the bot's own Hindi (before the claims check). Returns (the text to store, the
        extra fields): `original_text` when it was changed; when the model failed or is missing, the original text and a reason that starts
        "Not converted: ". It never blocks the save."""
        if kind not in SPOKEN or not text.strip():
            return text, {}
        model = rewrite_chat or review_chat or chat
        try:
            if model is None:
                raise RuntimeError("no language model is configured")
            from voice_agent.personas import load_persona

            who = load_persona(persona)  # the persona the answer is for: its first person is feminine for Pari, masculine for Rohit
            new, changed = await rewrite_for_bot(text, model, who.name, who.gender)
        except Exception as exc:
            log.warning("could not rewrite a proposed answer: %r", exc)
            note = f"Not converted: {exc}"[:200]
            return text, {"reason": f"{reason}. {note}" if reason else note, "original_text": None}
        extra = {"original_text": text.strip() if changed else None}
        if changed and (missing := dropped_terms(text, new)):  # a flag for the approver, nothing more
            note = "Check: may have dropped " + ", ".join(f"'{t}'" for t in missing)
            extra["reason"] = f"{reason}. {note}" if reason else note
        return new, extra

    def new_question_view(i: dict) -> dict:
        draft = i.get("draft_answer")
        return {"id": i["id"], "status": i["status"], "question": i["text"], "context": i.get("context") or {}, "call_id": i.get("call_id"), "turn_index": i.get("turn_index"),
                "topic": i["type"], "draft_answer": draft, "draft_note": "Draft from the fact sheet: check the facts before approving" if draft else None,
                "reason": i.get("reason"), "updated_at": i.get("updated_at")}

    @router.get("/api/new-questions")
    def new_questions(status: str = "suggested"):
        """The questions customers asked that no topic answers (the bot said it would find out): each with the customer's words, where it was said and a DRAFT answer
        from the post-call review (None if the facts do not cover it). status: suggested (to decide), approved or rejected."""
        library.refresh()
        return {"items": [new_question_view(i) for i in library.items(None, None, status, "new_question", None)]}

    def new_question_or_404(entry_id: str) -> dict:
        entry = library.get(entry_id)
        if entry is None or entry.get("source") != "new_question":
            raise HTTPException(404, "no such new question")
        return entry

    @router.post("/api/new-questions/{entry_id}/approve")
    async def approve_new_question(entry_id: str, body: ApproveQuestion):
        """The answer (written, edited or the draft) becomes an approved answer of the topic, in the bot's words and claims-checked; the customer's words become an approved
        example of the topic, so the next customer who asks it is understood. Returns {topic, answer, question}."""
        entry = new_question_or_404(entry_id)
        if entry["status"] != "suggested":
            raise HTTPException(409, f"this question is already {entry['status']}")
        written = (body.answer or entry.get("draft_answer") or "").strip()
        if not written:
            raise HTTPException(422, {"code": "invalid", "field": "answer", "reason": "an answer is needed: the review had no draft for this question"})
        text, extra = await in_the_bots_words("rebuttal", written, persona=body.persona)
        try:
            answer = library.add(body.topic, "rebuttal", text, status="approved", created_by="console", defer=body.defer, call_id=entry.get("call_id"),
                                 script=str(body.script) if body.script is not None else None, **extra)
            question = library.update(entry_id, status="approved", type=body.topic, kind="example")
        except ValueError as exc:
            raise _problem(exc)
        return {"topic": body.topic, "answer": answer, "question": new_question_view(question)}

    @router.post("/api/new-questions/{entry_id}/reject")
    def reject_new_question(entry_id: str):
        new_question_or_404(entry_id)
        return new_question_view(library.update(entry_id, status="rejected"))

    @router.post("/api/objections", status_code=201)
    async def create(body: NewEntry):
        text, extra = await in_the_bots_words(body.kind, body.text, persona=body.persona)
        try:
            return library.add(body.type, body.kind, text, body.flows, status=body.status, **extra)
        except ValueError as exc:
            raise _problem(exc)

    @router.patch("/api/objections/{entry_id}")
    async def patch(entry_id: str, body: EntryPatch):
        text, extra = body.text, {}
        current = library.get(entry_id)
        if body.text is not None and current is not None and (body.kind or current["kind"]) in SPOKEN:
            text, extra = await in_the_bots_words(body.kind or current["kind"], body.text, current.get("reason"))
        try:
            return library.update(entry_id, text, body.flows, body.status, body.type, body.kind, extra=extra or None)
        except KeyError:
            raise HTTPException(404, "no such entry")
        except ValueError as exc:
            raise _problem(exc)

    @router.delete("/api/objections/{entry_id}", status_code=204)
    def delete(entry_id: str):
        if not library.delete(entry_id):
            raise HTTPException(404, "no such entry")
        return Response(status_code=204)

    @router.post("/api/objections/suggest")
    async def suggest(body: Suggest):
        if (body.type not in TYPES and body.type not in INTENT_TYPES) or body.kind not in KINDS:
            raise HTTPException(422, {"code": "invalid", "field": "type", "reason": "unknown type or kind"})
        if body.dry_run:
            return {"estimate_inr": round(0.05 + body.n * EST_PER_SUGGESTION_INR, 2)}
        if chat is None:
            raise HTTPException(503, "no language model is configured")
        from voice_agent import session  # the same cost model as a call

        messages = _prompt(body.kind, body.type, body.n)
        reply = await asyncio.to_thread(chat, messages)
        try:
            texts = [str(t) for t in json.loads(reply)["items"]]
        except (ValueError, KeyError, TypeError):
            raise HTTPException(502, "the model did not return a usable list")
        saved, rejected = [], 0
        for text in texts[: body.n]:
            try:
                saved.append(library.add(body.type, body.kind, text, status="suggested", created_by="ai"))
            except ValueError:  # a claim, a duplicate or an empty text: dropped
                rejected += 1
        chars_in, chars_out = sum(len(m["content"]) for m in messages), len(reply)
        cost = chars_in / session.CHARS_PER_TOKEN * session.LLM_IN_PER_TOKEN + chars_out / session.CHARS_PER_TOKEN * session.LLM_OUT_PER_TOKEN
        return {"items": saved, "rejected": rejected, "cost_inr": round(cost, 4)}

    @router.post("/api/objections/eval")
    async def run(body: EvalRun):
        todo = eval_cases()
        if body.dry_run:
            llm = sum(1 for c in todo if interpret is not None and solve_offline(c) is None)
            return {"estimate_inr": round(llm * EST_PER_LLM_CASE_INR, 2)}
        result = await _evaluate(todo)
        last_path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        return result

    @router.get("/api/objections/stats")
    def variant_stats():
        return learning.stats(base)

    @router.get("/api/objections/search")
    def search(q: str = "", k: int = 20):
        return {"query": q, "results": library.search(q, max(1, min(k, 100)))}

    @router.get("/api/objections/{entry_id}/context")
    def context(entry_id: str):
        entry = library.get(entry_id)
        if entry is None or not entry.get("call_id") or entry.get("turn_index") is None or store is None:
            raise HTTPException(404, "this entry has no call context")
        try:
            record = store.load(entry["call_id"])
        except (FileNotFoundError, ValueError):
            raise HTTPException(404, "the call is no longer stored")
        i, turns = entry["turn_index"], record.turns
        if not 0 <= i < len(turns):
            raise HTTPException(404, "the turn is no longer in the call")
        before = next(({"speaker": turns[j].speaker, "text": turns[j].text} for j in range(i - 1, -1, -1) if turns[j].speaker == "bot"), None)
        after = {"speaker": turns[i + 1].speaker, "text": turns[i + 1].text} if i + 1 < len(turns) else None
        return {"call_id": record.call_id, "turn_index": i, "lead_name": record.lead_name, "started_at": record.started_at,
                "before": before, "line": {"speaker": turns[i].speaker, "text": turns[i].text}, "after": after,
                "detected": entry.get("detected"), "finding": entry.get("finding"), "reason": entry.get("reason"), "effect": entry.get("effect")}

    @router.post("/api/learning/analyze/{call_id}")
    async def analyze(call_id: str, body: EvalRun | None = None):
        if store is None:
            raise HTTPException(503, "no call store")
        try:
            record = store.load(call_id)
        except (FileNotFoundError, ValueError):
            raise HTTPException(404, "no such call")
        if body is not None and body.dry_run:
            return {"estimate_inr": learning.estimate_inr(record)}
        result = await asyncio.to_thread(learning.analyze_call_sync, record, library, review_chat or chat, review, base)
        store.save(record)  # the review's cost is part of the call's cost
        return {"call_id": call_id, "analyzed_turns": result.instances, "suggestions": result.suggestions, "cost_inr": result.cost_inr,
                **({"error": result.error} if result.error else {})}

    @router.get("/api/calls/{call_id}/learning")
    def call_learning(call_id: str):
        """The objection and question moments of one call, which library rebuttal answered each, how it went, and the review run."""
        if store is None:
            raise HTTPException(503, "no call store")
        try:
            record = store.load(call_id)
        except (FileNotFoundError, ValueError):
            raise HTTPException(404, "no such call")
        outcome = {"continued": "recovered", "callback": "recovered", "booked": "booked", "ended": "lost", "handover": "lost"}
        moments = []
        for row in learning.instances_for(record):
            intent = row["detected"]["intent"]
            if intent not in ("objection", "not_interested", "ask_family", "competitor", "question"):
                continue
            line = row["response_line_id"] or ""
            rebuttal = line.startswith(("rebuttal_", "reassure_"))
            moments.append({"turn_index": row["turn_index"], "kind": "question" if intent == "question" else "objection",
                            "detected": row["detected"]["type"] or intent,
                            "rebuttal_id": learning.variant_id(library, line, row["response_text"]) if rebuttal else None,
                            "rebuttal_text": row["response_text"] if rebuttal else None, "outcome": outcome.get(row["next"])})
        run = next((r for r in learning.runs(base, limit=10_000) if r["call_id"] == call_id), None)
        review = {"model": run.get("model") or "", "cost_inr": run["cost_inr"], "at": run["at"], "status": run["status"]} if run else None
        return {"instances": moments, "review": review}

    @router.get("/api/learning/runs")
    def learning_runs():
        return {"runs": learning.runs(base)}

    @router.get("/api/objections/eval/last")
    def last():
        if not last_path.exists():
            raise HTTPException(404, "no eval has run yet")
        return json.loads(last_path.read_text(encoding="utf-8"))

    async def _evaluate(todo) -> dict:
        """Each labelled case against what the system makes of it now (built-in keywords plus the library's approved phrases)."""
        if interpret is None:
            guesses = {c.id: solve_offline(c) for c in todo}  # parsers alone: no objection found means "none"
        else:
            guesses = {r.id: (Interpretation(Intent(r.actual["intent"]), r.actual.get("fields", {})) if r.actual else None)
                       for r in await run_eval(todo, interpret)}
        rows = [(c.text, _expected_objection(c.expect), (predicted_objection(guesses[c.id]) if guesses.get(c.id) else None) or "none")
                for c in todo if _expected_objection(c.expect)]
        per_type = []
        for kind in TYPES:
            tp = sum(1 for _, e, p in rows if e == kind and p == kind)
            fp = sum(1 for _, e, p in rows if e != kind and p == kind)
            fn = sum(1 for _, e, p in rows if e == kind and p != kind)
            per_type.append({"type": kind, "n": tp + fn, "tp": tp, "fp": fp, "fn": fn,
                             "precision": tp / (tp + fp) if tp + fp else None, "recall": tp / (tp + fn) if tp + fn else None})
        per_type.sort(key=lambda t: DISPLAY_ORDER.index(t["type"]))
        negatives = [(t, p) for t, e, p in rows if e == "none"]
        confusion: dict[tuple[str, str], list[str]] = {}
        for text, e, p in rows:
            if e != p and e != "none":
                confusion.setdefault((e, p), []).append(text)
        return {
            "ran_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "cost_inr": _approx_inr(interpret) if interpret is not None else 0.0, "cases": len(rows), "per_type": per_type,
            "hard_negatives": {"total": len(negatives), "false_alarms": [{"text": t, "taken_for": p} for t, p in negatives if p != "none"]},
            "confusion": [{"expected": e, "taken_for": p, "count": len(ex), "examples": ex[:5]} for (e, p), ex in sorted(confusion.items())],
        }

    return router
