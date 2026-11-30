"""Import real tele-calling calls from MongoDB (read-only) into the Postgres training corpus.

    python -m voice_agent.ingest.mongo_calls --sheet <xlsx> [--limit N] [--dry-run]

The sheet (git-ignored, real customer data) lists the calls (call_id, lead and quality columns); the transcripts come from Mongo's
transcription_LRM_v1 / _v2 collections, matched on call_id. Calls without a transcript in the sheet are skipped. Idempotent: an upsert keyed on
call_id (turns on call_id + idx), so a re-run changes nothing and keeps the labels.

PII: turn text (both languages), the lead summary and the QA answers are scrubbed (digit runs of 5+, emails, the customer's / caller's names).
The customer's name is kept only in source_calls.meta; speaker labels lose the names ("Nitesh (Agent)" -> "Agent").
"""
import argparse
import hashlib
import json
import os
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import date, datetime

from voice_agent.ingest.mask import mask_addresses, mask_spoken_numbers
from voice_agent.ingest.names import NameMatcher, introduced, mask_adjacent, scrub_introductions, scrub_titles

COLLECTIONS = ("transcription_LRM_v1", "transcription_LRM_v2")
CHUNK = 25
PROJECTION = {"call_id": 1, "lead_id": 1, "transcription": 1, "Talk_Ratio": 1, "agent_tone": 1, "call_type": 1, "stage": 1, "audio_duration": 1, "_id": 0}

_WORD = r"[\wऀ-ॿ]"
_EMAIL = re.compile(r"[\w.+-]*@[\w.-]*(?:\s+dot\s+\w+)*", re.I)  # also a spoken one: "name@gmail dot com"
_DIGITS = re.compile(r"(?<!\d)\d(?:[ -]?\d){4,}(?!\d)")  # five or more digits, allowing single spaces or hyphens between them (phone numbers, pincodes)
_ROLE = re.compile(r"^\s*(?:(?P<name>.+?)\s*\()?\s*(?P<role>agent|customer)\s*\)?\s*$", re.I)
_GENERIC = re.compile(r"^(speaker[ _-]?\w+|unknown|automated.*)$", re.I)


def speaker_info(label) -> tuple[str, str, str | None]:
    """(role, name-free speaker, name) of a transcript's speaker label: "Nitesh (Agent)" -> (agent, "Agent", "Nitesh")."""
    text = str(label or "").strip()
    m = _ROLE.match(text)
    if m:
        role = m["role"].lower()
        return role, role.capitalize(), (m["name"] or "").strip() or None
    if _GENERIC.match(text):
        return "other", text, None
    return "other", "Other", None


def scrub(text, terms: Iterable[str] = (), common: frozenset = frozenset()):
    """`text` without emails, digit runs of 5+ and names: the given ones (whole words, any case; in Devanagari too, by sound), and anyone who
    introduces themselves ("मेरा नाम X है", "main X bol raha hoon"), or follows a title ("Mr. X"). A possible name next to a masked one is masked too, unless it
    is in `common` (words that turn up across many calls). None stays None."""
    if text is None:
        return None
    terms = [t for t in terms if t]
    text = mask_addresses(mask_spoken_numbers(_DIGITS.sub("[number]", _EMAIL.sub("[email]", str(text)))))
    text = scrub_titles(scrub_introductions(text, common), common)
    for term in sorted({t for t in terms if len(t) >= 2}, key=len, reverse=True):
        text = re.sub(rf"(?<!{_WORD}){re.escape(term)}(?!{_WORD})", "[name]", text, flags=re.I)
    return " ".join(mask_adjacent(NameMatcher(terms).scrub(text), common).split())


def _name_terms(*names) -> set[str]:
    terms: set[str] = set()
    for name in names:
        if name and str(name).strip():
            terms.add(" ".join(str(name).split()))
            terms.update(w for w in re.split(r"[\s.,]+", str(name)) if len(w) >= 2)
    return terms


def _num(value):
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _jsonable(value):
    return value.isoformat() if isinstance(value, (datetime, date)) else value


def common_words(docs: dict) -> frozenset:
    """Words found in many different calls (7% of them, at least 3): ordinary language, not names. docs = {call_id: (collection, document)}."""
    seen: Counter = Counter()
    for _, doc in docs.values():
        words = set()
        for t in doc.get("transcription") or []:
            words.update(w.lower() for w in re.findall(rf"{_WORD}+", str((t or {}).get("transcript") or "")))
        seen.update(words)
    floor = max(3, int(0.07 * len(docs)))
    return frozenset(w for w, n in seen.items() if n >= floor)


def shape(doc: dict, row: dict, source: str, common: frozenset = frozenset()):
    """(call, turns) for a Mongo transcript document and its sheet row, or None when no turn has text. Turn idx is the position in the
    original transcript (turns without text keep their place so idx stays stable)."""
    raw = doc.get("transcription")
    raw = raw if isinstance(raw, list) else []
    labels = [speaker_info(t.get("speaker")) for t in raw if isinstance(t, dict)]
    spoken = [w for t in raw if isinstance(t, dict) for w in introduced(str(t.get("transcript") or ""))]  # people who introduced themselves in this call
    terms = _name_terms(row.get("customer_name"), row.get("SC"), *(name for _, _, name in labels), *spoken)
    turns = []
    for idx, t in enumerate(raw):
        if not isinstance(t, dict) or not str(t.get("transcript") or "").strip():
            continue
        role, speaker, _ = speaker_info(t.get("speaker"))
        turns.append({"idx": idx, "start_s": _num(t.get("start_time")), "end_s": _num(t.get("end_time")), "speaker": speaker, "role": role,
                      "text": scrub(t["transcript"], terms, common), "text_en": scrub(t.get("transcript_english"), terms, common) or None,
                      "sentiment": t.get("sentiment") if isinstance(t.get("sentiment"), str) else None})
    if not turns:
        return None
    ctype = doc.get("call_type")
    meta = {"customer_name": row.get("customer_name"), "talk_ratio": doc.get("Talk_Ratio"), "agent_tone": doc.get("agent_tone")}
    for key in ("SC", "lead_source", "onSpot", "s3_uri", "call_type_source", "fresh_call_confidence", "pincode_score_%", "processed_at_utc"):
        meta[key] = _jsonable(row.get(key))
    for key, value in row.items():
        if str(key).startswith("QA:"):
            meta[key] = scrub(value, terms, common) if isinstance(value, str) else _jsonable(value)
    meta["lead_summary"] = scrub(row.get("lead_summary"), terms, common)
    call = {"call_id": row["call_id"], "lead_id": row.get("lead_id") or doc.get("lead_id"), "source": source,
            "lead_classification": row.get("lead_classification"), "lead_score": _num(row.get("lead_score_%")),
            "qa_completeness": _num(row.get("qa_completeness_%")), "pitch_sop_score": _num(row.get("pitch_sop_score_%")),
            "stage": row.get("stage") or doc.get("stage"), "duration_s": _num(row.get("audio_duration_s")) or _num(doc.get("audio_duration")),
            "call_type": ctype.get("classification") if isinstance(ctype, dict) else None, "meta": meta}
    return call, turns


def read_sheet(path) -> list[dict]:
    import openpyxl

    ws = openpyxl.load_workbook(path, read_only=True, data_only=True)["fresh_calls"]
    rows = ws.iter_rows(values_only=True)
    header = next(rows)
    return [dict(zip(header, r)) for r in rows if r and any(v is not None for v in r)]


def fetch(db, call_ids: Sequence[str]) -> dict[str, tuple[str, dict]]:
    """{call_id: (collection, document)} from the LRM collections (v1 first), read-only."""
    found: dict[str, tuple[str, dict]] = {}
    for coll in COLLECTIONS:
        todo = [i for i in call_ids if i not in found]
        for k in range(0, len(todo), CHUNK):
            for d in db[coll].find({"call_id": {"$in": todo[k:k + CHUNK]}}, PROJECTION):
                found.setdefault(d["call_id"], (coll, d))
    return found


_CALL_COLS = ("call_id", "lead_id", "source", "lead_classification", "lead_score", "qa_completeness", "pitch_sop_score", "stage", "duration_s", "call_type")
_TURN_COLS = ("start_s", "end_s", "speaker", "role", "text", "text_en", "sentiment")


def upsert(conn, call: dict, turns: list[dict]) -> None:
    """One call and its turns, in one transaction. Turns that vanished upstream are removed (with their labels)."""
    from psycopg.types.json import Jsonb

    with conn.transaction():
        cols = ", ".join(_CALL_COLS)
        sets = ", ".join(f"{c} = EXCLUDED.{c}" for c in _CALL_COLS[1:])
        conn.execute(f"INSERT INTO source_calls ({cols}, meta) VALUES ({', '.join(['%s'] * len(_CALL_COLS))}, %s) "
                     f"ON CONFLICT (call_id) DO UPDATE SET {sets}, meta = EXCLUDED.meta",
                     [call[c] for c in _CALL_COLS] + [Jsonb(call["meta"])])
        tsets = ", ".join(f"{c} = EXCLUDED.{c}" for c in _TURN_COLS)
        with conn.cursor() as cur:
            cur.executemany(f"INSERT INTO call_turns (call_id, idx, {', '.join(_TURN_COLS)}) VALUES (%s, %s, {', '.join(['%s'] * len(_TURN_COLS))}) "
                            f"ON CONFLICT (call_id, idx) DO UPDATE SET {tsets}",
                            [[call["call_id"], t["idx"]] + [t[c] for c in _TURN_COLS] for t in turns])
        conn.execute("DELETE FROM call_turns WHERE call_id = %s AND idx <> ALL(%s)", (call["call_id"], [t["idx"] for t in turns]))


def import_calls(sheet_rows: list[dict], db, conn, *, dry_run: bool = False, limit: int | None = None) -> dict:
    """Shape (and, unless dry_run, upsert) every sheet call that has a transcript. Returns the counts."""
    wanted = [r for r in sheet_rows if str(r.get("has_transcript")).lower() == "yes"]
    counts = {"sheet_rows": len(sheet_rows), "skipped_no_transcript": len(sheet_rows) - len(wanted), "dry_run": dry_run or conn is None}
    wanted = wanted[:limit] if limit else wanted
    docs = fetch(db, [r["call_id"] for r in wanted])
    common = common_words(docs)
    counts.update(wanted=len(wanted), found=len(docs), missing=len(wanted) - len(docs), imported=0, empty=0, turns=0,
                  calls_without_both_roles=0)
    roles, labels, collections = Counter(), Counter(), Counter()
    for row in wanted:
        if row["call_id"] not in docs:
            continue
        coll, doc = docs[row["call_id"]]
        shaped = shape(doc, row, coll, common)
        if shaped is None:
            counts["empty"] += 1
            continue
        call, turns = shaped
        if not {"agent", "customer"} <= {t["role"] for t in turns}:
            counts["calls_without_both_roles"] += 1
        if not (dry_run or conn is None):
            upsert(conn, call, turns)
        counts["imported"] += 1
        counts["turns"] += len(turns)
        roles.update(t["role"] for t in turns)
        labels.update(t["speaker"] for t in turns)
        collections[coll] += 1
    counts.update(by_role=dict(roles), speaker_labels=dict(labels), by_collection=dict(collections))
    return counts


# ---------------------------------------------------------------- query mode: calls that are not in the sheet

ALL_COLLECTIONS = ("transcription_LRM_v1", "transcription_LRM_v2", "transcription_v3", "dialogiq-transcriptions", "dialogiq-transcription",
                   "transcription_SIQ_v1", "transcription_metadata")
QUERY_PROJECTION = {"_id": 0, "call_id": 1, "lead_id": 1, "transcription": 1, "audio_filename": 1, "audio_duration": 1, "stage": 1, "Customer Name": 1,
                    "SC": 1, "Lead_source": 1, "onSpot": 1, "call_type": 1, "final_lead_score": 1, "pitch_sop_final_score": 1, "overall_pitch_score": 1,
                    "Talk_Ratio": 1, "agent_tone": 1}
_HAS_TEXT = {"transcription.0.transcript": {"$exists": True}}
_FORBIDDEN = {"$where", "$function", "$accumulator"}  # server-side JavaScript


def _check_query(value) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            if k in _FORBIDDEN:
                raise ValueError(f"{k} is not allowed in a query")
            _check_query(v)
    elif isinstance(value, list):
        for v in value:
            _check_query(v)


def call_id_of(doc: dict):
    """The call's id: call_id, else the audio file's stem (transcription_metadata has no call_id). A stem that is not a plain DIA... id may hold a
    person's name, so it becomes md-<hash>."""
    if doc.get("call_id"):
        return str(doc["call_id"])
    stem = re.sub(r"\.[A-Za-z0-9]+$", "", str(doc.get("audio_filename") or "")).strip()
    if not stem:
        return None
    return stem if re.fullmatch(r"DIA[0-9a-f]+", stem) else "md-" + hashlib.sha1(stem.encode("utf-8")).hexdigest()[:16]


def row_from_doc(doc: dict, call_id: str) -> dict:
    """The sheet-row fields, from the Mongo document itself."""
    final = doc.get("final_lead_score") if isinstance(doc.get("final_lead_score"), dict) else {}
    sop = (doc.get("pitch_sop_final_score") or {}).get("score_percentage")
    if sop is None:
        sop = (doc.get("overall_pitch_score") or {}).get("final_score_percentage")
    return {"call_id": call_id, "lead_id": doc.get("lead_id"), "lead_classification": final.get("classification"), "lead_score_%": final.get("score_percentage"),
            "pitch_sop_score_%": sop, "stage": doc.get("stage"), "audio_duration_s": doc.get("audio_duration"), "customer_name": doc.get("Customer Name"),
            "SC": doc.get("SC"), "lead_source": doc.get("Lead_source"), "onSpot": doc.get("onSpot")}


def import_query(db, conn, *, collections=ALL_COLLECTIONS, query: dict | None = None, dry_run: bool = False, limit: int | None = None) -> dict:
    """Import the transcribed calls of these collections (in this order; the first copy of a call wins) that match `query`, skipping calls already
    in source_calls. Read-only on Mongo. Returns the counts. No labelling."""
    query = query or {}
    _check_query(query)
    existing = {r[0] for r in conn.execute("SELECT call_id FROM source_calls")} if conn is not None else set()
    seen: set[str] = set()
    counts = {"dry_run": dry_run or conn is None, "imported": 0, "duplicates": 0, "already_imported": 0, "no_id": 0, "empty": 0, "turns": 0, "customer_turns": 0}
    by_collection, by_type, batch = Counter(), Counter(), []
    for coll in collections:
        for d in db[coll].find({**query, **_HAS_TEXT}, QUERY_PROJECTION):
            if limit and len(batch) >= limit:
                break
            cid = call_id_of(d)
            if cid is None:
                counts["no_id"] += 1
            elif cid in seen:
                counts["duplicates"] += 1
            elif cid in existing:
                counts["already_imported"] += 1
                seen.add(cid)
            else:
                seen.add(cid)
                batch.append((coll, cid, d))
    common = common_words({cid: (coll, d) for coll, cid, d in batch})
    for coll, cid, d in batch:
        shaped = shape(d, row_from_doc(d, cid), coll, common)
        if shaped is None:
            counts["empty"] += 1
            continue
        call, turns = shaped
        if not (dry_run or conn is None):
            upsert(conn, call, turns)
        counts["imported"] += 1
        counts["turns"] += len(turns)
        counts["customer_turns"] += sum(t["role"] == "customer" for t in turns)
        by_collection[coll] += 1
        by_type[call["call_type"] or "untyped"] += 1
    counts.update(by_collection=dict(by_collection), by_type=dict(by_type))
    return counts


def main(argv=None) -> None:
    from dotenv import load_dotenv

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--sheet", help="the xlsx of calls (sheet mode)")
    ap.add_argument("--collections", help="query mode: comma-separated Mongo collections, in priority order (default: all transcript collections)")
    ap.add_argument("--query", help="query mode: a Mongo filter as JSON, e.g. '{\"call_type.classification\": \"FRESH_CALL\"}'")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    load_dotenv()
    from voice_agent.ingest.readonly import connect

    db = connect(os.environ["MONGO_URI"], os.environ["MONGO_DB"])
    conn = None
    if not args.dry_run:
        import psycopg

        conn = psycopg.connect(os.environ["DATABASE_URL"], autocommit=True)
    try:
        if args.sheet:
            counts = import_calls(read_sheet(args.sheet), db, conn, dry_run=args.dry_run, limit=args.limit)
        else:
            colls = tuple(c for c in (args.collections or "").split(",") if c) or ALL_COLLECTIONS
            counts = import_query(db, conn, collections=colls, query=json.loads(args.query) if args.query else None, dry_run=args.dry_run, limit=args.limit)
    finally:
        if conn:
            conn.close()
    for k, v in counts.items():
        print(f"{k}: {v}")
    if not args.dry_run:
        from voice_agent.ingest import call_kind, language

        with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:  # the new calls get their call_kind and language
            print("call_kind:", call_kind.apply(c))
            print("language:", language.apply(c))


if __name__ == "__main__":
    main()
