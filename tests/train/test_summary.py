from types import SimpleNamespace

from voice_agent.flow.record import CallRecord, Turn
from voice_agent.train import summary


def record():
    r = CallRecord(call_id="c", lead_name="P", started_at=0.0, stage="roof_type")
    r.fields = {"bill_amount": 3000, "meter_status": "self"}
    r.turns = [Turn("bot", "bill kitna aata hai?", 0), Turn("customer", "3000", 1, intent="answer"),
               Turn("bot", "meter kiske naam par hai?", 2), Turn("customer", "warranty kitni hai", 3, intent="question")]
    return r


def test_call_summary_from_controller_state():
    controller = SimpleNamespace(_objections={"price": 2}, _rebuttals=1, _topics={"meter"}, current_topic="meter")
    s = summary.call_summary(controller, record())
    assert s["stage"] == "roof_type" and s["collected"] == ["bill_amount", "meter_status"] and "roof_type" in s["pending"]
    assert s["objections"] == {"price": 2} and s["objections_handled"] == 1 and s["topics"] == ["meter"] and s["current_topic"] == "meter"
    assert s["questions_asked"] == 1 and s["customer_turns"] == 2
    assert s["last_bot"] == "meter kiske naam par hai?" and s["prev_customer"] == "warranty kitni hai"


def test_a_controller_without_the_attributes_gives_empty_parts():
    s = summary.call_summary(object(), record())
    assert s["objections"] == {} and s["topics"] == [] and s["current_topic"] is None


def test_tokens_and_the_corpus_history_share_a_vocabulary():
    controller = SimpleNamespace(_objections={"price": 1}, _rebuttals=1, _topics={"meter"}, current_topic="meter")
    live = summary.summary_tokens(summary.call_summary(controller, record())).split()
    assert {"stage=roof_type", "have=bill_amount", "need=roof_type", "objection=price", "handled=1", "topic=meter", "current=meter",
            "asked_questions=1", "turns=2"} <= set(live)
    history = summary.history_tokens(["price", "question", "answer", "hold"]).split()
    assert set(history) == {"objection=price", "asked_questions=1", "said=hold", "turns=4"}
    assert set(history) & set(live) == {"objection=price", "asked_questions=1"}
