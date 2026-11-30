"""From Ashwin's call 20261126-192932-063c: a later visit day taken for a callback, wrong FAQ answers at the end, an abrupt close,
a NOC answer heard as a question, a generic ack after a full roof answer."""
import random
from datetime import date, timedelta

import pytest

from voice_agent.flow.record import Outcome
from voice_agent.lines import content_file
from voice_agent.nlu import parsers
from voice_agent.nlu.parsers import parse_day, parse_for_stage
from voice_agent.nlu.types import Intent, Interpretation
from voice_agent.objections import ObjectionLibrary
from voice_agent.textsim import TextCall, load_lines

TO_CLOSE = ["haan", "haan", "solar lagwana hai", "haan", "3000", "mere naam par", "lanter 400 sqft", "independent house", "pune 411038"]
DAY_OFFER = {"close_offer_day", "offer_slots_day"}
LATER = "जी मैं अगले 3 दिन available नहीं हूँ, तो उसके बाद ही रख सकते हैं।"


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


async def interpret(text, record):
    return Interpretation(Intent.OTHER, {}, source="llm")


TODAY = date(2026, 11, 25)  # a Wednesday: "सोमवार" and "अगले हफ्ते" are not tomorrow whatever day the tests run


def make(tmp_path, llm=None):
    bank = ObjectionLibrary(tmp_path, questions_seed_path=content_file("questions.yaml"))
    call = TextCall("Pankaj", load_lines(), llm or interpret, objections=bank)
    call.controller._today = TODAY
    return call


async def go(call, *texts):
    call.start()
    r = None
    for t in texts:
        r = await call.say(t)
    return r


def ids(r):
    return [u.line_id for u in r.utterances]


# ============================================================ P1-a: a later VISIT is not a callback

async def test_a_visit_wanted_after_three_days_is_booked_for_that_day_not_taken_as_a_callback(tmp_path):
    call = make(tmp_path)
    r = await go(call, *TO_CLOSE, LATER)
    rec = call.record
    assert rec.fields["visit_date"] == (TODAY + timedelta(days=4)).isoformat()
    assert DAY_OFFER & set(ids(r)) and "ask_callback_time" not in ids(r) and rec.stage == "slot"
    await call.say("subah")
    assert rec.sub_outcome == "Meeting Scheduled" and rec.outcome == Outcome.QUALIFIED


@pytest.mark.parametrize("text", ["3 दिन बाद कीजिए।", "अगले हफ्ते रख लो", "सोमवार को रख दीजिए"])
async def test_other_visit_days_at_the_offer_go_to_that_days_slots(tmp_path, text):
    call = make(tmp_path)
    r = await go(call, *TO_CLOSE, text)
    assert DAY_OFFER & set(ids(r)) and call.record.outcome is None


async def test_a_real_callback_request_at_the_offer_is_still_a_callback(tmp_path):
    call = make(tmp_path)
    r = await go(call, *TO_CLOSE, "abhi baat nahi kar sakta, parso call karna")
    assert not DAY_OFFER & set(ids(r))


def test_the_days_unavailable_phrase_means_the_day_after_them():
    today = date(2026, 11, 27)
    assert parse_day(LATER, today) == today + timedelta(days=4)


# ============================================================ P1-b: FAQ answers at the end

async def test_loan_or_subsidy_process_answers_both_parts(tmp_path):
    call = make(tmp_path)
    await go(call, *TO_CLOSE, "subah")
    r = await call.say("loan या subsidy का क्या process है?")
    assert ids(r)[:2] == ["qa_subsidy_steps", "qa_loan_process"]


async def test_help_with_discom_registration_is_the_discom_paperwork_answer(tmp_path):
    call = make(tmp_path)
    await go(call, *TO_CLOSE, "subah")
    r = await call.say("Discom पे registration करने के लिए क्या Solar Square मेरी help करेगा?")
    assert ids(r)[0] == "qa_discom_paperwork" and "qa_panel_life" not in ids(r)


async def test_a_follow_up_about_the_process_stays_on_the_last_topic(tmp_path):
    call = make(tmp_path)
    await go(call, *TO_CLOSE, "subah")
    await call.say("subsidy का क्या process है?")
    r = await call.say("ये कैसे कर सकता हूँ मैं process या Solar Square मेरी help करेगा?")
    assert "qa_panel_life" not in ids(r) and ids(r)[0] in ("faq_again_prefix", "qa_subsidy_steps", "qa_discom_paperwork")


async def test_i_was_asking_about_x_is_a_correction_and_never_gets_the_same_wrong_answer_again(tmp_path):
    call = make(tmp_path)
    await go(call, *TO_CLOSE, "subah")
    await call.say("panels कितने साल चलते हैं?")
    r = await call.say("मैं Discom के बारे में पूछ रहा था। Discom पे registration करने के लिए क्या Solar Square मेरी help करेगा?")
    assert ids(r)[0] == "qa_discom_paperwork" and "faq_again_prefix" not in ids(r)


async def test_the_again_prefix_is_only_for_the_same_topic_asked_again(tmp_path):
    call = make(tmp_path)
    await go(call, *TO_CLOSE, "subah")
    await call.say("panels कितने साल चलते हैं?")
    r = await call.say("subsidy कैसे मिलती है?")
    assert "faq_again_prefix" not in ids(r)
    r = await call.say("panels कितने साल चलते हैं?")
    assert ids(r)[0] == "faq_again_prefix"


# ============================================================ P1-c: the cap closes politely

async def test_after_the_question_cap_a_polite_line_comes_before_the_close(tmp_path):
    call = make(tmp_path)
    await go(call, *TO_CLOSE, "subah")
    for q in ["panels कितने साल चलते हैं?", "subsidy कैसे मिलती है?"]:
        await call.say(q)
    r = await call.say("net metering क्या होती है?")
    assert r.end_call and ids(r)[-2:] == ["questions_cap_close", "goodbye"], ids(r)


# ============================================================ P2-a: a NOC answer is an answer

@pytest.mark.parametrize("text", ["सोसाइटी से NOC लेना होगा।", "society se noc lena hoga", "NOC लेना पड़ेगा"])
def test_needing_a_noc_is_the_answer_to_the_noc_question(text):
    p = parse_for_stage("noc", text)
    assert p is not None and p.intent == Intent.ANSWER and p.fields == {"noc_ok": True}  # they will get it


# ============================================================ P2-b: the roof answer is said back

async def test_a_full_roof_and_size_answer_is_said_back_not_a_generic_ack(tmp_path):
    call = make(tmp_path)
    r = await go(call, "haan", "haan", "solar lagwana hai", "haan", "3000", "mere naam par", "lanter 400 sqft")
    assert "say_back_roof_size" in ids(r)


# ============================================================ the context stored on each customer turn

async def test_each_customer_turn_keeps_the_stage_and_topic_it_was_said_in(tmp_path):
    call = make(tmp_path)
    await go(call, *TO_CLOSE, "subah")
    await call.say("subsidy कैसे मिलती है?")
    await call.say("ये process कैसे होगा?")
    turns = [t for t in call.record.turns if t.speaker == "customer"]
    assert turns[0].stage == "identity" and turns[0].topic == "identity"
    assert turns[-1].stage == "close" and turns[-1].topic == "subsidy_steps"  # the topic answered just before
    assert call.controller.current_topic == "subsidy_steps"
    await call.say("nahi")
    assert call.record.turns[-1].speaker == "bot"


async def test_a_noc_answer_with_no_question_in_it_is_not_answered_as_a_faq_and_the_call_moves_on(tmp_path):
    call = make(tmp_path)
    r = await go(call, "haan", "haan", "solar lagwana hai", "haan", "3000", "mere naam par", "lanter 400 sqft", "apartment hai")
    assert ids(r)[-1] == "ask_noc"
    r = await call.say("सोसाइटी से NOC लेना होगा।")
    assert not any(i.startswith(("qa_", "faq_")) for i in ids(r)) and ids(r)[-1] == "ask_location" and call.record.fields["noc_ok"] is True


# ---------------------------------------------------------------- Ashwin's test call on 4.0.0: two bugs at the close

@pytest.mark.parametrize("text,days", [("मैं अगले 3 दिन available नहीं हूँ।", 4), ("agle 3 din available nahi hoon", 4), ("अगले 5 दिन नहीं हूँ", 6),
                                       ("next 3 days not available", 4), ("मैं अगले 3 दिन busy रहूँगा", 4)])
def test_not_available_for_the_next_n_days_is_the_day_after(text, days):
    today = date(2026, 11, 27)
    assert parse_day(text, today) == today + timedelta(days=days)


@pytest.mark.parametrize("text", ["अगले 3 दिन में आ जाइए", "agle 3 din mein aa jaiye available hoon", "मैं अगले हफ्ते available हूँ"])
def test_available_in_the_next_days_is_not_the_day_after_them(text):
    today = date(2026, 11, 27)
    assert parse_day(text, today) != today + timedelta(days=4)


async def test_not_available_for_the_next_n_days_at_the_close_offer_offers_that_days_slots(tmp_path):
    call = make(tmp_path)
    r = await go(call, *TO_CLOSE, "मैं अगले 3 दिन available नहीं हूँ।")
    assert DAY_OFFER & set(ids(r)) and call.record.fields["visit_date"] == (TODAY + timedelta(days=4)).isoformat()
    assert ids(r)[-1] != "close_offer"  # (it used to offer tomorrow again)


GO_AHEAD = {"close_go_ahead": {"normal": ["जी, पूछिए।"]}}


def with_go_ahead(tmp_path):
    import copy

    import yaml

    from voice_agent.lines import LineLibrary, content_file
    from voice_agent.objections import ObjectionLibrary
    from voice_agent.textsim import TextCall

    data = yaml.safe_load(content_file("v2/lead_qualification.yaml").read_text(encoding="utf-8"))
    data["lines"].append({"id": "close_go_ahead", "tone": "warm", "text": copy.deepcopy(GO_AHEAD["close_go_ahead"])})
    return TextCall("Pankaj", LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path), interpret, objections=ObjectionLibrary(tmp_path / "bank", questions_seed_path=content_file("v2/questions.yaml")))


V2_CLOSE = ["haan", "haan", "3000", "mere naam par", "lanter 400 sqft", "independent house", "pune 411038", "is mahine, emi chahiye", "shaam"]


@pytest.mark.parametrize("yes", ["जी हां।", "haan", "haan ji hai"])
async def test_a_yes_to_any_questions_means_go_ahead_not_goodbye(tmp_path, yes):
    call = with_go_ahead(tmp_path)
    r = await go(call, *V2_CLOSE)
    assert ids(r)[-1] == "close_whatsapp"
    r = await call.say(yes)
    assert ids(r) == ["close_go_ahead"] and not r.end_call
    r = await call.say("subsidy कैसे मिलती है?")
    assert not r.end_call and ids(r)[0].startswith("qa_")
    r = await call.say("nahi bas")
    assert r.end_call and ids(r) == ["goodbye"]


async def test_a_no_still_says_goodbye_and_a_second_bare_yes_does_not_loop(tmp_path):
    call = with_go_ahead(tmp_path)
    await go(call, *V2_CLOSE)
    r = await call.say("nahi")
    assert r.end_call and ids(r) == ["goodbye"]
    call = with_go_ahead(tmp_path)
    await go(call, *V2_CLOSE)
    await call.say("haan")
    r = await call.say("haan")  # still nothing to ask
    assert r.end_call


async def test_without_the_go_ahead_line_a_yes_gets_the_more_questions_prompt(tmp_path):
    call = make(tmp_path)
    await go(call, *TO_CLOSE, "shaam")
    r = await call.say("haan")
    assert not r.end_call and ids(r)[-1] in ("any_more_questions",)
