"""Part 2 of Ashwin's calls 124425-50f2, 124747-6f17, 125057-97ff: don't-know phrases, a rhetorical yes, why-is-the-slot-asked, the preferred-day loop, no "समझ गई"."""
import copy

import pytest
import yaml

from voice_agent.flow.record import Outcome
from frozen_content import content_file
from voice_agent.lines import LineLibrary
from voice_agent.nlu import parsers
from voice_agent.nlu.parsers import parse_for_stage
from voice_agent.nlu.types import Intent
from voice_agent.objections import ObjectionLibrary
from voice_agent.textsim import TextCall, offline_interpret
from datetime import date

TODAY = date(2026, 11, 27)


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def ids(r):
    return [u.line_id for u in r.utterances if not u.line_id.startswith("ack_")]


def make(tmp_path, folder="v9"):
    data = yaml.safe_load(content_file(f"{folder}/lead_qualification.yaml").read_text(encoding="utf-8"))
    call = TextCall("Ashwin", LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path), offline_interpret,
                    objections=ObjectionLibrary(tmp_path / "bank", questions_seed_path=content_file(f"{folder}/questions.yaml")))
    call.controller.live_transfer = False
    call.controller._today = TODAY
    return call


@pytest.mark.parametrize("said", ["याद नहीं है", "अंदाज़ा नहीं है", "मुझे याद नहीं", "पता नहीं", "yaad nahi hai", "andaza nahi hai"])
def test_these_are_dont_know(said):
    assert parse_for_stage("roof_area", said).intent == Intent.DONT_KNOW


async def test_a_dont_know_phrase_at_the_roof_size_gets_the_simpler_question_never_didnt_hear(tmp_path):
    call = make(tmp_path)
    call.start()
    for said in ("haan", "haan", "haan", "haan", "3000", "haan laga hai", "mere naam par", "lenter"):
        r = await call.say(said)
    assert ids(r)[-1] == "ask_roof_area"
    r = await call.say("मुझे याद नहीं है")
    assert ids(r) == ["ask_roof_area_help"] and "reask_prefix" not in [u.line_id for u in r.utterances]


def test_a_rhetorical_yes_is_a_yes():
    assert parse_for_stage("meter_present", "हाँ, अगर नहीं लगा होता तो bill कैसे आता?").fields == {"meter_present": True}


async def _to_the_slot(call):
    call.start()
    for said in ("haan", "haan", "haan", "haan", "3000", "haan laga hai", "mere naam par", "lenter", "400 sqft", "independent house", "2 mahine mein"):
        r = await call.say(said)
    assert ids(r)[-1] == "close_offer"


async def test_why_is_the_slot_asked_is_explained_not_noted_as_a_question(tmp_path):
    call = make(tmp_path)
    await _to_the_slot(call)
    r = await call.say("किस लिए पूछ रही हैं?")
    assert ids(r) == ["slot_explain"] and "question_noted" not in [u.line_id for u in r.utterances]


async def test_preferred_day_is_never_asked_twice_in_a_row_and_a_far_date_is_noted_as_text(tmp_path):
    call = make(tmp_path)
    await _to_the_slot(call)
    r = await call.say("कल नहीं हो पाएगा")
    assert ids(r) == ["ask_preferred_day"]
    r = await call.say("next month में कोई भी date")  # not a day the parser reads
    assert ids(r) == ["ask_any_date_time"]
    r = await call.say("जब भी आपको ठीक लगे")
    assert call.record.fields.get("preferred_date_text") and call.record.fields.get("slot_unconfirmed") is True
    said = [t.line_id for t in call.record.turns if t.speaker == "bot"]
    assert said.count("ask_preferred_day") == 1


async def test_a_named_date_beyond_14_days_is_kept_and_only_the_time_is_asked_not_a_follow_up(tmp_path):
    call = make(tmp_path)
    await _to_the_slot(call)
    await call.say("कल नहीं हो पाएगा")
    r = await call.say("5 जनवरी")
    assert call.record.fields["visit_date"] == "2027-01-05" and ids(r) == ["offer_slots_day"]
    assert call.record.sub_outcome != "Future Follow Up"


async def test_no_samajh_gayi_as_a_filler(tmp_path):
    from voice_agent.flow.controller import _UNDERSTOOD_ACK

    assert _UNDERSTOOD_ACK.search("जी, समझ गई।") and not _UNDERSTOOD_ACK.search("जी, अच्छा।")
    call = make(tmp_path)
    call.start()
    for _ in range(30):
        pooled = call.controller._pooled_ack("normal")
        assert not any(_UNDERSTOOD_ACK.search(u.text) for u in pooled)
        call.controller._acks_said.clear()


async def test_the_bill_and_the_govt_meter_in_one_answer_are_both_kept(tmp_path):
    call = make(tmp_path)
    call.start()
    for said in ("haan", "haan", "haan", "haan"):
        r = await call.say(said)
    assert ids(r)[-1] == "ask_bill"
    r = await call.say("बिल चार हज़ार आता है और सरकारी meter लगा है")
    f = call.record.fields
    assert f["bill_amount"] == 4000 and f.get("meter_present") is True
    assert ids(r)[-1] == "ask_meter"  # the govt-meter question is skipped, the owner is next


async def test_a_volunteered_no_meter_is_confirmed_before_it_ends_the_call(tmp_path):
    call = make(tmp_path)
    call.start()
    for said in ("haan", "haan", "haan", "haan"):
        await call.say(said)
    r = await call.say("बिल 4000 आता है, meter नहीं लगा है अभी")
    assert call.record.fields["bill_amount"] == 4000 and not r.end_call  # (confirmed first: heard before its own question)


async def test_what_is_volunteered_follows_the_scripts_own_order(tmp_path):
    call = make(tmp_path)
    call.start()
    order = ["pitch", "bill", "meter_present", "meter", "name_match", "property", "noc", "roof_type", "roof_pipe", "roof_area", "timeline", "slot", "location"]
    call.controller._flow["order"] = order
    call.controller._scan = [*call.controller._scan[:3], *order]
    for said in ("haan", "haan", "haan", "haan", "3000", "haan laga hai", "mere naam par"):
        r = await call.say(said)
    assert ids(r)[-1] == "ask_property"
    r = await call.say("independent घर है, छत लेंटर की है")
    assert call.record.fields["roof_type"] == "rcc" and ids(r)[-1] == "ask_roof_area"  # the roof type is kept: the roof comes after the property in this order


@pytest.mark.parametrize("folder", ["v9", "live_sop", "v9_rohit", "v10_own"])
async def test_an_unrelated_question_gets_one_polite_line_then_the_pending_question_never_a_noted_one(tmp_path, folder):
    call = make(tmp_path, folder)
    call.start()
    for said in ("haan", "haan", "haan", "haan"):
        r = await call.say(said)
    asked = ids(r)[-1]
    r = await call.say("IPL में कौन जीतेगा?")
    assert ids(r)[0] == "off_topic" and ids(r)[-1] == asked and "question_noted" not in [u.line_id for u in r.utterances]
    male = folder.endswith("rohit")
    assert ("पाऊँगा" in r.utterances[0].text) == male and ("पाऊँगी" in r.utterances[0].text) != male


async def test_declining_the_quote_callback_asks_the_bill_afresh_without_didnt_hear(tmp_path):
    call = make(tmp_path)
    call.start()
    for said in ("haan", "haan", "पहले बताइए पैसा कितना लगेगा?", "नहीं, पहले cost बताइए solar का कितना खर्चा है", "कुल कितने का पड़ेगा, price बताओ"):
        r = await call.say(said)
    assert ids(r) == ["price_quote_callback"]
    r = await call.say("नहीं, visit ही रख दीजिए")
    assert "reask_prefix" not in [u.line_id for u in r.utterances] and ids(r)[-1] == "ask_bill"
