import json

import numpy as np

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from voice_agent import script_store as ss
from voice_agent.app.script import create_router
from voice_agent.lines import content_path

GOOD = "और आपका महीने का बिजली बिल लगभग कितना आता है, बताइए?"


def make(editable=True, chat=None, **kw):
    store = ss.ScriptStore(ss.MemoryRepo(), editable=editable)
    store.seed(content_path())
    app = FastAPI()
    app.include_router(create_router(store, rewrite_chat=chat, **kw))
    return TestClient(app), store


def post_edit(client, changes, base="1.0.0", **kw):
    return client.post("/api/script/edit", json={"base_version": base, "changes": changes, "note": "n", **kw})


def test_versions_lists_the_live_and_latest_versions():
    client, _ = make()
    body = client.get("/api/script/versions").json()
    assert body["editable"] is True and body["live"] == "1.0.0" and body["latest"] == "1.0.0"
    assert body["versions"][0]["version"] == "1.0.0" and "content" not in body["versions"][0]


def test_a_version_is_shown_grouped_by_stage_with_variants_and_flags():
    client, _ = make()
    body = client.get("/api/script/version/1.0.0").json()
    line = next(l for g in body["groups"] if g["stage"] == "bill" for l in g["lines"] if l["id"] == "ask_bill")
    assert line["variants"]["normal"] and line["locked"] is False and line["placeholders"] == []
    assert client.get("/api/script/version/9.9.9").status_code == 404


def test_an_edit_creates_a_new_version_that_is_not_live():
    client, _ = make()
    r = post_edit(client, [{"line_id": "ask_bill", "index": 0, "text": GOOD}], author="Ashwin")
    assert r.status_code == 201 and r.json()["version"] == "1.0.1" and r.json()["is_live"] is False and r.json()["author"] == "Ashwin"
    assert client.get("/api/script/versions").json()["live"] == "1.0.0"
    diff = client.get("/api/script/diff", params={"a": "1.0.0", "b": "1.0.1"}).json()
    assert [c["id"] for c in diff["changed"]] == ["ask_bill"]


def test_a_stale_base_is_a_409_with_the_latest_version():
    client, _ = make()
    post_edit(client, [{"line_id": "ask_bill", "index": 0, "text": GOOD}])
    r = post_edit(client, [{"line_id": "ask_bill", "index": 0, "text": "महीने का बिल लगभग कितना आता है?"}], base="1.0.0")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "conflict" and r.json()["detail"]["latest"] == "1.0.1"


def test_validation_failures_are_a_422_with_reasons_per_line():
    client, _ = make()
    r = post_edit(client, [{"line_id": "ask_bill", "index": 0, "text": "बिल 3000 आता है क्या?"},
                           {"line_id": "greet_identity", "index": 0, "text": "नमस्ते जी, कैसे हैं?"}])
    detail = r.json()["detail"]
    assert r.status_code == 422 and detail["code"] == "invalid"
    by_line = {e["line_id"]: e["reasons"] for e in detail["errors"]}
    assert any("claim" in x for x in by_line["ask_bill"]) and any("locked" in x for x in by_line["greet_identity"])


def test_a_locked_line_can_be_edited_with_confirm_locked():
    client, _ = make()
    r = post_edit(client, [{"line_id": "greet_identity", "index": 0, "text": "नमस्ते! {name} जी से बात हो रही है न?"}], confirm_locked=True)
    assert r.status_code == 201


def test_text_in_another_language_is_put_into_the_bots_hindi_and_the_original_is_kept():
    def chat(messages):
        return json.dumps({"text": "महीने का बिजली बिल लगभग कितना आता है?"})

    client, store = make(chat=chat)
    r = post_edit(client, [{"line_id": "ask_bill", "index": 0, "text": "What is your monthly electricity bill roughly?"}])
    assert r.status_code == 201
    assert store.get("1.0.1")["content"]["lines"][next(i for i, e in enumerate(store.get("1.0.1")["content"]["lines"]) if e["id"] == "ask_bill")]["text"]["normal"][0] \
        == "महीने का बिजली बिल लगभग कितना आता है?"
    assert store.get("1.0.1")["changes"][0]["original_text"] == "What is your monthly electricity bill roughly?"


def test_text_that_cannot_be_converted_is_refused_not_saved_as_english():
    client, store = make(chat=None)
    r = post_edit(client, [{"line_id": "ask_bill", "index": 0, "text": "What is your monthly bill?"}])
    assert r.status_code == 422 and "converted" in r.json()["detail"]["errors"][0]["reasons"][0]
    assert [v["version"] for v in store.versions()] == ["1.0.0"]


def test_live_and_rollback_are_explicit_steps():
    client, _ = make()
    post_edit(client, [{"line_id": "ask_bill", "index": 0, "text": GOOD}])
    for status in ("candidate", "stable"):
        assert client.post("/api/script/status", json={"version": "1.0.1", "status": status, "note": "checked", "by": "Ashwin"}).status_code == 200
    assert client.post("/api/script/live", json={"version": "1.0.1"}).json()["is_live"] is True
    assert client.get("/api/script/versions").json()["live"] == "1.0.1"
    assert client.post("/api/script/rollback", json={"version": "1.0.0"}).status_code == 200
    assert client.get("/api/script/versions").json()["live"] == "1.0.0"
    assert client.post("/api/script/live", json={"version": "7.0.0"}).status_code == 404


def test_only_a_stable_version_can_go_live_422_with_the_reason():
    client, store = make()
    post_edit(client, [{"line_id": "ask_bill", "index": 0, "text": GOOD}])
    r = client.post("/api/script/live", json={"version": "1.0.1"})
    detail = r.json()["detail"]
    assert r.status_code == 422 and detail["code"] == "not_stable" and detail["status"] == "draft" and "stable" in detail["reason"]
    assert client.get("/api/script/versions").json()["live"] == "1.0.0"
    assert client.post("/api/script/rollback", json={"version": "1.0.1"}).status_code == 422
    client.post("/api/script/status", json={"version": "1.0.1", "status": "candidate", "note": "checks passed", "by": "checks"})
    assert client.post("/api/script/live", json={"version": "1.0.1"}).status_code == 422  # a candidate is not stable yet
    assert client.post("/api/script/status", json={"version": "1.0.1", "status": "stable", "note": "Ashwin tested", "by": "Ashwin"}).json()["can_make_live"] is True


def test_a_read_only_script_cannot_be_edited_or_made_live():
    client, _ = make(editable=False)
    assert client.get("/api/script/versions").json()["editable"] is False
    r = post_edit(client, [{"line_id": "ask_bill", "index": 0, "text": GOOD}])
    assert r.status_code == 403 and r.json()["detail"]["code"] == "read_only"
    assert client.post("/api/script/live", json={"version": "1.0.0"}).status_code == 403


def test_a_failed_conversion_gives_one_short_reason_not_the_upstream_response():
    def chat(messages):
        raise RuntimeError("headers: {'x-request-id': 'abc'} body: {...} " * 20)

    client, _ = make(chat=chat)
    r = post_edit(client, [{"line_id": "ask_bill", "index": 0, "text": "What is your monthly bill?"}])
    reason = r.json()["detail"]["errors"][0]["reasons"][0]
    assert r.status_code == 422 and len(reason) < 120 and "headers" not in reason and "converted" in reason


def test_stats_are_the_per_version_report_as_json(tmp_path):
    from voice_agent.flow.record import CallRecord, Outcome, Turn
    from voice_agent.learning import analyze_call_sync
    from voice_agent.objections import ObjectionLibrary

    rec = CallRecord(call_id="c1", lead_name="X", started_at=0.0, ended_at=40.0, script={"version": "1.0.0", "hash": "h"})
    rec.outcome, rec.sub_outcome = Outcome.QUALIFIED, "Meeting Scheduled"
    rec.turns = [Turn("bot", "q", 0.0, line_id="ask_bill"), Turn("bot", "q", 0.0, line_id="ask_bill")]
    analyze_call_sync(rec, ObjectionLibrary(tmp_path / "lib"), None, data_dir=tmp_path)
    client, _ = make(data_dir=tmp_path)
    body = client.get("/api/script/stats").json()
    row = body["versions"][0]
    assert row["version"] == "1.0.0" and row["calls"] == 1 and row["outcomes"] == {"meeting": 1}
    assert row["repeats"] == 1 and row["faq_misses"] == 0 and row["avg_call_s"] == 40.0
    assert make()[0].get("/api/script/stats").json() == {"versions": []}


class FakeTts:
    def __init__(self, fail=False):
        self.said, self.fail = [], fail

    async def synth_async(self, text, tone):
        if self.fail:
            raise RuntimeError("upstream exploded with secrets")
        self.said.append((text, tone))
        return np.zeros(800, dtype=np.int16), 16000


def test_preview_speaks_the_text_as_wav_with_example_values_for_placeholders():
    tts = FakeTts()
    client, _ = make(tts=tts)
    r = client.get("/api/script/preview", params={"text": "नमस्ते {name} जी, मैं {agent}", "tone": "warm"})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav" and r.content[:4] == b"RIFF"
    assert tts.said == [("नमस्ते Pankaj जी, मैं Pari", "warm")]


def test_preview_refusals_are_short():
    assert make()[0].get("/api/script/preview", params={"text": "ठीक है"}).status_code == 503  # no voice
    client, _ = make(tts=FakeTts())
    assert client.get("/api/script/preview", params={"text": "x" * 400}).status_code == 422
    client, _ = make(tts=FakeTts(fail=True))
    r = client.get("/api/script/preview", params={"text": "ठीक है"})
    assert r.status_code == 502 and "secrets" not in r.text


def test_bump_tells_the_next_version_and_why_without_saving_and_the_client_cannot_pick_it():
    client, store = make()
    r = client.post("/api/script/bump", json={"base_version": "1.0.0", "changes": [{"line_id": "ask_bill", "index": 0, "text": GOOD}]})
    assert r.status_code == 200 and r.json() == {"base_version": "1.0.0", "next_version": "1.0.1", "bump": "patch", "reason": "wording (ask_bill)"}
    r = client.post("/api/script/bump", json={"base_version": "1.0.0", "bump": "major", "changes": [
        {"line_id": "ask_bill", "op": "add", "mood": "after_pitch", "text": "उसके लिए, बिल लगभग कितना आता है?"}]})
    assert r.json()["next_version"] == "1.1.0" and r.json()["bump"] == "minor" and "new mood" in r.json()["reason"]
    assert [v["version"] for v in store.versions()] == ["1.0.0"]
    assert client.post("/api/script/bump", json={"base_version": "0.1.0", "changes": [{"line_id": "ask_bill", "index": 0, "text": GOOD}]}).status_code == 409
    assert client.post("/api/script/bump", json={"base_version": "1.0.0", "changes": [{"line_id": "ask_bill", "index": 0, "text": "बिल 3000"}]}).status_code == 422


def test_a_saved_version_carries_its_bump_reason():
    client, _ = make()
    r = post_edit(client, [{"line_id": "ask_bill", "index": 0, "text": GOOD}])
    assert r.json()["bump_reason"] == "patch: wording (ask_bill)"
    assert client.get("/api/script/versions").json()["versions"][0]["bump_reason"] == "patch: wording (ask_bill)"


def test_versions_and_options_state_the_languages():
    from voice_agent.call_options import CallOptions

    client, store = make()
    row = client.get("/api/script/versions").json()["versions"][0]
    assert row["languages"] == {"spoken": ["hi"], "fallback": "language_english_close", "other": "Language - Other"}
    assert client.get("/api/script/version/1.0.0").json()["languages"]["spoken"] == ["hi"]
    assert CallOptions(store).as_dict()["scripts"][0]["languages"]["spoken"] == ["hi"]


def test_versions_are_listed_newest_first_by_number_not_by_text_in_both_endpoints():
    from voice_agent.call_options import CallOptions

    client, store = make()
    base = store.get("1.0.0")
    for i, version in enumerate(["1.2.0", "2.0.0", "1.10.0", "1.0.10", "1.0.2"]):  # inserted out of order, with the oldest dates last
        store.repo.insert({**base, "version": version, "parent": None, "is_live": False, "status": "stable", "created_at": f"2026-11-27T10:00:0{9 - i}+00:00"})
    expected = ["2.0.0", "1.10.0", "1.2.0", "1.0.10", "1.0.2", "1.0.0"]
    assert [v["version"] for v in client.get("/api/script/versions").json()["versions"]] == expected
    assert client.get("/api/script/versions").json()["latest"] == "2.0.0"
    assert [s["version"] for s in CallOptions(store).as_dict()["scripts"]] == ["2.0.0", "1.10.0", "1.2.0", "1.0.10", "1.0.2", "1.0.0"]  # (only stable ones are offered for a call)


def test_the_selector_lists_stable_versions_first_then_newest_first_and_versions_stay_newest_first():
    from voice_agent.call_options import CallOptions

    client, store = make()
    base = store.get("1.0.0")
    for version in ["1.0.1", "1.1.0", "2.0.0"]:
        store.repo.insert({**base, "version": version, "parent": None, "is_live": False, "status": "draft"})
    store.repo.set_meta("1.1.0", status="stable")
    store.repo.set_meta("1.0.0", status="deprecated")
    shown = CallOptions(store).as_dict()["scripts"]
    assert [s["version"] for s in shown] == ["1.1.0"] and [s["status"] for s in shown] == ["stable"]  # (drafts and deprecated are not offered for a call)
    assert [v["version"] for v in client.get("/api/script/versions").json()["versions"]] == ["2.0.0", "1.1.0", "1.0.1", "1.0.0"]
    assert client.get("/api/script/versions").json()["versions"][1]["status"] == "stable"


def test_marking_a_status_by_hand_needs_a_note_and_is_metadata_only():
    client, store = make()
    base = store.get("1.0.0")
    store.repo.insert({**base, "version": "1.1.0", "parent": None, "is_live": False, "status": "draft"})
    r = client.post("/api/script/status", json={"version": "1.1.0", "status": "candidate", "note": "", "by": "Ashwin"})
    assert r.status_code == 422 and "note" in r.json()["detail"]["errors"][0]["reasons"][0]
    r = client.post("/api/script/status", json={"version": "1.1.0", "status": "stable", "note": "too early", "by": "Ashwin"})
    assert r.status_code == 422 and "candidate" in r.json()["detail"]["errors"][0]["reasons"][0]  # draft -> stable is not a step
    client.post("/api/script/status", json={"version": "1.1.0", "status": "candidate", "note": "checks passed", "by": "checks"})
    r = client.post("/api/script/status", json={"version": "1.1.0", "status": "stable", "note": "Ashwin checked ten calls", "by": "Ashwin"})
    assert r.status_code == 200 and r.json()["status"] == "stable" and r.json()["status_by"] == "Ashwin" and r.json()["hash"] == base["hash"]
    assert client.get("/api/script/versions").json()["versions"][1]["status"] == "stable"  # marking does not deprecate: going live does
    assert client.post("/api/script/status", json={"version": "1.1.0", "status": "excellent", "note": "x", "by": "A"}).status_code == 422
    assert client.post("/api/script/status", json={"version": "7.0.0", "status": "candidate", "note": "x", "by": "A"}).status_code == 404


def test_validate_checks_the_analysed_calls_and_changes_nothing_when_it_fails(tmp_path):
    from voice_agent.flow.record import CallRecord, Outcome, Turn
    from voice_agent.learning import analyze_call_sync
    from voice_agent.objections import ObjectionLibrary

    client, store = make(data_dir=tmp_path)
    store.repo.insert({**store.get("1.0.0"), "version": "1.0.1", "parent": None, "is_live": False, "status": "draft"})
    lib = ObjectionLibrary(tmp_path / "lib")

    def analysed(version, n, meeting):
        for i in range(n):
            rec = CallRecord(call_id=f"{version}-{i}", lead_name="X", started_at=0.0, ended_at=30.0, script={"version": version, "hash": "h"})
            rec.outcome, rec.sub_outcome = (Outcome.QUALIFIED, "Meeting Scheduled") if i < meeting else (Outcome.CALLBACK, "Call Back - Interested")
            rec.turns = [Turn("bot", "q", 0.0, line_id="ask_bill")]
            analyze_call_sync(rec, lib, None, data_dir=tmp_path)

    analysed("1.0.0", 20, 10)
    analysed("1.0.1", 5, 5)
    r = client.post("/api/script/validate", json={"version": "1.0.1"}).json()
    assert r["passed"] is False and r["calls"] == 5 and "20" in r["reasons"][0] and store.get("1.0.1")["status"] == "draft"
    analysed("1.0.1", 20, 15)  # (the same 5 booked calls are replaced by 25 calls: 20 more with these ids overlap, so count on the new ones)
    r = client.post("/api/script/validate", json={"version": "1.0.1"}).json()
    assert r["passed"] is True and r["previous_stable"] == "1.0.0" and store.get("1.0.1")["status"] == "draft" and store.get("1.0.0")["status"] == "stable"  # (advice only)


def test_a_read_only_store_refuses_status_changes():
    client, _ = make(editable=False)
    assert client.post("/api/script/status", json={"version": "1.0.0", "status": "deprecated", "note": "x", "by": "A"}).status_code == 403
    assert client.post("/api/script/validate", json={"version": "1.0.0"}).status_code == 403
