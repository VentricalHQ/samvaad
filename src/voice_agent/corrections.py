"""Samvaad corrections (Track B): people say "the bot should have said X here" (move) or "the customer meant Y" (intent) on a saved call. A reviewer approves or
rejects each one; only APPROVED corrections reach training:
    chooser_pairs(store)  approved move corrections as weighted chooser pairs (the context the models saw -> the right act)
    intent_rows(store)    approved intent corrections as labelled rows for the intent classifier
and an approved intent correction also goes into the gold set (see app/corrections.py).

Storage: the Postgres table samvad_corrections (migration 016) when DATABASE_URL answers, else DATA_DIR/corrections/corrections.jsonl. Personal data (the
customer's words): never committed.
"""
import json
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from voice_agent.train import acts as act_table

CORRECTION_WEIGHT = 3.0  # an approved correction counts this much in the chooser: a person looked at exactly this turn
COLUMNS = ("id", "call_id", "turn_index", "kind", "bot_line", "samvad_line", "right_line", "right_label", "note", "created_by", "created_at", "status", "reviewed_by",
           "reviewed_at", "context")
_lock = threading.Lock()


def script_table(version: str | None) -> int:
    """Which act table a script version uses: 5 for 5.x and later, 2 for 2.x-4.x, else 1 (same rule as the live call)."""
    try:
        major = int(str(version).split(".")[0])
    except (TypeError, ValueError):
        return 1
    return 5 if major >= 5 else 2 if major >= 2 else 1


def act_of(line_id: str, table: int) -> str | None:
    acts = act_table.line_acts(table).get(line_id or "", [])
    return next((a for a in acts if a != "echo_ack"), acts[0] if acts else None)


class CorrectionStore:
    def __init__(self, data_dir: str | Path = "data", conn_factory=None):
        self.path = Path(data_dir) / "corrections" / "corrections.jsonl"
        if conn_factory is None and os.environ.get("DATABASE_URL"):
            from voice_agent.train import registry

            conn_factory = registry.get_conn
        self._conn_factory = conn_factory

    def _conn(self):
        conn = self._conn_factory() if self._conn_factory else None
        if conn is not None:
            conn.execute((Path(__file__).parent / "db" / "migrations" / "016_samvad_corrections.sql").read_text(encoding="utf-8"))
            conn.commit()
        return conn

    # ---- file backend -------------------------------------------------------------------------------------------------
    def _read(self) -> list[dict]:
        if not self.path.is_file():
            return []
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def _write(self, rows: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        os.replace(tmp, self.path)

    # ---- the three operations -----------------------------------------------------------------------------------------
    def add(self, row: dict) -> str:
        new = {"id": str(uuid.uuid4()), "status": "pending", "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "reviewed_by": None, "reviewed_at": None, **{k: row.get(k) for k in COLUMNS if k in row}}
        conn = self._conn()
        if conn is not None:
            try:
                conn.execute("INSERT INTO samvad_corrections (id, call_id, turn_index, kind, bot_line, samvad_line, right_line, right_label, note, created_by, context) "
                             "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)",
                             (new["id"], new["call_id"], new["turn_index"], new["kind"], new.get("bot_line"), new.get("samvad_line"), new.get("right_line"),
                              new.get("right_label"), new.get("note"), new["created_by"], json.dumps(new.get("context") or {}, ensure_ascii=False)))
                conn.commit()
            finally:
                conn.close()
            return new["id"]
        with _lock:
            self._write([*self._read(), new])
        return new["id"]

    def list(self, status: str | None = None) -> list[dict]:
        """Newest first."""
        conn = self._conn()
        if conn is not None:
            try:
                cur = conn.execute(f"SELECT {', '.join(COLUMNS)} FROM samvad_corrections" + (" WHERE status = %s" if status else "") + " ORDER BY created_at DESC",
                                   (status,) if status else ())
                rows = [dict(zip(COLUMNS, r)) for r in cur.fetchall()]
            finally:
                conn.close()
            for r in rows:
                r["id"] = str(r["id"])
                for k in ("created_at", "reviewed_at"):
                    r[k] = r[k].isoformat(timespec="seconds") if r[k] else None
            return rows
        rows = [r for r in self._read() if not status or r["status"] == status]
        return sorted(rows, key=lambda r: r["created_at"], reverse=True)

    def get(self, cid: str) -> dict:
        row = next((r for r in self.list() if r["id"] == cid), None)
        if row is None:
            raise KeyError(cid)
        return row

    def review(self, cid: str, status: str, by: str) -> dict:
        """Approve or reject (KeyError for an unknown id); a reviewer may change their mind later."""
        self.get(cid)
        now = datetime.now(timezone.utc)
        conn = self._conn()
        if conn is not None:
            try:
                conn.execute("UPDATE samvad_corrections SET status = %s, reviewed_by = %s, reviewed_at = %s WHERE id = %s", (status, by, now, cid))
                conn.commit()
            finally:
                conn.close()
        else:
            with _lock:
                rows = self._read()
                for r in rows:
                    if r["id"] == cid:
                        r.update(status=status, reviewed_by=by, reviewed_at=now.isoformat(timespec="seconds"))
                self._write(rows)
        return self.get(cid)


# ---- what training reads --------------------------------------------------------------------------------------------------

def chooser_pairs(store: CorrectionStore) -> list[dict]:
    """Approved move corrections as chooser training pairs: {call_id, turn_index, label, summary, prev_act, act, worked, weight}."""
    out = []
    for r in store.list("approved"):
        ctx = r.get("context") or {}
        if r["kind"] != "move" or not r.get("right_line") or not ctx.get("label"):
            continue
        table = ctx.get("script_table") or 1
        act = act_of(r["right_line"], table)
        if act is None:
            continue
        out.append({"call_id": r["call_id"], "turn_index": r["turn_index"], "label": ctx["label"], "summary": ctx.get("summary", ""),
                    "prev_act": act_of(ctx.get("prev_line"), table), "act": act, "worked": True, "weight": CORRECTION_WEIGHT})
    return out


def intent_rows(store: CorrectionStore) -> list[dict]:
    """Approved intent corrections as labelled rows for the intent classifier (text, label, prev, prev_customer, source)."""
    out = []
    for r in store.list("approved"):
        ctx = r.get("context") or {}
        if r["kind"] == "intent" and r.get("right_label") and ctx.get("text"):
            out.append({"text": ctx["text"], "label": r["right_label"], "prev": ctx.get("prev"), "prev_customer": ctx.get("prev_customer"),
                        "call_id": r["call_id"], "turn_index": r["turn_index"], "source": "correction"})
    return out
