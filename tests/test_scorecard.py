import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from voice_agent import scorecard
from voice_agent.app.scorecards import create_router
from voice_agent.flow.record import CallRecord, Outcome, Turn
from voice_agent.store import CallStore


def bot(text, line_id, at, **kw):
    return Turn("bot", text, at, line_id=line_id, **kw)


def cust(text, at, **kw):
    return Turn("customer", text, at, **kw)


def record(call_id="c1", script="5.0.0", led=False, started=1000.0, minutes=2.0):
    r = CallRecord(call_id=call_id, lead_name="x", started_at=started, ended_at=started + 60 * minutes, script={"version": script}, outcome=Outcome.QUALIFIED)
    d = "samvad" if led else "controller"
    r.turns = [
        bot("हेलो, नमस्ते! क्या मेरी बात राम जी से हो रही है?", "greet_identity", 1001.0, decided_by="controller"),
        cust("haan boliye", 1003.0, intent="answer"),
        bot("जी, बिजली का बिल कितना आता है?", "ask_bill", 1004.0, latency_ms=800, decided_by=d),
        cust("bahut mehenga hai", 1008.0, intent="objection", detected="price", chooser={"decided": "ask_bill"} if led else {"agree": True}),
        bot("समझ सकती हूँ। फाइनेंसिंग के options हैं।", "rebuttal_price", 1009.0, latency_ms=1200, decided_by="controller"),
        bot("बिल कितना आता है?", "ask_bill", 1011.0, decided_by="controller"),  # the same ask again
        cust("phir se boliye", 1013.0, intent="repeat"),
        bot("अच्छा, छत कैसी है, पक्की या टीन की?", "ask_roof_type", 1014.0, latency_ms=600, decided_by=d, interrupted=True),
        cust("ye bahut mehenga hai", 1020.0, intent="objection", detected="price"),
        bot("समझ सकती हूँ। फाइनेंसिंग के options हैं।", "rebuttal_price", 1021.0, latency_ms=700, decided_by="controller"),  # the identical reply to the same concern
        cust("theek hai", 1025.0, intent="complaint"),
        bot("ठीक है, meter किसके नाम पर है?", "ask_meter", 1026.0, latency_ms=900, decided_by="controller"),
    ]
    return r


def test_a_calls_scorecard_measures_the_humanization_metrics():
    c = scorecard.call_scorecard(record())
    m = c["metrics"]
    assert c["call_id"] == "c1" and c["script_version"] == "5.0.0" and c["turns"]["bot_replies"] == 6  # the two consecutive rebuttal+ask lines are one reply
    assert m["bot_words_per_turn"] == 8.5
    assert m["first_audio_ms"]["n"] == 5 and m["first_audio_ms"]["p50"] == 800 and m["first_audio_ms"]["p95"] >= 1100
    assert m["ack_rate"] == 1.0  # all five replies after the opening start with an ack word (जी, समझ, अच्छा, समझ, ठीक)
    assert m["ji_rate"] == pytest.approx(2 / 6, abs=0.001)  # the opening and the second reply say जी
    assert m["repeated_asks"] == 1  # ask_bill said twice
    assert m["identical_replies"] == 1  # the same rebuttal to the same concern twice
    assert m["barge_ins"] == 1
    assert m["customer_repeat_complaint"] == 2
    assert m["questions_per_min"] == 2.5  # five replies with a question in two minutes
    assert m["samvad_share"] == 0.0 and c["samvad_led"] is False
    assert c["outcome"] == "qualified" and c["duration_s"] == 120.0 and m["customer_repeat_complaint"] == 2


def test_question_order_is_measured_against_the_blueprint():
    r = record()
    order = scorecard.call_scorecard(r)["metrics"]["question_order"]
    assert order["asked"] == ["bill", "roof_type", "meter"]  # first time each stage was asked
    # blueprint: bill < meter < roof_type; bill->roof_type ok, bill->meter ok, roof_type->meter not: 2 of 3 pairs
    assert order["score"] == pytest.approx(2 / 3, abs=0.001)
    r.turns = r.turns[:3]
    assert scorecard.call_scorecard(r)["metrics"]["question_order"]["score"] is None  # fewer than two stages asked


def test_a_samvad_led_call_is_recognised_and_its_share_counted():
    c = scorecard.call_scorecard(record(led=True))
    assert c["samvad_led"] is True and c["metrics"]["samvad_share"] == pytest.approx(1 / 3, abs=0.001)  # of the six replies, the first line of two was Samvaad's


def test_an_empty_or_one_sided_call_does_not_crash():
    r = CallRecord(call_id="e", lead_name="x", started_at=1.0)
    c = scorecard.call_scorecard(r)
    assert c["metrics"]["bot_words_per_turn"] is None and c["metrics"]["first_audio_ms"]["n"] == 0 and c["metrics"]["questions_per_min"] is None


def test_aggregate_groups_by_script_and_samvad_led_with_pooled_latency():
    cards = [scorecard.call_scorecard(record("a", "5.0.0", led=False)), scorecard.call_scorecard(record("b", "5.0.0", led=True)),
             scorecard.call_scorecard(record("c", "5.0.0", led=True)), scorecard.call_scorecard(record("d", "2.0.0"))]
    groups = {(g["script_version"], g["samvad_led"]): g for g in scorecard.aggregate(cards)}
    assert set(groups) == {("5.0.0", False), ("5.0.0", True), ("2.0.0", False)} and groups[("5.0.0", True)]["calls"] == 2
    g = groups[("5.0.0", True)]
    assert g["metrics"]["first_audio_ms"]["n"] == 10 and g["metrics"]["repeated_asks"] == 1.0 and g["outcomes"] == {"qualified": 2}


def test_the_corpus_benchmark_is_computed_from_agent_turns():
    calls = [{"lead_class": "Hot", "duration_s": 120.0, "agent_turns": ["जी, बिल कितना आता है?", "ठीक है। meter किसके नाम पर है?", "अच्छा"]},
             {"lead_class": "Cold", "duration_s": 60.0, "agent_turns": ["नमस्ते, सोलर के बारे में बात करनी थी"]}]
    b = scorecard.benchmark_from_calls(calls)
    assert b["Hot"]["calls"] == 1 and b["Hot"]["ack_rate"] == 1.0  # जी, ठीक, अच्छा all open a turn and b["Hot"]["questions_per_min"] == pytest.approx(1.0)
    assert b["Hot"]["ji_rate"] == pytest.approx(1 / 3, abs=0.001) and b["Cold"]["questions_per_min"] == 0.0 and b["Cold"]["bot_words_per_turn"] == 8.0


@pytest.fixture
def client(tmp_path):
    store = CallStore(tmp_path)
    for r in (record("a", "5.0.0"), record("b", "5.0.0", led=True), record("c", "2.0.0")):
        store.save(r)
    (tmp_path / "scorecards").mkdir()
    (tmp_path / "scorecards" / "benchmark.json").write_text(json.dumps({"generated_at": "t", "Hot": {"calls": 3}}))
    app = FastAPI()
    app.include_router(create_router(store, tmp_path))
    return TestClient(app)


def test_the_call_scorecard_endpoint(client):
    body = client.get("/api/calls/a/scorecard").json()
    assert body["call_id"] == "a" and "metrics" in body and body["targets"]["ack_rate"] == 0.35 and body["benchmark"]["Hot"]["calls"] == 3
    assert client.get("/api/calls/nope/scorecard").status_code == 404


def test_the_aggregate_endpoint_filters_by_script_and_samvad_led(client):
    allv = client.get("/api/scorecards").json()
    assert {(g["script_version"], g["samvad_led"]) for g in allv["groups"]} == {("5.0.0", False), ("5.0.0", True), ("2.0.0", False)} and allv["targets"] and allv["benchmark"]
    only = client.get("/api/scorecards?script=5.0.0").json()["groups"]
    assert {g["script_version"] for g in only} == {"5.0.0"}
    led = client.get("/api/scorecards?samvad_led=true").json()["groups"]
    assert [(g["script_version"], g["samvad_led"]) for g in led] == [("5.0.0", True)]
    assert client.get("/api/scorecards?samvad_led=maybe").status_code == 422
