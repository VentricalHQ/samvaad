"""The Bots tab's backend (TECH-92): the bot personas (Pari, Rohit, new ones) as versioned records, not files.

A persona version is {name, company, gender, language, voice{tts_speaker, voice_id, pace, pitch, temperature, sample_text}, tone{voice, style, good_examples, bad_examples,
warmth, formality}}. Versions are semver and never edited in place: a change is a new version as a candidate, and the server picks the bump (gender or language: major; voice:
minor; anything else: patch). Only a stable version goes live; the live version of a persona is what the next call speaks with. The yaml files in content/personas/ seed
1.0.0 (stable, live) the first time and stay the fallback when there is no database."""
import copy
import re
import threading
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

import yaml

from voice_agent.gender_slots import ANY
from voice_agent.script_store import SEMVER, bumped, semver_key

MIGRATION = Path(__file__).parent / "db" / "migrations" / "023_bot_personas.sql"
STATUSES = ("candidate", "stable", "deprecated")
LANGUAGES = [{"value": "hi-IN", "label": "Hindi"}]  # only what the speech-to-text, the voice and the own listener (Suno, Hindi only) all support
GENDERS = ("female", "male")
WARMTH = {"warm": "Sound warm and friendly.", "neutral": "Sound even and matter-of-fact.", "crisp": "Sound brisk and to the point, never gushing."}
FORMALITY = {"casual": "Keep it casual, like talking to a neighbour.", "respectful": "Be respectful (आप, जी) without sounding stiff.", "formal": "Be formal and polished, never slangy."}
RANGES = {"pace": (0.7, 1.3), "pitch": (-0.3, 0.3), "temperature": (0.3, 0.9)}  # Sarvam bulbul:v4-flash: pace multiplies each tone's pace, pitch shifts it, temperature replaces it
DEFAULT_SAMPLE = "नमस्ते, मैं SolarSquare से बोल रही हूँ। आपकी solar की enquiry आई थी।"
ID = re.compile(r"[a-z][a-z0-9_-]{1,29}")  # (the console makes it from the name: "Meera Devi" -> meera-devi)


class Invalid(Exception):
    def __init__(self, errors: list[dict]):
        super().__init__("; ".join(f"{e['field']}: {e['reason']}" for e in errors))
        self.errors = errors


class NotFound(KeyError):
    pass


class Conflict(Exception):
    pass


class NotStable(Exception):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def content_from_yaml(data: dict) -> dict:
    """The bot content of a content/personas/<id>.yaml: the same values, in the Bots tab's shape."""
    sample = DEFAULT_SAMPLE if data.get("gender") != "male" else DEFAULT_SAMPLE.replace("बोल रही", "बोल रहा")
    return {"name": str(data.get("name") or data.get("id")), "company": str(data.get("company") or "SolarSquare"), "gender": data.get("gender") or "female", "language": "hi-IN",
            "voice": {"tts_speaker": data.get("tts_speaker"), "voice_id": data.get("voice_id") or None, "pace": 1.0, "pitch": 0.0, "temperature": None, "sample_text": sample},
            "tone": {"voice": str(data.get("voice") or "").strip(), "style": list(data.get("style") or []), "good_examples": copy.deepcopy(data.get("good_examples") or []),
                     "bad_examples": copy.deepcopy(data.get("bad_examples") or []), "warmth": None, "formality": None}}  # (none chosen: the file's own style stands as it is)


def style_of(bot_id: str, content: dict) -> dict:
    """The yaml-shaped style dict the responders and the writer read (Persona.style), with the warmth and formality choices turned into short style lines."""
    tone = content["tone"]
    lines = [*tone.get("style", []), *([WARMTH[tone["warmth"]]] if tone.get("warmth") else []), *([FORMALITY[tone["formality"]]] if tone.get("formality") else [])]
    return {"id": bot_id, "name": content["name"], "company": content.get("company", "SolarSquare"), "gender": content["gender"], "tts_speaker": content["voice"].get("tts_speaker"),
            "voice_id": content["voice"].get("voice_id"), "voice": tone.get("voice", ""), "style": lines, "good_examples": tone.get("good_examples", []), "bad_examples": tone.get("bad_examples", [])}


def bump_for(old: dict, new: dict) -> tuple[str, str]:
    """(bump, why): gender or language is major, the voice is minor, everything else is patch."""
    if old["gender"] != new["gender"] or old.get("language") != new.get("language"):
        return "major", "gender or language changed"
    if old["voice"] != new["voice"]:
        return "minor", "voice changed"
    return "patch", "tone or wording changed"


def validate(content: dict, base: dict | None = None, scripts_of: Callable[[str], list[dict]] | None = None, bot_id: str | None = None) -> list[dict]:
    """Every problem with a bot's content as [{field, reason}] (empty = fine). `base`: the version it follows (only changed good examples are re-checked, unless the gender
    changed); `scripts_of(id)`: the contents of the live scripts the persona uses."""
    errors: list[dict] = []

    def bad(field: str, reason: str) -> None:
        errors.append({"field": field, "reason": reason})

    for key in ("name", "company"):
        if not isinstance(content.get(key), str) or not content[key].strip():
            bad(key, "is required")
    if content.get("gender") not in GENDERS:
        bad("gender", f"must be one of {', '.join(GENDERS)}")
    if content.get("language") not in [x["value"] for x in LANGUAGES]:
        bad("language", f"must be one of {', '.join(x['value'] for x in LANGUAGES)}")
    voice, tone = content.get("voice"), content.get("tone")
    if not isinstance(voice, dict):
        bad("voice", "is required")
        voice = {}
    if not isinstance(tone, dict):
        bad("tone", "is required")
        tone = {}
    if voice and not (isinstance(voice.get("tts_speaker"), str) and voice["tts_speaker"].strip()):
        bad("voice.tts_speaker", "is required (the stock speaker, also the fallback of a cloned voice)")
    if voice.get("voice_id") is not None and not isinstance(voice["voice_id"], str):
        bad("voice.voice_id", "must be text or empty")
    for key, (low, high) in RANGES.items():
        value = voice.get(key, None if key == "temperature" else (1.0 if key == "pace" else 0.0))
        if value is None and key == "temperature":
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            bad(f"voice.{key}", f"must be a number from {low} to {high}")
    if voice and (not isinstance(voice.get("sample_text", ""), str) or len(voice.get("sample_text", "")) > 300):
        bad("voice.sample_text", "must be text of at most 300 characters")
    if tone:
        if not isinstance(tone.get("voice"), str) or not tone["voice"].strip():
            bad("tone.voice", "is required")
        if not isinstance(tone.get("style"), list) or not all(isinstance(s, str) and s.strip() for s in tone["style"]):
            bad("tone.style", "must be a list of lines")
        if tone.get("warmth") is not None and tone["warmth"] not in WARMTH:
            bad("tone.warmth", f"must be one of {', '.join(WARMTH)}")
        if tone.get("formality") is not None and tone["formality"] not in FORMALITY:
            bad("tone.formality", f"must be one of {', '.join(FORMALITY)}")
        for field in ("good_examples", "bad_examples"):
            if not isinstance(tone.get(field, []), list) or not all(isinstance(e, dict) for e in tone.get(field, [])):
                bad(f"tone.{field}", "must be a list of examples")
    if errors:
        return errors
    gender_changed = base is not None and base["gender"] != content["gender"]
    if gender_changed and scripts_of is not None and bot_id:
        for script in scripts_of(bot_id):  # a script written for this persona alone has its first person in the old gender
            if script.get("persona") != ANY:
                bad("gender", f"a live script of this bot ({script.get('script_version', '?')}) is written in one gender; use a slotted script (persona: any) before changing it")
    from voice_agent.reply_writer.checks import check_reply  # noqa: PLC0415

    old_examples = {(e.get("customer"), e.get("reply")) for e in (base or {}).get("tone", {}).get("good_examples", [])}
    for i, example in enumerate(tone.get("good_examples", [])):
        if not (example.get("customer") and example.get("reply")):
            bad(f"tone.good_examples[{i}]", "needs a customer line and a reply")
        elif gender_changed or base is None or (example.get("customer"), example.get("reply")) not in old_examples:
            if problems := check_reply(example["reply"], content["gender"], example["customer"]):
                bad(f"tone.good_examples[{i}]", "the writer's checks reject this reply: " + ", ".join(problems))
    return errors


class MemoryRepo:
    def __init__(self):
        self.rows: dict[tuple[str, str], dict] = {}
        self.audit_log: list[dict] = []
        self._lock = threading.Lock()

    def all(self, bot_id: str | None = None) -> list[dict]:
        with self._lock:
            return [copy.deepcopy(r) for r in self.rows.values() if bot_id is None or r["id"] == bot_id]

    def insert(self, row: dict) -> None:
        with self._lock:
            if (row["id"], row["version"]) in self.rows:
                raise Conflict(row["version"])
            self.rows[(row["id"], row["version"])] = copy.deepcopy(row)

    def set_status(self, bot_id: str, version: str, status: str) -> None:
        with self._lock:
            self.rows[(bot_id, version)]["status"] = status

    def set_live(self, bot_id: str, version: str) -> None:
        with self._lock:
            for (i, v), r in self.rows.items():
                if i == bot_id:
                    r["is_live"] = v == version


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
        r["created_at"] = r["created_at"].isoformat(timespec="seconds")
        return r

    def all(self, bot_id: str | None = None) -> list[dict]:
        with self._conn() as c:
            q, args = ("SELECT * FROM bot_personas WHERE id = %s", (bot_id,)) if bot_id else ("SELECT * FROM bot_personas", ())
            return [self._row(r) for r in c.execute(q, args)]

    def insert(self, row: dict) -> None:
        import psycopg  # noqa: PLC0415
        from psycopg.types.json import Jsonb  # noqa: PLC0415

        try:
            with self._conn() as c:
                c.execute("INSERT INTO bot_personas (id, version, status, is_live, content, note, by, bump_reason, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                          (row["id"], row["version"], row["status"], row["is_live"], Jsonb(row["content"]), row["note"], row["by"], row["bump_reason"], row["created_at"]))
        except psycopg.errors.UniqueViolation:
            raise Conflict(row["version"]) from None

    def set_status(self, bot_id: str, version: str, status: str) -> None:
        with self._conn() as c:
            c.execute("UPDATE bot_personas SET status = %s WHERE id = %s AND version = %s", (status, bot_id, version))

    def set_live(self, bot_id: str, version: str) -> None:
        with self._conn() as c, c.transaction():
            c.execute("UPDATE bot_personas SET is_live = false WHERE id = %s AND is_live", (bot_id,))
            c.execute("UPDATE bot_personas SET is_live = true WHERE id = %s AND version = %s", (bot_id, version))


class BotStore:
    """`audit(key, old, new, by)` records every change (the Settings audit log, key "bot:<id>"). `scripts_of(id)` -> the contents of the live scripts the persona uses."""

    def __init__(self, repo=None, audit: Callable | None = None, scripts_of: Callable[[str], list[dict]] | None = None):
        self.repo = repo or MemoryRepo()
        self._audit = audit or (lambda *a, **k: None)
        self.scripts_of = scripts_of
        self.editable = True  # False: no database, the yaml files are read-only

    # ---- reading
    def ids(self) -> list[str]:
        found = sorted({r["id"] for r in self.repo.all()})
        return sorted(found, key=lambda i: (i != "pari", i))

    def versions(self, bot_id: str) -> list[dict]:
        rows = sorted(self.repo.all(bot_id), key=lambda r: semver_key(r["version"]), reverse=True)
        if not rows:
            raise NotFound(bot_id)
        return rows

    def get(self, bot_id: str, version: str) -> dict:
        row = next((r for r in self.versions(bot_id) if r["version"] == version), None)
        if row is None:
            raise NotFound(f"{bot_id} {version}")
        return row

    def live(self, bot_id: str) -> dict | None:
        """The live version of a bot, or None (the yaml file is then the fallback)."""
        return next((r for r in self.repo.all(bot_id) if r["is_live"]), None)

    # ---- seeding
    def seed(self, directory: Path) -> None:
        """Each content/personas/<id>.yaml that has no version yet becomes 1.0.0, stable and live: the real current values."""
        have = {r["id"] for r in self.repo.all()}
        for path in sorted(Path(directory).glob("*.yaml")):
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            bot_id = str(data.get("id") or path.stem)
            if bot_id in have:
                continue
            self.repo.insert({"id": bot_id, "version": "1.0.0", "status": "stable", "is_live": True, "content": content_from_yaml(data), "note": f"seeded from content/personas/{path.name}",
                              "by": "seed", "bump_reason": "major: first version", "created_at": _now()})

    # ---- writing
    def create(self, bot_id: str, content: dict, note: str, by: str) -> dict:
        if not ID.fullmatch(bot_id or ""):
            raise Invalid([{"field": "id", "reason": "must be lower-case letters, digits, - or _ (2 to 30 characters, starting with a letter)"}])
        if self.repo.all(bot_id):
            raise Conflict(f"{bot_id} already exists")
        self._need_who(by)
        content = self._full(content)
        if errors := validate(content):
            raise Invalid(errors)
        row = {"id": bot_id, "version": "1.0.0", "status": "candidate", "is_live": False, "content": content, "note": note or "", "by": by.strip(), "bump_reason": "major: first version",
               "created_at": _now()}
        self.repo.insert(row)
        self._audit(f"bot:{bot_id}", None, {"version": "1.0.0", "status": "candidate"}, by.strip())
        return row

    def update(self, bot_id: str, changes: dict, note: str, by: str, base_version: str | None = None) -> dict:
        """A new version (a candidate) from the latest one with `changes` merged in; the server picks the bump."""
        self._need_who(by)
        versions = self.versions(bot_id)
        latest = versions[0]
        if base_version and base_version != latest["version"]:
            raise Conflict(f"{base_version} is not the latest version ({latest['version']}): reload and change again")
        content = self._merge(latest["content"], changes)
        if errors := validate(content, base=latest["content"], scripts_of=self.scripts_of, bot_id=bot_id):
            raise Invalid(errors)
        if content == latest["content"]:
            raise Invalid([{"field": "*", "reason": "no changes"}])
        bump, why = bump_for(latest["content"], content)
        version = bumped(max((r["version"] for r in versions), key=semver_key), bump)
        row = {"id": bot_id, "version": version, "status": "candidate", "is_live": False, "content": content, "note": note or "", "by": by.strip(), "bump_reason": f"{bump}: {why}",
               "created_at": _now()}
        self.repo.insert(row)
        self._audit(f"bot:{bot_id}", {"version": latest["version"]}, {"version": version, "bump": bump, "why": why}, by.strip())
        return row

    def mark(self, bot_id: str, version: str, status: str, note: str, by: str) -> dict:
        """candidate -> stable -> deprecated (a note is needed). Nothing becomes stable without being a candidate, and a live version cannot be deprecated."""
        if status not in STATUSES:
            raise Invalid([{"field": "status", "reason": f"must be one of {', '.join(STATUSES)}"}])
        self._need_who(by)
        if not (note or "").strip():
            raise Invalid([{"field": "note", "reason": "a note is needed (what was checked)"}])
        row = self.get(bot_id, version)
        order = {"candidate": 0, "stable": 1, "deprecated": 2}
        if order[status] < order[row["status"]] or status == row["status"]:
            raise Invalid([{"field": "status", "reason": f"{version} is {row['status']}: it can only move on to a later status"}])
        if row["is_live"] and status == "deprecated":
            raise Invalid([{"field": "status", "reason": "the live version cannot be deprecated: make another live first"}])
        self.repo.set_status(bot_id, version, status)
        self._audit(f"bot:{bot_id}", {"version": version, "status": row["status"]}, {"version": version, "status": status, "note": note}, by.strip())
        return self.get(bot_id, version)

    def set_live(self, bot_id: str, version: str, by: str, rollback: bool = False) -> dict:
        """Only a stable version goes live (a rollback may also go back to a deprecated one that was live before). Older stable versions are then deprecated."""
        self._need_who(by)
        row = self.get(bot_id, version)
        if row["status"] != "stable" and not (rollback and row["status"] == "deprecated"):
            raise NotStable(f"{version} is {row['status']}: only a stable version goes live")
        before = self.live(bot_id)
        self.repo.set_live(bot_id, version)
        if row["status"] == "stable":
            for other in self.repo.all(bot_id):
                if other["status"] == "stable" and semver_key(other["version"]) < semver_key(version):
                    self.repo.set_status(bot_id, other["version"], "deprecated")
        self._audit(f"bot:{bot_id}", {"live": before["version"] if before else None}, {"live": version, "rollback": rollback}, by.strip())
        return self.get(bot_id, version)

    # ---- helpers
    @staticmethod
    def _need_who(by: str) -> None:
        if not (by or "").strip():
            raise Invalid([{"field": "by", "reason": "who makes the change is required"}])

    @staticmethod
    def _full(content: dict) -> dict:
        """A new bot's content with the defaults filled in."""
        out = copy.deepcopy(content)
        out.setdefault("company", "SolarSquare")
        out.setdefault("language", "hi-IN")
        out["voice"] = {"voice_id": None, "pace": 1.0, "pitch": 0.0, "temperature": None, "sample_text": DEFAULT_SAMPLE, **(out.get("voice") or {})}
        out["tone"] = {"style": [], "good_examples": [], "bad_examples": [], "warmth": "warm", "formality": "respectful", **(out.get("tone") or {})}
        return out

    @staticmethod
    def _merge(old: dict, changes: dict) -> dict:
        new = copy.deepcopy(old)
        for key, value in (changes or {}).items():
            if key in ("voice", "tone") and isinstance(value, dict):
                new[key] = {**new[key], **value}
            else:
                new[key] = value
        return new


def open_bots(directory: Path, url: str | None = None, audit: Callable | None = None, scripts_of: Callable[[str], list[dict]] | None = None) -> BotStore:
    """Postgres when DATABASE_URL is set (seeded from the yaml files); else the yaml files, read-only (an in-memory store holds the same seed)."""
    import os  # noqa: PLC0415

    url = url if url is not None else os.environ.get("DATABASE_URL")
    store = BotStore(PgRepo(url) if url else MemoryRepo(), audit, scripts_of)
    store.seed(directory)
    store.editable = bool(url)
    return store
