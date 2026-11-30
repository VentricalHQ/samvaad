"""Human call uploads: the store, the background job and the suggestions it makes. STT and the chat are fakes."""
import asyncio
import json

import pytest

from voice_agent import human_calls as hcs
from voice_agent.nlu import parsers
from voice_agent.objections import ObjectionLibrary
from voice_agent.speech.batch import BatchError


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


SEGMENTS = [
    {"speaker": "0", "start_s": 0.0, "end_s": 3.0, "text": "Namaste, main Rahul SolarSquare se bol raha hoon"},
    {"speaker": "1", "start_s": 5.5, "end_s": 7.0, "text": "solar bahut mehenga hota hai"},
    {"speaker": "0", "start_s": 7.5, "end_s": 12.0, "text": "Samajh sakta hoon ji, pehle free visit hota hai phir expert batate hain"},
    {"speaker": "1", "start_s": 12.5, "end_s": 14.0, "text": "net metering kya hota hai"},
    {"speaker": "0", "start_s": 14.5, "end_s": 18.0, "text": "Bijli ka meter dono taraf ginta hai ji"},
    {"speaker": "1", "start_s": 18.5, "end_s": 19.0, "text": "paisa kitna lagega"},
    {"speaker": "0", "start_s": 19.5, "end_s": 22.0, "text": "Lagbhag 2 lakh rupaye lagenge ji"},
]
ANALYSIS = {"flow": ["greeting", "objection", "questions"], "outcome": "callback", "rapport_phrases": ["Samajh sakta hoon ji"],
            "objections": [{"turn_index": 1, "type": "price", "outcome_after": "recovered"}],
            "questions": [{"turn_index": 3, "topic": "net_metering"}, {"turn_index": 5, "topic": "price_question"}]}


def fake_chat(analysis=ANALYSIS):
    def chat(messages):
        system = messages[0]["content"]
        if "which speaker" in system:
            return json.dumps({"roles": {"0": "agent", "1": "customer"}})
        if "comparisons" in system:
            return json.dumps({"comparisons": []})
        return analysis if isinstance(analysis, str) else json.dumps(analysis)

    chat.model_name = "fake"
    return chat


def make(tmp_path, segments=SEGMENTS, chat=None, transcribe=None):
    store = hcs.HumanCallStore(tmp_path)
    library = ObjectionLibrary(tmp_path)
    events = []
    cid = store.create("call.mp3", b"audio", duration_s=120.0, estimate_inr=1.5)
    job = dict(store=store, library=library, transcribe=transcribe or (lambda path: segments), chat=chat or fake_chat(),
               publish=lambda type, data: events.append((type, data)))
    return store, library, events, cid, job


# ---------------------------------------------------------------- the store

def test_create_stores_the_audio_and_a_queued_record(tmp_path):
    store = hcs.HumanCallStore(tmp_path)
    cid = store.create("My Call.MP3", b"abc", duration_s=61.5, estimate_inr=1.0)
    assert cid.startswith("hc-")
    assert store.audio_path(cid).read_bytes() == b"abc" and store.audio_path(cid).suffix == ".mp3"
    assert (tmp_path / "human_calls" / cid / "record.json").exists()
    rec = store.read(cid)
    assert rec["status"] == "queued" and rec["filename"] == "My Call.MP3" and rec["duration_s"] == 61.5


def test_ids_cannot_escape_the_folder(tmp_path):
    store = hcs.HumanCallStore(tmp_path)
    for bad in ("../x", "", "a/b", ".."):
        with pytest.raises(ValueError):
            store.read(bad)


def test_list_is_newest_first_and_skips_broken_records(tmp_path):
    store = hcs.HumanCallStore(tmp_path)
    a = store.create("a.wav", b"1", duration_s=1, estimate_inr=0)
    b = store.create("b.wav", b"1", duration_s=1, estimate_inr=0)
    (tmp_path / "human_calls" / "broken").mkdir()
    (tmp_path / "human_calls" / "broken" / "record.json").write_text("{nope")
    rows = store.list()
    assert [r["id"] for r in rows] == [b, a]
    assert set(rows[0]) >= {"id", "filename", "status", "created_at", "duration_s", "suggestions", "outcome", "error"}


def test_delete_removes_everything(tmp_path):
    store = hcs.HumanCallStore(tmp_path)
    cid = store.create("a.wav", b"1", duration_s=1, estimate_inr=0)
    assert store.delete(cid) is True
    assert not (tmp_path / "human_calls" / cid).exists()
    assert store.delete(cid) is False


def test_unfinished_calls_are_failed_on_restart(tmp_path):
    store = hcs.HumanCallStore(tmp_path)
    a = store.create("a.wav", b"1", duration_s=1, estimate_inr=0)
    b = store.create("b.wav", b"1", duration_s=1, estimate_inr=0)
    store.update(b, status="done")
    assert store.fail_unfinished() == 1
    assert store.read(a)["status"] == "failed" and "restart" in store.read(a)["error"]
    assert store.read(b)["status"] == "done"


# ---------------------------------------------------------------- the job

def test_job_runs_to_done_and_stores_the_record(tmp_path):
    store, library, events, cid, job = make(tmp_path)
    asyncio.run(hcs.run_job(cid, **job))
    rec = store.read(cid)
    assert rec["status"] == "done" and rec["error"] is None
    assert [t["speaker"] for t in rec["turns"]] == ["agent", "customer", "agent", "customer", "agent", "customer", "agent"]
    assert rec["turns"][1] == {"speaker": "customer", "text": "solar bahut mehenga hota hai", "start_s": 5.5}
    assert rec["analysis"]["outcome"] == "callback" and rec["analysis"]["objections"][0]["type"] == "price"
    assert rec["roles"] == {"0": "agent", "1": "customer"}
    assert rec["cost"]["stt_inr"] == pytest.approx(2 * 0.59) and rec["cost"]["total_inr"] > rec["cost"]["stt_inr"]
    statuses = [d["status"] for t, d in events if t == "human_call"]
    assert statuses == ["transcribing", "analysing", "done"]
    assert events[-1][1]["id"] == cid and events[-1][1]["suggestions"] == len(rec["suggestions"]) > 0


def test_suggestions_go_into_the_library(tmp_path):
    store, library, events, cid, job = make(tmp_path)
    asyncio.run(hcs.run_job(cid, **job))
    items = library.items(status="suggested", source="human_call")
    got = {(i["type"], i["kind"], i["text"]) for i in items}
    assert ("price", "example", "solar bahut mehenga hota hai") in got                       # the customer's phrasing
    assert ("price", "rebuttal", "Samajh sakta hoon ji, pehle free visit hota hai phir expert batate hain") in got
    assert ("net_metering", "rebuttal", "Bijli ka meter dono taraf ginta hai ji") in got      # the human's answer
    assert ("net_metering", "example", "net metering kya hota hai") in got                    # how it was asked
    for i in items:
        assert i["status"] == "suggested" and i["call_id"] == cid and i["turn_index"] is not None
        assert i["reason"] and i["context"]["line"]
    assert store.read(cid)["suggestions"] and all(s["id"] for s in store.read(cid)["suggestions"])


def test_a_reply_that_fails_the_claims_check_is_dropped_with_the_reason(tmp_path):
    store, library, events, cid, job = make(tmp_path)
    asyncio.run(hcs.run_job(cid, **job))
    rec = store.read(cid)
    # "Lagbhag 2 lakh rupaye lagenge ji" mentions a number
    assert not any("2 lakh" in i["text"] for i in library.items(source="human_call"))
    dropped = [d for d in rec["dropped"] if "2 lakh" in d["text"]]
    assert dropped and dropped[0]["kind"] == "rebuttal" and "number" in dropped[0]["why"]


def test_a_reply_after_which_the_customer_was_lost_is_not_proposed(tmp_path):
    lost = {**ANALYSIS, "objections": [{"turn_index": 1, "type": "price", "outcome_after": "lost"}], "questions": []}
    store, library, events, cid, job = make(tmp_path, chat=fake_chat(lost))
    asyncio.run(hcs.run_job(cid, **job))
    kinds = {(i["kind"]) for i in library.items(source="human_call")}
    assert kinds == {"example"}                      # the customer's phrasing still teaches the parsers
    assert any(d["kind"] == "rebuttal" and "lost" in d["why"] for d in store.read(cid)["dropped"])


def test_a_duplicate_suggestion_is_dropped_not_an_error(tmp_path):
    store, library, events, cid, job = make(tmp_path)
    library.add("price", "example", "solar bahut mehenga hota hai")
    asyncio.run(hcs.run_job(cid, **job))
    assert store.read(cid)["status"] == "done"
    assert any(d["why"].startswith("already") for d in store.read(cid)["dropped"])


def test_stt_failure_marks_the_call_failed(tmp_path):
    def boom(path):
        raise BatchError("transcription failed: Timeout")

    store, library, events, cid, job = make(tmp_path, transcribe=boom)
    asyncio.run(hcs.run_job(cid, **job))
    rec = store.read(cid)
    assert rec["status"] == "failed" and "Timeout" in rec["error"]
    assert events[-1][1]["status"] == "failed"
    assert store.audio_path(cid).exists()            # kept: the user can see it failed and delete it


def test_no_speech_marks_the_call_failed(tmp_path):
    store, library, events, cid, job = make(tmp_path, segments=[])
    asyncio.run(hcs.run_job(cid, **job))
    assert store.read(cid)["status"] == "failed" and "speech" in store.read(cid)["error"]


def test_junk_analysis_marks_the_call_failed_but_keeps_the_transcript(tmp_path):
    store, library, events, cid, job = make(tmp_path, chat=fake_chat("sorry I cannot"))
    asyncio.run(hcs.run_job(cid, **job))
    rec = store.read(cid)
    assert rec["status"] == "failed" and rec["turns"] and rec["analysis"] is None


def test_no_chat_marks_the_call_failed(tmp_path):
    store, library, events, cid, job = make(tmp_path)
    job["chat"] = None
    asyncio.run(hcs.run_job(cid, **job))
    assert store.read(cid)["status"] == "failed" and "language model" in store.read(cid)["error"]


def test_delete_call_also_drops_its_pending_suggestions(tmp_path):
    store, library, events, cid, job = make(tmp_path)
    asyncio.run(hcs.run_job(cid, **job))
    approved = library.items(status="suggested", source="human_call")[0]
    library.update(approved["id"], status="approved")
    assert hcs.delete_call(store, library, cid) is True
    assert library.items(source="human_call", status="suggested") == []
    assert [i["id"] for i in library.items(source="human_call")] == [approved["id"]]    # an approved one stays


def test_a_reply_that_is_itself_a_question_is_not_proposed_as_an_answer(tmp_path):
    """Seen live: the model took 'mera bill 3000 aata hai' for a question, and the agent's next ask became a 'rebuttal'."""
    segs = [{"speaker": "0", "start_s": 0.0, "end_s": 3.0, "text": "Namaste, Rahul bol raha hoon SolarSquare se"},
            {"speaker": "1", "start_s": 4.0, "end_s": 6.0, "text": "mera bill lagbhag teen hazaar aata hai"},
            {"speaker": "0", "start_s": 6.5, "end_s": 9.0, "text": "Ye accha hai ji. Kya aapki chhat RCC ki hai?"}]
    analysis = {"flow": [], "objections": [], "rapport_phrases": [], "outcome": "other",
                "questions": [{"turn_index": 1, "topic": "bill_amount"}]}
    store, library, events, cid, job = make(tmp_path, segments=segs, chat=fake_chat(analysis))
    asyncio.run(hcs.run_job(cid, **job))
    assert not [i for i in library.items(source="human_call") if i["kind"] == "rebuttal"]
    assert any(d["kind"] == "rebuttal" and "question" in d["why"] for d in store.read(cid)["dropped"])


@pytest.mark.parametrize("text", ["मैं समझ सकता हूँ जी", "मैं बता रहा हूं", "मैं यही करता हूँ", "main bata sakta hoon ji", "main aapko bata raha hun",
                                  "pehle visit par gaya tha", "मैं कल वहाँ गया था"])
def test_masculine_first_person_is_detected(text):
    assert hcs.masculine_form(text)


@pytest.mark.parametrize("text", ["मैं समझ सकती हूँ जी", "मैं बता रही हूँ", "main bata sakti hoon ji", "expert aapko sab batate hain",
                                  "visit free hota hai", "मेरा बेटा करता है"])
def test_feminine_neutral_or_third_person_is_not_flagged(text):
    assert not hcs.masculine_form(text)


def test_rebuttals_with_masculine_forms_get_a_gender_note_and_are_not_rewritten(tmp_path):
    segs = [{"speaker": "0", "start_s": 0.0, "end_s": 3.0, "text": "Namaste"},
            {"speaker": "1", "start_s": 4.0, "end_s": 6.0, "text": "solar bahut mehenga hota hai"},
            {"speaker": "0", "start_s": 6.5, "end_s": 9.0, "text": "Main samajh sakta hoon ji, pehle free visit hota hai"}]
    analysis = {"flow": [], "questions": [], "rapport_phrases": [], "outcome": "other",
                "objections": [{"turn_index": 1, "type": "price", "outcome_after": "recovered"}]}
    store, library, events, cid, job = make(tmp_path, segments=segs, chat=fake_chat(analysis))
    asyncio.run(hcs.run_job(cid, **job))
    items = {i["kind"]: i for i in library.items(source="human_call")}
    assert items["rebuttal"]["text"] == "Main samajh sakta hoon ji, pehle free visit hota hai"          # as the human said it
    assert items["rebuttal"]["reason"].endswith("Check gender: Pari speaks in the feminine (सकती/रही/करती)")
    assert "Check gender" not in items["example"]["reason"]                                              # only what the bot would say
