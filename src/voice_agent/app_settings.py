"""The Settings page's backend (TECH-92): which Sarvam or Samvaad pieces a new call uses by default.

A value comes from the settings store (what someone saved on the page), else from the environment (the server's own configuration), else the built-in default;
`source` says which. A call reads them as its DEFAULTS at start (a per-call option from the Calls page still wins), so a change applies from the next call, no restart.
Every change is kept in an append-only audit log. An option that cannot run on this server (its model server is down, its data is missing) shows why and cannot be saved."""
import threading
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

MIGRATION = Path(__file__).parent / "db" / "migrations" / "021_app_settings.sql"


def _opts(*rows):
    return [{"value": v, "label": label, "cost_note": cost} for v, label, cost in rows]


# key -> {type, options (enum) | min/max (float), default}; the cost notes are the page's, so the console hardcodes none
CATALOG: dict[str, dict] = {
    "listener": {"type": "enum", "default": "sarvam", "options": _opts(("sarvam", "Sarvam (speech to text)", "Paid per audio minute"), ("suno", "Suno (our own)", "No per-minute fee; needs the Suno server"))},
    "understanding_backup": {"type": "enum", "default": "sarvam_llm", "options": _opts(("sarvam_llm", "Samjho, Sarvam LLM as backup", "Sarvam chat tokens on the turns Samjho is unsure about"), ("samjho_only", "Samjho only", "No Sarvam LLM calls for understanding"))},
    "writer": {"type": "enum", "default": "sarvam", "options": _opts(("sarvam", "Sarvam writes replies", "Sarvam chat tokens per written reply"), ("likho", "Likho (our own) writes replies", "No token fee; needs the Likho server"), ("off", "Script lines only", "No writer: the approved line is spoken"))},
    "likho_backup": {"type": "enum", "default": "sarvam", "options": _opts(("sarvam", "Sarvam, when Likho fails the checks", "Sarvam chat tokens on those turns"), ("script", "The script line, when Likho fails the checks", "No extra cost"))},
    "voice": {"type": "enum", "default": "sarvam", "options": _opts(("sarvam", "Sarvam (Bulbul)", "Paid per character"))},
    "samvad_led": {"type": "bool", "default": True},
    "experimental_speed": {"type": "bool", "default": False},
    "default_persona": {"type": "persona", "default": "pari"},
    "default_script_family": {"type": "enum", "default": "own", "options": _opts(("own", "Our script", ""), ("sop", "SOP script", ""))},
    "stt_silence_ms": {"type": "enum", "default": 500, "options": _opts((400, "400 ms (faster, may cut in)", ""), (500, "500 ms", ""))},
    "filler_delay_s": {"type": "float", "default": 0.9, "min": 0.2, "max": 3.0},
}


# Settings no code path reads yet: they are saved, validated, audited and recorded, but a call does not act on them. Each track removes its key from this set when it wires it
# (the page then stops saying "not active yet").
NOT_WIRED = {"listener", "understanding_backup", "likho_backup", "voice"}


class Invalid(Exception):
    def __init__(self, errors: list[dict]):
        super().__init__("; ".join(f"{e['key']}: {e['reason']}" for e in errors))
        self.errors = errors


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class MemoryRepo:
    def __init__(self):
        self.rows: dict[str, dict] = {}
        self.log: list[dict] = []
        self._lock = threading.Lock()

    def all(self) -> dict[str, dict]:
        with self._lock:
            return {k: dict(v) for k, v in self.rows.items()}

    def apply(self, changes: dict, by: str) -> None:
        """changes: {key: (old, new)}; the rows and their audit entries are written together."""
        with self._lock:
            for key, (old, new) in changes.items():
                at = _now()
                self.rows[key] = {"value": new, "updated_by": by, "updated_at": at}
                self.log.append({"key": key, "old": old, "new": new, "by": by, "at": at})

    def record_event(self, key: str, old, new, by: str) -> None:
        """An audit entry that is not a setting change (a bot's new version, its going live, a sample's cost)."""
        with self._lock:
            self.log.append({"key": key, "old": old, "new": new, "by": by, "at": _now()})

    def audit(self, limit: int, key: str | None) -> list[dict]:
        with self._lock:
            rows = [dict(r) for r in reversed(self.log) if key is None or r["key"] == key]
        return rows[:limit]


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

    def all(self) -> dict[str, dict]:
        with self._conn() as c:
            return {r["key"]: {"value": r["value"], "updated_by": r["updated_by"], "updated_at": r["updated_at"].isoformat(timespec="seconds")}
                    for r in c.execute("SELECT key, value, updated_by, updated_at FROM app_settings")}

    def apply(self, changes: dict, by: str) -> None:
        from psycopg.types.json import Jsonb  # noqa: PLC0415

        with self._conn() as c, c.transaction():
            for key, (old, new) in changes.items():
                c.execute("INSERT INTO app_settings (key, value, updated_by, updated_at) VALUES (%s, %s, %s, now()) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, "
                          "updated_by = EXCLUDED.updated_by, updated_at = now()", (key, Jsonb(new), by))
                c.execute("INSERT INTO app_settings_audit (key, old, new, by) VALUES (%s, %s, %s, %s)", (key, Jsonb(old), Jsonb(new), by))

    def record_event(self, key: str, old, new, by: str) -> None:
        from psycopg.types.json import Jsonb  # noqa: PLC0415

        with self._conn() as c:
            c.execute("INSERT INTO app_settings_audit (key, old, new, by) VALUES (%s, %s, %s, %s)", (key, Jsonb(old), Jsonb(new), by))

    def audit(self, limit: int, key: str | None) -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT key, old, new, by, at FROM app_settings_audit WHERE (%s::text IS NULL OR key = %s) ORDER BY id DESC LIMIT %s", (key, key, limit)).fetchall()
        return [{**r, "at": r["at"].isoformat(timespec="seconds")} for r in rows]


class AppSettings:
    """`env`: {key: value} from the server's configuration (the fallback when nothing is saved). `availability`: () -> {key: {value: reason}} where a value that
    is listed has that reason for being unavailable (a value not listed is available). `personas`: () -> the persona ids."""

    def __init__(self, repo=None, env: Callable[[], dict] | None = None, availability: Callable[[], dict] | None = None, personas: Callable[[], list[str]] | None = None):
        self.repo = repo or MemoryRepo()
        self._env = env or (lambda: {})
        self._availability = availability or (lambda: {})
        self._personas = personas or (lambda: ["pari"])

    def _options(self, key: str) -> list[dict] | None:
        spec = CATALOG[key]
        if spec["type"] == "persona":
            return [{"value": p, "label": p.title(), "cost_note": ""} for p in self._personas()]
        return spec.get("options")

    def values(self) -> dict[str, dict]:
        """{key: {value, source, updated_by, updated_at}} for every setting."""
        stored, env = self.repo.all(), self._env()
        out = {}
        for key, spec in CATALOG.items():
            if key in stored:
                row = stored[key]
                out[key] = {"value": row["value"], "source": "settings", "updated_by": row["updated_by"], "updated_at": row["updated_at"]}
            elif env.get(key) is not None:
                out[key] = {"value": env[key], "source": "env", "updated_by": None, "updated_at": None}
            else:
                out[key] = {"value": spec["default"], "source": "default", "updated_by": None, "updated_at": None}
        return out

    def effective(self) -> dict:
        """{key: value}: what a call starting now uses as its defaults."""
        return {k: v["value"] for k, v in self.values().items()}

    def saved(self) -> dict:
        """{key: value} of only what someone saved: the keys a call start applies over the server's own behaviour."""
        return {k: v["value"] for k, v in self.values().items() if v["source"] == "settings"}

    def describe(self) -> dict:
        """The GET /api/settings body."""
        why = self._availability()
        out = {}
        for key, row in self.values().items():
            spec = CATALOG[key]
            item = {**row, "type": spec["type"] if spec["type"] != "persona" else "enum", "active": key not in NOT_WIRED}  # active: a code path reads it
            if opts := self._options(key):
                reasons = why.get(key, {})
                item["options"] = [{**o, "available": reasons.get(o["value"]) is None, "reason": reasons.get(o["value"])} for o in opts]
            if spec["type"] == "float":
                item["min"], item["max"] = spec["min"], spec["max"]
            out[key] = item
        return {"settings": out}

    def _check(self, key: str, value, why: dict) -> str | None:
        """Why this value cannot be saved (code, reason) or None."""
        spec = CATALOG[key]
        if spec["type"] == "bool":
            if not isinstance(value, bool):
                return "bad_value", "must be true or false"
            return ("unavailable", why[key][value]) if why.get(key, {}).get(value) else None
        if spec["type"] == "float":
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not spec["min"] <= value <= spec["max"]:
                return "bad_value", f"must be a number from {spec['min']} to {spec['max']}"
            return None
        allowed = [o["value"] for o in self._options(key)]
        if value not in allowed or isinstance(value, bool):
            return "bad_value", f"must be one of {', '.join(str(a) for a in allowed)}"
        if reason := why.get(key, {}).get(value):
            return "unavailable", reason
        return None

    def put(self, changes: dict, by: str) -> dict:
        """All or nothing: every change is checked, then saved together. Raises Invalid([{key, reason, code}]) and saves nothing when any is wrong."""
        if not (by or "").strip():
            raise Invalid([{"key": "*", "reason": "by (who changes it) is required", "code": "bad_value"}])
        why, errors, current = self._availability(), [], self.effective()
        for key, value in changes.items():
            if key not in CATALOG:
                errors.append({"key": key, "reason": "unknown setting", "code": "unknown_key"})
            elif problem := self._check(key, value, why):
                errors.append({"key": key, "reason": problem[1], "code": problem[0]})
        if errors:
            raise Invalid(errors)
        if not changes:
            raise Invalid([{"key": "*", "reason": "no changes", "code": "bad_value"}])
        self.repo.apply({k: (current[k], v) for k, v in changes.items() if v != current[k]}, by.strip())
        return self.describe()

    def record_event(self, key: str, old, new, by: str) -> None:
        self.repo.record_event(key, old, new, by)

    def audit(self, limit: int = 50, key: str | None = None) -> list[dict]:
        return self.repo.audit(max(1, min(limit, 500)), key)


def open_settings(env: Callable[[], dict] | None = None, availability=None, personas=None, url: str | None = None) -> AppSettings:
    import os  # noqa: PLC0415

    url = url if url is not None else os.environ.get("DATABASE_URL")
    return AppSettings(PgRepo(url) if url else MemoryRepo(), env, availability, personas)


def writer_choice(writer: str) -> dict:
    """The per-call options a `writer` setting stands for."""
    return {"sarvam": {"writer_backend": "sarvam", "samvad_writes": True}, "likho": {"writer_backend": "samvad", "samvad_writes": True}, "off": {"samvad_writes": False}}[writer]


def call_defaults(app: AppSettings, chosen: dict, live_script: Callable[[str, str], str | None] | None = None) -> dict:
    """What a call asked for without naming it takes from the saved settings: returns the per-call options to add to `chosen` (only saved settings count: with nothing saved a
    call starts exactly as the server's own configuration says)."""
    saved, add = app.saved(), {}
    if "samvad_led" in saved and "samvad_led" not in chosen:
        add["samvad_led"] = saved["samvad_led"]
    if "writer" in saved and not {"samvad_writes", "writer_backend"} & chosen.keys():
        add.update(writer_choice(saved["writer"]))
    if "experimental_speed" in saved and "experimental_speed" not in chosen:
        add["experimental_speed"] = saved["experimental_speed"]
    if "stt_silence_ms" in saved and "stt_silence_ms" not in chosen:
        add["stt_silence_ms"] = saved["stt_silence_ms"]
    if "default_persona" in saved and "persona" not in chosen:
        add["persona"] = saved["default_persona"]
    if "default_script_family" in saved and "script_version" not in chosen and live_script is not None:
        if version := live_script(chosen.get("persona") or add.get("persona") or "pari", saved["default_script_family"]):
            add["script_version"] = version
    return add


def settings_used(app: AppSettings, chosen: dict) -> dict:
    """The effective settings a call ran with (stored on its record): the defaults, with what the call itself chose on top."""
    used = app.effective()
    for key, name in (("samvad_led", "samvad_led"), ("stt_silence_ms", "stt_silence_ms"), ("default_persona", "persona"), ("experimental_speed", "experimental_speed")):
        if name in chosen:
            used[key] = chosen[name]
    if "samvad_writes" in chosen or "writer_backend" in chosen:
        used["writer"] = "off" if chosen.get("samvad_writes") is False else "likho" if chosen.get("writer_backend") == "samvad" else "sarvam"
    if chosen.get("script_version"):
        used["script_version"] = chosen["script_version"]
    return used
