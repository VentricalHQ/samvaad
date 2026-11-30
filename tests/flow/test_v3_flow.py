"""Script 3.0.0 (content/v3/lead_qualification.yaml): its flow flags are on, and the rest of the call is the v2 call."""
import random

import pytest

from voice_agent.flow.record import Outcome
from voice_agent.lines import LineLibrary, content_file
from voice_agent.nlu import parsers
from voice_agent.nlu.types import Intent, Interpretation, Sentiment
from voice_agent.objections import ObjectionLibrary
from voice_agent.textsim import TextCall, offline_interpret


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def make(tmp_path, interpret=offline_interpret):
    lines = LineLibrary.load(content_file("v3/lead_qualification.yaml"), "t", tmp_path)
    bank = ObjectionLibrary(tmp_path / "bank", seed_path=content_file("objections.yaml"), questions_seed_path=content_file("questions.yaml"),
                            extra_seed_paths=[content_file("v2/objections.yaml"), content_file("v3/objections.yaml")],
                            extra_questions_paths=[content_file("v2/questions.yaml"), content_file("v3/questions.yaml")])
    return TextCall("Pankaj", lines, interpret, objections=bank), lines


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


async def test_script_3_runs_the_v2_flow_with_its_flags_on(tmp_path):
    call, lines = make(tmp_path)
    r = await go(call, "haan", "haan")
    assert call.controller._v2 and call.controller._major == 3 and call.controller.ack_rate == 0.35 and call.controller._flow["negative_ack"] is True
    assert ids(r) == ["pitch_visit", "ask_bill"] and call.record.script["version"].startswith("3.")
    assert len(r.utterances[0].text.split()) + len(r.utterances[1].text.split()) <= 20


async def test_the_roof_question_asks_only_the_type_after_the_pitch_and_the_size_follows(tmp_path):
    call, lines = make(tmp_path)
    r = await go(call, "haan", "haan naya ghar bana rahe hain")  # a new house: the roof is the first question
    assert ids(r) == ["pitch_visit", "ask_roof_combo"] and r.utterances[1].text in variants(lines, "ask_roof_combo", "after_pitch")
    r = await call.say("lanter hai")
    assert ids(r)[-1] == "ask_roof_area" and call.record.fields["roof_type"] == "rcc"
    r = await call.say("400 sqft")
    assert call.record.fields["roof_area_sqft"] == 400


async def test_a_meter_in_the_familys_name_asks_the_house_name_next(tmp_path):
    call, lines = make(tmp_path)
    r = await go(call, "haan", "haan", "3000", "papa ke naam par hai")
    assert ids(r)[-1] == "ask_house_name"
    r = await call.say("haan ghar bhi papa ke naam par hai")
    assert ids(r)[-1] == "ask_roof_combo"


async def test_a_second_worry_is_acknowledged_with_the_dedicated_line_and_the_call_goes_on(tmp_path):
    call, lines = make(tmp_path)
    await go(call, "haan", "haan", "3000")
    r = await call.say("solar bahut mehenga hota hai")
    assert ids(r)[0] == "rebuttal_price"
    r = await call.say("barish mein toh kaam nahi karega")
    assert ids(r)[0] == "ack_negative" and ids(r)[-1] == "ask_meter" and not any(i.startswith("rebuttal_") for i in ids(r))
    assert r.utterances[0].text in variants(lines, "ack_negative", "normal")


async def test_a_full_booking_still_closes_with_the_recap_and_close_whatsapp(tmp_path):
    call, lines = make(tmp_path)
    await go(call, "haan", "haan", "3000", "mere naam par", "lanter 400 sqft", "independent house", "pune 411038", "is mahine, emi chahiye")
    r = await call.say("shaam")
    assert ids(r) == ["close_recap_3", "close_whatsapp"] and call.record.sub_outcome == "Meeting Scheduled" and call.record.outcome == Outcome.QUALIFIED


async def test_the_rebuttals_come_from_the_script_2_bank_until_script_3_has_its_own(tmp_path):
    call, lines = make(tmp_path)
    await go(call, "haan", "haan", "3000")
    r = await call.say("solar bahut mehenga hota hai")
    import yaml
    v2_rows = {x["text"] for name in ("v2", "v3") for x in yaml.safe_load(open(content_file(f"{name}/objections.yaml"), encoding="utf-8"))
               if x["type"] == "price" and x["kind"] == "rebuttal" and str(x.get("script")) == "2"}  # (the v3 file carries 2.1's rewording, still tagged 2)
    assert r.utterances[0].text in v2_rows


JUNK = ["blah blah blah", "hmm", "पता नहीं", "kya?", "ek aur baat", "haan", "solar mehenga hai", "3000", "ruko", "nahi", "lanter 400 sqft",
        "mere naam par", "papa ke naam par", "pune 411038", "subsidy kaise milegi?", "bete se puchna padega", "independent house",
        "aap bahut sawal puchte ho", "shaam", "kal", "baarish mein kaam karega kya"]


async def test_no_turn_that_goes_on_has_more_than_two_utterances_in_script_3_either(tmp_path):
    for seed in range(20):
        rnd = random.Random(seed)
        call, lines = make(tmp_path)
        r = await go(call, "haan", "haan")
        for _ in range(30):
            if r.end_call:
                break
            r = call.silence() if rnd.random() < 0.1 else await call.say(rnd.choice(JUNK))
            assert r.end_call or len(r.utterances) <= 2 or (len(r.utterances) == 3 and ids(r)[-1].startswith("any_")), (seed, ids(r))
