"""The bot's script as versions in a database. Every saved version is kept and never changed; an edit makes a new one, and which one new
calls use (`is_live`) is a separate, explicit step. Without DATABASE_URL the packaged yaml is served read-only.

    python -m voice_agent.script_store import content/lead_qualification.yaml --version 2.0.0 --note "script v2"
    python -m voice_agent.script_store list

Versions are semantic, and the SERVER decides the bump from what changed (the client never picks it):
  MAJOR X.0.0  the conversation structure or flow behaviour changed in a way that needs code (stages, order, gates, moods the controller must
               know) or a line id the code references was removed or renamed. Only by import with the code, never from an edit.
  MINOR x.Y.0  a backward-compatible addition: a new variant or mood on a line, a new Q&A topic or objection reply, a new optional line the
               code already supports; a meaning change to a locked line (confirmed); a variant removed (a mood keeps at least one).
  PATCH x.y.Z  wording that keeps the meaning: rephrasing, shortening, a typo, a gender fix, a conversion fix.
An edit with both minor and patch changes is one minor bump. A whole line cannot be removed from an edit. Every version stores why (bump_reason).
Metadata is not content: the languages a version states (`languages`) and its note are not part of the hash, and adding or correcting them on an
existing version is a metadata update, never a new version.
"""
import argparse
import copy
import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from voice_agent.gender_slots import ANY, content_problems, slot_problems
from voice_agent.script_version import diff_content, script_info

MIGRATION = Path(__file__).parent / "db" / "migrations" / "005_script_versions.sql"
MIGRATION_PER_PERSONA = Path(__file__).parent / "db" / "migrations" / "019_script_live_per_persona.sql"  # (drops the one-live-row index)
MIGRATION_PER_FAMILY = Path(__file__).parent / "db" / "migrations" / "020_script_live_per_family.sql"  # (one live row per persona and family)
FAMILIES = ("own", "sop")  # a script's `family:` (none = own): "sop" follows the sales SOP's order, "own" is our own conversation
FAMILY_LABEL = {"sop": "SOP script", "own": "Our script"}
MAX_WORDS = 20
MAX_VARIANTS = 3
PLACEHOLDER = re.compile(r"\{(\w+)\}")
SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
# What the script speaks (metadata): spoken Hindi in Devanagari with English product terms. An English request gets the fallback line, then a callback
# ("Language - English"); anything else (Marathi...) is a callback ("Language - Other").
# Where a version stands (metadata: not in the hash, never a new version). A saved version is a draft; made live or used for a test call it is a
# candidate; validated (20+ calls with no worse outcome mix, repeated asks or FAQ misses than the stable one before it, or marked by hand with a
# note) it is stable; a newer stable version deprecates the older stable ones.
STATUSES = ("draft", "candidate", "stable", "deprecated")
VALIDATION_CALLS = 20
META_FIELDS = ("languages", "status", "status_note", "status_by", "status_at")
DEFAULT_LANGUAGES = {"spoken": ["hi"], "fallback": "language_english_close", "other": "Language - Other"}


class Conflict(Exception):
    def __init__(self, latest: str):
        super().__init__(f"the script has moved on: the latest version is {latest}")
        self.latest = latest


class ReadOnly(Exception):
    pass


class NotStable(Exception):
    """Only a stable version may be made live. `status` is what the version is; str() is the reason shown to the operator."""

    def __init__(self, version: str, status: str):
        super().__init__(f"{version} is {status}: only a stable version can be made live (draft -> candidate when the checks pass -> stable when marked by hand after test calls)")
        self.version, self.status = version, status


class Invalid(ValueError):
    """`errors`: [{line_id, mood, index, reasons: [..]}], one entry per line that cannot be saved."""

    def __init__(self, errors: list[dict]):
        super().__init__("; ".join(f"{e['line_id']}: {', '.join(e['reasons'])}" for e in errors))
        self.errors = errors


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def semver_key(version: str) -> tuple[int, int, int]:
    a, b, c = version.split(".")
    return int(a), int(b), int(c)


def bumped(version: str, bump: str) -> str:
    a, b, c = semver_key(version)
    return {"major": f"{a + 1}.0.0", "minor": f"{a}.{b + 1}.0", "patch": f"{a}.{b}.{c + 1}"}[bump]


def bump_between(old: str, new: str) -> str | None:
    """Which component of the version went up from `old` to `new` ("major", "minor" or "patch"); None when `new` is not newer."""
    (a, b, c), (x, y, z) = semver_key(old), semver_key(new)
    return "major" if x > a else "minor" if x == a and y > b else "patch" if (x, y) == (a, b) and z > c else None


def required_bump(old: dict, new: dict) -> tuple[str, str]:
    """The least bump an import needs, and why: a line id gone is a major; a line, variant or mood added or a variant removed is a minor;
    wording alone is a patch."""
    before, after = _entries(old), _entries(new)
    if gone := sorted(before.keys() - after.keys()):
        return "major", "line ids removed: " + ", ".join(gone[:5])
    if (old.get("flow") or {}) != (new.get("flow") or {}):
        return "major", "flow settings changed: " + ", ".join(sorted(set(old.get("flow") or {}) ^ set(new.get("flow") or {}) or (new.get("flow") or {})))
    reasons = []
    if str(old.get("family") or "own") != str(new.get("family") or "own"):
        reasons.append(f"family {old.get('family') or 'own'} -> {new.get('family') or 'own'}")
    if str(old.get("persona") or "pari") != str(new.get("persona") or "pari"):
        reasons.append(f"persona {old.get('persona') or 'pari'} -> {new.get('persona') or 'pari'}")  # a copy for another persona is at least a minor
    if added := sorted(after.keys() - before.keys()):
        reasons.append("new lines: " + ", ".join(added[:5]))
    for line_id, e in after.items():
        if line_id not in before:
            continue
        for mood, variants in e["text"].items():
            old_variants = before[line_id]["text"].get(mood)
            if old_variants is None:
                reasons.append(f"new mood {line_id} {mood}")
            elif len(variants) != len(old_variants):
                reasons.append(f"variants added or removed ({line_id} {mood})")
        if before[line_id]["text"].keys() - e["text"].keys():
            reasons.append(f"a mood removed ({line_id})")
    if reasons:
        return "minor", "; ".join(reasons[:5])
    return "patch", "wording only"


# ---------------------------------------------------------------- where the versions are kept

class MemoryRepo:
    """The versions in memory: the tests, and the read-only fallback served from the yaml."""

    def __init__(self):
        self._rows: dict[str, dict] = {}
        self._lock = threading.Lock()

    def all(self) -> list[dict]:
        return [copy.deepcopy(r) for r in self._rows.values()]

    def get(self, version: str) -> dict | None:
        return copy.deepcopy(self._rows.get(version))

    def insert(self, row: dict) -> None:
        with self._lock:
            if row["version"] in self._rows:
                raise Conflict(max(self._rows, key=semver_key))
            self._rows[row["version"]] = copy.deepcopy(row)

    def set_live(self, version: str) -> None:
        if version not in self._rows:
            raise KeyError(version)
        who = _live_key(self._rows[version])  # live is per persona and family: only the versions of the same persona and family are switched
        for r in self._rows.values():
            if _live_key(r) == who or (who[0] == ANY and _family_of(r) == who[1]):  # (a slotted script replaces the persona copies of its family)
                r["is_live"] = r["version"] == version

    def set_meta(self, version: str, **fields) -> None:
        """Metadata only (languages, status...): the content, hash and number of the version stay as they were."""
        if version not in self._rows:
            raise KeyError(version)
        for key, value in fields.items():
            assert key in META_FIELDS, key
            self._rows[version][key] = copy.deepcopy(value)

    def set_languages(self, version: str, languages: dict) -> None:
        self.set_meta(version, languages=languages)


class PgRepo:
    """The versions in Postgres (table script_versions, migration db/migrations/005_script_versions.sql). One short connection per call.
    `schema`: keep the table in its own schema (the tests)."""

    def __init__(self, url: str, schema: str | None = None):
        self.url, self.schema = url, schema
        self._ready = False

    def _conn(self):
        import psycopg  # noqa: PLC0415 (only the database mode needs the driver)
        from psycopg.rows import dict_row  # noqa: PLC0415

        conn = psycopg.connect(self.url, autocommit=True, row_factory=dict_row)
        if self.schema:
            conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{self.schema}"')
            conn.execute(f'SET search_path TO "{self.schema}"')
        if not self._ready:
            conn.execute(MIGRATION.read_text(encoding="utf-8"))  # idempotent (IF NOT EXISTS), so it does not matter who ran it first
            conn.execute(MIGRATION_PER_PERSONA.read_text(encoding="utf-8"))
            conn.execute(MIGRATION_PER_FAMILY.read_text(encoding="utf-8"))
            self._ready = True
        return conn

    @staticmethod
    def _row(r: dict) -> dict:
        r = dict(r)
        r["created_at"] = r["created_at"].isoformat(timespec="seconds")
        if r.get("status_at") is not None:
            r["status_at"] = r["status_at"].isoformat(timespec="seconds")
        return r

    def all(self) -> list[dict]:
        with self._conn() as c:
            return [self._row(r) for r in c.execute("SELECT * FROM script_versions")]

    def get(self, version: str) -> dict | None:
        with self._conn() as c:
            r = c.execute("SELECT * FROM script_versions WHERE version = %s", (version,)).fetchone()
        return self._row(r) if r else None

    def insert(self, row: dict) -> None:
        import psycopg  # noqa: PLC0415
        from psycopg.types.json import Jsonb  # noqa: PLC0415

        with self._conn() as c:
            try:
                c.execute("INSERT INTO script_versions (version, parent, content, hash, note, author, changes, is_live, bump_reason, languages, status) "
                          "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                          (row["version"], row["parent"], Jsonb(row["content"]), row["hash"], row["note"], row["author"],
                           Jsonb(row.get("changes") or []), row["is_live"], row.get("bump_reason") or "", Jsonb(row.get("languages") or {}), row.get("status") or "draft"))
            except psycopg.errors.UniqueViolation:
                latest = max((r["version"] for r in c.execute("SELECT version FROM script_versions")), key=semver_key)
                raise Conflict(latest) from None

    def set_live(self, version: str) -> None:
        with self._conn() as c, c.transaction():
            if c.execute("SELECT 1 FROM script_versions WHERE version = %s", (version,)).fetchone() is None:
                raise KeyError(version)
            c.execute("UPDATE script_versions SET is_live = false WHERE is_live AND COALESCE(content->>'family', 'own') = "
                      "(SELECT COALESCE(content->>'family', 'own') FROM script_versions WHERE version = %s) AND (COALESCE(content->>'persona', 'pari') = "
                      "(SELECT COALESCE(content->>'persona', 'pari') FROM script_versions WHERE version = %s) OR "
                      "(SELECT COALESCE(content->>'persona', 'pari') FROM script_versions WHERE version = %s) = 'any')", (version, version, version))  # live is per persona and family (a slotted script, persona any, replaces the persona copies of its family)
            c.execute("UPDATE script_versions SET is_live = true WHERE version = %s", (version,))

    def set_meta(self, version: str, **fields) -> None:
        from psycopg.types.json import Jsonb  # noqa: PLC0415

        with self._conn() as c:
            for key, value in fields.items():
                assert key in META_FIELDS, key  # (a fixed set of column names: never text from a request)
                c.execute(f"UPDATE script_versions SET {key} = %s WHERE version = %s", (Jsonb(value) if key == "languages" else value, version))

    def set_languages(self, version: str, languages: dict) -> None:
        self.set_meta(version, languages=languages)

    def drop(self) -> None:
        import psycopg  # noqa: PLC0415

        with psycopg.connect(self.url, autocommit=True) as c:
            c.execute(f'DROP SCHEMA IF EXISTS "{self.schema}" CASCADE')


# ---------------------------------------------------------------- the content

def _entries(content: dict) -> dict[str, dict]:
    """{line id: entry}; the FAQ answers are `faq_<id>`, as the line library names them."""
    return {**{e["id"]: e for e in content.get("lines", [])}, **{f"faq_{e['id']}": e for e in content.get("faq", [])}}


def placeholders(text: str) -> set[str]:
    return set(PLACEHOLDER.findall(text))


def locked_ids() -> set[str]:
    from voice_agent.flow.controller import _LOCKED_IDS  # noqa: PLC0415

    return set(_LOCKED_IDS)


STAGE_ORDER = ["identity", "opening", "interest", "pitch", "bill", "meter", "roof", "property", "noc", "name_match", "location", "discom",
               "timeline", "finance", "slot", "close", "callback", "objections", "faq", "hold", "acks", "closings", "other"]
_STAGE_RULES = [  # (line id prefix, stage), first match wins
    ("greet_", "identity"), ("identity", "identity"), ("ask_who", "identity"), ("ask_other", "identity"), ("contact_", "identity"),
    ("intro", "opening"), ("recording", "opening"), ("ask_open", "interest"), ("open_", "interest"), ("pitch_", "pitch"),
    ("ask_permission", "pitch"), ("ask_bill", "bill"), ("ack_bill", "bill"), ("say_back_bill", "bill"), ("confirm_bill", "bill"),
    ("ask_meter", "meter"), ("confirm_no_meter", "meter"), ("confirm_meter", "meter"), ("ask_roof", "roof"), ("confirm_roof", "roof"),
    ("say_back_roof", "roof"), ("confirm_area", "roof"), ("nq_reason_roof", "roof"), ("nq_reason_round", "roof"), ("nq_reason_area", "roof"),
    ("ask_property", "property"), ("ask_noc", "noc"), ("confirm_no_noc", "noc"), ("ask_name_match", "name_match"), ("ask_house", "name_match"),
    ("ask_location", "location"), ("ack_city", "location"), ("ask_discom", "discom"), ("ask_timeline", "timeline"), ("ask_finance", "finance"),
    ("close_offer", "slot"), ("offer_slots", "slot"), ("close_confirm", "slot"), ("ask_preferred_day", "slot"), ("summary_", "slot"),
    ("close_recap", "close"), ("any_", "close"), ("question_noted", "close"), ("callback", "callback"), ("ask_callback", "callback"),
    ("silence_callback", "callback"), ("rebuttal_", "objections"), ("reassure_", "objections"), ("faq_", "faq"), ("hold_", "hold"),
    ("ack_", "acks"), ("filler_", "acks"), ("bc_", "acks"), ("skip_kind", "acks"), ("reask_", "acks"), ("goodbye", "closings"),
    ("nq_", "closings"), ("dnc_", "closings"), ("wrong_number", "closings"), ("language_", "closings"), ("noisy_", "closings"),
    ("silence_close", "closings"), ("routed_close", "closings"), ("handover", "closings"),
]


def stage_of(line_id: str) -> str:
    return next((stage for prefix, stage in _STAGE_RULES if line_id.startswith(prefix)), "other")


def baseline_texts(path: Path, agent_name: str) -> dict[tuple[str, str, int], str]:
    """{(line id, mood, n): text} of the packaged yaml as the line library holds it (agent name baked in): what the pre-generated wavs were
    made from. A line that still says the same is allowed to play its wav."""
    from voice_agent.lines import LineLibrary  # noqa: PLC0415

    lib = LineLibrary.load(path, "baseline", Path("."), agent_name)
    return {(i, mood, n): t for i, e in lib._entries.items() for mood, vs in e["text"].items() for n, t in enumerate(vs)}


# ---------------------------------------------------------------- the store

class ScriptStore:
    def __init__(self, repo, editable: bool = True):
        self.repo, self.editable = repo, editable

    # reading
    def versions(self) -> list[dict]:
        """Every version, newest first, without the content."""
        rows = sorted(self.repo.all(), key=lambda r: (semver_key(r["version"]), r.get("created_at") or ""), reverse=True)  # newest first: 1.10.0 above 1.2.0
        return [{**{k: v for k, v in r.items() if k not in ("content", "changes")}, "can_make_live": _can_make_live(r), "persona": _persona_of(r), "family": _family_of(r)} for r in rows]

    def get(self, version: str) -> dict:
        row = self.repo.get(version)
        if row is None:
            raise KeyError(version)
        return row

    def latest(self) -> dict:
        rows = self.repo.all()
        if not rows:
            raise KeyError("no versions")
        return max(rows, key=lambda r: semver_key(r["version"]))

    def live(self, persona: str | None = None, family: str | None = None) -> dict:
        """The live version of a persona (pari when none is named) in a family; without a family, our own script's, else the other one. KeyError when there is none."""
        who = persona or "pari"
        rows = sorted((r for r in self.repo.all() if r["is_live"] and _serves(r, who) and (family is None or _family_of(r) == family)), key=lambda r: _persona_of(r) != who)
        if not rows:
            raise KeyError(f"no live script for persona {who}" + (f" in family {family}" if family else ""))
        return next((r for r in rows if _family_of(r) == "own"), rows[0])  # (rows are in each family: the persona's own script before a slotted one that serves every persona)

    def live_contents(self, persona: str) -> list[dict]:
        """The contents (with their version as script_version) of the live scripts a persona uses, its own and slotted ones."""
        return [{**(r.get("content") or {}), "script_version": r["version"]} for r in self.repo.all() if r["is_live"] and _serves(r, persona)]

    def live_scripts(self, persona: str | None = None) -> list[dict]:
        """The live script of each family a persona has: [{family, version, label}] (our own first)."""
        who = persona or "pari"
        found: dict[str, dict] = {}
        for r in self.repo.all():  # one per family: a script written for this persona wins over a slotted one that serves every persona
            if r["is_live"] and _serves(r, who) and (_family_of(r) not in found or _persona_of(r) == who):
                found[_family_of(r)] = r
        rows = sorted(found.values(), key=lambda r: FAMILIES.index(_family_of(r)))
        return [{"family": _family_of(r), "version": r["version"], "label": FAMILY_LABEL[_family_of(r)]} for r in rows]

    def view(self, version: str) -> dict:
        """The version for the console: lines grouped by stage, each with its variants per mood, whether it is locked, and its placeholders."""
        row = self.get(version)
        locked = locked_ids()
        groups: dict[str, list] = {}
        for line_id, e in _entries(row["content"]).items():
            texts = [t for vs in e["text"].values() for t in vs]
            groups.setdefault(stage_of(line_id), []).append({
                "id": line_id, "tone": e.get("tone"), "locked": line_id in locked, "variants": e["text"],
                "placeholders": sorted(set().union(*[placeholders(t) for t in texts])) if texts else [],
                "describe": e.get("describe")})
        meta = {k: v for k, v in row.items() if k not in ("content", "changes")}
        return {**meta, "can_make_live": _can_make_live(row), "editable": self.editable, "flow": row["content"].get("flow") or {}, "changes": row.get("changes") or [],
                "groups": [{"stage": s, "lines": groups[s]} for s in STAGE_ORDER if s in groups]}

    def diff(self, a: str, b: str) -> dict:
        return {"a": a, "b": b, **diff_content(self.get(a)["content"], self.get(b)["content"])}

    # writing
    def seed(self, path: Path) -> None:
        """The packaged yaml as the first version, live, if the store is empty; and, every time, the languages on any record that lacks them
        (a metadata update: no new version)."""
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        languages = data.get("languages") or DEFAULT_LANGUAGES
        if not self.repo.all():
            content = {"lines": data["lines"], "faq": data.get("faq", [])} | ({"flow": data["flow"]} if data.get("flow") else {})
            self.repo.insert({"version": str(data.get("script_version") or "1.0.0"), "parent": None, "content": content,
                              "hash": script_info(content)["hash"], "note": "the packaged script", "author": "seed", "changes": [],
                              "created_at": _now(), "is_live": True, "bump_reason": "major: first version", "languages": languages,
                              "status": "stable"})  # the script we started with is the stable one
        for row in self.repo.all():
            if not row.get("languages"):
                self.repo.set_meta(row["version"], languages=DEFAULT_LANGUAGES)
            if not row.get("status"):  # a record from before statuses: the packaged script is stable, anything else a draft
                self.repo.set_meta(row["version"], status="stable" if row.get("author") == "seed" else "draft", status_note="initial",
                                   status_by="system", status_at=_now())

    def import_content(self, content: dict, version: str, note: str = "", author: str = "import", parent: str | None = None,
                       languages: dict | None = None) -> dict:
        """A whole script (for example script v2 from its yaml) as a new version, with the code that goes with it: this is the only way to a major
        version. Never live, never over an existing version, and the version must be newer than the latest and at least as big a step as the
        change needs (a removed line id needs a major, an added variant a minor)."""
        if not SEMVER.match(version) or self.repo.get(version):
            raise Invalid([{"line_id": "*", "reasons": [f"{version!r} is not a new semver version"]}])
        if not content.get("lines"):
            raise Invalid([{"line_id": "*", "reasons": ["the content has no lines"]}])
        content = {"lines": content["lines"], "faq": content.get("faq", [])} | ({"flow": content["flow"]} if content.get("flow") else {}) \
            | ({"persona": content["persona"]} if content.get("persona") else {}) | ({"family": content["family"]} if content.get("family") else {})  # (who the script is written for, and which family: part of its content, so its hash)
        if content.get("family") is not None and content["family"] not in FAMILIES:
            raise Invalid([{"line_id": "*", "reasons": [f"unknown family {content['family']!r}: one of {', '.join(FAMILIES)}"]}])
        from voice_agent.personas import load_persona  # noqa: PLC0415

        if content.get("persona") != ANY:
            try:
                load_persona(content.get("persona"))
            except KeyError:
                raise Invalid([{"line_id": "*", "reasons": [f"unknown persona {content.get('persona')!r}: there is no content/personas/{content.get('persona')}.yaml (or any, for a script with gender slots)"]}]) from None
        else:  # a slotted script: every gendered first-person form is a {g:F|M} slot
            if problems := content_problems(content):
                raise Invalid(problems)
        from voice_agent.flow.controller import flow_problems  # noqa: PLC0415

        if problems := flow_problems(content.get("flow") or {}):
            raise Invalid([{"line_id": "*", "reasons": problems}])
        from voice_agent.flow.controller import REQUIRED_LINES  # noqa: PLC0415

        have = {e["id"] for e in content["lines"]}
        for flag, needed in REQUIRED_LINES.items():
            if (content.get("flow") or {}).get(flag) and (missing := [i for i in needed if i not in have]):
                raise Invalid([{"line_id": "*", "reasons": [f"flow flag {flag} needs the lines: " + ", ".join(missing)]}])
        existing = self.repo.all()
        if existing:
            # compared with the version it follows: the highest one below it (a 1.0.1 patch comes after 1.0.0 even when 3.1.0 exists)
            earlier = [r for r in existing if semver_key(r["version"]) < semver_key(version)]
            if not earlier:
                raise Invalid([{"line_id": "*", "reasons": [f"{version} is not newer than any existing version"]}])
            base = max(earlier, key=lambda r: semver_key(r["version"]))
            step = bump_between(base["version"], version)
            need, why = required_bump(base["content"], content)
            rank = {"patch": 0, "minor": 1, "major": 2}
            if rank[step] < rank[need]:
                raise Invalid([{"line_id": "*", "reasons": [f"this change needs a {need} version ({why}); {version} is only a {step} step from {base['version']}"]}])
            reason = f"{step}: {why}"
            parent = parent or base["version"]
        else:
            reason = "major: first version"
        row = {"version": version, "parent": parent, "content": content, "hash": script_info(content)["hash"], "note": note, "author": author,
               "changes": [], "created_at": _now(), "is_live": False, "bump_reason": reason, "languages": languages or DEFAULT_LANGUAGES, "status": "draft"}
        self.repo.insert(row)
        return {k: v for k, v in row.items() if k not in ("content", "changes")}

    def set_live(self, version: str, rollback: bool = False) -> dict:
        """Make a STABLE version live (a rollback may also go back to a deprecated one that was live before). The older stable versions are then deprecated."""
        if not self.editable:
            raise ReadOnly("the script store is read-only (no DATABASE_URL)")
        status = self.get(version).get("status")
        if status != "stable" and not (rollback and status == "deprecated"):
            raise NotStable(version, status)
        self.repo.set_live(version)
        if status == "stable":
            who = _live_key(self.get(version))
            for row in self.repo.all():
                if row["status"] == "stable" and (_live_key(row) == who or (who[0] == ANY and _family_of(row) == who[1])) and semver_key(row["version"]) < semver_key(version):  # (another persona's stable scripts are not its; a slotted script supersedes the persona copies of its family)
                    self.repo.set_meta(row["version"], status="deprecated", status_note=f"superseded by {version}", status_by="system", status_at=_now())
        return next(v for v in self.versions() if v["version"] == version)

    # status (metadata)
    def mark(self, version: str, status: str, note: str, by: str) -> dict:
        """Set a status by hand: draft -> candidate (the automated checks passed), candidate -> stable (after the manual test calls), or deprecated.
        Each needs a note and who marks it (deprecated: a note). Nothing becomes stable without being a candidate first."""
        if status not in ("candidate", "stable", "deprecated"):
            raise Invalid([{"line_id": "*", "reasons": [f"status {status!r} cannot be set by hand: use candidate, stable or deprecated"]}])
        if not (note or "").strip():
            raise Invalid([{"line_id": "*", "reasons": [f"marking a version {status} needs a note saying why"]}])
        if status != "deprecated" and not (by or "").strip():
            raise Invalid([{"line_id": "*", "reasons": [f"marking a version {status} needs who is marking it (by)"]}])
        if not self.editable:
            raise ReadOnly("the script store is read-only (no DATABASE_URL)")
        current = self.get(version).get("status")  # KeyError for an unknown one
        if status == "stable" and current != "candidate":
            raise Invalid([{"line_id": "*", "reasons": [f"{version} is {current}: it must be a candidate (automated checks passed) before it can be marked stable"]}])
        if status == "candidate" and current not in ("draft", "candidate"):
            raise Invalid([{"line_id": "*", "reasons": [f"{version} is {current}: only a draft can become a candidate"]}])
        self.repo.set_meta(version, status=status, status_note=note.strip(), status_by=(by or "").strip(), status_at=_now())
        return next(v for v in self.versions() if v["version"] == version)

    def previous_stable(self, version: str) -> str | None:
        """The latest stable version other than `version`: what a version is compared with."""
        stable = [r for r in self.repo.all() if r.get("status") == "stable" and r["version"] != version]
        return max(stable, key=lambda r: semver_key(r["version"]))["version"] if stable else None

    def validate(self, version: str, calls: dict | None, previous: dict | None = None) -> dict:
        """Check a version against the stable one before it (advice only: nothing is marked; stable is a manual step after test calls). `calls`: its metrics (calls, outcomes,
        repeated_asks, faq_misses from learning.by_version); `previous`: the same for the latest other stable version. It needs 20 calls and
        no worse booking share, not-interested share, repeated asks per call and FAQ misses per call. A version that fails changes nothing."""
        self.get(version)
        before = self.previous_stable(version)
        reasons: list[str] = []
        n = (calls or {}).get("calls", 0)
        if n < VALIDATION_CALLS:
            reasons.append(f"only {n} analysed calls so far; {VALIDATION_CALLS} are needed")
        elif before is not None and not (previous or {}).get("calls"):
            reasons.append(f"no analysed calls on {before}, the stable version, to compare with: mark it stable by hand")
        elif before is not None:
            def rate(m: dict, key: str) -> float:
                return (m["outcomes"].get(key, 0) if key in ("meeting", "not_interested") else m.get(key, 0)) / m["calls"]

            for key, label, worse in (("meeting", "booked share", lambda a, b: a < b), ("not_interested", "not-interested share", lambda a, b: a > b),
                                      ("repeated_asks", "repeated asks per call", lambda a, b: a > b), ("faq_misses", "FAQ misses per call", lambda a, b: a > b)):
                new, old = rate(calls, key), rate(previous, key)
                if worse(round(new, 4), round(old, 4)):
                    reasons.append(f"{label} is worse than {before}: {new:.2f} against {old:.2f}")
        passed = not reasons
        return {"version": version, "passed": passed, "reasons": reasons, "calls": n, "previous_stable": before}

    def plan(self, base_version: str, changes: list[dict], confirm_locked: bool = False) -> dict:
        """What an edit would do, without saving: {base_version, next_version, bump, reason}. Raises what `edit` raises."""
        latest, _, _, bump, reason = self._apply(base_version, changes, confirm_locked)
        return {"base_version": base_version, "next_version": bumped(latest["version"], bump), "bump": bump, "reason": reason}

    def edit(self, base_version: str, changes: list[dict], note: str, author: str, confirm_locked: bool = False) -> dict:
        """A new version from the latest one with `changes` applied. A change is {line_id, mood="normal", index, text} (replace a variant, the
        default), {op: "add", line_id, mood, text} or {op: "remove", line_id, mood, index}. The server decides the bump (see the module
        docstring): wording is a patch; a new variant or mood, a variant removed, or a confirmed change to a locked line is a minor one.
        Raises Conflict (base is not the latest), Invalid (per-line reasons) or ReadOnly."""
        latest, content, applied, bump, reason = self._apply(base_version, changes, confirm_locked)
        row = {"version": bumped(latest["version"], bump), "parent": latest["version"], "content": content, "hash": script_info(content)["hash"],
               "note": note, "author": author, "changes": applied, "created_at": _now(), "is_live": False, "bump_reason": f"{bump}: {reason}",
               "languages": latest.get("languages") or DEFAULT_LANGUAGES, "status": "draft"}
        self.repo.insert(row)  # a Conflict here means another edit got in first
        return {k: v for k, v in row.items() if k not in ("content", "changes")}

    def _apply(self, base_version: str, changes: list[dict], confirm_locked: bool) -> tuple[dict, dict, list, str, str]:
        """(latest row, the new content, what was applied, bump, reason) or Conflict / Invalid / ReadOnly."""
        if not self.editable:
            raise ReadOnly("the script store is read-only (no DATABASE_URL)")
        latest = self.latest()
        if base_version != latest["version"]:
            raise Conflict(latest["version"])
        content = copy.deepcopy(latest["content"])
        entries = _entries(content)
        locked = locked_ids()
        errors: dict[tuple, list[str]] = {}
        applied: list[dict] = []
        found: list[tuple[str, str]] = []  # (level, reason) of every change

        def fail(change: dict, reason: str) -> None:
            errors.setdefault((change.get("line_id"), change.get("mood", "normal"), change.get("index")), []).append(reason)

        for change in changes:
            line_id, mood, op = change.get("line_id"), change.get("mood") or "normal", change.get("op") or "set"
            entry = entries.get(line_id)
            if entry is None:
                fail(change, "unknown line")
                continue
            if line_id in locked and not confirm_locked:
                fail(change, "this line is locked (spoken exactly as written): confirm_locked is needed")
                continue
            variants = entry["text"].get(mood)
            index = change.get("index")
            if op in ("set", "remove") and (variants is None or not isinstance(index, int) or not 0 <= index < len(variants)):
                fail(change, "no such variant")
                continue
            if op == "remove":
                if len(variants) == 1:
                    fail(change, f"a line always keeps at least one variant per mood: the last {mood} variant stays")
                    continue
                variants.pop(index)
                found.append(("minor", f"variant removed ({line_id} {mood})"))
                applied.append({"line_id": line_id, "mood": mood, "op": "remove", "index": index})
                continue
            text = " ".join(str(change.get("text") or "").split())
            if op == "add" and variants is not None and len(variants) >= MAX_VARIANTS:
                fail(change, f"a mood has at most {MAX_VARIANTS} variants")
                continue
            if op not in ("set", "add"):
                fail(change, f"unknown op {op!r}")
                continue
            problems = self._text_problems(text, entry, mood, index if op == "set" else None, _persona_gender(content))
            if op == "set" and text == variants[index]:
                problems.append("the text is unchanged")
            if problems:
                for reason in problems:
                    fail(change, reason)
                continue
            if op == "set":
                variants[index] = text
                found.append(("minor", f"meaning of a locked line changed ({line_id})") if line_id in locked else ("patch", f"wording ({line_id})"))
            else:
                found.append(("minor", f"new {'variant' if variants is not None else 'mood'} ({line_id} {mood})"))
                entry["text"].setdefault(mood, []).append(text)
            applied.append({"line_id": line_id, "mood": mood, "op": op, "index": index, "text": text,
                            **({"original_text": change["original_text"]} if change.get("original_text") else {})})
        if not changes:
            errors[("*", "normal", None)] = ["no changes"]
        if errors:
            raise Invalid([{"line_id": k[0] or "?", "mood": k[1], "index": k[2], "reasons": v} for k, v in errors.items()])
        bump = "minor" if any(level == "minor" for level, _ in found) else "patch"
        reason = ", ".join(dict.fromkeys(r for level, r in found if level == bump))
        return latest, content, applied, bump, reason

    @staticmethod
    def _text_problems(text: str, entry: dict, mood: str, index: int | None, gender: str | None = "female") -> list[str]:
        """Why `text` may not be a variant of this line, as short reasons. `index`: the variant it replaces (None: a new one)."""
        from voice_agent.human_calls import wrong_gender_form  # noqa: PLC0415
        from voice_agent.objections import claims_check  # noqa: PLC0415

        problems: list[str] = []
        if not text:
            return ["the text is empty"]
        every = [t for vs in entry["text"].values() for t in vs]
        if index is None:
            required = set.intersection(*(placeholders(t) for t in every)) if every else set()
        else:
            required = placeholders(entry["text"][mood][index])
        allowed = set().union(*(placeholders(t) for t in every)) if every else set()
        have = placeholders(text)
        if missing := required - have:
            problems.append("placeholders missing: " + ", ".join("{%s}" % m for m in sorted(missing)))
        if extra := have - allowed - required:
            problems.append("unknown placeholders: " + ", ".join("{%s}" % m for m in sorted(extra)))
        if len(text.split()) > MAX_WORDS:
            problems.append(f"too long: {len(text.split())} words (at most {MAX_WORDS})")
        if claims := claims_check(text):
            problems.append(f"claim check: {claims}")
        if gender is None:  # a slotted script: every gendered first-person form is a slot
            problems += slot_problems(text)
        elif wrong_gender_form(text, gender):
            problems.append("this persona speaks in the masculine (सकता, रहा, करता), not the feminine" if gender == "male"
                            else "Pari speaks in the feminine (सकती, रही, करती), not the masculine")
        return problems


# ---------------------------------------------------------------- what a new call uses

class LiveScript:
    """The line library for a NEW call: whatever version is live now. A running call keeps the library it was given."""

    def __init__(self, store: ScriptStore, baseline: dict | None = None):
        self.store, self.baseline = store, baseline

    def library(self, voice_key: str, assets_dir: Path, agent_name: str, version: str | None = None, persona: str | None = None):
        """The library of `version` (a chosen test version), else of the persona's live one (also when the chosen one is not there any more)."""
        from voice_agent.lines import LineLibrary  # noqa: PLC0415

        try:
            row = self.store.get(version) if version else self.store.live(persona)
        except KeyError:
            row = self.store.live(persona)
        from voice_agent.personas import load_persona  # noqa: PLC0415

        try:
            gender = load_persona(persona).gender  # the persona's grammar decides the {g:F|M} slots of a slotted script
        except KeyError:
            gender = "female"
        return LineLibrary.from_data(row["content"], voice_key, assets_dir, agent_name,
                                     script={"version": row["version"], "hash": row["hash"]}, baseline=self.baseline, gender=gender)


def _persona_of(row: dict) -> str:
    """The persona a stored script version is written for (`persona:` in its yaml; pari when it says nothing)."""
    return str((row.get("content") or {}).get("persona") or "pari")


def _serves(row: dict, who: str) -> bool:
    """Is this script for `who`? Its own persona's, or a slotted one (persona any) that serves every persona."""
    return _persona_of(row) in (who, ANY)


def _family_of(row: dict) -> str:
    """The family a stored script version belongs to (`family:` in its yaml; own when it says nothing)."""
    return str((row.get("content") or {}).get("family") or "own")


def _live_key(row: dict) -> tuple[str, str]:
    return _persona_of(row), _family_of(row)


def _persona_gender(content: dict) -> str | None:
    """The gender a script is written in, None for a slotted one (persona any: it is written in both)."""
    from voice_agent.personas import load_persona, script_persona  # noqa: PLC0415

    if script_persona(content) == ANY:
        return None
    try:
        return load_persona(script_persona(content)).gender
    except KeyError:
        return "female"


def _can_make_live(row: dict) -> bool:
    return row.get("status") == "stable" and not row.get("is_live")


def open_store(url: str | None = None, path: Path | None = None) -> ScriptStore:
    """DATABASE_URL set: the versions live in Postgres (seeded from the yaml on first use). Otherwise the packaged yaml, read-only."""
    from voice_agent.lines import content_path  # noqa: PLC0415

    path = path or content_path()
    url = url if url is not None else os.environ.get("DATABASE_URL")
    store = ScriptStore(PgRepo(url) if url else MemoryRepo(), editable=bool(url))
    store.seed(path)
    return store


def open_live_script(agent_name: str, url: str | None = None) -> tuple[ScriptStore, LiveScript]:
    from voice_agent.lines import content_path  # noqa: PLC0415

    store = open_store(url)
    return store, LiveScript(store, baseline_texts(content_path(), agent_name))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m voice_agent.script_store")
    sub = p.add_subparsers(dest="cmd", required=True)
    imp = sub.add_parser("import", help="add a yaml script as a new version (not live)")
    imp.add_argument("path")
    imp.add_argument("--version", required=True)
    imp.add_argument("--note", default="")
    imp.add_argument("--author", default="import")
    sub.add_parser("list")
    args = p.parse_args(argv)
    if not os.environ.get("DATABASE_URL"):
        from dotenv import load_dotenv  # noqa: PLC0415

        load_dotenv()
    if not os.environ.get("DATABASE_URL"):
        raise SystemExit("DATABASE_URL is not set: the script store needs the database")
    store = open_store()
    if args.cmd == "list":
        for v in store.versions():
            print(f"{v['version']:8} {'LIVE ' if v['is_live'] else '     '}{v['hash']}  {v['author']:12} {v.get('bump_reason') or '':40} {v['note']}")
        return 0
    data = yaml.safe_load(Path(args.path).read_text(encoding="utf-8"))
    if data.get("superseded_by"):
        raise SystemExit(f"not imported: this script is superseded by {data['superseded_by']} (import that one)")
    if str(data.get("script_version")) != args.version:
        raise SystemExit(f"not imported: the file says script_version {data.get('script_version')}, not {args.version}")
    try:
        meta = store.import_content(data, args.version, args.note, args.author, languages=data.get("languages"))
    except Invalid as exc:
        raise SystemExit(f"not imported: {exc}")
    print(f"imported {meta['version']} (hash {meta['hash']}, {meta['bump_reason']}); not live: make it live in the console")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
