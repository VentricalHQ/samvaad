"""/api/human-calls: upload, dry run, list, get, delete. STT and the chat are fakes."""
import io
import json
import wave

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from voice_agent.app.human_calls import create_router
from voice_agent.human_calls import HumanCallStore
from voice_agent.nlu import parsers
from voice_agent.objections import ObjectionLibrary

SEGMENTS = [{"speaker": "0", "start_s": 0.0, "end_s": 3.0, "text": "Namaste, main Rahul SolarSquare se bol raha hoon"},
            {"speaker": "1", "start_s": 5.5, "end_s": 7.0, "text": "solar bahut mehenga hota hai"},
            {"speaker": "0", "start_s": 7.5, "end_s": 12.0, "text": "Samajh sakta hoon ji, pehle free visit hota hai"}]
ANALYSIS = {"flow": ["greeting"], "outcome": "callback", "rapport_phrases": [], "questions": [],
            "objections": [{"turn_index": 1, "type": "price", "outcome_after": "recovered"}]}


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def chat(messages):
    system = messages[0]["content"]
    if "which speaker" in system:
        return json.dumps({"roles": {"0": "agent", "1": "customer"}})
    if "comparisons" in system:
        return json.dumps({"comparisons": []})
    return json.dumps(ANALYSIS)


def wav(seconds: float) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000)
        w.writeframes(b"\x00\x00" * int(8000 * seconds))
    return buf.getvalue()


def make(tmp_path, **kw):
    store, library, events = HumanCallStore(tmp_path), ObjectionLibrary(tmp_path), []
    calls = []

    def transcribe(path):
        calls.append(path)
        return SEGMENTS

    kw = {"transcribe": transcribe, "chat": chat, **kw}
    app = FastAPI()
    app.include_router(create_router(store, library, publish=lambda t, d: events.append((t, d)), **kw))
    return TestClient(app), store, library, events, calls


def upload(client, data, name="call.wav", **params):
    return client.post("/api/human-calls", files={"file": (name, data, "application/octet-stream")}, params=params)


def test_dry_run_returns_duration_and_estimate_and_stores_nothing(tmp_path):
    client, store, library, events, calls = make(tmp_path)
    r = upload(client, wav(60), dry_run=1)
    assert r.status_code == 200
    body = r.json()
    assert body["duration_s"] == pytest.approx(60, abs=0.1) and body["estimate_inr"] == pytest.approx(0.69, abs=0.01)
    assert store.list() == [] and calls == [] and events == []


def test_upload_runs_the_job_and_stores_the_result(tmp_path):
    client, store, library, events, calls = make(tmp_path)
    r = upload(client, wav(10))
    assert r.status_code == 202
    cid = r.json()["id"]
    assert r.json()["status"] == "queued"
    got = client.get(f"/api/human-calls/{cid}").json()
    assert got["status"] == "done" and got["analysis"]["outcome"] == "callback"
    assert got["turns"][0]["speaker"] == "agent" and got["suggestions"]
    assert [d["status"] for t, d in events] == ["transcribing", "analysing", "done"]
    assert library.items(status="suggested", source="human_call", call_id=cid)


def test_list_has_statuses_and_counts(tmp_path):
    client, *_ = make(tmp_path)
    upload(client, wav(5))
    rows = client.get("/api/human-calls").json()["items"]
    assert len(rows) == 1 and rows[0]["status"] == "done" and rows[0]["suggestions"] >= 1 and rows[0]["filename"] == "call.wav"


def test_get_unknown_is_404(tmp_path):
    client, *_ = make(tmp_path)
    assert client.get("/api/human-calls/hc-nope").status_code == 404
    assert client.get("/api/human-calls/..%2Fx").status_code in (404, 422)


def test_delete_removes_audio_and_pending_suggestions(tmp_path):
    client, store, library, events, calls = make(tmp_path)
    cid = upload(client, wav(5)).json()["id"]
    assert client.delete(f"/api/human-calls/{cid}").status_code == 204
    assert client.get(f"/api/human-calls/{cid}").status_code == 404
    assert not (tmp_path / "human_calls" / cid).exists()
    assert library.items(status="suggested", source="human_call") == []
    assert client.delete(f"/api/human-calls/{cid}").status_code == 404


def test_audio_is_served_for_playback(tmp_path):
    client, *_ = make(tmp_path)
    cid = upload(client, wav(2)).json()["id"]
    r = client.get(f"/api/human-calls/{cid}/audio")
    assert r.status_code == 200 and r.content[:4] == b"RIFF"


@pytest.mark.parametrize("dry", [True, False])
def test_too_long_is_rejected(tmp_path, dry):
    client, store, *_ = make(tmp_path, max_duration_s=5)
    r = upload(client, wav(10), **({"dry_run": 1} if dry else {}))
    assert r.status_code == 422 and r.json()["detail"]["code"] == "too_long"
    assert store.list() == []


def test_too_big_is_rejected(tmp_path):
    client, store, *_ = make(tmp_path, max_bytes=1000)
    r = upload(client, wav(1))
    assert r.status_code == 413 and r.json()["detail"]["code"] == "too_big"
    assert store.list() == [] and not list((tmp_path / "human_calls").glob("*"))


def test_unsupported_format_is_rejected(tmp_path):
    client, store, *_ = make(tmp_path)
    r = upload(client, b"hello", name="notes.txt")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "unsupported_format"


def test_unreadable_audio_is_rejected(tmp_path):
    client, store, *_ = make(tmp_path)
    r = upload(client, b"not audio", name="call.mp3")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "unreadable"
    assert store.list() == []


def test_a_failing_job_is_reported_in_the_record(tmp_path):
    def boom(path):
        raise RuntimeError("sarvam is down")

    client, *_ = make(tmp_path, transcribe=boom)
    cid = upload(client, wav(5)).json()["id"]
    got = client.get(f"/api/human-calls/{cid}").json()
    assert got["status"] == "failed" and "sarvam is down" in got["error"]


def test_startup_fails_calls_a_restart_cut_off(tmp_path):
    store = HumanCallStore(tmp_path)
    cid = store.create("a.wav", b"x", duration_s=1, estimate_inr=0)
    make(tmp_path)
    assert store.read(cid)["status"] == "failed"
