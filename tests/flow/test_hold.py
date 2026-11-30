""""Give me a moment, I'll look": the call waits, ignores background talk, resumes on a real answer, offers to go on, and re-asks pending items."""
import random

import pytest

from voice_agent.flow.controller import Controller, Utterance
from voice_agent.flow.record import CallRecord, Outcome
from voice_agent.nlu.types import Intent, Interpretation

TO_ROOF_AREA = ["haan", "haan", "haan", "haan", "3000", "haan hai", "lanter"]
TO_LOCATION = TO_ROOF_AREA + ["400 sqft", "independent house"]


class Lines:
    def __init__(self):
        self.moods, self.values = {}, {}

    def line(self, line_id, mood="normal", **values):
        if line_id in ("ack_bill", "ack_city", "summary_before_slots"):
            raise KeyError(line_id)
        self.moods.setdefault(line_id, []).append(mood)
        self.values[line_id] = values
        return Utterance(line_id, line_id, "warm", None)


def make():
    async def interpret(text, record):
        return Interpretation(Intent.OTHER, {}, source="llm")

    rec = CallRecord(call_id="c1", lead_name="Pankaj", started_at=0.0)
    lines = Lines()
    return Controller(rec, lines, interpret, rng=random.Random(1), ack_rate=0.0), rec, lines


def ids(reply):
    return [u.line_id for u in reply.utterances if not u.line_id.startswith("ack_")]


async def at(texts):
    c, rec, lines = make()
    c.start()
    r = None
    for t in texts:
        r = await c.on_customer(t)
    return c, rec, lines, r


# ============================================================ entering and waiting

async def test_a_hold_is_acknowledged_and_remembered_without_counting_as_an_attempt():
    c, rec, lines, r = await at(TO_LOCATION)
    assert ids(r) == ["ask_location"]
    r = await c.on_customer("ek minute pincode dekh ke batata hoon")
    assert ids(r) == ["hold_ok"] and not r.end_call and rec.stage == "location"
    assert rec.hold["stage"] == "location" and rec.hold["since"] > 0
    assert rec.attempts == {} and rec.outcome is None


async def test_background_talk_during_a_hold_is_ignored_with_no_attempts_no_acks_and_no_noisy_line():
    c, rec, lines, r = await at(TO_LOCATION + ["ek minute"])
    before = {k: list(v) for k, v in lines.moods.items()}
    for text in ["haan haan abhi aata hoon", "mummy chai rakh do", "अरे सुनो ज़रा", "hmm", "ok ok", "arre yeh kahan hai"]:
        r = await c.on_customer(text)
        assert r.utterances == [] and not r.end_call
    assert rec.hold is not None and rec.attempts == {} and lines.moods == before and "noisy_line_close" not in lines.moods


async def test_a_real_answer_ends_the_hold_and_the_flow_goes_on():
    c, rec, lines, r = await at(TO_LOCATION + ["ek minute"])
    r = await c.on_customer("411038 hai pincode")
    assert rec.hold is None and rec.fields["pincode"] == "411038" and ids(r) == ["close_offer"]


@pytest.mark.parametrize("text,check", [("call mat karo", lambda rec: rec.outcome == Outcome.DO_NOT_CALL),
                                        ("nahi pata", lambda rec: "city_unknown" in rec.flags)])
async def test_a_stop_request_or_a_dont_know_during_a_hold_is_handled_as_usual(text, check):
    c, rec, lines, r = await at(TO_LOCATION + ["ek minute"])
    await c.on_customer(text)
    assert rec.hold is None and check(rec)


async def test_a_hold_is_not_for_the_callback_time_question():
    c, rec, lines, r = await at(["haan", "abhi busy hoon, baad mein call karna"])
    assert rec.stage == "callback_time"
    r = await c.on_customer("ek minute")
    assert rec.hold is None


# ============================================================ the ticks

async def test_the_ticks_check_in_then_offer_to_go_on_and_do_nothing_without_a_hold():
    c, rec, lines, r = await at(TO_LOCATION)
    assert c.on_hold_tick(1) is None
    await c.on_customer("ek minute")
    assert ids(c.on_hold_tick(1)) == ["hold_checkin"] and rec.hold is not None
    assert ids(c.on_hold_tick(2)) == ["hold_continue_offer"] and rec.hold is not None


async def test_going_on_marks_the_item_pending_and_re_asks_it_once_before_the_summary():
    c, rec, lines, r = await at(TO_ROOF_AREA)
    assert ids(r) == ["ask_roof_area"]
    await c.on_customer("ek minute, naap ke batata hoon")
    c.on_hold_tick(1)
    c.on_hold_tick(2)
    r = await c.on_customer("haan theek hai")
    assert rec.hold is None and ids(r) == ["ask_property"]  # on to the next required item
    r = await c.on_customer("independent house")
    assert ids(r) == ["ask_location"]
    r = await c.on_customer("411038")
    assert ids(r) == ["ask_pending_prefix", "ask_roof_area"] and lines.values["ask_pending_prefix"]["item"]
    r = await c.on_customer("400 sqft")
    assert rec.fields["roof_area_sqft"] == 400 and ids(r) == ["close_offer"] and "roof_area_unknown" not in rec.flags


async def test_a_pending_item_that_is_still_unknown_is_flagged_for_the_visit_and_does_not_block_the_booking():
    c, rec, lines, r = await at(TO_ROOF_AREA)
    await c.on_customer("ek minute")
    c.on_hold_tick(2)
    await say(c, "haan", "independent house", "411038")
    r = await c.on_customer("abhi bhi nahi mila")
    assert ids(r) == ["close_offer"] and "roof_area_unknown" in rec.flags
    assert ids(await c.on_customer("doosra")) == ["close_recap_2", "any_questions"] and rec.outcome == Outcome.QUALIFIED


async def say(c, *texts):
    r = None
    for t in texts:
        r = await c.on_customer(t)
    return r


async def test_a_no_to_going_on_keeps_waiting_and_a_third_tick_offers_a_callback():
    c, rec, lines, r = await at(TO_LOCATION)
    await c.on_customer("ek minute")
    c.on_hold_tick(2)
    r = await c.on_customer("nahi, ruko")
    assert r.utterances == [] and rec.hold is not None
    r = c.on_hold_tick(3)
    assert ids(r) == ["ask_callback_time"] and rec.hold is None and rec.outcome == Outcome.CALLBACK


def test_the_hold_survives_the_record_roundtrip():
    rec = CallRecord("c", "P", 0.0, hold={"stage": "bill", "since": 5.0})
    assert CallRecord.from_dict(rec.to_dict()).hold == {"stage": "bill", "since": 5.0}
    assert CallRecord("c", "P", 0.0).hold is None


# ---------------------------------------------------------------- found replaying a real human call: a hold that never ended

async def test_a_customer_who_cannot_hear_is_not_put_on_hold_and_gets_the_question_again():
    from voice_agent.nlu.parsers import parse_global
    from voice_agent.nlu.types import Intent

    assert parse_global("Ek second awaaz nahi aa rahi hai. Boliye.") == Intent.REPEAT
    assert parse_global("sunai nahi de raha, ek minute") == Intent.REPEAT
    assert parse_global("Hain?") == Intent.REPEAT and parse_global("ek minute, bill dhoondh raha hoon") == Intent.HOLD


@pytest.mark.parametrize("text", ["kya?", "ye aap kahan se baat kar rahe hain?", "mujhe interest nahi hai, call mat kijiye", "aap bahut sawal puchte ho"])
async def test_a_customer_on_hold_who_asks_something_or_refuses_is_answered_not_ignored(text):
    c, rec, lines, _ = await at(["haan", "haan", "haan", "haan"])
    await c.on_customer("ek minute, bill dhoondh raha hoon")
    assert rec.hold
    r = await c.on_customer(text)
    assert r.utterances or r.end_call, text  # (before: nothing at all, for as long as the customer spoke)
    assert not rec.hold
