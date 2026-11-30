"""The objections library: customer examples, look-alikes (negatives), rebuttals and reassurances, kept in
DATA_DIR/objections.json and edited from the console. Approved examples teach the parsers; approved rebuttals are what
the controller says. Every change is appended to objections_audit.jsonl."""
import hashlib
import json
import logging
import math
import os
import random
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

import yaml
from collections.abc import Collection

from voice_agent.gender_slots import has_slots, render_slots, slot_problems
from voice_agent.nlu import parsers
from voice_agent.nlu.parsers import normalize
from voice_agent.nlu.types import FIELD_DOMAINS

log = logging.getLogger(__name__)

TYPES = sorted(FIELD_DOMAINS["objection_type"])
DISPLAY_ORDER = ["price", "monsoon", "maintenance", "roof_safety", "think_later", "ask_family", "competitor", "trust", "not_interested"]
KINDS = ("example", "negative", "rebuttal", "reassure")
SPOKEN = ("rebuttal", "reassure")  # said by the bot: these get the claims check
FLOWS = ["lead_qualification"]
STATUSES = ("approved", "suggested", "rejected")  # rejected: kept so the same suggestion is not made again
NAMES = {"price": "Price", "monsoon": "Rain / monsoon", "maintenance": "Maintenance", "roof_safety": "Roof safety",
         "think_later": "Think it over (later)", "ask_family": "Ask family", "competitor": "Other company", "trust": "Trust",
         "not_interested": "Not interested"}
# What a customer may mean besides an objection: the library teaches the parsers these too. The ids are the library types; the label is what
# the console shows.
INTENT_TYPES = ["annoyance", "feedback", "hurry", "hold", "callback", "dont_know", "dnc", "wrong_person", "repeat"]
INTENT_NAMES = {"annoyance": "Complaint or annoyance", "feedback": "Comment on how the bot talks", "hurry": "In a hurry", "hold": "Asks to wait a moment",
                "callback": "Asks for a call later", "dont_know": "Does not know", "dnc": "Asks not to be called", "wrong_person": "Wrong person",
                "repeat": "Asks to repeat"}
# intent values the controller records on a turn -> the library intent type
INTENT_TYPE_OF_VALUE = {"complaint": "annoyance", "feedback": "feedback", "hurry": "hurry", "hold": "hold", "busy": "callback", "callback": "callback",
                        "dont_know": "dont_know", "dnc": "dnc", "wrong_number": "wrong_person", "repeat": "repeat"}
LABELS = {**NAMES, **INTENT_NAMES}
TOPIC = re.compile(r"[a-z][a-z0-9_]{1,39}")  # a question topic: any other type name is a topic of the Q&A bank
MAX_TEXT = 600
QUESTION_MIN_SCORE = 0.35  # how much of a bank question a customer's words must cover (rarity-weighted)
QUESTION_KEY_DF = 7.4  # a shared word in more than 1/7.4 of the bank's questions is too common to count as the topic

# Spoken text may not carry a figure or a promise (spec anti-goals).
_CLAIMS = (
    (re.compile(r"[0-9०-९]"), "mentions a number"), (re.compile(r"₹|\brs\.?\b|रुपये|रुपए|\brupee", re.I), "mentions a price (₹)"),
    (re.compile(r"%|percent|प्रतिशत", re.I), "mentions a percentage"),
    (re.compile(r"guarantee|गारंटी", re.I), "promises a guarantee"),
    (re.compile(r"discount|छूट|offer|ऑफर", re.I), "mentions a discount or offer"),
    (re.compile(r"confirmed|कन्फर्म्ड|कंफर्म्ड", re.I), "says something is confirmed"),
)


def effect_for(type: str, kind: str) -> str:
    """A plain sentence on what approving a suggestion of this type and kind changes."""
    if type == "questions":
        return "Approve adds this as a customer question in the Questions inbox; nothing answers it until you give it a topic and an answer."
    if type in INTENT_TYPES:
        name = INTENT_NAMES[type]
        return {"example": f"Approve adds this as an example of '{name}', so similar remarks are recognised as that.",
                "negative": f"Approve adds this as a look-alike for '{name}', so similar remarks are no longer read that way."}.get(
                    kind, f"Approve adds this to '{name}'.")
    if type not in TYPES:
        topic = type.replace("_", " ")
        return {"example": f"Approve adds this as a customer question for '{topic}'.",
                "negative": f"Approve adds this as a look-alike for '{topic}', so similar remarks are no longer taken for that question.",
                "rebuttal": f"Approve makes this the answer given for '{topic}'."}.get(kind, f"Approve adds this to '{topic}'.")
    name = NAMES[type]
    return {"example": f"Approve adds this as a '{name}' customer example, so similar remarks are recognised as that.",
            "negative": f"Approve adds this as a look-alike for '{name}', so similar remarks are no longer treated as a {name.lower()} objection.",
            "rebuttal": f"Approve makes this a reply the bot may say to a '{name}' concern.",
            "reassure": f"Approve makes this a shorter second reply the bot may say to a '{name}' concern."}[kind]


class InvalidType(ValueError):
    """A type that is neither an objection type nor an existing Q&A topic."""


class DuplicateError(ValueError):
    """The same entry already exists."""


class ClaimError(ValueError):
    """Spoken text that states a figure or a promise."""


def claims_check(text: str) -> str | None:
    """Why `text` may not be spoken by the bot, or None."""
    for rx, reason in _CLAIMS:
        if rx.search(text):
            return reason
    return None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _tokens(text: str) -> set[str]:
    return set(normalize(text).split())


# The bank is written in Devanagari with English terms; a customer's words may come Roman. The small everyday words are mapped over
# so that "net metering kya hota hai" and "net metering क्या होता है" meet.
_ROMAN_WORDS = {
    "kya": "क्या", "hota": "होता", "hoti": "होती", "hote": "होते", "hai": "है", "hain": "हैं", "ka": "का", "ke": "के", "ki": "की",
    "mein": "में", "me": "में", "se": "से", "kaise": "कैसे", "kitna": "कितना", "kitni": "कितनी", "kitne": "कितने", "kab": "कब",
    "kyun": "क्यों", "kyon": "क्यों", "ho": "हो", "hoga": "होगा", "hogi": "होगी", "milega": "मिलेगा", "milegi": "मिलेगी",
    "chahiye": "चाहिए", "lagta": "लगता", "lagega": "लगेगा", "lagegi": "लगेगी", "aur": "और", "ya": "या", "nahi": "नहीं", "bhi": "भी",
    "to": "तो", "toh": "तो", "kaun": "कौन", "kahan": "कहाँ", "kaam": "काम", "karta": "करता", "karti": "करती", "karte": "करते",
    "kar": "कर", "karna": "करना", "karni": "करनी", "padega": "पड़ेगा", "padegi": "पड़ेगी", "jata": "जाता", "jati": "जाती",
    "wala": "वाला", "wali": "वाली", "par": "पर", "pe": "पर", "ko": "को", "ye": "ये", "yeh": "ये", "woh": "वो", "wo": "वो",
    "saal": "साल", "chalte": "चलते", "chalta": "चलता", "kharcha": "खर्चा", "kharch": "खर्च", "aayega": "आएगा", "aata": "आता", "din": "दिन",
    "mahine": "महीने", "paisa": "पैसा", "company": "कंपनी", "lagenge": "लगेंगे", "lagta": "लगता", "milta": "मिलता", "milti": "मिलती",
    "battery": "बैटरी", "panel": "पैनल", "panels": "पैनल", "inverter": "इन्वर्टर", "solar": "solar",
}


_STOP = {"है", "हैं", "होता", "होती", "होते", "होगा", "होगी", "हो", "क्या", "का", "के", "की", "में", "से", "को", "पर", "और", "या", "भी", "तो", "ये",
         "वो", "कि", "कर", "करना", "करते", "करता", "करती", "जाएगा", "जाएगी", "आप", "मुझे", "मेरे", "मैं", "हम", "कौन", "कैसे", "कितना", "कितनी",
         "कितने", "कब", "कहाँ", "क्यों", "लगता", "लगेगा", "लगेगी", "पड़ेगा", "पड़ेगी", "सकता", "सकती", "सकते", "रहा", "रहे", "रही", "आपको", "ही", "कुछ", "जो", "उसका", "उसकी", "उसके", "इसका", "इसकी", "इसके", "यह", "वह", "लिए", "सब", "कोई", "अगर", "एक", "मतलब",
         "होने", "जाए", "बता", "बताइए", "बताइये", "बताओ", "पहले", "ज़रा", "जरा", "बोलो", "बोलिए", "सुनिए", "देखिए", "अच्छा", "फिर", "अब"}


def _qtokens(text: str) -> set[str]:
    """Tokens for matching: the everyday Roman words mapped to Devanagari, and a trailing plural "s" dropped from English terms."""
    out = set()
    for w in normalize(text).split():
        w = _ROMAN_WORDS.get(w, w)
        if len(w) > 3 and w.isascii() and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        out.add(w)
    return out


class JsonBackend:
    """The library as files in the data directory: objections.json (the rows), objections_audit.jsonl and objections_seeded.json."""

    shared = False  # one process owns the files

    def __init__(self, directory):
        self.dir = Path(directory)
        self.path, self.audit_path, self.seeded_path = self.dir / "objections.json", self.dir / "objections_audit.jsonl", self.dir / "objections_seeded.json"

    def exists(self) -> bool:
        return self.path.exists()

    def load(self) -> list[dict]:
        return json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else []

    def save(self, items: list[dict]) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def audit(self, row: dict) -> None:
        with self.audit_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def read_audit(self) -> list[dict]:
        return [json.loads(line) for line in self.audit_path.read_text(encoding="utf-8").splitlines()] if self.audit_path.exists() else []

    def load_seeded(self) -> set[str]:
        return set(json.loads(self.seeded_path.read_text(encoding="utf-8"))) if self.seeded_path.exists() else set()

    def save_seeded(self, done: set[str]) -> None:
        self.seeded_path.write_text(json.dumps(sorted(done)), encoding="utf-8")


_ITEM_COLUMNS = ("id", "type", "kind", "text", "status", "flows", "created_by", "updated_at")
_OPTIONAL_COLUMNS = ("script", "call_id", "original_text", "reason", "persona")
IMPORTED_MARK = "__json_imported__"


class PgBackend:
    """The library in Postgres (tables library_items, library_audit, library_seeded: db/migrations/009_library.sql). The first start imports the
    JSON files of `import_dir` once and leaves them untouched. Writes are diffs against what this process last read or wrote, so a call's copy never
    overwrites a row it did not change; `load()` reads the rows again."""

    shared = True

    def __init__(self, url: str, schema: str | None = None, import_dir=None):
        self.url, self.schema, self.import_dir = url, schema, Path(import_dir) if import_dir else None
        self._ready = False
        self._conn_open = None  # one connection, kept (a seed writes hundreds of audit rows)
        self._known: dict[str, str] = {}  # id -> the row as last read or written
        self._imported_checked = False

    MIGRATION = Path(__file__).parent / "db" / "migrations" / "009_library.sql"

    def _conn(self):
        """The connection (autocommit), opened on first use and again if it was lost. Callers use it without closing it."""
        import psycopg  # noqa: PLC0415 (only the database mode needs the driver)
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
            conn.execute(self.MIGRATION.read_text(encoding="utf-8"))  # idempotent (IF NOT EXISTS): whoever ran it first
            conn.execute("ALTER TABLE library_items ADD COLUMN IF NOT EXISTS persona text")  # (migration 017: replies by persona; idempotent)
            self._ready = True
        return conn

    # rows <-> dicts
    @staticmethod
    def _to_row(item: dict) -> dict:
        row = {k: item.get(k) for k in _ITEM_COLUMNS}
        row["defer"] = bool(item.get("defer"))
        extra = {k: v for k, v in item.items() if k not in _ITEM_COLUMNS and k != "defer"}
        for col in _OPTIONAL_COLUMNS:
            if item.get(col) is not None:
                row[col] = item[col]
                extra.pop(col, None)  # (a None value stays in extra so the dict comes back exactly)
            else:
                row[col] = None
        row["extra"] = extra
        return row

    @staticmethod
    def _to_item(row: dict) -> dict:
        item = {k: row[k] for k in _ITEM_COLUMNS}
        if row["defer"]:
            item["defer"] = True
        for col in _OPTIONAL_COLUMNS:
            if row[col] is not None:
                item[col] = row[col]
        item.update(row["extra"] or {})
        return item

    def _insert(self, c, item: dict) -> None:
        from psycopg.types.json import Jsonb  # noqa: PLC0415

        row = self._to_row(item)
        c.execute("INSERT INTO library_items (id, type, kind, text, status, flows, created_by, updated_at, script, defer, call_id, original_text, reason, persona, extra) "
                  "VALUES (%(id)s, %(type)s, %(kind)s, %(text)s, %(status)s, %(flows)s, %(created_by)s, %(updated_at)s, %(script)s, %(defer)s, %(call_id)s, "
                  "%(original_text)s, %(reason)s, %(persona)s, %(extra)s) ON CONFLICT (id) DO NOTHING",
                  {**row, "flows": Jsonb(row["flows"]), "extra": Jsonb(row["extra"])})

    def _update(self, c, item: dict) -> None:
        from psycopg.types.json import Jsonb  # noqa: PLC0415

        row = self._to_row(item)
        c.execute("UPDATE library_items SET type=%(type)s, kind=%(kind)s, text=%(text)s, status=%(status)s, flows=%(flows)s, created_by=%(created_by)s, "
                  "updated_at=%(updated_at)s, script=%(script)s, defer=%(defer)s, call_id=%(call_id)s, original_text=%(original_text)s, reason=%(reason)s, "
                  "persona=%(persona)s, extra=%(extra)s WHERE id=%(id)s", {**row, "flows": Jsonb(row["flows"]), "extra": Jsonb(row["extra"])})

    @staticmethod
    def _fingerprint(item: dict) -> str:
        return json.dumps(item, sort_keys=True, ensure_ascii=False)

    # the interface
    def exists(self) -> bool:
        c = self._conn()
        return bool(c.execute("SELECT 1 FROM library_items LIMIT 1").fetchone() or c.execute("SELECT 1 FROM library_seeded LIMIT 1").fetchone())

    def load(self) -> list[dict]:
        c = self._conn()
        self._import_json(c)
        items = [self._to_item(r) for r in c.execute("SELECT * FROM library_items ORDER BY position")]
        self._known = {i["id"]: self._fingerprint(i) for i in items}
        return items

    def save(self, items: list[dict]) -> None:
        current = {i["id"]: i for i in items}
        c = self._conn()
        with c.transaction():
            for item_id, item in current.items():
                seen = self._fingerprint(item)
                if item_id not in self._known:
                    self._insert(c, item)
                elif self._known[item_id] != seen:
                    self._update(c, item)
                else:
                    continue
                self._known[item_id] = seen
            for item_id in [i for i in self._known if i not in current]:  # deleted here
                c.execute("DELETE FROM library_items WHERE id = %s", (item_id,))
                del self._known[item_id]

    def audit(self, row: dict) -> None:
        from psycopg.types.json import Jsonb  # noqa: PLC0415

        self._conn().execute("INSERT INTO library_audit (at, action, item_id, by, before, after) VALUES (%s, %s, %s, %s, %s, %s)",
                             (row["at"], row["action"], row["id"], row.get("by"), Jsonb(row.get("before")), Jsonb(row.get("after"))))

    def read_audit(self) -> list[dict]:
        return [{"at": r["at"], "action": r["action"], "id": r["item_id"], "by": r["by"], "before": r["before"], "after": r["after"]}
                for r in self._conn().execute("SELECT * FROM library_audit ORDER BY id")]

    def load_seeded(self) -> set[str]:
        return {r["key"] for r in self._conn().execute("SELECT key FROM library_seeded") if r["key"] != IMPORTED_MARK}

    def save_seeded(self, done: set[str]) -> None:
        c = self._conn()
        with c.transaction():
            for key in done:
                c.execute("INSERT INTO library_seeded (key) VALUES (%s) ON CONFLICT DO NOTHING", (key,))

    def _import_json(self, c) -> None:
        """Once per database: the JSON files of the data directory become rows. They are only read."""
        if self._imported_checked:
            return
        self._imported_checked = True
        if c.execute("SELECT 1 FROM library_seeded WHERE key = %s", (IMPORTED_MARK,)).fetchone():
            return
        if self.import_dir is not None:
            json_backend = JsonBackend(self.import_dir)
            with c.transaction():
                for item in json_backend.load():
                    self._insert(c, item)
                from psycopg.types.json import Jsonb  # noqa: PLC0415

                for row in json_backend.read_audit():
                    c.execute("INSERT INTO library_audit (at, action, item_id, by, before, after) VALUES (%s, %s, %s, %s, %s, %s)",
                              (row["at"], row["action"], row["id"], row.get("by"), Jsonb(row.get("before")), Jsonb(row.get("after"))))
                for key in json_backend.load_seeded():
                    c.execute("INSERT INTO library_seeded (key) VALUES (%s) ON CONFLICT DO NOTHING", (key,))
        c.execute("INSERT INTO library_seeded (key) VALUES (%s) ON CONFLICT DO NOTHING", (IMPORTED_MARK,))

    def drop(self) -> None:
        import psycopg  # noqa: PLC0415

        if self._conn_open is not None:
            self._conn_open.close()
        with psycopg.connect(self.url, autocommit=True) as c:
            c.execute(f'DROP SCHEMA IF EXISTS "{self.schema}" CASCADE')


class ObjectionLibrary:
    def __init__(self, data_dir, seed_path=None, rng_seed=None, questions_seed_path=None, extra_seed_paths=(), extra_questions_paths=(),
                 backend=None):
        """Besides the nine objection types, any other type is a topic of the Q&A bank: its `example` entries are the ways customers ask it
        and its `rebuttal` entry is the answer."""
        self.dir = Path(data_dir)
        self._rng = random.Random(rng_seed)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.backend = backend or JsonBackend(self.dir)  # where the rows live; the items below are the in-memory cache of them
        self._items = self.backend.load()
        self.seed_path = Path(seed_path) if seed_path else None
        self.questions_seed_path = Path(questions_seed_path) if questions_seed_path else None
        self.extra_seed_paths = [Path(p) for p in extra_seed_paths]
        self.extra_questions_paths = [Path(p) for p in extra_questions_paths]
        self._seed()
        self._explain_suggestions()
        self.apply_to_parsers()

    def refresh(self) -> None:
        """Read the rows again (another process, for example a call, may have added suggestions). A no-op for the JSON backend, whose one
        process owns the file."""
        if self.backend.shared:
            self._items = self.backend.load()
            self.apply_to_parsers()

    # ------------------------------------------------------------ reading

    def items(self, type=None, kind=None, status=None, source=None, call_id=None) -> list[dict]:
        """Entries, rejected ones left out unless asked for by status. `source`: seed, console, ai or real_call."""
        return [self._view(i) for i in self._items
                if (type is None or i["type"] == type) and (kind is None or i["kind"] == kind) and (source is None or i["created_by"] == source)
                and (call_id is None or i.get("call_id") == call_id) and (i["status"] == status if status else i["status"] != "rejected")]

    @staticmethod
    def _view(item: dict) -> dict:
        view = {"source": item["created_by"], "reason": None, "call_id": None, "turn_index": None, **item}
        if item["status"] == "suggested":
            view.setdefault("effect", effect_for(item["type"], item["kind"]))
        return view

    @staticmethod
    def _category(type_: str) -> str:
        return "objection" if type_ in TYPES else "intent" if type_ in INTENT_TYPES else "question"

    def groups(self) -> dict:
        """The types by group, for the console: the nine objections, the intents, the Q&A topics."""
        return {"objections": list(DISPLAY_ORDER), "intents": list(INTENT_TYPES), "questions": self.topics()}

    def topics(self) -> list[str]:
        """The topics of the Q&A bank, in the order they were added."""
        return list(dict.fromkeys(i["type"] for i in self._items if i["type"] not in TYPES and i["type"] not in INTENT_TYPES))

    def get(self, entry_id: str) -> dict | None:
        return next((self._view(i) for i in self._items if i["id"] == entry_id), None)

    def similar(self, text: str, k: int = 5, kind: str = "example", questions: bool = False, intents: bool = False) -> list[dict]:
        """The approved entries of `kind` (customer examples by default) closest to `text` by token overlap, best first:
        few-shot hints for the interpreter. Objection types only, unless `questions` asks for the Q&A bank's topics instead."""
        words = _tokens(text)
        scored = []
        for item in self._items:
            if item["kind"] == kind and item["status"] == "approved" and self._category(item["type"]) == ("intent" if intents else "question" if questions else "objection"):
                other = _tokens(item["text"])
                if overlap := len(words & other):
                    scored.append((overlap / len(words | other), item))
        scored.sort(key=lambda p: -p[0])
        return [self._view(i) for _, i in scored[:k]]

    def has_near(self, text: str, kind: str, threshold: float = 0.85) -> bool:
        """Is there already an entry of this kind (in any status, rejected ones too) with almost the same words?"""
        words = _tokens(text)
        for item in self._items:
            if item["kind"] == kind:
                other = _tokens(item["text"])
                if words and other and len(words & other) / len(words | other) >= threshold:
                    return True
        return False

    def search(self, query: str, k: int = 20) -> list[dict]:
        """Entries of every type, kind and status ranked by how much of the query they cover (rejected ones left out), as
        {entry, score 0..1, highlights [[start, end]...]} with highlights as character offsets into the entry's text."""
        words = [w for w in normalize(query).split() if w]
        q = query.strip().lower()
        if not words:
            return []
        results = []
        for item in self._items:
            if item["status"] == "rejected":
                continue
            text = item["text"].lower()
            covered = [w for w in words if w in text]
            if not covered:
                continue
            score = len(covered) / len(words) * 0.9 + 0.1 * (len(set(words) & _tokens(item["text"])) / max(1, len(_tokens(item["text"]))))
            if q and q in text:
                score = 1.0
            spans = []
            for w in ([q] if q in text else covered):
                start = text.find(w)
                while start != -1:
                    spans.append([start, start + len(w)])
                    start = text.find(w, start + len(w))
            results.append({"entry": self._view(item), "score": round(min(score, 1.0), 3), "highlights": sorted(spans)})
        results.sort(key=lambda r: -r["score"])
        return results[:k]

    # ------------------------------------------------------------ the Q&A bank

    persona: str | None = None  # (a per-call view, see for_persona: None = the default persona)

    def for_persona(self, persona_id: str | None) -> "ObjectionLibrary":
        """A view of this library for one call: the same rows (shared, so edits show), but only the replies that are shared or written for this persona are used."""
        import copy as _copy

        from voice_agent.personas import load_persona  # noqa: PLC0415

        view = _copy.copy(self)
        view.persona = persona_id
        try:
            view.gender = load_persona(persona_id).gender  # the {g:F|M} slots of a row are put in this persona's grammar when it is spoken
        except KeyError:
            view.gender = "female"
        return view

    gender: str = "female"

    def _spoken(self, text: str) -> str:
        return render_slots(text, self.gender)

    def _tag_for(self, type_: str, kind: str, major: int) -> int | None:
        """Which script version's rows a type and kind use for a script of this major version: its own if it has any, else the highest earlier
        one (script 3 shares script 2's rebuttals until it has some of its own). None: no tagged rows at all."""
        tags = {int(i["script"]) for i in self._items if i["type"] == type_ and i["kind"] == kind and i["status"] == "approved"
                and str(i.get("script", "")).isdigit() and int(i["script"]) <= major}
        return max(tags) if tags else None

    def _applies(self, item: dict, major: int) -> bool:
        """Does this row belong to the script whose major version is `major`? A row tagged `script: N` is used by the script of major N, or by a
        later one that has no rows of its own for that type and kind. An untagged rebuttal, reassurance or answer that came from the seed (an
        older deployment's, before tags existed) yields to any tagged row of the same type and kind; everything else untagged (the examples,
        and anything written in the console) applies to every version."""
        if item.get("persona") is not None and item["kind"] in ("rebuttal", "reassure") and item["persona"] != (self.persona or "pari"):
            return False  # a reply written for one persona (its grammar) is not said by another; no persona = shared, gender-neutral
        tag = item.get("script")
        if tag is not None:
            return str(tag).isdigit() and int(tag) == self._tag_for(item["type"], item["kind"], major)
        if item["created_by"] == "seed" and item["kind"] in ("rebuttal", "reassure"):
            return self._tag_for(item["type"], item["kind"], major) is None
        return True

    def _answers(self, major: int = 1) -> dict[str, dict]:
        """{topic: {answer_text, defer}} for the Q&A topics that have an approved answer (for the script's major version)."""
        out: dict[str, dict] = {}
        for i in self._items:
            if self._category(i["type"]) == "question" and i["kind"] == "rebuttal" and i["status"] == "approved" and self._applies(i, major):
                out.setdefault(i["type"], {"answer_text": self._spoken(i["text"]), "defer": bool(i.get("defer"))})
        return out

    def match_question(self, text: str, exclude: Collection[str] = (), major: int = 1, min_shared: int = 1) -> dict | None:
        """The Q&A topic `text` is asking about, as {answer_id (the topic), answer_text, defer, score}, or None (never one of `exclude`; `min_shared`: how many content words the
        question must share with the way a topic is asked, 2 to stop one product word picking the wrong topic). Only topics with an
        approved answer count. Words are weighted by how rare they are in the bank, so "net metering" counts for more than "क्या"."""
        answers = self._answers(major)
        questions = [i for i in self._items if i["kind"] == "example" and i["status"] == "approved" and i["type"] in answers
                     and i["type"] not in exclude]
        words = _qtokens(text)
        if not questions or not words:
            return None
        df: dict[str, int] = {}
        for item in questions:
            for w in _qtokens(item["text"]):
                df[w] = df.get(w, 0) + 1
        n = len(questions)

        def weight(w: str) -> float:
            if w in _STOP:
                return 0.3
            return math.log((n + 1) / (df[w] + 0.5)) if w in df else 1.0  # a word the bank never uses is not the topic

        wq = sum(weight(w) ** 2 for w in words)
        best, best_score = None, 0.0
        for item in questions:
            other = _qtokens(item["text"])
            shared = words & other
            key = [w for w in shared if w not in _STOP and df[w] <= max(2, n / QUESTION_KEY_DF)]
            if not key or (len(key) == 1 and len([w for w in words if w not in _STOP]) >= 5):
                continue  # only filler words in common, or one word of a long remark
            if min_shared > 1 and len([w for w in shared if w not in _STOP]) < min_shared:
                continue
            score = sum(weight(w) ** 2 for w in shared) / math.sqrt(wq * sum(weight(w) ** 2 for w in other))
            if score > best_score:
                best, best_score = item, score
        if best is None or best_score < QUESTION_MIN_SCORE:
            return None
        return {"answer_id": best["type"], **answers[best["type"]], "score": round(best_score, 3)}

    def bank_hashes(self) -> dict[str, str]:
        """A short hash of the approved entries of the Q&A bank and of the objections + intents, to tell which bank a call ran on."""
        from voice_agent.script_version import digest

        rows: dict[str, list] = {"questions": [], "objections": []}
        for i in self._items:
            if i["status"] == "approved":
                rows["questions" if self._category(i["type"]) == "question" else "objections"].append(
                    [i["type"], i["kind"], i["text"], bool(i.get("defer")), sorted(i["flows"])])
        return {k: digest(sorted(v)) for k, v in rows.items()}

    def qa_answer(self, topic: str, major: int = 1) -> dict | None:
        """{answer_text, defer} for a topic of the bank (as the script of this major version says it), or None."""
        return self._answers(major).get(topic)

    def question_index(self, major: int = 1) -> dict[str, str]:
        """{topic: a description} of the bank's answered topics, for the interpreter's list of known questions."""
        answers = self._answers(major)
        index: dict[str, str] = {}
        for item in self._items:
            if item["kind"] == "example" and item["status"] == "approved" and item["type"] in answers:
                index.setdefault(item["type"], f"{item['type']}: {item['text']}")
        return index

    def pick(self, type: str, kind: str, flow: str = "lead_qualification", major: int = 1) -> str | None:
        """An approved rebuttal/reassure text for this flow and script version, or None (the controller then uses its built-in line)."""
        found = [i["text"] for i in self._items if i["type"] == type and i["kind"] == kind and i["status"] == "approved"
                 and ("all" in i["flows"] or flow in i["flows"]) and self._applies(i, major)]
        return self._spoken(self._rng.choice(found)) if found else None

    # ------------------------------------------------------------ changing

    def add(self, type, kind, text, flows=None, status="approved", created_by="console", defer=False, **extra) -> dict:
        """`extra`: what a suggestion from a real call carries (reason, call_id, turn_index, context)."""
        flows = ["all"] if flows is None else flows
        entry = self._entry(type, kind, text, flows, status, created_by, defer)
        entry.update({k: v for k, v in extra.items() if v is not None})
        if any(i["type"] == type and i["kind"] == kind and normalize(i["text"]) == normalize(entry["text"]) for i in self._items):
            raise DuplicateError("duplicate: this entry already exists")
        self._items.append(entry)
        self._changed("add", entry["id"], None, entry)
        return self._view(entry)

    def update(self, entry_id: str, text=None, flows=None, status=None, type=None, kind=None, by="console", extra: dict | None = None) -> dict:
        """Change an entry. `type` moves it to another objection type, an intent type or an existing Q&A topic (or the "questions" inbox);
        `kind` changes what sort of entry it is (a look-alike that turns out to be a real example). `by` is who did it, for the audit log."""
        entry = next((i for i in self._items if i["id"] == entry_id), None)
        if entry is None:
            raise KeyError(entry_id)
        before = dict(entry)
        if type is not None and type != entry["type"] and type not in TYPES and type not in INTENT_TYPES and type != "questions" \
                and type not in self.topics():
            raise InvalidType(f"unknown type {type!r}: use an objection type or an existing question topic")
        type = entry["type"] if type is None else type
        kind = entry["kind"] if kind is None else kind
        new = self._entry(type, kind, entry["text"] if text is None else text,
                          entry["flows"] if flows is None else flows, entry["status"] if status is None else status, entry["created_by"],
                          entry.get("defer", False))
        duplicate = next((i for i in self._items if i is not entry and i["type"] == type and i["kind"] == kind
                          and normalize(i["text"]) == normalize(new["text"])), None)
        if duplicate is not None:
            if entry["status"] == "suggested" and duplicate["status"] == "approved" and (type != entry["type"] or kind != entry["kind"]):
                # a suggestion re-typed into something already known: the lesson is learned, so the suggestion is closed, not refused
                name = LABELS.get(type) or type.replace("_", " ")
                entry.update(status="rejected", reason=f"Already known as {name} ({duplicate['id']})", updated_at=_now())
                self._changed("update", entry_id, before, entry, by)
                return {**self._view(entry), "merged_into": duplicate["id"]}
            raise DuplicateError("duplicate: this entry already exists")
        if (type != entry["type"] or kind != entry["kind"]) and "effect" in entry:
            entry["effect"] = effect_for(type, kind)  # approving now does something else
        entry.update(type=type, kind=kind, text=new["text"], flows=new["flows"], status=new["status"], updated_at=new["updated_at"])
        for key, value in (extra or {}).items():  # e.g. original_text: what the person wrote before it was put in the bot's words
            if value is None:
                entry.pop(key, None)
            else:
                entry[key] = value
        self._changed("update", entry_id, before, entry, by)
        return self._view(entry)

    def delete(self, entry_id: str) -> bool:
        entry = next((i for i in self._items if i["id"] == entry_id), None)
        if entry is None:
            return False
        self._items.remove(entry)
        self._changed("delete", entry_id, entry, None)
        return True

    # ------------------------------------------------------------ internals

    def _explain_suggestions(self) -> None:
        """Suggestions from real calls made before they said what they were: fill in what the bot thought (`detected`), what the review
        found (`finding`) and what approving does (`effect`), from the stored call. Only what is missing is filled, so it runs once."""
        todo = [i for i in self._items if i["created_by"] == "real_call" and not all(k in i for k in ("detected", "finding", "effect"))]
        if not todo:
            return
        from voice_agent import learning  # (it imports this module)
        from voice_agent.store import CallStore

        store, labels = CallStore(self.dir), {}
        for item in todo:
            before = dict(item)
            call = item.get("call_id")
            if call not in labels:
                try:
                    labels[call] = learning.labels_for(store.load(call))
                except (FileNotFoundError, ValueError, TypeError):
                    labels[call] = {}
            detected = labels[call].get(item.get("turn_index"), "nothing")
            item.setdefault("detected", detected)
            if "finding" not in item:
                if item["kind"] == "negative":
                    item["finding"] = "false_alarm"
                elif self._category(item["type"]) == "question":
                    item["finding"] = "unanswered_question"
                else:
                    item["finding"] = "mislabeled" if detected in TYPES and detected != item["type"] else "missed"
            item.setdefault("effect", effect_for(item["type"], item["kind"]))
            self._audit("migrate", item["id"], before, item)
        self._save()

    def _seed(self) -> None:
        """Add the seed rows this deployment has not had yet. Each row is applied once (recorded in objections_seeded.json), so a
        deleted entry stays deleted, an edited one is never overwritten, and a row whose text is already in the library (an older
        file) is not duplicated."""
        rows: list[dict] = []
        for path in [self.seed_path, *self.extra_seed_paths]:  # a script version's own rebuttals sit in an extra file, tagged `script: N`
            if path and Path(path).exists():
                rows += yaml.safe_load(Path(path).read_text(encoding="utf-8")) or []
        for path in [self.questions_seed_path, *self.extra_questions_paths]:  # the Q&A bank: one row per way of asking
            if path and Path(path).exists():
                for e in yaml.safe_load(Path(path).read_text(encoding="utf-8")) or []:
                    rows += [{"type": e["id"], "kind": "example", "text": q} for q in e["questions"]]
                    rows.append({"type": e["id"], "kind": "rebuttal", "text": e["answer"], "defer": e.get("defer", False), "script": e.get("script")})
        done = self.backend.load_seeded()
        added = []
        for row in rows:
            key = f"{row['type']}:{row['kind']}:{hashlib.sha1(normalize(row['text']).encode()).hexdigest()[:12]}"
            if row.get("script") not in (None, 1, "1"):
                key += f":script{row['script']}"  # the same words as a row of the first script are still a row of their own
            if key in done:
                continue
            done.add(key)
            tag = None if row.get("script") is None else str(row["script"])
            if any(i["type"] == row["type"] and i["kind"] == row["kind"] and normalize(i["text"]) == normalize(row["text"])
                   and (i.get("script") == tag or row["kind"] not in ("rebuttal", "reassure"))  # the same words for another script version is its own row
                   for i in self._items):
                continue
            try:
                entry = self._entry(row["type"], row["kind"], row["text"], row.get("flows") or ["all"], row.get("status", "approved"), "seed",
                                    row.get("defer", False))
                if row.get("script") is not None:
                    entry["script"] = str(row["script"])  # the script major version this row belongs to (see _applies)
            except ValueError as exc:  # a seed row that breaks the rules is skipped, never a failed start
                log.warning("objections seed row skipped (%s): %r", exc, row.get("text"))
                continue
            self._items.append(entry)
            added.append(entry)
        if added or not self.backend.exists():
            self._save()
        if done:
            self.backend.save_seeded(done)
        for entry in added:
            self._audit("seed", entry["id"], None, entry)

    @staticmethod
    def _entry(type, kind, text, flows, status, created_by, defer=False) -> dict:
        if kind not in KINDS:
            raise ValueError(f"unknown kind {kind!r}")
        if type not in TYPES and type not in INTENT_TYPES and not (isinstance(type, str) and TOPIC.fullmatch(type)):
            raise ValueError(f"unknown type {type!r}")
        if status not in STATUSES:
            raise ValueError(f"unknown status {status!r}")
        text = (text or "").strip()
        if not text or len(text) > MAX_TEXT:
            raise ValueError(f"text must be 1-{MAX_TEXT} characters")
        if not flows or not all(isinstance(f, str) and f for f in flows):
            raise ValueError("flows must be a non-empty list")
        if kind in SPOKEN and (reason := claims_check(text)):
            raise ClaimError(reason)
        if has_slots(text) and (bad := slot_problems(text)):
            raise ValueError("; ".join(bad))
        entry = {"id": uuid.uuid4().hex[:12], "type": type, "flows": list(flows), "kind": kind, "text": text, "status": status,
                 "created_by": created_by, "updated_at": _now()}
        if defer:
            entry["defer"] = True  # a Q&A answer that only defers to the expert
        return entry

    def _changed(self, action: str, entry_id: str, before, after, by: str | None = None) -> None:
        self._save()
        self.apply_to_parsers()
        self._audit(action, entry_id, before, after, by)

    def _audit(self, action: str, entry_id: str, before, after, by: str | None = None) -> None:
        self.backend.audit({"at": _now(), "action": action, "id": entry_id, "by": by, "before": before, "after": dict(after) if after else None})

    def reviewed(self) -> list[dict]:
        """The suggestions that were decided (approved or rejected), newest first, each with `decision`, `reviewed_by` and `reviewed_at`
        from the audit log. A decision that was undone (back to suggested) is not listed."""
        last: dict[str, dict] = {}
        for position, logged in enumerate(self.backend.read_audit()):
            row = {**logged, "position": position}
            before, after = row.get("before") or {}, row.get("after") or {}
            if row["action"] == "update" and before.get("status") == "suggested" and after.get("status") in ("approved", "rejected"):
                last[row["id"]] = row
            elif row["action"] == "update" and after.get("status") == "suggested":
                last.pop(row["id"], None)  # undone
        out = []
        for entry_id, row in last.items():
            entry = self.get(entry_id)
            if entry and entry["status"] in ("approved", "rejected"):
                out.append({**entry, "decision": entry["status"], "reviewed_by": row.get("by"), "reviewed_at": row["at"], "_position": row["position"]})
        out.sort(key=lambda e: (e["reviewed_at"], e["_position"]), reverse=True)  # (the audit order breaks a tie inside one second)
        for e in out:
            del e["_position"]
        return out

    def _save(self) -> None:
        self.backend.save(self._items)

    def apply_to_parsers(self) -> None:
        approved = [i for i in self._items if i["status"] == "approved"]  # (the Q&A topics are not read by the parsers)
        objections = [i for i in approved if i["type"] in TYPES]
        intents = [i for i in approved if i["type"] in INTENT_TYPES]
        parsers.set_library_examples([(i["type"], i["text"]) for i in objections if i["kind"] == "example"],
                                     [(i["type"], i["text"]) for i in objections if i["kind"] == "negative"],
                                     [(i["type"], i["text"]) for i in intents if i["kind"] == "example"],
                                     [(i["type"], i["text"]) for i in intents if i["kind"] == "negative"])


def bank_paths(kind: str) -> list[Path]:
    """The per-script bank files that exist (content/v2/, v3/, v4/ ... objections.yaml or questions.yaml), oldest script first: their rows are tagged
    `script: N` and seeded next to the packaged ones."""
    from voice_agent.lines import content_file

    root = content_file("objections.yaml").parent
    return sorted((p for p in root.glob(f"v[0-9]*/{kind}.yaml")), key=lambda p: int(re.sub(r"\D", "", p.parent.name) or 0))


def open_library(settings, url: str | None = None, schema: str | None = None) -> ObjectionLibrary:
    """The library for this deployment, seeded from content/objections.yaml on first start. With DATABASE_URL (or `url`) its rows live in Postgres
    next to the script versions, imported once from DATA_DIR/objections.json, which then stays as a read-only backup; without, that JSON file is the
    library. (A test run never takes the database from the environment: only an explicit `url`.)"""
    from voice_agent.lines import content_file

    if url is None and "PYTEST_CURRENT_TEST" not in os.environ:
        url = os.environ.get("DATABASE_URL")
    backend = PgBackend(url, schema=schema, import_dir=Path(settings.data_dir)) if url else None
    return ObjectionLibrary(settings.data_dir, seed_path=content_file("objections.yaml"), questions_seed_path=content_file("questions.yaml"),
                            extra_seed_paths=bank_paths("objections"), extra_questions_paths=bank_paths("questions"), backend=backend)
