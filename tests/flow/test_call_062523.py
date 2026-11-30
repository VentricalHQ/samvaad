"""From Ashwin's 7.1.0 call (20261127-062523-800c): the cost ladder did not run in the questions loop (the same answer four times), "number बता दो कि कितना पैसा लगेगा"
was answered as "where did you get my number", the house was asked after a combined ownership answer, and ack_negative was said after a plain answer."""
import copy

import pytest
import yaml

from voice_agent.flow.record import Outcome
from voice_agent.lines import LineLibrary, content_file
from voice_agent.nlu import parsers
from voice_agent.nlu.types import Intent, Interpretation
from voice_agent.objections import ObjectionLibrary
from voice_agent.textsim import TextCall, offline_interpret


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def make(tmp_path):
    data = yaml.safe_load(content_file("v7/lead_qualification.yaml").read_text(encoding="utf-8"))
    call = TextCall("Ankita", LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path), offline_interpret,
                    objections=ObjectionLibrary(tmp_path / "bank", questions_seed_path=content_file("v7/questions.yaml")))
    call.controller.live_transfer = False
    return call


def ids(r):
    return [u.line_id for u in r.utterances]


async def go(call, *texts):
    call.start()
    r = None
    for t in texts:
        r = await call.say(t)
    return r


BOOKED = ("जी हां।", "हां बिल्कुल।", "हां, ठीक है।", "2 महीने तक।", "4 से 5000।", "मेरे पापा के नाम पे।", "अपार्टमेंट है।", "सोसाइटी से NOC लेना पड़ेगा।",
          "छत पक्की है।", "20 by 50 feet.", "कल तो नहीं हो पाएगा।", "अगले Sunday.", "दोपहर को।", "घर मेरा Bangalore में है, PIN code मुझे नहीं पता।")
PRICE_ASKS = ["कितना पैसा लगेगा मेरा?", "हाँ, थोड़ा estimate तो दो कि कितना लगेगा पैसा।", "हाँ, आप नहीं बता सकते क्या estimate पैसे का?",
              "हाँ, मुझे पूछना है कि कितना पैसा लगेगा? एक number बताओ।", "अरे इतना frustrate क्यों कर रहे हो? number बता दो ना कि कितना पैसा लगेगा मेरा।"]


async def test_a_combined_ownership_answer_fills_the_house_too_and_the_house_is_not_asked(tmp_path):
    call = make(tmp_path)
    r = await go(call, *BOOKED[:6])
    f = call.record.fields
    assert f["meter_status"] == "family" and f["name_match"] == "family"
    said = [t.line_id for t in call.record.turns if t.speaker == "bot"]
    assert "ask_house_name" not in said and "ask_name_match" not in said and ids(r)[-1] == "ask_property"


async def test_the_cost_ladder_runs_in_the_questions_loop_and_no_reply_repeats(tmp_path):
    call = make(tmp_path)
    r = await go(call, *BOOKED)
    assert call.record.stage == "close"
    r = await call.say("हाँ।")
    assert ids(r) == ["invite_question"]
    said, price_lines = [], []
    for text in PRICE_ASKS:
        r = await call.say(text)
        if r.end_call:
            break
        lines = [i for i in ids(r) if i not in ("any_more_questions", "any_questions")]
        price_lines += lines
    assert "qa_price_total" not in price_lines and "qa_number_source" not in price_lines
    assert len(set(price_lines)) == len(price_lines), price_lines  # never the same reply twice for the same concern
    assert price_lines[0] == "price_deflect" and call.record.outcome == Outcome.QUALIFIED  # the booking stands


async def test_a_yes_to_the_expert_call_offer_at_the_close_is_noted_and_the_booking_stands(tmp_path):
    call = make(tmp_path)
    await go(call, *BOOKED)
    await call.say("हाँ।")
    for text in PRICE_ASKS[:3]:  # deflect, size, quote callback offer
        r = await call.say(text)
    assert ids(r) == ["price_quote_callback"]
    r = await call.say("हाँ, करवा दीजिए।")
    assert r.end_call and call.record.fields.get("expert_callback") is True and call.record.outcome == Outcome.QUALIFIED and "expert_callback" in call.record.flags


async def test_a_number_in_a_price_context_is_a_price_ask_not_the_number_source(tmp_path):
    call = make(tmp_path)
    await go(call, *BOOKED)
    r = await call.say("number बता दो ना कि कितना पैसा लगेगा मेरा।")
    assert "qa_number_source" not in ids(r) and call.controller._price_asks == 1


async def test_ack_negative_is_never_a_plain_ack_after_a_plain_answer(tmp_path):
    for seed in range(40):
        call = make(tmp_path)
        call.controller._rng.seed(seed)
        call.start()
        for t in BOOKED[:9]:
            r = await call.say(t)
            assert "ack_negative" not in ids(r), (seed, t)


async def test_a_concern_ladder_runs_in_the_questions_loop_too(tmp_path):
    call = make(tmp_path)
    await go(call, *BOOKED)
    r1 = await call.say("visit free hai kya?")
    r2 = await call.say("visit ka charge kitna hai?")
    assert ids(r1)[0] != ids(r2)[0] and ids(r2)[0] == "deep_visit"


# ------------------------------------------------------------ from Ashwin's 7.1.0 call 072306-377a

def make_llm(tmp_path, reads):
    call = make(tmp_path)

    async def interpret(text, record):
        return reads.get(text) or await offline_interpret(text, record)

    call.controller.interpret = interpret
    return call


ADDRESS = "हरिधाम building के लेंटर गली में, मंदिर के पास"


async def test_an_address_at_the_property_question_is_not_apartment_and_never_asks_the_noc(tmp_path):
    call = make_llm(tmp_path, {ADDRESS: Interpretation(Intent.ANSWER, {"property_type": "apartment"}, source="llm")})
    r = await go(call, "haan", "haan", "haan", "kuch mahine mein", "3000", "mere naam par")
    assert ids(r)[-1] == "ask_property"
    r = await call.say(ADDRESS)
    assert "property_type" not in call.record.fields and "ask_noc" not in ids(r) and ids(r)[-1] == "ask_property"  # asked again, once
    r = await call.say("independent house")
    assert call.record.fields["property_type"] == "independent" and "ask_noc" not in ids(r)


async def test_a_real_apartment_answer_still_asks_the_noc(tmp_path):
    call = make_llm(tmp_path, {"मेरा apartment है building में": Interpretation(Intent.ANSWER, {"property_type": "apartment"}, source="llm")})
    r = await go(call, "haan", "haan", "haan", "kuch mahine mein", "3000", "mere naam par", "मेरा apartment है building में")
    assert call.record.fields["property_type"] == "apartment" and ids(r)[-1] == "ask_noc"


async def test_number_source_needs_words_about_the_number(tmp_path):
    vague = "ए अंकी आ गया तुम लोगों का?"
    call = make_llm(tmp_path, {vague: Interpretation(Intent.QUESTION, {}, faq_id="qa:number_source", source="llm")})
    await go(call, "haan", "haan", "haan", "kuch mahine mein")
    r = await call.say(vague)
    assert "qa_number_source" not in ids(r)
    for ask in ("mera number kahan se mila", "मेरा नंबर कहां से मिला", "number kisne diya"):  # (a fresh call each: a second company question climbs the ladder)
        call = make(tmp_path)
        await go(call, "haan", "haan", "haan", "kuch mahine mein")
        r = await call.say(ask)
        assert ids(r)[0] == "qa_number_source", ask


async def test_the_reading_says_whether_samvads_pick_was_applied_and_what_blocked_it(tmp_path):
    from voice_agent.flow.controller import Controller  # noqa: F401

    call = make(tmp_path)
    await go(call, "haan", "haan", "haan")  # the timeline is asked next

    def decide(reply):
        turn = next(t for t in reversed(call.record.turns) if t.speaker == "customer")
        turn.chooser = {"ranked": [{"id": "close_offer", "score": 0.9}, {"id": "ask_timeline", "score": 0.1}]}
        return {"ranked": [{"id": "close_offer", "score": 0.9}, {"id": "ask_timeline", "score": 0.1}], "guess": False}

    call.controller.decider = decide
    r = await call.say("kuch mahine mein")  # the bill is asked: close_offer is not allowed before the gates are through
    turn = next(t for t in reversed(call.record.turns) if t.speaker == "customer")
    assert ids(r)[-1] == "ask_bill" and turn.chooser["applied"] is False and turn.chooser["blocked_by"] == "gates_not_passed"


# ------------------------------------------------------------ the ownership answer that names only part of it

TO_OWNERSHIP = ("जी हां।", "हां बिल्कुल।", "हां, ठीक है।", "2 महीने तक।", "4 से 5000।")


def make_with(tmp_path, extra=()):
    data = yaml.safe_load(content_file("v7/lead_qualification.yaml").read_text(encoding="utf-8"))
    data["lines"] += [copy.deepcopy(e) for e in extra]
    call = TextCall("Ankita", LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path), offline_interpret,
                    objections=ObjectionLibrary(tmp_path / "bank", questions_seed_path=content_file("v7/questions.yaml")))
    call.controller.live_transfer = False
    return call


async def test_only_the_meter_named_asks_only_the_house_in_its_short_form(tmp_path):
    call = make(tmp_path)
    r = await go(call, *TO_OWNERSHIP)
    assert ids(r)[-1] == "ask_meter"
    r = await call.say("meter मेरे नाम पे है")
    f = call.record.fields
    assert f["meter_status"] == "self" and "name_match" not in f
    assert ids(r)[-1] == "ask_name_match" and "ask_house_name" not in ids(r) and "ask_meter" not in ids(r)  # "और घर किसके नाम पर है?", not the whole question
    r = await call.say("घर पापा के नाम पे है")
    assert call.record.fields["name_match"] == "family" and ids(r)[-1] == "ask_property"


async def test_only_the_house_named_asks_only_the_meter(tmp_path):
    short = {"id": "ask_meter_only", "tone": "warm", "text": {"normal": ["और बिजली का meter किसके नाम पर है?"]}}
    call = make_with(tmp_path, [short])
    await go(call, *TO_OWNERSHIP)
    r = await call.say("घर मेरे नाम पे है")
    f = call.record.fields
    assert f["name_match"] == "self" and "meter_status" not in f
    assert ids(r)[-1] == "ask_meter_only" and "ask_meter" not in ids(r)
    r = await call.say("meter पापा के नाम पे है")
    assert call.record.fields["meter_status"] == "family" and ids(r)[-1] == "ask_property"


@pytest.mark.parametrize("text", ["दोनों मेरे नाम पे हैं", "सब मेरे नाम पे है", "ghar aur meter dono mere naam par hain", "मेरे नाम पे"])
async def test_both_or_a_bare_owner_fills_both(tmp_path, text):
    call = make(tmp_path)
    await go(call, *TO_OWNERSHIP)
    r = await call.say(text)
    f = call.record.fields
    assert f["meter_status"] == "self" and f["name_match"] == "self" and ids(r)[-1] == "ask_property"
    said = [t.line_id for t in call.record.turns if t.speaker == "bot"]
    assert "ask_house_name" not in said and "ask_name_match" not in said


# ------------------------------------------------------------ from Ashwin's 7.1.0 call 075008-989b

UP_TO_SLOT = ("जी हां।", "हां बिल्कुल।", "हां, ठीक है।", "2 महीने तक।", "4 से 5000।", "मेरे नाम पे।", "independent house", "छत पक्की है।", "20 by 50 feet.")


@pytest.mark.parametrize("text", ["कल तो नहीं हो पाएगा, कल मैं busy हूँ।", "कल मैं available नहीं हूँ", "कल नहीं हो पाएगा, कोई और दिन रख लीजिए", "कोई और date choose करना पड़ेगा"])
async def test_a_day_constraint_at_the_slot_offer_asks_for_another_day_and_never_starts_a_callback(tmp_path, text):
    call = make(tmp_path)
    r = await go(call, *UP_TO_SLOT)
    assert ids(r) == ["close_offer"]
    r = await call.say(text)
    assert ids(r)[-1] in ("ask_preferred_day", "offer_slots_day") and call.record.stage == "slot" and call.record.outcome is None and "callback_confirm" not in ids(r)
    r = await call.say("अगले Sunday")  # a day: the slots for it, the booking goes on
    assert call.record.outcome is None and "callback_close" not in [t.line_id for t in call.record.turns]


async def test_a_busy_reply_to_ask_preferred_day_with_a_day_constraint_is_still_choosing_a_day(tmp_path):
    call = make(tmp_path)
    await go(call, *UP_TO_SLOT)
    await call.say("कल तो नहीं हो पाएगा, कल मैं busy हूँ।")
    r = await call.say("नहीं नहीं, कल मत call कीजिए, कोई और date choose करना पड़ेगा।")
    assert call.record.outcome != Outcome.CALLBACK and "callback_close" not in ids(r) and not r.end_call


async def test_an_explicit_call_later_is_still_a_callback(tmp_path):
    call = make(tmp_path)
    await go(call, *UP_TO_SLOT)
    r = await call.say("अभी बात नहीं हो पाएगी, बाद में call करना")
    assert call.record.stage == "callback_time" and call.record.outcome == Outcome.CALLBACK


async def test_a_plain_busy_without_a_day_is_still_a_callback(tmp_path):
    call = make(tmp_path)
    await go(call, *UP_TO_SLOT)
    await call.say("अभी busy हूँ")
    assert call.record.stage == "callback_time"


async def test_a_confirmation_question_about_the_roof_is_answered_and_the_roof_is_filled(tmp_path):
    line = {"id": "answer_roof_pakka", "tone": "warm", "text": {"normal": ["जी, ज़्यादातर पक्की ही होती है, visit पर confirm हो जाएगा।"]}}
    data = yaml.safe_load(content_file("v7/lead_qualification.yaml").read_text(encoding="utf-8"))
    data["lines"].append(line)
    call = TextCall("Ankita", LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path), offline_interpret,
                    objections=ObjectionLibrary(tmp_path / "bank", questions_seed_path=content_file("v7/questions.yaml")))
    await go(call, "जी हां।", "हां बिल्कुल।", "हां, ठीक है।", "2 महीने तक।", "4 से 5000।", "मेरे नाम पे।", "अपार्टमेंट है।", "सोसाइटी से NOC लेना पड़ेगा।")
    r = await call.say("अगर apartment है तो छत पक्की ही होगी ना?")
    assert ids(r)[0] == "answer_roof_pakka" and call.record.fields["roof_type"] == "rcc" and not r.end_call and ids(r)[-1] != "ask_noc"  # answered, then on to the next question
