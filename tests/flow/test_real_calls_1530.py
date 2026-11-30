"""Ashwin's real calls 20261126-153245-4647 (Hemant) and 20261126-153606-6b4f (Bishan), with the customers' exact words."""
import random

import pytest

from voice_agent.flow.controller import Controller, Utterance
from voice_agent.flow.record import CallRecord, Outcome
from voice_agent.nlu.types import Intent, Interpretation

GARBLED_ROOF = "लेंटी फिर से गट्टरपट्टी।"
HEMANT_OPEN = "कि मेरी बिजली का bill कैसे घटे और I need to see how can we reduce the cost"
ENGLISH = "Sorry, I don't understand Hindi. Can you speak in English please?"
TO_BILL = ["haan", "haan", "haan", "haan"]


class Lines:
    ACKS = {"ack_1": "अच्छा", "ack_2": "जी, ठीक है", "ack_3": "बढ़िया", "ack_5": "बिल्कुल", "ack_short_1": "जी", "ack_short_2": "अच्छा"}

    def __init__(self, missing=(), faq=None):
        self.moods, self.values, self.missing, self.faq = {}, {}, set(missing), faq or {}

    def line(self, line_id, mood="normal", **values):
        if line_id in ("ack_bill", "ack_city", "summary_before_slots") or line_id in self.missing:
            raise KeyError(line_id)
        self.moods.setdefault(line_id, []).append(mood)
        self.values[line_id] = values
        return Utterance(line_id, self.ACKS.get(line_id, line_id), "warm", None)

    def pool(self, prefix):
        return sorted(i for i in self.ACKS if i.startswith(prefix))

    def faq_index(self):
        return self.faq


def make(answers=None, ack_rate=0.0, **kw):
    answers = answers or {}

    async def interpret(text, record):
        return answers.get(text, Interpretation(Intent.OTHER, {}, source="llm"))

    rec = CallRecord(call_id="c1", lead_name="Pankaj", started_at=0.0)
    lines = Lines(**kw)
    return Controller(rec, lines, interpret, rng=random.Random(1), ack_rate=ack_rate), rec, lines


def ids(r):
    return [u.line_id for u in r.utterances if not u.line_id.startswith("ack_")]


async def at(*texts, **kw):
    c, rec, lines = make(**kw)
    c.start()
    r = None
    for t in texts:
        r = await c.on_customer(t)
    return c, rec, lines, r


# ============================================================ P1-a: a garbled word out of its stage never disqualifies

async def test_the_exact_garble_names_two_roofs_so_nothing_is_taken_and_nothing_ends_the_call():
    c, rec, lines, r = await at("haan", "haan", "haan", GARBLED_ROOF)  # "लेंटी" (lenter) and "गट्टरपट्टी" in one breath: ambiguous
    assert rec.outcome is None and not r.end_call and "nq_close" not in lines.moods and "roof_type" not in rec.fields


async def test_a_roof_word_heard_before_the_roof_question_fills_the_field_but_asks_instead_of_ending():
    c, rec, lines, r = await at("haan", "haan", "haan", "गट्टरपट्टी वाली छत है")
    assert rec.outcome is None and not r.end_call and "nq_close" not in lines.moods
    assert ids(r) == ["confirm_roof_brick"] and rec.fields["roof_type"] == "gattarpatti"


async def test_the_correction_fixes_the_roof_and_the_call_goes_on():
    c, rec, lines, r = await at("haan", "haan", "haan", "गट्टरपट्टी वाली छत है", "नहीं, लेंटर है")
    assert rec.fields["roof_type"] == "rcc" and rec.outcome is None and not r.end_call


async def test_a_yes_to_the_confirmation_still_disqualifies():
    c, rec, lines, r = await at("haan", "haan", "haan", "गट्टरपट्टी वाली छत है", "हाँ गट्टरपट्टी ही है")
    assert r.end_call and rec.outcome == Outcome.NOT_QUALIFIED and rec.sub_outcome == "Non Qualified - Roof Type Not Suitable"


async def test_a_clear_answer_to_the_roof_question_itself_is_not_asked_to_confirm():
    c, rec, lines, r = await at(*TO_BILL, "3000", "haan hai", "gattarpatti ki chhat hai")
    assert r.end_call and rec.outcome == Outcome.NOT_QUALIFIED and "confirm_roof_brick" not in lines.moods


@pytest.mark.parametrize("text,field,value,sub,line", [
    ("round pipe hain, tin shed", "roof_type", "tin_round", "Non Qualified - Tin Shed Round Pipe", "confirm_roof_round_pipe"),
    ("मेरे पास meter नहीं है", "meter_status", "none", "Non Qualified - No Govt Meter", "confirm_no_meter"),
    ("chhat sirf 100 sqft ki hai", "roof_area_sqft", 100, "Non Qualified - Roof Area Below 250 sqft", "confirm_area_small")])
async def test_any_disqualifying_value_heard_outside_its_own_question_is_confirmed_first(text, field, value, sub, line):
    c, rec, lines, r = await at("haan", "haan", "haan", text)
    assert rec.outcome is None and not r.end_call
    assert line in lines.moods or rec.fields.get(field) != value  # asked to confirm, or not taken at all


async def test_two_roof_types_in_one_utterance_are_ambiguous_and_the_roof_is_asked():
    c, rec, lines, r = await at(*TO_BILL, "3000", "haan hai", "लेंटर भी है और गट्टरपट्टी भी")
    assert rec.outcome is None and "roof_type" not in rec.fields and ids(r)[-1] in ("ask_roof_combo", "ask_roof_type", "ask_roof_area", "ask_roof_pipe")


# ============================================================ P1-b: the answer to the open question is the interest

async def test_a_substantive_answer_to_the_open_question_is_the_interest_and_goes_to_the_pitch_never_a_repeat():
    c, rec, lines, r = await at("haan", "haan", HEMANT_OPEN)
    assert rec.fields["interested"] is True and rec.fields["interest_note"] == HEMANT_OPEN
    assert [u.line_id for u in r.utterances] == ["say_back_bill_saving", "pitch_short", "ask_permission"]
    assert "qa_payback" not in lines.moods and len(lines.moods["ask_open"]) == 1  # asked once, never again


async def test_the_llm_calling_it_a_question_does_not_send_it_to_the_faq_and_ask_open_again():
    q = Interpretation(Intent.QUESTION, {}, faq_id="savings_amount", source="llm")
    c, rec, lines, r = await at("haan", "haan", HEMANT_OPEN, answers={HEMANT_OPEN: q})
    assert rec.fields["interested"] is True and "faq_savings_amount" not in lines.moods and ids(r)[-1] == "ask_permission"


async def test_a_plain_reason_without_a_bill_gets_no_bill_acknowledgement_but_still_moves_on():
    c, rec, lines, r = await at("haan", "haan", "ghar ke liye solar lagwana hai kaafi time se soch raha hoon")
    assert ids(r) == ["pitch_short", "ask_permission"]


@pytest.mark.parametrize("text", ["अरे फिर से।", "अरे फिर से पूछ रहे हो", "फिर से पूछ रहे हो आप", "arre phir se"])
async def test_asking_again_annoys_the_customer_an_apology_and_on_not_an_interest_note(text):
    c, rec, lines, r = await at("haan", "haan", HEMANT_OPEN, text)
    assert ids(r)[0] == "apology_short" and "interest_note" in rec.fields and rec.fields["interest_note"] == HEMANT_OPEN
    assert ids(r)[-1] == "ask_permission" and not r.end_call


# ============================================================ P1-c: a customer who needs another language

@pytest.mark.parametrize("text,language", [(ENGLISH, "english"), ("English please", "english"), ("Hindi nahi aati mujhe", "english"), ("can you speak english", "english"),
                                           ("Marathi mein bolo please", "marathi"), ("मुझे हिंदी नहीं आती", "english")])
async def test_a_customer_who_asks_for_another_language_gets_one_line_in_that_language_and_a_callback(text, language):
    c, rec, lines, r = await at("haan", text)
    assert r.end_call and rec.outcome == Outcome.CALLBACK and rec.fields["language"] == language
    expected = "language_english_close" if language == "english" else "language_other_close"
    assert ids(r) == [expected] and r.locked is True
    assert rec.sub_outcome == "Language Issue"
    assert "intro" not in lines.moods or lines.moods["intro"] == ["normal"]  # not the intro again


async def test_it_works_at_the_very_first_answer_too():
    c, rec, lines, r = await at(ENGLISH)
    assert r.end_call and rec.sub_outcome == "Language Issue"


# ============================================================ P2-a: garbage is never a random FAQ

async def test_a_garbled_reply_the_llm_called_a_visit_question_is_not_answered_with_the_faq():
    faq = Interpretation(Intent.QUESTION, {}, faq_id="visit_free", source="llm")

    async def interpret(text, record):
        return faq

    rec = CallRecord("c1", "Pankaj", 0.0)
    c = Controller(rec, Lines(faq={"visit_free": "Is the visit free of charge? Does it cost anything?"}), interpret, rng=random.Random(1), ack_rate=0.0)
    c.start()
    for t in TO_BILL:
        await c.on_customer(t)
    r = await c.on_customer("लेंटी में से करा।")
    assert not any(i.startswith("faq_") for i in ids(r)) and ids(r)[-1].startswith("ask_bill")


async def test_a_real_question_with_a_matching_topic_is_still_answered():
    faq = Interpretation(Intent.QUESTION, {}, faq_id="visit_free", source="llm")

    async def interpret(text, record):
        return faq

    rec = CallRecord("c1", "Pankaj", 0.0)
    c = Controller(rec, Lines(faq={"visit_free": "Is the visit free of charge? Does it cost anything?"}), interpret, rng=random.Random(1), ack_rate=0.0)
    c.start()
    for t in TO_BILL:
        await c.on_customer(t)
    r = await c.on_customer("visit ka koi charge lagta hai kya")
    assert ids(r)[0] == "faq_visit_free"


# ============================================================ P2-b: a non-answer to "is that Pankaj?"

async def test_a_reply_with_no_yes_no_name_or_greeting_gets_the_identity_question_once_more():
    c, rec, lines, r = await at("24 घंटे में इससे ज्यादा।")
    assert ids(r) == ["identity_again"] and rec.stage == "identity" and "identity_ok" not in rec.fields
    r = await c.on_customer("पता नहीं कुछ और ही बात है इसमें तो")
    assert ids(r) == ["intro"] and rec.fields["identity_ok"] is True  # unclear again: go on, as before


@pytest.mark.parametrize("text", ["haan", "boliye", "hello", "kaun?", "जी", "हाँ बोलिए", "main hi hoon"])
async def test_a_greeting_a_yes_or_a_who_is_it_still_goes_straight_to_the_intro(text):
    c, rec, lines, r = await at(text)
    assert ids(r) == ["intro"]


# ============================================================ P2-c: the area said at the pipe question

async def test_an_area_said_at_the_pipe_question_is_acknowledged_and_the_pipe_asked_again_once():
    c, rec, lines, r = await at(*TO_BILL, "3000", "haan hai", "छत टीन की है और लगभग.")
    assert rec.fields["roof_type"] == "tin_unknown" and ids(r)[-1] in ("ask_roof_pipe", "ask_roof_area")
    asks_before = lines.moods.get("ask_roof_pipe", [])
    c2, rec2, lines2, r2 = await at(*TO_BILL, "3000", "haan hai", "टीन की छत है")
    assert ids(r2) == ["ask_roof_pipe"]
    r2 = await c2.on_customer("20 by 20 की होगी।")
    assert rec2.fields["roof_area_sqft"] == 400 and [u.line_id for u in r2.utterances] == ["say_back_roof_size", "ask_roof_pipe"]
    assert lines2.values["say_back_roof_size"]["size"] == "20 by 20"
    assert rec2.attempts.get("roof_pipe", 0) == 0 and lines2.moods["ask_roof_pipe"].count("normal") + lines2.moods["ask_roof_pipe"].count("continue") <= 2
    r2 = await c2.on_customer("गोल वाले")
    assert rec2.outcome is not None  # the pipe was answered: round pipe is the business rule's call, not asked a third time


async def test_after_a_partial_answer_the_ack_is_neutral_never_bilkul_or_badhiya():
    for seed in range(10):
        async def interpret(text, record):
            return Interpretation(Intent.OTHER, {}, source="llm")

        rec = CallRecord("c1", "Pankaj", 0.0)
        c = Controller(rec, Lines(), interpret, rng=random.Random(seed), ack_rate=1.0)
        c.start()
        for t in TO_BILL + ["3000", "haan hai"]:
            await c.on_customer(t)
        r = await c.on_customer("छत टीन की है और लगभग.")
        acks = [u.text for u in r.utterances if u.line_id.startswith("ack_")]
        assert not set(acks) & {"बिल्कुल", "बढ़िया"}, (seed, acks)


# ============================================================ P2-d: a reason before the roof close

@pytest.mark.parametrize("texts,reason", [
    (["round pipe hai tin ka shed"], "nq_reason_round_pipe"),
    (["gattarpatti ki chhat hai"], "nq_reason_roof_type"),
    (["lanter hai", "100 sqft"], "nq_reason_area")])
async def test_a_roof_disqualification_gives_one_kind_reason_before_the_close(texts, reason):
    c, rec, lines, r = await at(*TO_BILL, "3000", "haan hai", *texts)
    assert r.end_call and ids(r) == [reason, "nq_close"] and rec.outcome == Outcome.NOT_QUALIFIED


async def test_the_other_disqualifications_close_as_before():
    c, rec, lines, r = await at(*TO_BILL, "1000")
    assert ids(r) == ["nq_close"]


async def test_without_the_reason_line_the_close_is_unchanged():
    c, rec, lines, r = await at(*TO_BILL, "3000", "haan hai", "gattarpatti ki chhat hai", missing={"nq_reason_roof_type"})
    assert ids(r) == ["nq_close"]
