"""Samvaad corrections API (Track B):
    POST /api/calls/{call_id}/corrections {turn_index, kind: "move"|"intent", bot_line?, samvad_line?, right_line? | right_label?, note?, by} -> {id}   (status pending)
    GET  /api/samvad/corrections?status=pending|approved|rejected -> {corrections: [...]}   (newest first; no status = all)
    POST /api/samvad/corrections/{id} {status: approved|rejected, by} -> the row
A move correction is about a BOT turn (turn_index) and needs right_line (a line the chooser can learn); an intent correction is about a CUSTOMER turn and needs
right_label. The row keeps the context the models saw (label, summary, previous line, script table, the customer's words). Approving an intent correction
also puts it in the gold set (a person looked at a real bot call's turn); rejecting it afterwards takes it out again.
"""
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, field_validator

from voice_agent.corrections import CorrectionStore, act_of, script_table
from voice_agent.store import CallStore
from voice_agent.train.corpus import CLASSES
from voice_agent.train.gold import GoldStore, candidate_id
from voice_agent.train.shadow import live_label
from voice_agent.train.summary import history_tokens


class Correction(BaseModel):
    turn_index: int
    kind: Literal["move", "intent"]
    bot_line: str | None = None
    samvad_line: str | None = None
    right_line: str | None = None
    right_label: str | None = None
    samvad_label: str | None = None  # intent: what Samvaad read (the page sends it; kept in the context)
    note: str | None = None
    by: str

    @field_validator("by")
    @classmethod
    def _by(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("by is required")
        return v


class Review(BaseModel):
    status: Literal["approved", "rejected"]
    by: str

    @field_validator("by")
    @classmethod
    def _by(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("by is required")
        return v.strip()


def _context(record, index: int, kind: str) -> dict:
    """What the models saw at that point of the call (the same vocabulary the corpus is trained in)."""
    turns = record.turns
    table = script_table((record.script or {}).get("version"))
    cust = index if kind == "intent" else max((i for i in range(index) if turns[i].speaker == "customer"), default=None)
    if cust is None:
        raise HTTPException(422, "there is no customer turn before that bot turn")
    turn = turns[cust]
    prior = [live_label(t.intent, t.detected) or "answer" for t in turns[:cust] if t.speaker == "customer"]
    prev_bot = next((t for t in reversed(turns[:cust]) if t.speaker == "bot"), None)
    prev_customer = next((t.text for t in reversed(turns[:cust]) if t.speaker == "customer"), None)
    return {"label": live_label(turn.intent, turn.detected), "live_label": live_label(turn.intent, turn.detected), "summary": history_tokens(prior),
            "prev_line": prev_bot.line_id if prev_bot else None, "prev": prev_bot.text if prev_bot else None, "prev_customer": prev_customer,
            "script_table": table, "script_version": (record.script or {}).get("version"), "text": turn.text,
            "shadow_label": (turn.shadow or {}).get("label")}


def create_router(store: CorrectionStore, calls: CallStore, data_dir: str | Path = "data", trainer=None, debounce_s: float = 30.0) -> APIRouter:
    """`trainer` (train.percall.PerCallTrainer): approving a correction asks it to retrain on that call (30 s after the last approval); POST /api/calls/{id}/train
    does it at once; GET /api/samvad/training lists the runs."""
    router = APIRouter()
    gold = GoldStore(data_dir)

    @router.post("/api/calls/{call_id}/corrections")
    def file_correction(call_id: str, body: Correction):
        try:
            record = calls.load(call_id)
        except (FileNotFoundError, ValueError):
            raise HTTPException(404, "call not found")
        if not 0 <= body.turn_index < len(record.turns):
            raise HTTPException(422, f"turn_index {body.turn_index} is not a turn of this call")
        speaker = record.turns[body.turn_index].speaker
        if body.kind == "move":
            if speaker != "bot":
                raise HTTPException(422, "a move correction is about a bot turn")
            if not body.right_line:
                raise HTTPException(422, "a move correction needs right_line")
            if act_of(body.right_line, script_table((record.script or {}).get("version"))) is None:
                raise HTTPException(422, f"{body.right_line!r} is not a line Samvaad can learn")
        else:
            if speaker != "customer":
                raise HTTPException(422, "an intent correction is about a customer turn")
            if body.right_label not in CLASSES:
                raise HTTPException(422, f"right_label must be one of {sorted(CLASSES)}")
        cid = store.add({"call_id": call_id, "turn_index": body.turn_index, "kind": body.kind, "bot_line": body.bot_line, "samvad_line": body.samvad_line,
                         "right_line": body.right_line if body.kind == "move" else None, "right_label": body.right_label if body.kind == "intent" else None,
                         "note": body.note, "created_by": body.by,
                         "context": {**_context(record, body.turn_index, body.kind), **({"samvad_label": body.samvad_label} if body.samvad_label else {})}})
        return {"id": cid}

    @router.get("/api/samvad/corrections")
    def list_corrections(status: str | None = None):
        if status not in (None, "pending", "approved", "rejected"):
            raise HTTPException(422, "status is pending, approved or rejected")
        return {"corrections": store.list(status)}

    @router.post("/api/samvad/corrections/{cid}")
    def review(cid: str, body: Review):
        try:
            row = store.review(cid, body.status, body.by)
        except KeyError:
            raise HTTPException(404, "no such correction")
        if row["kind"] == "intent":  # a person's label on a real bot turn is gold while it stands
            ctx = row.get("context") or {}
            gold_row = {"call_id": row["call_id"], "turn_index": row["turn_index"], "text": ctx.get("text")}
            if body.status == "approved":
                gold.add_confirmed({**gold_row, "prev": ctx.get("prev"), "prev_customer": ctx.get("prev_customer"), "label": row["right_label"],
                                    "llm_label": ctx.get("live_label"), "label_by": "human"})
            else:
                gold.drop(candidate_id(gold_row))
        if trainer is not None and body.status == "approved":
            trainer.request(row["call_id"], debounce_s)
        return row

    @router.post("/api/calls/{call_id}/train")
    def train_on_call(call_id: str):
        """"Train on this call": retrain Samvaad now on the corpus, the gold set and every approved correction, this call credited. Local, no paid call."""
        if trainer is None:
            raise HTTPException(503, "per-call training is not available on this server")
        return trainer.request(call_id)

    @router.get("/api/samvad/training")
    def training():
        if trainer is None:
            return {"available": False, "running": False, "pending_calls": [], "jobs": []}
        return {"available": True, **trainer.listing()}

    return router
