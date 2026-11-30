import json

from voice_agent.flow.controller import STAGES, Reply, Utterance
from voice_agent.flow.record import CallRecord, Outcome, Turn


def test_record_roundtrip_through_json():
    rec = CallRecord("c1", "Pankaj", 100.0, stage="bill", fields={"bill_amount": 3000}, flags=["bill_estimated"],
                     attempts={"bill": 1},
                     turns=[Turn("bot", "hi", 1.0, line_id="opening", latency_ms=420),
                            Turn("customer", "haan", 2.0, sentiment="positive", interrupted=True)],
                     outcome=Outcome.QUALIFIED, sub_outcome="Meeting Scheduled", ended_at=200.0,
                     lead_score=85, summary="ok", cost_inr=2.5)
    data = json.loads(json.dumps(rec.to_dict()))
    assert data["outcome"] == "qualified"
    assert CallRecord.from_dict(data) == rec


def test_record_defaults_and_open_call_roundtrip():
    rec = CallRecord("c2", "Asha", 0.0)
    assert rec.stage == "opening" and rec.outcome is None and rec.turns == []
    assert CallRecord.from_dict(json.loads(json.dumps(rec.to_dict()))) == rec


def test_stages_and_reply_defaults():
    assert STAGES[0] == "identity" and STAGES[-1] == "ended" and "callback_time" in STAGES
    r = Reply([Utterance("opening", "hi", "warm", None)])
    assert not r.end_call and not r.handover


def test_natural_mode_fields_default_and_round_trip():
    rec = CallRecord("c3", "Meena", 0.0)
    assert rec.mode == "script" and rec.generated_turns == 0 and rec.fallback_turns == 0
    rec.mode, rec.generated_turns, rec.fallback_turns = "natural", 7, 2
    rec.turns.append(Turn("bot", "ji", 1.0, line_id="gen:ask_bill", generated=True))
    data = json.loads(json.dumps(rec.to_dict()))
    assert data["mode"] == "natural" and data["generated_turns"] == 7 and data["fallback_turns"] == 2
    assert data["turns"][0]["generated"] is True
    assert CallRecord.from_dict(data) == rec


def test_records_saved_before_natural_mode_still_load():
    old = {"call_id": "old", "lead_name": "X", "started_at": 1.0, "stage": "ended",
           "turns": [{"speaker": "bot", "text": "hi", "at": 1.0}]}
    rec = CallRecord.from_dict(old)
    assert rec.mode == "script" and rec.generated_turns == 0 and rec.turns[0].generated is False


def test_a_turn_is_not_generated_by_default():
    assert Turn("customer", "haan", 0.0).generated is False


def test_a_turn_can_be_marked_as_a_fallback_and_it_round_trips():
    assert Turn("bot", "ji", 0.0).fallback is False
    rec = CallRecord("c9", "Ravi", 0.0, turns=[Turn("bot", "ji", 1.0, line_id="ask_bill", fallback=True)])
    data = json.loads(json.dumps(rec.to_dict()))
    assert data["turns"][0]["fallback"] is True and CallRecord.from_dict(data) == rec
