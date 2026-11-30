"""I don't know is a valid answer: help once, then mark it for the visit and carry on. It is never noise, never an attempt."""
import random

import pytest

from voice_agent.flow.controller import Controller, Utterance
from voice_agent.flow.record import CallRecord, Outcome
from voice_agent.nlu.types import Intent, Interpretation, Sentiment

TO_ROOF_TYPE = ["haan", "haan", "haan", "haan", "3000", "haan hai"]
TO_ROOF_AREA = TO_ROOF_TYPE + ["lanter"]
TO_PROPERTY = TO_ROOF_AREA + ["400 sqft"]
TO_NOC = TO_PROPERTY + ["apartment flat hai"]
TO_LOCATION = TO_PROPERTY + ["independent house"]  # the location question is next
DK = "नहीं पता"


class Lines:
    def __init__(self, missing=()):
        self.moods, self.missing = {}, set(missing)

    def line(self, line_id, mood="normal", **values):
        if line_id in self.missing or line_id in ("ack_bill", "ack_city", "summary_before_slots"):
            raise KeyError(line_id)
        self.moods.setdefault(line_id, []).append(mood)
        return Utterance(line_id, line_id, "warm", None)


def make(answers=None, missing=()):
    answers = answers or {}

    async def interpret(text, record):
        return answers.get(text, Interpretation(Intent.OTHER, {}, source="llm"))

    rec = CallRecord(call_id="c1", lead_name="Pankaj", started_at=0.0)
    lines = Lines(missing)
    return Controller(rec, lines, interpret, rng=random.Random(1), ack_rate=0.0), rec, lines


def ids(reply):
    return [u.line_id for u in reply.utterances]


async def say(c, *texts):
    r = None
    for t in texts:
        r = await c.on_customer(t)
    return r


async def at(lines_to_say, **kw):
    c, rec, lines = make(**kw)
    c.start()
    r = await say(c, *lines_to_say)
    return c, rec, lines, r


# ============================================================ the roof: one helpful rephrase, then "verify at the visit"

async def test_roof_type_dont_know_is_left_for_the_visit_at_once_and_the_call_goes_on():
    c, rec, lines, r = await at(TO_ROOF_TYPE)
    assert ids(r) == ["ask_roof_combo"]
    r = await c.on_customer("वो तो मुझे नहीं पता")
    assert ids(r) == ["skip_kind", "ask_roof_area"] and not r.end_call and rec.attempts.get("roof_type", 0) == 0
    assert rec.outcome is None and "roof_type_unknown" in rec.flags and "roof_type" not in rec.fields  # never disqualify on "I don't know"


async def test_roof_area_dont_know_is_left_for_the_visit_at_once_with_the_flag():
    c, rec, lines, r = await at(TO_ROOF_AREA)
    r = await c.on_customer(DK)
    assert ids(r) == ["skip_kind", "ask_property"] and "roof_area_unknown" in rec.flags and "roof_area_sqft" not in rec.fields


# ============================================================ the other stages

async def test_bill_dont_know_goes_to_the_binary_question_then_is_estimated_for_the_visit():
    c, rec, lines, r = await at(["haan", "haan", "haan", "haan"])
    assert ids(await c.on_customer(DK)) == ["ask_bill_over_1500"]
    r = await c.on_customer(DK)
    assert ids(r) == ["ask_meter"] and rec.outcome is None
    assert rec.fields["bill_over_1500"] is True and {"bill_unknown", "bill_estimated"} <= set(rec.flags)


async def test_meter_dont_know_continues_flagged():
    c, rec, lines, r = await at(["haan", "haan", "haan", "haan", "3000"])
    r = await c.on_customer(DK)
    assert ids(r) == ["ask_roof_combo"] and rec.fields["meter_status"] == "not_sure"
    assert {"meter_unknown"} <= set(rec.flags) and rec.outcome is None


async def test_the_location_question_is_skipped_with_a_flag():
    c, rec, lines, r = await at(TO_LOCATION)
    assert ids(r) == ["ask_location"]
    r = await c.on_customer(DK)
    assert ids(r) == ["skip_kind", "close_offer"] and "city_unknown" in rec.flags and rec.outcome is None


async def test_property_dont_know_is_left_for_the_visit_at_once():
    c, rec, lines, r = await at(TO_PROPERTY)
    r = await c.on_customer(DK)
    assert ids(r) == ["skip_kind", "ask_location"] and "property_unknown" in rec.flags and rec.outcome is None and "property_type" not in rec.fields


async def test_noc_dont_know_never_disqualifies():
    c, rec, lines, r = await at(TO_NOC)
    assert ids(r) == ["ask_noc"]
    r = await c.on_customer(DK)
    assert rec.outcome is None and "noc_unknown" in rec.flags and not r.end_call


async def test_interest_dont_know_is_no_specific_thoughts_so_a_short_bridge_then_the_pitch_never_the_question_again():
    c, rec, lines, r = await at(["haan", "haan"])
    assert ids(r) == ["ask_open"]
    r = await c.on_customer(DK)
    assert ids(r) == ["open_nothing_bridge", "pitch_short", "ask_permission"] and rec.attempts.get("interest", 0) == 0


async def test_the_llm_can_report_dont_know_too():
    answers = {"hmm wo to dekha nahi kabhi": Interpretation(Intent.DONT_KNOW, {}, source="llm")}
    c, rec, lines, r = await at(TO_ROOF_TYPE, answers=answers)
    r = await c.on_customer("hmm wo to dekha nahi kabhi")
    assert ids(r) == ["skip_kind", "ask_roof_area"] and rec.attempts.get("roof_type", 0) == 0


# ============================================================ never noise, never an attempt

async def test_dont_know_never_counts_toward_the_noisy_line_or_attempts():
    c, rec, lines, r = await at(TO_ROOF_TYPE)
    await c.on_customer(DK)  # the roof type: left for the visit, on to roof_area
    r = await c.on_customer("यह भी नहीं पता")  # roof_area unknown, on to property
    assert "noisy_line_close" not in lines.moods
    assert not any(k for k in rec.attempts if k in ("roof_type", "roof_area", "silence")) and ids(r) == ["skip_kind", "ask_property"]


async def test_dont_know_resets_a_building_noise_streak():
    c, rec, lines, r = await at(["haan", "haan", "haan", "haan"])
    await say(c, "hmm", "hmm")  # two noisy turns in a row
    await c.on_customer(DK)  # a real answer: resets the streak
    r = await c.on_customer("hmm")
    assert "noisy_line_close" not in lines.moods


async def test_a_hedged_answer_is_just_the_answer():
    c, rec, lines, r = await at(["haan", "haan", "haan", "haan"])
    r = await c.on_customer("pata nahi, shayad 3000 hoga")
    assert rec.fields["bill_amount"] == 3000 and ids(r) == ["ask_meter"]


# ============================================================ "you ask too many questions"

async def test_a_complaint_about_the_questions_gets_a_short_apology_and_the_question_again_not_a_callback():
    c, rec, lines, r = await at(TO_ROOF_TYPE)
    r = await c.on_customer("आप बहुत सवाल पूछ रहे हैं")
    assert ids(r) == ["apology_short", "ask_roof_type"] and not r.end_call and r.handover is False
    assert lines.moods["ask_roof_type"][-1] == "empathetic" and rec.outcome is None
    assert rec.attempts.get("roof_type", 0) == 0 and "noisy_line_close" not in lines.moods


async def test_without_the_apology_line_the_question_is_just_asked_again_softly():
    c, rec, lines, r = await at(TO_ROOF_TYPE, missing={"apology_short"})
    r = await c.on_customer("आप बहुत सवाल पूछ रहे हैं")
    assert ids(r) == ["ask_roof_type"]


async def test_a_third_complaint_without_answers_hands_over_and_the_apology_is_made_once():
    c, rec, lines, r = await at(TO_ROOF_TYPE)
    r = await c.on_customer("आप बहुत सवाल पूछ रहे हैं")
    assert ids(r) == ["apology_short", "ask_roof_type"]
    r = await c.on_customer("itne sawal kyun puch rahe ho")
    assert ids(r) == ["ask_roof_type"] and not r.handover  # no second apology
    c.live_transfer = True  # (without a live transfer the third is an expert callback, never a hang-up: tests/flow/test_no_hangups.py)
    r = await c.on_customer("आप फिर बहुत सवाल पूछ रहे हैं")
    assert r.handover and rec.outcome == Outcome.HANDOVER


async def test_an_irritated_other_from_the_llm_is_treated_like_a_complaint():
    answers = {"arre yaar ab kitna aur": Interpretation(Intent.OTHER, {}, sentiment=Sentiment.IRRITATED, source="llm")}
    c, rec, lines, r = await at(TO_ROOF_TYPE, answers=answers)
    r = await c.on_customer("arre yaar ab kitna aur")
    assert ids(r) == ["apology_short", "ask_roof_type"] and rec.attempts.get("roof_type", 0) == 0


# ============================================================ the Ashwin transcript, in full

async def test_ashwins_script_call_reaches_the_slot_offer():
    c, rec, lines, r = await at(TO_ROOF_TYPE)
    seen = []
    for text in ["वो तो मुझे नहीं पता", "नहीं पता", "यह भी नहीं पता", "आप बहुत सवाल पूछ रहे हैं", "पता नहीं", "independent house",
                 "411038"]:
        seen += ids(await c.on_customer(text))
    assert seen[-1] == "close_offer" and "noisy_line_close" not in seen and "callback_close" not in seen
    assert rec.outcome is None and {"roof_type_unknown", "roof_area_unknown"} <= set(rec.flags)
    r = await c.on_customer("doosra")
    assert ids(r) == ["close_recap_2", "any_questions"] and rec.outcome == Outcome.QUALIFIED
