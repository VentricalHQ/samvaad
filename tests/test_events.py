import asyncio

import pytest

from voice_agent.events import EventBus


async def _take(it, n):
    return [await asyncio.wait_for(it.__anext__(), 1) for _ in range(n)]


async def test_subscriber_receives_published_events():
    bus = EventBus()
    sub = bus.subscribe()
    bus.publish("stage", {"stage": "opening", "status": "pending"})
    (ev,) = await _take(sub, 1)
    assert ev["type"] == "stage"
    assert ev["data"] == {"stage": "opening", "status": "pending"}


async def test_late_subscriber_gets_history():
    bus = EventBus()
    bus.publish("call.started", {"call_id": "c1", "lead_name": "Pankaj"})
    bus.publish("partial", {"text": "haan"})
    evs = await _take(bus.subscribe(), 2)
    assert [e["type"] for e in evs] == ["call.started", "partial"]


async def test_history_capped_at_500():
    bus = EventBus()
    for i in range(600):
        bus.publish("partial", {"text": str(i)})
    evs = await _take(bus.subscribe(), 500)
    assert evs[0]["data"]["text"] == "100"
    assert evs[-1]["data"]["text"] == "599"


async def test_unknown_type_rejected():
    with pytest.raises(ValueError):
        EventBus().publish("nope", {})


async def test_new_call_clears_history():
    bus = EventBus()
    bus.publish("call.started", {"call_id": "a", "lead_name": "A"})
    bus.publish("partial", {"text": "old"})
    bus.publish("call.started", {"call_id": "b", "lead_name": "B"})
    (ev,) = await _take(bus.subscribe(), 1)
    assert ev["data"]["call_id"] == "b"


async def test_learning_event_is_accepted_and_delivered():
    bus = EventBus()
    sub = bus.subscribe()
    bus.publish("learning", {"call_id": "c1", "lead_name": "Pankaj", "suggestions": 3})
    (ev,) = await _take(sub, 1)
    assert ev == {"type": "learning", "data": {"call_id": "c1", "lead_name": "Pankaj", "suggestions": 3}}


async def test_learning_event_does_not_reset_history():
    # only call.started clears history; a learning event after a call must not wipe the call's events
    bus = EventBus()
    bus.publish("call.started", {"call_id": "c1", "lead_name": "A"})
    bus.publish("call.ended", {"call_id": "c1"})
    bus.publish("learning", {"call_id": "c1", "suggestions": 0})
    evs = await _take(bus.subscribe(), 3)
    assert [e["type"] for e in evs] == ["call.started", "call.ended", "learning"]


async def test_human_call_event_is_accepted_and_delivered():
    bus = EventBus()
    sub = bus.subscribe()
    bus.publish("human_call", {"id": "h1", "status": "transcribing"})
    bus.publish("human_call", {"id": "h1", "status": "done", "suggestions": 4})
    evs = await _take(sub, 2)
    assert [e["data"]["status"] for e in evs] == ["transcribing", "done"]
    assert evs[1]["data"]["suggestions"] == 4


async def test_human_call_event_does_not_reset_history():
    # only call.started clears history: a human-call upload finishing must not wipe a live call's events
    bus = EventBus()
    bus.publish("call.started", {"call_id": "c1", "lead_name": "A"})
    bus.publish("human_call", {"id": "h1", "status": "queued"})
    evs = await _take(bus.subscribe(), 2)
    assert [e["type"] for e in evs] == ["call.started", "human_call"]
