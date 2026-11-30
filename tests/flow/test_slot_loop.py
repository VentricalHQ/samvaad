"""Ashwin's live call 20261127-115023-f878 (Pari, 9.0.0): the slot stage looped ten times on offer_slots_day. The customer's days ("10 दिन बाद", "next to next Sunday", "अगले हफ्ते का
Sunday", "रविवार") were not read or read as the wrong day, and the same offer came again and again. Today is Friday 27 November 2026."""
import copy
import pathlib
from datetime import date

import pytest
import yaml

from voice_agent.flow.record import Outcome
from voice_agent.lines import LineLibrary, content_file
from voice_agent.nlu import parsers
from voice_agent.nlu.parsers import parse_day_slot
from voice_agent.objections import ObjectionLibrary
from voice_agent.textsim import TextCall, offline_interpret

TODAY = date(2026, 11, 27)


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def ids(r):
    return [u.line_id for u in r.utterances if not u.line_id.startswith("ack_")]


def texts(r):
    return " ".join(u.text for u in r.utterances)


FROZEN = pathlib.Path(__file__).parents[1] / "fixtures" / "sop_roof_first"  # the SOP script as it was tested (roof before property and NOC): the live script's order is the product's to change


def where(folder, name):
    if folder == "live_sop":  # the live SOP script, whatever order it asks in
        return content_file(f"v9/{name}")
    return FROZEN / name if folder == "sop_roof_first" else content_file(f"{folder}/{name}")


ORDER = {"folder": "sop_roof_first"}


@pytest.fixture(autouse=True, params=["sop_roof_first", "live_sop"])
def _script_order(request):
    """Every scenario runs on the frozen roof-first script and on the live one (property and NOC before the roof)."""
    ORDER["folder"] = request.param


def make(tmp_path, folder=None):
    folder = folder or ORDER["folder"]
    data = yaml.safe_load(where(folder, "lead_qualification.yaml").read_text(encoding="utf-8"))
    call = TextCall("Ashwin", LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path), offline_interpret,
                    objections=ObjectionLibrary(tmp_path / "bank", questions_seed_path=where(folder, "questions.yaml")))
    call.controller.live_transfer = False
    call.controller._today = TODAY
    return call


ANSWERS = {"ask_bill": "3000", "ask_meter_present": "haan laga hai", "ask_meter": "mere naam par", "ask_name_match": "mere naam par", "ask_property": "independent house",
           "ask_noc": "haan mil jayega", "ask_roof_combo": "lenter", "ask_roof_type": "lenter", "ask_roof_pipe": "haan", "ask_roof_area": "400 sqft", "ask_timeline": "2 mahine mein"}


async def to_the_slot_offer(call):
    call.start()
    for said in ("haan", "haan", "haan", "haan"):
        r = await call.say(said)
    for _ in range(14):  # answers whatever is asked, so any gate order gets to the slot offer
        if ids(r)[-1] == "close_offer":
            break
        assert ids(r)[-1] in ANSWERS, f"no answer prepared for {ids(r)}"
        r = await call.say(ANSWERS[ids(r)[-1]])
    assert ids(r)[-1] == "close_offer"
    return r


@pytest.mark.parametrize("said,expected", [
    ("रविवार", date(2026, 11, 29)), ("Sunday", date(2026, 11, 29)), ("इतवार", date(2026, 11, 29)), ("अगला रविवार", date(2026, 11, 29)),
    ("next to next Sunday", date(2026, 12, 6)), ("उसके अगले रविवार", date(2026, 12, 6)), ("दूसरे रविवार", date(2026, 12, 6)),
    ("अगले हफ्ते का Sunday", date(2026, 12, 6)), ("अगले हफ्ते के Sunday", date(2026, 12, 6)), ("next week Sunday", date(2026, 12, 6)),
    ("अगले हफ्ते", date(2026, 11, 30)), ("10 दिन बाद", date(2026, 12, 7)), ("दस दिन बाद", date(2026, 12, 7)),
    ("कल", date(2026, 11, 28)), ("परसों", date(2026, 11, 29)), ("सोमवार", date(2026, 11, 30)), ("शुक्रवार", date(2026, 12, 4)),
    ("5 दिसंबर", date(2026, 12, 5)),
])
def test_the_days_the_customer_names_are_read_right(said, expected):
    assert parse_day_slot(said, TODAY)[0] == expected


async def test_a_named_day_gets_its_own_slots_with_the_right_date(tmp_path):
    call = make(tmp_path)
    await to_the_slot_offer(call)
    r = await call.say("अगले हफ्ते का Sunday")
    assert ids(r) == ["offer_slots_day"] and "रविवार, 6 दिसंबर" in texts(r)


async def test_the_replayed_call_never_makes_the_same_offer_a_third_time_and_books_as_noted(tmp_path):
    call = make(tmp_path)
    await to_the_slot_offer(call)
    offers = 1
    r = await call.say("हम्म")  # not a slot, not a day
    offers += ids(r)[-1] in ("close_offer", "offer_slots_day")
    r = await call.say("आप सुन ही नहीं रही हैं, पहले बात पूरी सुनिए")
    assert ids(r)[-1] == "ask_any_date_time" and not r.end_call  # sorry, and any date and time (never a third offer)
    r = await call.say("जब भी आपकी team को ठीक लगे")
    assert call.record.fields.get("slot_unconfirmed") is True and "slot" not in call.record.fields
    assert ids(r) == ["slot_noted", "ask_location"]  # noted, the team confirms on WhatsApp; the city is still taken
    r = await call.say("Pune 411038")
    assert ids(r)[-1] == "close_whatsapp"
    assert call.record.outcome == Outcome.QUALIFIED and call.record.sub_outcome == "Meeting Scheduled"
    assert call.record.fields["preferred_date_text"] and "pincode" in call.record.fields
    said = [t.line_id for t in call.record.turns if t.speaker == "bot"]
    assert said.count("close_offer") + said.count("offer_slots_day") <= 2


async def test_two_offers_without_a_match_switch_to_any_date_and_time(tmp_path):
    call = make(tmp_path)
    await to_the_slot_offer(call)
    seen = []
    for _ in range(4):
        r = await call.say("पता नहीं")
        seen.append(ids(r)[-1])
        if ids(r)[-1] == "ask_any_date_time":
            break
    assert seen[-1] == "ask_any_date_time"
    assert max(seen.count("close_offer"), seen.count("offer_slots_day")) <= 1  # (the first offer was before these)


async def test_a_day_and_a_time_in_the_free_reply_are_booked_normally(tmp_path):
    call = make(tmp_path)
    await to_the_slot_offer(call)
    await call.say("आप सुन ही नहीं रही")
    await call.say("रविवार सुबह")
    f = call.record.fields
    assert f["slot"] == 1 and f["visit_date"] == "2026-11-29" and "slot_unconfirmed" not in f


async def test_a_no_at_the_slot_stage_is_one_rebuttal_then_a_close_not_the_same_offer_again(tmp_path):
    call = make(tmp_path)
    await to_the_slot_offer(call)
    r = await call.say("नहीं चाहिए")
    r2 = await call.say("नहीं, नहीं चाहिए")
    said = [t.line_id for t in call.record.turns if t.speaker == "bot"]
    assert said.count("close_offer") <= 2 and (r2.end_call or ids(r2)[-1] != "close_offer")


@pytest.mark.parametrize("said,expected", [("अगले महीने 10th December को", date(2026, 12, 10)), ("10 दिसंबर", date(2026, 12, 10)), ("दस दिसंबर", date(2026, 12, 10)),
                                           ("दस तारीख", date(2026, 12, 10)), ("next month 10th", date(2026, 12, 10)), ("Thursday 10 December", date(2026, 12, 10)),
                                           ("पाँच दिसंबर", date(2026, 12, 5))])
def test_an_explicit_date_is_read_whatever_the_distance(said, expected):
    assert parse_day_slot(said, TODAY)[0] == expected


async def test_a_clear_date_with_no_time_asks_only_the_time_never_any_date_and_time(tmp_path):
    call = make(tmp_path)
    await to_the_slot_offer(call)
    r = await call.say("कल नहीं हो पाएगा")
    assert ids(r) == ["ask_preferred_day"]
    r = await call.say("अगले महीने 10th December को")
    assert ids(r) == ["offer_slots_day"] and "10 दिसंबर" in texts(r)  # the date is kept, only the time is asked
    r = await call.say("साढ़े नौ")
    assert call.record.fields["slot"] == 1 and call.record.fields["visit_date"] == "2026-12-10"
    said = [t.line_id for t in call.record.turns if t.speaker == "bot"]
    assert "ask_any_date_time" not in said


async def test_a_date_and_a_time_beyond_the_calendar_are_booked_as_said(tmp_path):
    call = make(tmp_path)
    await to_the_slot_offer(call)
    await call.say("कल नहीं हो पाएगा")
    await call.say("10 दिसंबर सुबह")
    f = call.record.fields
    assert f["slot"] == 1 and f["visit_date"] == "2026-12-10" and "slot_unconfirmed" not in f
