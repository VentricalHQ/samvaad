"""Script v2: a busy customer is offered a concrete time, the roof type is said back, and timeline and finance are each asked once."""
from datetime import datetime

import pytest

from voice_agent.flow import days
from voice_agent.flow.record import Outcome
from voice_agent.lines import LineLibrary, content_file
from voice_agent.nlu import parsers
from voice_agent.textsim import TextCall, offline_interpret

TO_LOCATION = ["haan", "haan", "3000", "mere naam par", "lanter 400 sqft", "independent house"]


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def make(tmp_path, hour=10):
    lines = LineLibrary.load(content_file("v2/lead_qualification.yaml"), "t", tmp_path)
    now = datetime(2026, 11, 27, hour, 0, tzinfo=days.IST)
    return TextCall("Pankaj", lines, offline_interpret, now=lambda: now), lines


async def go(call, *said):
    call.start()
    r = None
    for t in said:
        r = await call.say(t)
    return r


def ids(r):
    return [u.line_id for u in r.utterances]


def variants(lines, line_id, mood):
    return set(lines._entries[line_id]["text"][mood])


async def test_a_busy_customer_is_offered_six_this_evening_and_a_yes_closes_with_that_time(tmp_path):
    call, lines = make(tmp_path, hour=10)
    r = await go(call, "haan", "abhi busy hoon, gaadi chala raha hoon")
    assert ids(r) == ["callback_offer_time"] and "आज शाम" in r.utterances[0].text and "छह" in r.utterances[0].text
    r = await call.say("haan theek hai")
    assert ids(r) == ["callback_close"] and r.end_call
    f = call.record.fields
    assert call.record.outcome == Outcome.CALLBACK and f["callback_label"] == "आज शाम छह बजे" and f["callback_at"].startswith("2026-11-27T18:00")


async def test_after_half_past_four_the_offer_is_tomorrow_at_eleven(tmp_path):
    call, lines = make(tmp_path, hour=17)
    r = await go(call, "haan", "abhi busy hoon")
    assert ids(r) == ["callback_offer_time"] and "कल सुबह" in r.utterances[0].text and "ग्यारह" in r.utterances[0].text


async def test_another_time_named_in_answer_to_the_offer_is_confirmed_and_a_no_asks_for_a_time(tmp_path):
    call, lines = make(tmp_path)
    await go(call, "haan", "abhi busy hoon")
    r = await call.say("nahi, kal subah 10 baje kar do")
    assert ids(r) == ["callback_confirm"]
    call, lines = make(tmp_path)
    await go(call, "haan", "abhi busy hoon")
    r = await call.say("nahi")
    assert ids(r) == ["ask_callback_time"] and call.record.stage == "callback_time"


async def test_a_customer_who_names_a_time_when_busy_is_not_offered_one(tmp_path):
    call, lines = make(tmp_path)
    r = await go(call, "haan", "abhi busy hoon, kal shaam 5 baje call karna")
    assert ids(r) == ["callback_confirm"]


async def test_the_roof_type_alone_is_said_back_before_asking_the_size(tmp_path):
    call, lines = make(tmp_path)
    r = await go(call, "haan", "haan", "3000", "mere naam par", "lanter hai")
    assert ids(r) == ["ack_roof", "ask_roof_area"] and "लेंटर" in r.utterances[0].text


async def test_timeline_and_finance_are_one_turn_after_the_location_before_the_close_offer(tmp_path):
    call, lines = make(tmp_path)
    r = await go(call, *TO_LOCATION, "pune 411038")
    assert ids(r)[-1] == "ask_timeline_finance" and r.utterances[-1].text in variants(lines, "ask_timeline_finance", "after_location")
    assert call.record.stage == "timeline"
    r = await call.say("is mahine ke andar, emi ki jaankari bhi chahiye")
    f = call.record.fields
    assert f["timeline"] and f["loan_interest"] is True
    assert ids(r)[-1] == "close_offer" and r.utterances[-1].text in variants(lines, "close_offer", "after_timeline_finance")


async def test_a_bare_yes_or_no_sets_neither_field_and_is_flagged(tmp_path):
    for said in ("haan", "nahi"):
        call, lines = make(tmp_path)
        await go(call, *TO_LOCATION, "pune 411038")
        r = await call.say(said)
        f = call.record.fields
        assert "timeline" not in f and "loan_interest" not in f and "timeline_finance_ambiguous" in call.record.flags, said
        assert ids(r)[-1] == "close_offer"


async def test_only_what_was_said_is_taken_a_time_alone_or_emi_alone(tmp_path):
    call, lines = make(tmp_path)
    await go(call, *TO_LOCATION, "pune 411038")
    await call.say("2 mahine mein lagwana hai")
    assert call.record.fields["timeline"] and "loan_interest" not in call.record.fields
    call, lines = make(tmp_path)
    await go(call, *TO_LOCATION, "pune 411038")
    await call.say("emi nahi chahiye")
    assert call.record.fields["loan_interest"] is False and "timeline" not in call.record.fields


async def test_the_turn_is_asked_once_whatever_the_answer(tmp_path):
    call, lines = make(tmp_path)
    await go(call, *TO_LOCATION, "pune 411038")
    for _ in range(3):
        await call.say("hmm")
    said = [t.line_id for t in call.record.turns if t.speaker == "bot"]
    assert said.count("ask_timeline_finance") == 1 and "close_offer" in said


async def test_a_volunteered_pair_is_not_asked_and_a_hurried_call_skips_it(tmp_path):
    call, lines = make(tmp_path)
    call.start()
    for t in TO_LOCATION:
        await call.say(t)
    call.record.fields.update(timeline="2 mahine mein", loan_interest=True)  # said earlier, in passing
    r = await call.say("pune 411038")
    assert ids(r)[-1] == "close_offer"
    call, lines = make(tmp_path)
    r = await go(call, "haan", "haan jaldi boliye", "3000", "mere naam par", "lanter 400 sqft", "independent house", "pune 411038")
    assert ids(r)[-1] == "close_offer"


async def test_a_day_named_at_the_timeline_turn_is_the_visit_day_and_the_offer_is_for_that_day(tmp_path):
    for said, near in (("सोमवार को देख सकते हैं", True), ("3 दिन बाद", True), ("अगले हफ्ते", True), ("kal", False), ("haan", False)):
        call, lines = make(tmp_path)
        await go(call, *TO_LOCATION, "pune 411038")
        r = await call.say(said)
        if near:
            assert ids(r)[-1] in ("offer_slots_day", "close_offer_day") and "visit_date" in call.record.fields, said
        else:
            assert ids(r)[-1] == "close_offer" and "visit_date" not in call.record.fields, said


async def test_dont_know_at_the_timeline_turn_ends_it_and_the_call_goes_on(tmp_path):
    """Found replaying a real call: "nahi pata" at the timeline turn asked it again, for ever."""
    for said in ("nahi pata", "पता नहीं"):
        call, lines = make(tmp_path)
        await go(call, *TO_LOCATION, "pune 411038")
        r = await call.say(said)
        assert ids(r)[-1] == "close_offer", said
        said_lines = [t.line_id for t in call.record.turns if t.speaker == "bot"]
        assert said_lines.count("ask_timeline_finance") == 1
