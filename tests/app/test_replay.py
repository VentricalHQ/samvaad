import json

from voice_agent.app.replay import ReplaySession
from voice_agent.events import EventBus

RECORD = {
    "call_id": "c1", "lead_name": "Pankaj", "started_at": 100.0, "stage": "close",
    "fields": {"bill_amount": 3000, "roof_type": "rcc"}, "flags": ["bill_estimated"],
    "mode": "natural", "generated_turns": 2, "fallback_turns": 1,
    "callback_label": "कल शाम पाँच बजे", "callback_at": "2026-11-27T17:00:00+05:30",
    "outcome": "qualified", "sub_outcome": "Meeting Scheduled", "lead_score": 85,
    "summary": "Interested.", "cost_inr": 2.4,
    "turns": [
        {"speaker": "bot", "text": "Namaste", "at": 100.0, "line_id": "opening", "generated": True},
        {"speaker": "customer", "text": "haan bolo", "at": 101.0, "sentiment": "positive"},
        {"speaker": "bot", "text": "Bill?", "at": 102.0, "line_id": "ask_bill", "latency_ms": 640},
    ],
}


async def collect(bus, until="call.ended"):
    out = []
    async for ev in bus.subscribe():
        out.append(ev)
        if ev["type"] == until:
            return out


async def test_replay_publishes_whole_call(tmp_path):
    p = tmp_path / "record.json"
    p.write_text(json.dumps(RECORD))
    bus = EventBus()
    session = ReplaySession(bus, p, speed=1000)
    await session.run()
    evs = await collect(bus)
    types = [e["type"] for e in evs]
    assert types[0] == "call.started" and types[-1] == "call.ended"
    turns = [e["data"] for e in evs if e["type"] == "turn"]
    assert [t["index"] for t in turns] == [0, 1, 2]
    assert turns[2]["latency_ms"] == 640 and turns[1]["sentiment"] == "positive"
    assert any(e["type"] == "partial" for e in evs)
    last_fields = [e["data"] for e in evs if e["type"] == "fields"][-1]
    assert last_fields == {"fields": RECORD["fields"], "flags": ["bill_estimated"]}
    outcome = next(e["data"] for e in evs if e["type"] == "outcome")
    assert outcome["lead_score"] == 85 and outcome["outcome"] == "qualified"
    # mode, AI-turn counts and the callback travel with the replay, like a live call
    assert evs[0]["data"]["mode"] == "natural"
    assert turns[0]["generated"] is True and turns[2]["generated"] is False
    assert (outcome["generated_turns"], outcome["fallback_turns"]) == (2, 1)
    assert outcome["callback_label"] == "कल शाम पाँच बजे" and outcome["callback_at"].startswith("2026-11-27T17:00")


async def test_replay_stop_ends_early(tmp_path):
    p = tmp_path / "record.json"
    p.write_text(json.dumps(RECORD))
    bus = EventBus()
    session = ReplaySession(bus, p, speed=0.01)
    session.stop()
    await session.run()
    evs = await collect(bus)
    assert evs[-1]["type"] == "call.ended"
