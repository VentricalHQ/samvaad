"""Leads the bot makes itself. For now one kind: the owner of a house, when the tenant who called about solar cannot get the owner's permission and gives the
owner's name and number (source "owner_referral"). They live in Postgres (table leads, migration 013) when DATABASE_URL is set, else in DATA_DIR/leads.json.

This is operational data, not training data: the name and number are kept in the lead and on the call record's fields, and the call's transcript has them
masked ("[owner phone]"), so nothing that is exported or learned from carries them."""
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

SOURCE_OWNER_REFERRAL = "owner_referral"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def lead_from_call(record) -> dict | None:
    """The owner-referral lead a finished call makes, or None when the tenant gave no owner details."""
    f = record.fields
    if not (f.get("owner_name") or f.get("owner_phone")):
        return None
    return {"name": f.get("owner_name") or "", "phone": f.get("owner_phone") or "", "address": f.get("address") or "", "city": f.get("city") or "",
            "pincode": f.get("pincode") or "", "source": SOURCE_OWNER_REFERRAL, "referred_by": record.lead_name, "created_from_call": record.call_id}


class JsonLeads:
    """Leads in DATA_DIR/leads.json (no database)."""

    def __init__(self, data_dir):
        self.path = Path(data_dir) / "leads.json"

    def _load(self) -> list[dict]:
        return json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else []

    def add(self, lead: dict) -> dict:
        """The lead stored, or the one already made from this call for this source (a call makes at most one)."""
        rows = self._load()
        if (existing := next((r for r in rows if r["created_from_call"] == lead["created_from_call"] and r["source"] == lead["source"]), None)):
            return existing
        row = {"lead_id": uuid.uuid4().hex[:12], **lead, "status": "new", "created_at": _now()}
        rows.append(row)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        return row

    def list(self, source: str | None = None, limit: int = 200) -> list[dict]:
        rows = [r for r in self._load() if source is None or r["source"] == source]
        return sorted(rows, key=lambda r: r["created_at"], reverse=True)[:limit]

    def get(self, lead_id: str) -> dict | None:
        return next((r for r in self._load() if r["lead_id"] == lead_id), None)


class PgLeads:
    """Leads in Postgres (table leads, db/migrations/013_leads.sql)."""

    MIGRATION = Path(__file__).parent / "db" / "migrations" / "013_leads.sql"

    def __init__(self, url: str, schema: str | None = None):
        self.url, self.schema, self._ready, self._conn_open = url, schema, False, None

    def _conn(self):
        import psycopg  # noqa: PLC0415
        from psycopg.rows import dict_row  # noqa: PLC0415

        if self._conn_open is not None and not self._conn_open.closed:
            try:
                self._conn_open.execute("SELECT 1")
                return self._conn_open
            except psycopg.Error:
                pass
        conn = self._conn_open = psycopg.connect(self.url, autocommit=True, row_factory=dict_row)
        if self.schema:
            conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{self.schema}"')
            conn.execute(f'SET search_path TO "{self.schema}"')
        if not self._ready:
            conn.execute(self.MIGRATION.read_text(encoding="utf-8"))
            self._ready = True
        return conn

    @staticmethod
    def _row(r: dict) -> dict:
        r = dict(r)
        r["created_at"] = r["created_at"].isoformat(timespec="seconds")
        return r

    def add(self, lead: dict) -> dict:
        c = self._conn()
        lead_id = uuid.uuid4().hex[:12]
        c.execute("INSERT INTO leads (lead_id, name, phone, address, city, pincode, source, referred_by, created_from_call) "
                  "VALUES (%(id)s, %(name)s, %(phone)s, %(address)s, %(city)s, %(pincode)s, %(source)s, %(referred_by)s, %(created_from_call)s) "
                  "ON CONFLICT (created_from_call, source) WHERE created_from_call IS NOT NULL DO NOTHING", {**lead, "id": lead_id})
        row = c.execute("SELECT * FROM leads WHERE created_from_call = %s AND source = %s", (lead["created_from_call"], lead["source"])).fetchone()
        return self._row(row)

    def list(self, source: str | None = None, limit: int = 200) -> list[dict]:
        rows = self._conn().execute("SELECT * FROM leads WHERE (%(s)s::text IS NULL OR source = %(s)s) ORDER BY created_at DESC LIMIT %(n)s", {"s": source, "n": limit})
        return [self._row(r) for r in rows]

    def get(self, lead_id: str) -> dict | None:
        r = self._conn().execute("SELECT * FROM leads WHERE lead_id = %s", (lead_id,)).fetchone()
        return self._row(r) if r else None

    def drop(self) -> None:
        import psycopg  # noqa: PLC0415

        if self._conn_open is not None:
            self._conn_open.close()
        with psycopg.connect(self.url, autocommit=True) as c:
            c.execute(f'DROP SCHEMA IF EXISTS "{self.schema}" CASCADE')


def open_leads(settings, url: str | None = None, schema: str | None = None):
    """Postgres when DATABASE_URL is set (a test run only with an explicit `url`), else the JSON file in the data directory."""
    if url is None and "PYTEST_CURRENT_TEST" not in os.environ:
        url = os.environ.get("DATABASE_URL")
    return PgLeads(url, schema) if url else JsonLeads(settings.data_dir)


def after_call(record, leads) -> dict | None:
    """Make the owner-referral lead of a finished call, if there is one. Never raises into a call's ending."""
    lead = lead_from_call(record)
    if lead is None:
        return None
    try:
        return leads.add(lead)
    except Exception:  # (a lead that could not be saved is logged by the caller; the call's record still holds the owner's details)
        import logging

        logging.getLogger(__name__).exception("owner referral lead not saved for call %s", record.call_id)
        return None
