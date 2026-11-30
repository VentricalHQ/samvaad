"""Candidate replies (TECH-91): every reply the writer (Likho or Sarvam) spoke on a call is kept for a person to review: approve it (optionally edited) or reject it.
An approved reply becomes an approved answer of its moment in the objection library, so the next call can say it as an approved line."""
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

MIGRATION = Path(__file__).parent / "db" / "migrations" / "022_candidate_replies.sql"
STATUSES = ("pending", "approved", "rejected")
FIELDS = ("id", "call_id", "turn_index", "persona", "label", "customer_text", "reply_text", "original_text", "writer", "pending_question", "status", "created_at",
          "decided_by", "decided_at", "reason", "audio_url")


class NotFound(KeyError):
    pass


class AlreadyDecided(Exception):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _norm(text: str) -> str:
    return re.sub(r"\W+", " ", text or "").strip().lower()


class MemoryRepo:
    def __init__(self):
        self.rows: dict[str, dict] = {}
        self._lock = threading.Lock()

    def insert(self, row: dict) -> bool:
        with self._lock:
            if any(r["label"] == row["label"] and r["persona"] == row["persona"] and _norm(r["reply_text"]) == _norm(row["reply_text"]) and r["status"] != "rejected"
                   for r in self.rows.values()):
                return False  # the same reply for the same moment and persona is already there
            self.rows[row["id"]] = dict(row)
            return True

    def get(self, cid: str) -> dict | None:
        with self._lock:
            return dict(self.rows[cid]) if cid in self.rows else None

    def list(self, status: str, limit: int) -> list[dict]:
        with self._lock:
            rows = sorted((dict(r) for r in self.rows.values() if r["status"] == status), key=lambda r: r["created_at"], reverse=True)
        return rows[:limit]

    def save(self, row: dict) -> None:
        with self._lock:
            self.rows[row["id"]] = dict(row)


class PgRepo:
    def __init__(self, url: str, schema: str | None = None):
        self.url, self.schema, self._ready = url, schema, False

    def _conn(self):
        import psycopg  # noqa: PLC0415
        from psycopg.rows import dict_row  # noqa: PLC0415

        conn = psycopg.connect(self.url, autocommit=True, row_factory=dict_row)
        if self.schema:
            conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{self.schema}"')
            conn.execute(f'SET search_path TO "{self.schema}"')
        if not self._ready:
            conn.execute(MIGRATION.read_text(encoding="utf-8"))
            self._ready = True
        return conn

    @staticmethod
    def _row(r: dict) -> dict:
        r = dict(r)
        for k in ("created_at", "decided_at"):
            if r.get(k) is not None:
                r[k] = r[k].isoformat(timespec="seconds")
        return r

    def insert(self, row: dict) -> bool:
        with self._conn() as c:
            if c.execute("SELECT 1 FROM writer_reply_candidates WHERE label IS NOT DISTINCT FROM %s AND persona IS NOT DISTINCT FROM %s AND status <> 'rejected' AND "
                         "regexp_replace(lower(reply_text), '\\W+', ' ', 'g') = regexp_replace(lower(%s), '\\W+', ' ', 'g') LIMIT 1", (row["label"], row["persona"], row["reply_text"])).fetchone():
                return False
            c.execute(f"INSERT INTO writer_reply_candidates ({', '.join(FIELDS)}) VALUES ({', '.join(['%s'] * len(FIELDS))})", [row.get(k) for k in FIELDS])
            return True

    def get(self, cid: str) -> dict | None:
        with self._conn() as c:
            r = c.execute("SELECT * FROM writer_reply_candidates WHERE id = %s", (cid,)).fetchone()
        return self._row(r) if r else None

    def list(self, status: str, limit: int) -> list[dict]:
        with self._conn() as c:
            return [self._row(r) for r in c.execute("SELECT * FROM writer_reply_candidates WHERE status = %s ORDER BY created_at DESC LIMIT %s", (status, limit))]

    def save(self, row: dict) -> None:
        with self._conn() as c:
            c.execute("UPDATE writer_reply_candidates SET reply_text=%s, original_text=%s, status=%s, decided_by=%s, decided_at=%s, reason=%s, audio_url=%s WHERE id=%s",
                      (row["reply_text"], row["original_text"], row["status"], row["decided_by"], row["decided_at"], row["reason"], row["audio_url"], row["id"]))


class CandidateStore:
    def __init__(self, repo=None):
        self.repo = repo or MemoryRepo()

    def add(self, *, call_id: str | None, turn_index: int | None, persona: str | None, label: str | None, customer_text: str | None, reply_text: str, writer: str | None,
            pending_question: str | None = None) -> dict | None:
        """Keep a spoken reply for review. None when the same reply for the same moment and persona is already kept (the review list is not filled with repeats)."""
        row = {"id": uuid.uuid4().hex[:12], "call_id": call_id, "turn_index": turn_index, "persona": persona, "label": label, "customer_text": customer_text,
               "reply_text": reply_text.strip(), "original_text": None, "writer": writer, "pending_question": pending_question, "status": "pending", "created_at": _now(),
               "decided_by": None, "decided_at": None, "reason": None, "audio_url": None}
        return row if reply_text.strip() and self.repo.insert(row) else None

    def list(self, status: str = "pending", limit: int = 50) -> list[dict]:
        if status not in STATUSES:
            raise ValueError(f"status must be one of {', '.join(STATUSES)}")
        return self.repo.list(status, max(1, min(limit, 500)))

    def get(self, cid: str) -> dict:
        row = self.repo.get(cid)
        if row is None:
            raise NotFound(cid)
        return row

    def decide(self, cid: str, status: str, by: str, reply_text: str | None = None, reason: str | None = None) -> dict:
        row = self.get(cid)
        if row["status"] != "pending":
            raise AlreadyDecided(row["status"])
        if reply_text is not None and reply_text.strip() != row["reply_text"]:
            row["original_text"], row["reply_text"] = row["reply_text"], reply_text.strip()
        row.update(status=status, decided_by=by.strip(), decided_at=_now(), reason=reason)
        self.repo.save(row)
        return row


def open_candidates(url: str | None = None) -> CandidateStore:
    import os  # noqa: PLC0415

    url = url if url is not None else os.environ.get("DATABASE_URL")
    return CandidateStore(PgRepo(url) if url else MemoryRepo())
