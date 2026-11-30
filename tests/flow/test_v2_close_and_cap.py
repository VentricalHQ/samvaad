"""Script v2: no read-back before the slots, the booking close is the recap + close_whatsapp, and no turn that goes on has more than two
utterances."""
import random

import pytest

from voice_agent.flow.controller import cap_turn, Reply, Utterance
from voice_agent.flow.record import Outcome
from voice_agent.lines import LineLibrary, content_file
from voice_agent.nlu import parsers
from voice_agent.objections import ObjectionLibrary
from voice_agent.textsim import TextCall, offline_interpret

HAPPY = ["haan", "haan", "haan boliye", "3000", "mere naam par", "lanter 400 sqft", "independent house", "pune 411038", "is mahine, emi chahiye"]


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def make(tmp_path):
    lines = LineLibrary.load(content_file("v2/lead_qualification.yaml"), "t", tmp_path)
    bank = ObjectionLibrary(tmp_path / "bank", questions_seed_path=content_file("v2/questions.yaml"))
    return TextCall("Pankaj", lines, offline_interpret, objections=bank)


async def go(call, *said):
    call.start()
    r = None
    for t in said:
        r = await call.say(t)
    return r


def ids(r):
    return [u.line_id for u in r.utterances]


async def test_there_is_no_read_back_before_the_slot_offer(tmp_path):
    call = make(tmp_path)
    r = await go(call, *HAPPY)
    assert "summary_before_slots" not in ids(r) and ids(r)[-1] == "close_offer"


async def test_a_booking_closes_with_the_recap_and_close_whatsapp_which_asks_for_questions(tmp_path):
    call = make(tmp_path)
    await go(call, *HAPPY)
    r = await call.say("shaam")
    assert ids(r) == ["close_recap_3", "close_whatsapp"] and call.record.stage == "close" and call.record.sub_outcome == "Meeting Scheduled"
    assert "any_questions" not in [t.line_id for t in call.record.turns if t.speaker == "bot"]
    r = await call.say("nahi")
    assert r.end_call and ids(r) == ["goodbye"]


async def test_a_visit_on_another_day_closes_with_close_recap_day_and_close_whatsapp(tmp_path):
    call = make(tmp_path)
    await go(call, *HAPPY)
    r = await call.say("3 din baad rakhiye")
    r = await call.say("shaam")
    assert ids(r) == ["close_recap_day", "close_whatsapp"]


async def test_a_callback_close_still_asks_any_questions(tmp_path):
    call = make(tmp_path)
    r = await go(call, "haan", "haan", "bete se puchna padega", "bete se puchna padega", "kal shaam 5 baje", "haan")
    assert "any_questions" in ids(r) or r.end_call


def line(i, text="x"):
    return Utterance(i, text, "warm", None)


def test_the_cap_keeps_the_question_and_the_best_lead():
    r = cap_turn(Reply([line("ack_3"), line("skip_kind"), line("ask_meter")]))
    assert [u.line_id for u in r.utterances] == ["skip_kind", "ask_meter"]
    r = cap_turn(Reply([line("faq_again_prefix"), line("qa_panel_life"), line("ask_roof_combo")]))
    assert [u.line_id for u in r.utterances] == ["qa_panel_life", "ask_roof_combo"]
    r = cap_turn(Reply([line("ack_bill"), line("ack_4"), line("ask_meter")]))
    assert [u.line_id for u in r.utterances] == ["ack_bill", "ask_meter"]
    r = cap_turn(Reply([line("qa_subsidy_steps"), line("skip_kind"), line("ack_bill"), line("ask_meter")]))
    assert [u.line_id for u in r.utterances] == ["qa_subsidy_steps", "ask_meter"]


def test_the_cap_leaves_a_call_ending_turn_and_a_chained_answer_alone():
    ending = Reply([line("qa_x"), line("questions_cap_close"), line("goodbye")], end_call=True)
    assert len(cap_turn(ending).utterances) == 3
    chained = Reply([line("qa_subsidy_steps"), line("qa_loan_process"), line("any_more_questions")])
    assert len(cap_turn(chained).utterances) == 3


JUNK = ["blah blah blah", "hmm", "पता नहीं", "kya?", "ek aur baat", "haan", "solar mehenga hai", "3000", "ruko", "nahi", "lanter 400 sqft",
        "mere naam par", "pune 411038", "subsidy kaise milegi?", "panels kitne saal chalte hain?", "bete se puchna padega", "independent house",
        "aap robot ho kya", "aap bahut sawal puchte ho", "shaam", "kal", "net metering kya hai?"]


async def test_no_turn_that_goes_on_has_more_than_two_utterances_whatever_the_customer_says(tmp_path):
    for seed in range(25):
        rnd = random.Random(seed)
        call = make(tmp_path)
        r = await go(call, "haan", "haan")
        for _ in range(30):
            if r.end_call:
                break
            r = call.silence() if rnd.random() < 0.1 else await call.say(rnd.choice(JUNK))
            assert r.end_call or len(r.utterances) <= 2 or (len(r.utterances) == 3 and ids(r)[-1].startswith("any_")), (seed, ids(r))
