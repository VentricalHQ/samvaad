import json

import pytest

from voice_agent.flow.record import CallRecord, Outcome, Turn
from voice_agent.store import CallStore


def make(call_id, started, **kw):
    return CallRecord(call_id, "Pankaj", started, turns=[Turn("bot", "hi", started)], **kw)


def test_store_roundtrip_and_list(tmp_path):
    store = CallStore(tmp_path)
    a = make("a1", 100.0, outcome=Outcome.QUALIFIED, sub_outcome="Meeting Scheduled", lead_score=85)
    b = make("b2", 200.0, outcome=Outcome.NOT_QUALIFIED, sub_outcome="Not Interested", lead_score=0)
    path = store.save(a)
    store.save(b)
    assert path == tmp_path / "calls" / "a1" / "record.json" and path.is_file()
    assert store.load("a1") == a
    assert store.list() == [  # newest first
        {"id": "b2", "name": "Pankaj", "started_at": 200.0, "outcome": "not_qualified",
         "sub_outcome": "Not Interested", "score": 0, "mode": "script", "callback_label": None, "callback_at": None,
         "ended_at": None, "suggestions": 0, "writer_version": None},
        {"id": "a1", "name": "Pankaj", "started_at": 100.0, "outcome": "qualified",
         "sub_outcome": "Meeting Scheduled", "score": 85, "mode": "script", "callback_label": None, "callback_at": None,
         "ended_at": None, "suggestions": 0, "writer_version": None},
    ]


def test_save_overwrites_and_open_call_lists_without_outcome(tmp_path):
    store = CallStore(tmp_path)
    r = make("c3", 1.0)
    store.save(r)
    assert store.list()[0]["outcome"] is None
    r.outcome = Outcome.CALLBACK
    store.save(r)
    assert store.load("c3").outcome == Outcome.CALLBACK and len(store.list()) == 1


def test_recording_path_dir_exists_for_the_recorder(tmp_path):
    p = CallStore(tmp_path).recording_path("d4")
    assert p == tmp_path / "calls" / "d4" / "recording.wav" and p.parent.is_dir()


def test_load_missing_raises_filenotfound(tmp_path):
    with pytest.raises(FileNotFoundError):
        CallStore(tmp_path).load("nope")


def test_list_empty_and_skips_corrupt(tmp_path):
    store = CallStore(tmp_path)
    assert store.list() == []
    store.save(make("ok", 1.0))
    bad = tmp_path / "calls" / "bad"
    bad.mkdir()
    (bad / "record.json").write_text("{not json")
    assert [c["id"] for c in store.list()] == ["ok"]


def test_rejects_path_traversal(tmp_path):
    with pytest.raises(ValueError):
        CallStore(tmp_path).recording_path("../x")
    with pytest.raises(ValueError):
        CallStore(tmp_path).load("a/b")


def test_record_json_is_plain_json(tmp_path):
    store = CallStore(tmp_path)
    path = store.save(make("j1", 1.0, outcome=Outcome.QUALIFIED))
    assert json.loads(path.read_text(encoding="utf-8"))["outcome"] == "qualified"


def test_list_rows_carry_the_mode_and_the_callback_for_the_history_page(tmp_path):
    store = CallStore(tmp_path)
    r = make("n1", 5.0, outcome=Outcome.CALLBACK, sub_outcome="Call Back - Interested", mode="natural",
             fields={"callback_label": "कल शाम पाँच बजे", "callback_at": "2026-11-27T17:00:00+05:30"})
    store.save(r)
    store.save(make("s1", 4.0))  # a plain script-mode call with no callback
    rows = {row["id"]: row for row in store.list()}
    assert rows["n1"]["mode"] == "natural" and rows["n1"]["callback_label"] == "कल शाम पाँच बजे"
    assert rows["n1"]["callback_at"] == "2026-11-27T17:00:00+05:30"
    assert rows["s1"]["mode"] == "script" and rows["s1"]["callback_label"] is None and rows["s1"]["callback_at"] is None


def test_an_old_record_without_a_mode_lists_as_script(tmp_path):
    store = CallStore(tmp_path)
    folder = tmp_path / "calls" / "old1"
    folder.mkdir(parents=True)
    (folder / "record.json").write_text(json.dumps({"call_id": "old1", "lead_name": "X", "started_at": 1.0, "fields": {}}), encoding="utf-8")
    assert store.list()[0]["mode"] == "script"


def test_list_rows_carry_ended_at_and_how_many_library_entries_came_from_the_call(tmp_path):
    import json

    from voice_agent.flow.record import CallRecord

    store = CallStore(tmp_path)
    done = CallRecord("done", "A", 10.0, ended_at=70.5)
    open_call = CallRecord("open", "B", 20.0)
    store.save(done)
    store.save(open_call)
    (tmp_path / "objections.json").write_text(json.dumps([
        {"id": "1", "call_id": "done", "status": "suggested"}, {"id": "2", "call_id": "done", "status": "approved"},
        {"id": "3", "call_id": "done", "status": "rejected"}, {"id": "4", "status": "approved"}]), encoding="utf-8")
    rows = {r["id"]: r for r in store.list()}
    assert rows["done"]["ended_at"] == 70.5 and rows["done"]["suggestions"] == 2
    assert rows["open"]["ended_at"] is None and rows["open"]["suggestions"] == 0


def test_list_works_without_a_library_file(tmp_path):
    from voice_agent.flow.record import CallRecord

    store = CallStore(tmp_path)
    store.save(CallRecord("c", "A", 1.0))
    assert store.list()[0]["suggestions"] == 0


def test_a_record_with_keys_this_version_does_not_know_still_loads(tmp_path, caplog):
    import logging

    store = CallStore(tmp_path)
    rec = CallRecord("c1", "A", 5.0, turns=[Turn("customer", "hi", 1.0)])
    store.save(rec)
    path = tmp_path / "calls" / "c1" / "record.json"
    d = json.loads(path.read_text(encoding="utf-8"))
    d["from_the_future"] = {"x": 1}
    d["turns"][0]["emotion"] = "calm"
    path.write_text(json.dumps(d), encoding="utf-8")
    with caplog.at_level(logging.DEBUG, logger="voice_agent.flow.record"):
        loaded = store.load("c1")
    assert loaded == rec and "from_the_future" in caplog.text and "emotion" in caplog.text
    assert [r["id"] for r in store.list()] == ["c1"]


def test_one_bad_record_never_breaks_the_history_or_the_other_calls(tmp_path):
    store = CallStore(tmp_path)
    store.save(CallRecord("good", "A", 5.0))
    for name, text in [("garbage", "{not json"), ("wrongshape", '["a list"]'), ("missing", '{"call_id": "missing"}'), ("badturn", None)]:
        folder = tmp_path / "calls" / name
        folder.mkdir()
        (folder / "record.json").write_text(text if text is not None else json.dumps(
            {"call_id": "badturn", "lead_name": "B", "started_at": 1.0, "turns": ["oops"]}), encoding="utf-8")
    assert [r["id"] for r in store.list()] == ["good", "badturn"]  # only what cannot be read at all is skipped from the list
    for name in ("garbage", "wrongshape", "missing", "badturn"):
        with pytest.raises(FileNotFoundError):  # callers answer 404, not 500
            store.load(name)
    assert store.load("good").call_id == "good"


def test_list_rows_carry_the_writer_version_of_an_a_b_call(tmp_path):
    store = CallStore(tmp_path)
    store.save(make("w1", 6.0, models={"writer_version": "0.4.2", "writer_url": "http://x:8092"}))
    store.save(make("w2", 5.0))  # a call on the default server, or without Samvaad's writer
    rows = {row["id"]: row for row in store.list()}
    assert rows["w1"]["writer_version"] == "0.4.2" and rows["w2"]["writer_version"] is None
