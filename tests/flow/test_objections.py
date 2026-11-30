"""Objection handling: rebut, steer back, escalate on repeats, cap the rebuttals, and never count it as a failed answer."""
import pytest

from voice_agent.flow.controller import Controller, Utterance
from voice_agent.flow.record import CallRecord, Outcome
from voice_agent.nlu.types import Intent, Interpretation, Sentiment


class Lines:
    def __init__(self):
        self.moods = {}

    def line(self, line_id, mood="normal", **values):
        if line_id in ("ack_bill", "ack_city", "summary_before_slots"):
            raise KeyError(line_id)  # optional naturalness lines: covered by test_naturalness.py
        self.moods.setdefault(line_id, []).append(mood)
        return Utterance(line_id, line_id, "warm", None)


class PoolLines(Lines):
    IDS = ["ack_1", "ack_2", "ack_3", "ack_4", "ack_5", "ack_6", "ack_7", "ack_8", "ack_short_1"]

    def pool(self, prefix):
        return sorted(i for i in self.IDS if i.startswith(prefix))


def make(answers=None, lines=None):
    answers = answers or {}
    calls = []

    async def interpret(text, record):
        calls.append(text)
        return answers.get(text, Interpretation(Intent.OTHER, {}, source="llm"))

    rec = CallRecord(call_id="c1", lead_name="Pankaj", started_at=0.0)
    lines = lines or Lines()
    return Controller(rec, lines, interpret, ack_rate=1.0), rec, lines, calls


def obj(kind, **fields):
    return Interpretation(Intent.OBJECTION, {"objection_type": kind, **fields}, source="llm")


def ids(reply):
    return [u.line_id for u in reply.utterances]


async def say(c, *texts):
    r = None
    for t in texts:
        r = await c.on_customer(t)
    return r


# ============================================================ the first objection: rebut, then steer back

@pytest.mark.parametrize("text,kind", [
    ("solar toh bahut mehenga hota hai", "price"), ("baarish mein kaam karta hai kya?", "monsoon"),
    ("maintenance kaun karega", "maintenance"), ("chhat leak ho jayegi", "roof_safety"),
    ("soch ke batata hoon", "think_later"), ("ghar walon se puchna padega", "ask_family"),
    ("tata power se baat chal rahi hai", "competitor"), ("pata nahi aap genuine ho ya fraud", "trust"),
    ("interested nahi hoon", "not_interested"),
])
async def test_every_objection_type_gets_its_rebuttal_and_the_call_goes_on_at_the_open_question(text, kind):
    c, rec, lines, calls = make()
    c.start()
    await say(c, "haan", "haan")  # now at the open question
    r = await c.on_customer(text)
    # after any rebuttal at the open question the call goes on to the pitch and the permission: it is never asked again
    expected = ["pitch_short", "ask_permission"]
    assert ids(r) == [f"rebuttal_{kind}", *expected] and not r.end_call and r.used_llm is False
    assert rec.fields["objections"] == [kind] and rec.outcome is None
    assert rec.attempts.get("interest", 0) == 0  # an objection is not a failed answer


async def test_at_a_data_stage_the_current_question_is_asked_again_softly():
    c, rec, lines, calls = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan")  # at bill
    r = await c.on_customer("solar toh bahut mehenga hota hai")
    assert ids(r) == ["rebuttal_price", "ask_bill"] and lines.moods["ask_bill"][-1] == "empathetic"
    assert rec.attempts.get("bill", 0) == 0


async def test_at_the_permission_question_a_worry_is_answered_and_the_permission_asked_again():
    c, rec, lines, calls = make()
    c.start()
    await say(c, "haan", "haan", "haan")  # at pitch: permission pending
    r = await c.on_customer("baarish mein kaam karta hai kya?")
    assert ids(r) == ["rebuttal_monsoon", "ask_permission"]
    r = await c.on_customer("haan")
    assert rec.fields["permission"] is True and ids(r) == ["ask_bill"]


async def test_an_answer_given_with_the_objection_is_kept_and_the_next_question_follows():
    c, rec, lines, calls = make({"around three thousand, but that much money for panels?": obj("price", bill_amount=3000)})
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r = await c.on_customer("around three thousand, but that much money for panels?")
    assert ids(r) == ["rebuttal_price", "ask_meter"] and rec.fields["bill_amount"] == 3000


# ============================================================ the same objection again

@pytest.mark.parametrize("kind,text", [
    ("price", "solar toh bahut mehenga hota hai"), ("monsoon", "baarish mein kaam karta hai kya?"),
    ("maintenance", "maintenance kaun karega"), ("roof_safety", "chhat leak ho jayegi"),
    ("trust", "pata nahi aap genuine ho ya fraud"),
])
async def test_reassure_types_get_one_shorter_reassurance_then_the_customers_decision_is_accepted(kind, text):
    c, rec, lines, calls = make()
    c.start()
    await say(c, "haan", "haan", "haan")  # at the permission question
    assert ids(await c.on_customer(text)) == [f"rebuttal_{kind}", "ask_permission"]
    assert ids(await c.on_customer(text)) == [f"reassure_{kind}", "ask_permission"]
    r = await c.on_customer(text)  # a third time: it is their decision
    assert ids(r) == ["nq_close"] and r.end_call
    assert rec.outcome == Outcome.NOT_QUALIFIED and rec.sub_outcome == "Not Interested"
    assert rec.fields["objections"] == [kind]  # listed once


@pytest.mark.parametrize("text", ["soch ke batata hoon", "ghar walon se puchna padega", "beta se puchna padega"])
async def test_think_later_and_ask_family_become_a_callback_the_second_time(text):
    c, rec, lines, calls = make()
    c.start()
    await say(c, "haan", "haan", "haan")
    assert ids(await c.on_customer(text))[1] == "ask_permission"
    r = await c.on_customer(text)
    assert ids(r) == ["ask_callback_time"] and rec.outcome == Outcome.CALLBACK and rec.sub_outcome == "Call Back - Interested"
    assert ids(await c.on_customer("kal shaam 5 baje")) == ["callback_confirm"]
    r = await c.on_customer("haan")
    assert ids(r) == ["any_questions"]  # questions before the callback close


@pytest.mark.parametrize("text,sub", [("tata power se baat chal rahi hai", "Lost to Competitor"),
                                      ("dusri company se quote mil gaya", "Lost to Competitor"),
                                      ("interested nahi hoon", "Not Interested"), ("nahi chahiye", "Not Interested")])
async def test_competitor_and_not_interested_get_a_respectful_close_the_second_time(text, sub):
    c, rec, lines, calls = make()
    c.start()
    await c.on_customer("haan")
    r = await c.on_customer(text)
    assert ids(r)[0].startswith("rebuttal_") and not r.end_call  # a competitor no longer ends the call at once
    r = await c.on_customer(text)
    if sub == "Not Interested":  # a no after a rebuttal is not rebutted again: the callback is offered once, a refusal of that is the goodbye
        assert ids(r) == ["ask_callback_time"] and not r.end_call
        r = await c.on_customer("नहीं, रखो")
    assert ids(r) == ["nq_close"] and r.end_call
    assert rec.outcome == Outcome.NOT_QUALIFIED and rec.sub_outcome == sub


async def test_already_installed_still_ends_at_once():
    c, rec, lines, calls = make()
    c.start()
    await c.on_customer("haan")
    r = await c.on_customer("already laga hua hai")
    assert ids(r) == ["nq_close"] and rec.sub_outcome == "Already Installed"


# ============================================================ the cap: 3 rebuttals per call

async def test_three_rebuttals_in_total_then_the_decision_is_accepted():
    c, rec, lines, calls = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    assert ids(await c.on_customer("solar toh bahut mehenga hota hai"))[0] == "rebuttal_price"
    assert ids(await c.on_customer("baarish mein kaam karta hai kya?"))[0] == "rebuttal_monsoon"
    assert ids(await c.on_customer("maintenance kaun karega"))[0] == "rebuttal_maintenance"
    r = await c.on_customer("chhat leak ho jayegi")  # a fourth concern: no more rebuttals
    assert ids(r) == ["nq_close"] and r.end_call and rec.sub_outcome == "Not Interested"
    assert rec.fields["objections"] == ["price", "monsoon", "maintenance", "roof_safety"]


async def test_reassurances_count_toward_the_cap_and_think_later_after_the_cap_is_a_callback():
    c, rec, lines, calls = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    await say(c, "solar toh bahut mehenga hota hai", "solar toh bahut mehenga hota hai")  # rebuttal + reassure = 2
    await c.on_customer("maintenance kaun karega")  # 3
    r = await c.on_customer("soch ke batata hoon")
    assert ids(r) == ["ask_callback_time"] and rec.outcome == Outcome.CALLBACK


# ============================================================ the LLM's way of saying it

async def test_the_llm_can_report_any_objection_type_including_family_hesitation():
    answers = {"hmm toh kaafi paisa lagega na": obj("price"), "pehle ghar mein baat karni hogi": obj("ask_family")}
    c, rec, lines, calls = make(answers)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r = await c.on_customer("hmm toh kaafi paisa lagega na")
    assert ids(r) == ["rebuttal_price", "ask_bill"] and r.used_llm is True
    assert ids(await c.on_customer("pehle ghar mein baat karni hogi")) == ["rebuttal_ask_family", "ask_bill"]
    assert ids(await c.on_customer("pehle ghar mein baat karni hogi")) == ["ask_callback_time"]  # the second time


async def test_an_objection_with_no_valid_type_is_a_generic_concern_not_a_failed_answer():
    answers = {"kuch aur hi baat hai": Interpretation(Intent.OBJECTION, {"objection_type": "weather"}, source="llm"),
               "ek aur baat": Interpretation(Intent.OBJECTION, {}, source="llm")}
    c, rec, lines, calls = make(answers, PoolLines())
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    for text in ("kuch aur hi baat hai", "ek aur baat"):
        r = await c.on_customer(text)  # an empathetic acknowledgement, then the question again: no crash, no attempt
        assert ids(r)[-1] == "ask_bill" and ids(r)[0].startswith("ack_") and not r.end_call
        assert lines.moods["ask_bill"][-1] == "empathetic"
    assert rec.attempts.get("bill", 0) == 0 and rec.fields["objections"] == ["other"]


async def test_a_generic_concern_at_the_open_question_moves_on_to_the_pitch():
    answers = {"hmm pata nahi kyun par theek nahi lag raha": Interpretation(Intent.OBJECTION, {}, source="llm")}
    c, rec, lines, calls = make(answers, PoolLines())
    c.start()
    await say(c, "haan", "haan")
    r = await c.on_customer("hmm pata nahi kyun par theek nahi lag raha")
    assert ids(r)[-2:] == ["pitch_short", "ask_permission"] and not r.end_call and rec.fields["interested"] is True


# ============================================================ (3c) a concern asked as a question gets that concern's rebuttal

@pytest.mark.parametrize("faq_id,kind", [("maintenance", "maintenance"), ("monsoon", "monsoon"), ("roof_safety", "roof_safety"),
                                          ("why_solarsquare", "trust")])
async def test_a_question_about_a_concern_is_answered_with_that_concerns_rebuttal(faq_id, kind):
    answers = {"yeh sab kaun dekhega, kaise hoga": Interpretation(Intent.QUESTION, {}, faq_id=faq_id, source="llm")}
    c, rec, lines, calls = make(answers)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r = await c.on_customer("yeh sab kaun dekhega, kaise hoga")
    assert ids(r) == [f"rebuttal_{kind}", "ask_bill"] and rec.fields["objections"] == [kind]
    assert rec.attempts.get("faq", 0) == 0  # it was a concern, not a counted FAQ


@pytest.mark.parametrize("faq_id", ["visit_free", "emi_available", "subsidy_process", "installation_time", "warranty_general"])
async def test_ordinary_questions_stay_questions(faq_id):
    answers = {"ek sawal hai": Interpretation(Intent.QUESTION, {}, faq_id=faq_id, source="llm")}
    c, rec, lines, calls = make(answers)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    assert ids(await c.on_customer("ek sawal hai")) == [f"faq_{faq_id}", "ask_bill"]


async def test_at_the_close_a_concern_question_still_gets_the_real_faq_answer():
    answers = {"maintenance ka kya": Interpretation(Intent.QUESTION, {}, faq_id="maintenance", source="llm")}
    c, rec, lines, calls = make(answers)
    c.start()
    await say(c, "haan", "haan", "haan", "haan", "3000", "haan hai", "lanter", "400 sqft", "independent house", "mere naam par",
              "411038", "doosra")
    r = await c.on_customer("maintenance ka kya")
    assert ids(r) == ["faq_maintenance", "any_more_questions"]  # a real question after the booking: a real answer


async def test_the_explicit_no_to_the_interest_question_is_a_not_interested_objection():
    c, rec, lines, calls = make()
    c.start()
    await say(c, "haan", "haan")
    r = await c.on_customer("nahi")  # "no" to the open question
    assert ids(r)[0] == "rebuttal_not_interested"
    assert ids(await c.on_customer("nahi"))[0] == "ask_callback_time"  # (the callback is offered once)
    assert ids(await c.on_customer("nahi, rakho"))[0] == "nq_close"


# ============================================================ at the close and elsewhere

async def test_an_objection_at_the_close_is_answered_like_a_question_without_the_steer():
    answers = {"solar mehenga to hai": obj("price")}
    c, rec, lines, calls = make(answers)
    c.start()
    await say(c, "haan", "haan", "haan", "haan", "3000", "haan hai", "lanter", "400 sqft", "independent house", "mere naam par",
              "411038", "doosra")
    r = await c.on_customer("solar mehenga to hai")
    assert ids(r) == ["rebuttal_price", "any_more_questions"] and not r.end_call


async def test_a_stop_request_beats_an_objection():
    c, rec, lines, calls = make()
    c.start()
    await c.on_customer("haan")
    assert ids(await c.on_customer("mehenga hai, call mat karo")) == ["dnc_close"]


# ============================================================ the bridge

def with_bridge(text, bridge, **kw):
    return {text: Interpretation(Intent.ANSWER, {"bill_amount": 3000}, bridge=bridge, source="llm", **kw)}


async def test_a_bridge_is_spoken_instead_of_the_pooled_ack():
    text = "My monthly bill is around three thousand"
    c, rec, lines, calls = make(with_bridge(text, "अच्छा, तो आपका bill ठीक-ठाक आता है"), PoolLines())
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r = await c.on_customer(text)
    assert ids(r) == ["bridge", "ask_meter"] and r.utterances[0].text == "अच्छा, तो आपका bill ठीक-ठाक आता है"


async def test_a_bridge_with_a_claim_or_an_unsaid_number_is_dropped_for_the_pooled_ack():
    for bridge in ("free mein ho jayega isliye", "subsidy mil jayegi to aage", "5000 ka bill matlab"):
        text = "My monthly bill is around three thousand"
        c, rec, lines, calls = make(with_bridge(text, bridge), PoolLines())
        c.start()
        await say(c, "haan", "haan", "haan", "haan")
        r = await c.on_customer(text)
        assert ids(r)[0].startswith("ack_") and ids(r)[-1] == "ask_meter", bridge


async def test_no_bridge_on_an_objection_a_question_or_an_irritated_customer():
    text = "My monthly bill is around three thousand"
    c, rec, lines, calls = make(with_bridge(text, "ठीक है, आगे बढ़ते हैं", sentiment=Sentiment.IRRITATED), PoolLines())
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    assert "bridge" not in ids(await c.on_customer(text))
    c, rec, lines, calls = make({"solar mehenga hai?": Interpretation(Intent.OBJECTION, {"objection_type": "price"},
                                                                       bridge="ठीक है, आगे बढ़ते हैं", source="llm")})
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    assert ids(await c.on_customer("solar mehenga hai?")) == ["rebuttal_price", "ask_bill"]


# ============================================================ a number word next to an objection keyword: ask the LLM too

async def test_a_number_word_next_to_an_objection_keyword_consults_the_llm_and_keeps_both():
    answers = {"three thousand but costly": Interpretation(Intent.ANSWER, {"bill_amount": 3000}, source="llm")}
    c, rec, lines, calls = make(answers)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r = await c.on_customer("three thousand but costly")
    assert calls == ["three thousand but costly"] and r.used_llm is True
    assert ids(r) == ["rebuttal_price", "ask_meter"] and rec.fields["bill_amount"] == 3000  # the number is not lost
    assert rec.fields["objections"] == ["price"]


async def test_if_the_llm_adds_nothing_the_parsers_objection_still_stands():
    c, rec, lines, calls = make()  # the LLM returns OTHER
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r = await c.on_customer("do hazaar ka bill hai par mehenga lagta hai bhai")  # parsable number: no LLM needed at all
    assert calls == [] and rec.fields["bill_amount"] == 2000
    r = await c.on_customer("it is costly, maybe five rooms")  # an English number word: the LLM is asked, says nothing
    assert calls == ["it is costly, maybe five rooms"]
    assert ids(r)[0] == "rebuttal_price"  # the concern is not lost


async def test_an_objection_keyword_without_any_number_never_costs_an_llm_call():
    c, rec, lines, calls = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r = await c.on_customer("solar toh bahut mehenga hota hai")
    assert calls == [] and r.used_llm is False and ids(r)[0] == "rebuttal_price"


async def test_the_llms_own_objection_type_wins_when_it_has_one():
    answers = {"it is costly, maybe five rooms": Interpretation(Intent.OBJECTION, {"objection_type": "trust"}, source="llm")}
    c, rec, lines, calls = make(answers)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    assert ids(await c.on_customer("it is costly, maybe five rooms"))[0] == "rebuttal_trust"


# ============================================================ a bill remark must never disqualify on the LLM's say-so

async def test_an_llm_only_bill_over_1500_false_is_confirmed_before_disqualifying():
    answers = {"bijli ka bill toh bahut mehenga aata hai yaar": Interpretation(
        Intent.ANSWER, {"bill_over_1500": False}, source="llm")}
    c, rec, lines, calls = make(answers)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r = await c.on_customer("bijli ka bill toh bahut mehenga aata hai yaar")
    assert ids(r) == ["confirm_bill_low"] and not r.end_call and rec.outcome is None
    r = await c.on_customer("nahi")  # "no, that's not what I meant"
    assert ids(r) == ["ask_bill"] and "bill_over_1500" not in rec.fields and rec.outcome is None
    c, rec, lines, calls = make(answers)
    c.start()
    await say(c, "haan", "haan", "haan", "haan", "bijli ka bill toh bahut mehenga aata hai yaar")
    r = await c.on_customer("haan sahi hai")  # yes: it really is under 1500
    assert ids(r) == ["nq_close"] and rec.sub_outcome == "Non Qualified - Bill Amount Insufficient"


async def test_the_customers_own_no_to_the_binary_bill_question_still_ends_at_once():
    c, rec, lines, calls = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan", "arre yeh sab kya chal raha hai bhai")  # unknown bill -> ask_bill_over_1500
    r = await c.on_customer("nahi")  # parser-sourced: the customer said it
    assert ids(r) == ["nq_close"] and rec.sub_outcome == "Non Qualified - Bill Amount Insufficient"


# ============================================================ (4) approved library text replaces the built-in line

async def test_an_approved_library_rebuttal_is_spoken_live_in_place_of_the_built_in_line(tmp_path):
    from voice_agent.objections import ObjectionLibrary

    lib = ObjectionLibrary(tmp_path)
    c, rec, lines, calls = make({"mehenga": obj("price")})
    c.objections = lib
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    assert ids(await c.on_customer("mehenga")) == ["rebuttal_price", "ask_bill"]  # nothing approved: the built-in line
    lib.add("price", "rebuttal", "हम समझते हैं, visit पर सब आराम से समझा देंगे")
    lib.add("price", "reassure", "visit में कोई commitment नहीं है")
    r = await c.on_customer("mehenga")  # second time: the reassurance
    assert r.utterances[0].text == "visit में कोई commitment नहीं है" and r.utterances[0].audio_path is None
    assert r.utterances[0].line_id == "reassure_price"
