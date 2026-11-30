"""The Mongo call importer, with a fake Mongo (reads only) and, where DATABASE_URL is set, a throwaway Postgres schema."""
import re
from pathlib import Path

import pytest

from voice_agent.db import migrate
from voice_agent.ingest import mongo_calls as mc
from voice_agent.ingest.readonly import ReadOnlyDB


# ---------------------------------------------------------------- speakers and scrubbing

@pytest.mark.parametrize("label, role, speaker, name", [
    ("Agent", "agent", "Agent", None), ("Customer", "customer", "Customer", None),
    ("Nitesh (Agent)", "agent", "Agent", "Nitesh"), ("Mahendra (Customer)", "customer", "Customer", "Mahendra"),
    ("customer", "customer", "Customer", None),
    ("Speaker 1", "other", "Speaker 1", None), ("SPEAKER_01", "other", "SPEAKER_01", None), ("Automated Voice", "other", "Automated Voice", None),
    ("Unknown", "other", "Unknown", None), ("Rahul Verma", "other", "Other", None), (None, "other", "Other", None), ("", "other", "Other", None)])
def test_speaker_labels_become_a_role_and_a_name_free_speaker(label, role, speaker, name):
    assert mc.speaker_info(label) == (role, speaker, name)


@pytest.mark.parametrize("text, terms, expected", [
    ("call me on 9876543210 please", [], "call me on [number] please"),
    ("mera number 98765 43210 hai", [], "mera number [number] hai"),
    ("pin 411-045 hai", [], "pin [number] hai"),
    ("bill 3000 aata hai", [], "bill 3000 aata hai"),               # four digits are not a run of five
    ("mail rahul.k@example.com par", [], "mail [email] par"),
    ("mera id rahul@gmail dot com hai", [], "mera id [email] hai"),
    ("Namaste Suresh ji, Suresh Patil bol rahe hain?", ["Suresh Patil", "Suresh", "Patil"], "Namaste [name] ji, [name] bol rahe hain?"),
    ("सुरेश जी नमस्ते", ["सुरेश"], "[name] जी नमस्ते"),
    ("Sureshkumar ji", ["Suresh"], "Sureshkumar ji"),                # whole words only
    ("९८७६५४३२१०", [], "[number]"),                                 # Devanagari digits too
    (None, [], None)])
def test_scrub(text, terms, expected):
    assert mc.scrub(text, terms) == expected


# ---------------------------------------------------------------- shaping one call

def doc(call_id="C1", turns=None, **extra):
    turns = turns if turns is not None else [
        {"start_time": 0.0, "end_time": 2.0, "speaker": "Neha (Agent)", "transcript": "Namaste Rajesh ji, main Neha SolarSquare se",
         "transcript_english": "Hello Rajesh, I am Neha from SolarSquare", "sentiment": "neutral"},
        {"start_time": 2.5, "end_time": 4.0, "speaker": "Rajesh Kumar (Customer)", "transcript": "mera number 9876543210 hai, bill bahut aata hai",
         "transcript_english": "my number is 9876543210, the bill is high", "sentiment": "negative"},
        {"start_time": 4.5, "end_time": 5.0, "speaker": "Speaker 1", "transcript": "", "transcript_english": "", "sentiment": None},
        {"start_time": 5.5, "end_time": 6.0, "speaker": "Automated Voice", "transcript": "please hold", "transcript_english": "please hold"}]
    return {"call_id": call_id, "lead_id": "LUP1", "transcription": turns, "Talk_Ratio": 0.4, "agent_tone": "warm",
            "call_type": {"classification": "FRESH_CALL", "confidence_score": 0.9}, **extra}


ROW = {"call_id": "C1", "lead_id": "LUP1", "s3_uri": "s3://b/LUP1/x.mp3", "has_transcript": "yes", "lead_classification": "Hot",
       "lead_score_%": 92.86, "qa_completeness_%": 85.7, "pitch_sop_score_%": 71.2, "stage": "Call Later", "audio_duration_s": 300.5,
       "customer_name": "Rajesh Kumar", "SC": "Neha Gupta", "lead_source": "Digital Marketing", "onSpot": False,
       "QA: Roof Accessibility": "Yes", "lead_summary": "Rajesh Kumar wants solar, call 9876543210", "source_collection": "transcription_LRM_v1"}


def test_shape_keeps_original_indexes_roles_and_no_pii_in_text():
    call, turns = mc.shape(doc(), ROW, "transcription_LRM_v1")
    assert call["call_id"] == "C1" and call["lead_classification"] == "Hot" and call["lead_score"] == 92.86
    assert call["pitch_sop_score"] == 71.2 and call["duration_s"] == 300.5 and call["call_type"] == "FRESH_CALL"
    assert call["source"] == "transcription_LRM_v1"
    assert [(t["idx"], t["role"], t["speaker"]) for t in turns] == [(0, "agent", "Agent"), (1, "customer", "Customer"), (3, "other", "Automated Voice")]
    blob = " ".join(f"{t['text']} {t['text_en']} {t['speaker']}" for t in turns)
    assert not re.search(r"\d{5,}", blob) and "Rajesh" not in blob and "Neha" not in blob and "@" not in blob
    assert turns[1]["text"] == "mera number [number] hai, bill bahut aata hai"
    assert turns[0]["text"] == "Namaste [name] ji, main [name] SolarSquare se"        # the sheet's customer, the speaker label's agent
    assert call["meta"]["customer_name"] == "Rajesh Kumar"                              # the name is kept in meta only
    assert "9876543210" not in call["meta"]["lead_summary"] and "Rajesh" not in call["meta"]["lead_summary"]
    assert call["meta"]["QA: Roof Accessibility"] == "Yes" and call["meta"]["talk_ratio"] == 0.4


def test_shape_skips_a_call_with_no_usable_turns():
    assert mc.shape(doc(turns=[{"speaker": "Agent", "transcript": ""}]), ROW, "transcription_LRM_v1") is None
    assert mc.shape(doc(turns=None, transcription=None) | {"transcription": None}, ROW, "transcription_LRM_v1") is None


# ---------------------------------------------------------------- reading from Mongo: reads only

class RecordingCollection:
    def __init__(self, docs, log):
        self.docs, self.log = docs, log

    def find(self, flt, projection=None, **kw):
        self.log.append("find")
        wanted = set(flt["call_id"]["$in"])
        return iter([d for d in self.docs if d["call_id"] in wanted])

    def find_one(self, *a, **k):
        self.log.append("find_one")

    def count_documents(self, *a, **k):
        self.log.append("count_documents")
        return len(self.docs)

    def __getattr__(self, name):  # any other method would be a write, an index or an admin call
        self.log.append(name)
        raise AssertionError(f"the importer called {name}")


class FakeMongo:
    def __init__(self, v1, v2=()):
        self.log, self.colls = [], {"transcription_LRM_v1": list(v1), "transcription_LRM_v2": list(v2)}

    def __getitem__(self, name):
        return RecordingCollection(self.colls.get(name, []), self.log)

    def list_collection_names(self):
        return list(self.colls)


def rows(*ids, yes=True):
    return [{**ROW, "call_id": i, "has_transcript": "yes" if yes else "no"} for i in ids]


def test_the_importer_only_reads_from_mongo():
    mongo = FakeMongo([doc("C1"), doc("C2")])
    mc.import_calls(rows("C1", "C2"), ReadOnlyDB(mongo), conn=None)
    assert mongo.log and set(mongo.log) <= {"find", "find_one", "count_documents"}


def test_the_importer_source_names_no_write_index_or_drop_method():
    text = (Path(mc.__file__).parent / "mongo_calls.py").read_text(encoding="utf-8")
    for name in ("insert_one", "insert_many", "update_one", "update_many", "replace_one", "delete_one", "delete_many", "drop", "create_index",
                 "drop_index", "bulk_write", "find_one_and", "aggregate", "rename", "MongoClient"):
        assert name not in text, name


def test_counts_for_a_dry_run_and_no_database_is_touched():
    mongo = FakeMongo([doc("C1"), doc("C2")], v2=[doc("C3")])
    sheet = rows("C1", "C2", "C3", "C4") + rows("C5", yes=False)
    counts = mc.import_calls(sheet, ReadOnlyDB(mongo), conn=None, dry_run=True)
    assert counts["sheet_rows"] == 5 and counts["skipped_no_transcript"] == 1 and counts["wanted"] == 4
    assert counts["found"] == 3 and counts["missing"] == 1 and counts["imported"] == 3 and counts["dry_run"] is True
    assert counts["turns"] == 9 and counts["by_role"] == {"agent": 3, "customer": 3, "other": 3}
    assert counts["speaker_labels"]["Agent"] == 3


def test_limit_caps_the_calls():
    counts = mc.import_calls(rows("C1", "C2", "C3"), ReadOnlyDB(FakeMongo([doc("C1"), doc("C2"), doc("C3")])), conn=None, dry_run=True, limit=2)
    assert counts["wanted"] == 2 and counts["imported"] == 2


# ---------------------------------------------------------------- Postgres

def test_import_is_an_idempotent_upsert(pg):
    migrate.run(pg)
    mongo = ReadOnlyDB(FakeMongo([doc("C1"), doc("C2")]))
    first = mc.import_calls(rows("C1", "C2"), mongo, conn=pg)
    assert first["imported"] == 2
    count = lambda t: pg.execute(f"select count(*) from {t}").fetchone()[0]  # noqa: E731
    assert (count("source_calls"), count("call_turns")) == (2, 6)
    pg.execute("insert into turn_labels (call_id, idx, label, label_kind, source) values ('C1', 1, 'price', 'objection', 'llm')")
    changed = doc("C1", turns=doc()["transcription"][:2])                       # the call lost a turn upstream
    mc.import_calls(rows("C1", "C2"), ReadOnlyDB(FakeMongo([changed, doc("C2")])), conn=pg)
    assert (count("source_calls"), count("call_turns")) == (2, 5)               # same calls, the vanished turn removed, nothing duplicated
    assert count("turn_labels") == 1                                            # a re-import keeps the labels
    row = pg.execute("select lead_classification, lead_score, meta->>'customer_name', imported_at is not null from source_calls where call_id='C1'").fetchone()
    assert (row[0], float(row[1]), row[2], row[3]) == ("Hot", 92.86, "Rajesh Kumar", True)
    assert pg.execute("select role, text from call_turns where call_id='C1' and idx=1").fetchone() == ("customer", "mera number [number] hai, bill bahut aata hai")


def test_common_words_are_the_ones_found_in_many_calls():
    docs = {f"C{i}": ("x", {"transcription": [{"transcript": f"Aap kaise hain {'Ankit' if i == 0 else ''}"}]}) for i in range(10)}
    common = mc.common_words(docs)
    assert {"aap", "kaise", "hain"} <= common and "ankit" not in common


def test_shape_does_not_mask_a_common_word_next_to_a_name():
    turns = [{"speaker": "Agent", "transcript": "Aap Rajesh ji se baat"}]
    _, out = mc.shape({"call_id": "C", "transcription": turns}, {"call_id": "C", "customer_name": "Rajesh"}, "x", common=frozenset({"aap"}))
    assert out[0]["text"] == "Aap [name] ji se baat"


# ---------------------------------------------------------------- query mode (other collections)

class QueryCollection:
    """find() returns the stored documents whose transcription has text, whatever the filter (the real filter is Mongo's job)."""

    def __init__(self, docs, log, name):
        self.docs, self.log, self.name = docs, log, name

    def find(self, flt, projection=None, **kw):
        self.log.append(("find", self.name, flt))
        return iter([d for d in self.docs if d.get("transcription")])

    def count_documents(self, *a, **k):
        self.log.append(("count_documents", self.name))
        return len(self.docs)

    def __getattr__(self, name):
        raise AssertionError(f"the importer called {name}")


class QueryMongo:
    def __init__(self, colls):
        self.colls, self.log = colls, []

    def __getitem__(self, name):
        return QueryCollection(self.colls.get(name, []), self.log, name)

    def list_collection_names(self):
        return list(self.colls)


def qdoc(call_id=None, ctype=None, filename=None, **extra):
    base = doc(call_id or "x")
    base.pop("call_id")
    d = {**base, "Customer Name": "Rajesh Kumar", "SC": "Neha Gupta", "stage": "Call Later", "audio_duration": 120.0,
         "final_lead_score": {"classification": "Cold", "score_percentage": 40.0}, "pitch_sop_final_score": {"score_percentage": 55.0}, **extra}
    d.pop("call_type")
    if call_id:
        d["call_id"] = call_id
    if ctype:
        d["call_type"] = {"classification": ctype}
    if filename:
        d["audio_filename"] = filename
    return d


def qmongo():
    return QueryMongo({
        "transcription_LRM_v1": [qdoc("DIAaa", "FRESH_CALL"), qdoc("DIAbb", "FOLLOWUP_CALL"), qdoc("DIAempty", turns=[]) | {"transcription": []}],
        "transcription_v3": [qdoc("DIAcc"), qdoc("DIAaa")],                                        # DIAaa is also in LRM v1
        "transcription_metadata": [qdoc(filename="DIAbb.mp3"), qdoc(filename="rup1234_Aman Jha.mp3"), qdoc(filename="DIAdd.mp3")]})


def test_query_mode_dedupes_across_collections_and_counts_by_collection_and_type():
    counts = mc.import_query(ReadOnlyDB(qmongo()), conn=None, dry_run=True,
                             collections=("transcription_LRM_v1", "transcription_v3", "transcription_metadata"))
    assert counts["imported"] == 5 and counts["duplicates"] == 2                                       # DIAaa again in v3, DIAbb again in metadata
    assert counts["by_collection"] == {"transcription_LRM_v1": 2, "transcription_v3": 1, "transcription_metadata": 2}
    assert counts["by_type"] == {"FRESH_CALL": 1, "FOLLOWUP_CALL": 1, "untyped": 3}
    assert counts["customer_turns"] == 5 and counts["dry_run"] is True


def test_query_mode_passes_the_query_and_only_reads():
    mongo = qmongo()
    mc.import_query(ReadOnlyDB(mongo), conn=None, dry_run=True, collections=("transcription_LRM_v1",), query={"stage": "Call Later"})
    finds = [e for e in mongo.log if e[0] == "find"]
    assert finds and finds[0][2]["stage"] == "Call Later" and "transcription.0.transcript" in finds[0][2]
    assert {e[0] for e in mongo.log} <= {"find", "count_documents"}
    with pytest.raises(ValueError):
        mc.import_query(ReadOnlyDB(mongo), conn=None, dry_run=True, collections=("x",), query={"$where": "sleep(10)"})


def test_a_filename_with_a_persons_name_never_becomes_the_call_id():
    assert mc.call_id_of({"audio_filename": "DIAdd.mp3"}) == "DIAdd"
    hashed = mc.call_id_of({"audio_filename": "rup1234_Aman Jha.mp3"})
    assert hashed.startswith("md-") and "Aman" not in hashed and "rup1234" not in hashed
    assert mc.call_id_of({"call_id": "C9"}) == "C9" and mc.call_id_of({}) is None


def test_query_mode_imports_into_postgres_and_skips_calls_already_there(pg):
    migrate.run(pg)
    pg.execute("insert into source_calls (call_id, source) values ('DIAaa', 'transcription_LRM_v1')")   # imported earlier (from the sheet)
    counts = mc.import_query(ReadOnlyDB(qmongo()), conn=pg, collections=("transcription_LRM_v1", "transcription_v3", "transcription_metadata"))
    assert counts["already_imported"] == 1 and counts["imported"] == 4
    again = mc.import_query(ReadOnlyDB(qmongo()), conn=pg, collections=("transcription_LRM_v1", "transcription_v3", "transcription_metadata"))
    assert again["imported"] == 0 and again["already_imported"] == 5
    row = pg.execute("select source, call_type, lead_classification, stage, meta->>'customer_name' from source_calls where call_id='DIAbb'").fetchone()
    assert row == ("transcription_LRM_v1", "FOLLOWUP_CALL", "Cold", "Call Later", "Rajesh Kumar")
    assert pg.execute("select count(*) from source_calls where call_id like 'md-%'").fetchone()[0] == 1
    assert pg.execute("select count(*) from call_turns where text ~ 'Rajesh'").fetchone()[0] == 0
