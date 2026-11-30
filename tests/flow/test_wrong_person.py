"""A wrong person on the line is not hung up on: who is it, are they interested, or a callback for the one we wanted. And feedback with a yes."""
import random
from datetime import datetime

import pytest

from voice_agent.flow.controller import Controller, Utterance
from voice_agent.flow.days import IST
from voice_agent.flow.record import CallRecord, Outcome
from voice_agent.nlu.types import Intent, Interpretation

NOW = datetime(2026, 11, 26, 10, 0, tzinfo=IST)


class Lines:
    def __init__(self, missing=()):
        self.moods, self.values, self.missing = {}, {}, set(missing)

    def line(self, line_id, mood="normal", **values):
        if line_id in ("ack_bill", "ack_city", "summary_before_slots") or line_id in self.missing:
            raise KeyError(line_id)
        self.moods.setdefault(line_id, []).append(mood)
        self.values[line_id] = values
        return Utterance(line_id, line_id, "warm", None)


def make(missing=()):
    async def interpret(text, record):
        return Interpretation(Intent.OTHER, {}, source="llm")

    rec = CallRecord(call_id="c1", lead_name="Rahul", started_at=0.0)
    lines = Lines(missing)
    return Controller(rec, lines, interpret, rng=random.Random(1), ack_rate=0.0, now=lambda: NOW), rec, lines


def ids(r):
    return [u.line_id for u in r.utterances if not u.line_id.startswith("ack_")]


async def at(*texts, **kw):
    c, rec, lines = make(**kw)
    c.start()
    r = None
    for t in texts:
        r = await c.on_customer(t)
    return c, rec, lines, r


# ============================================================ who is it, and are they interested

@pytest.mark.parametrize("text", ["मेरा नाम राहुल नहीं है", "नहीं, गलत आदमी", "वो घर पर नहीं हैं", "नहीं, यह राहुल नहीं है", "wo ghar pe nahi hain"])
async def test_not_the_person_goes_to_who_is_speaking_not_to_a_hang_up(text):
    c, rec, lines, r = await at(text)
    assert ids(r) == ["ask_who_speaking"] and not r.end_call and rec.outcome is None and rec.stage == "identity"


async def test_the_name_is_captured_and_the_other_person_is_asked_if_they_are_interested():
    c, rec, lines, r = await at("मेरा नाम राहुल नहीं है", "main Suresh bol raha hoon, Rahul ka bhai")
    assert ids(r) == ["ask_other_interest"] and lines.values["ask_other_interest"]["contact_name"] == "Suresh"
    assert rec.fields["contact_name"] == "Suresh" and rec.fields["spoke_with"] == "other"


async def test_a_yes_continues_the_normal_flow_with_them_and_skips_the_intro():
    c, rec, lines, r = await at("मेरा नाम राहुल नहीं है", "Suresh", "haan")
    assert ids(r) == ["ask_open"] and rec.fields["identity_ok"] is True and rec.fields["consent"] is True
    assert "intro" not in lines.moods or lines.moods["intro"] == []
    for t in ("haan", "haan", "3000", "mere naam par", "lanter 400 sqft", "independent house", "411038", "dopahar", "nahi bas"):
        r = await c.on_customer(t)
    assert rec.outcome == Outcome.QUALIFIED and rec.fields["contact_name"] == "Suresh"


async def test_a_callback_for_the_person_we_wanted_is_taken_with_its_time():
    c, rec, lines, r = await at("वो घर पर नहीं हैं", "Rahul mera bhai hai, kal shaam 5 baje call karna")
    assert ids(r) == ["callback_confirm"] and rec.outcome == Outcome.CALLBACK and rec.fields["callback_label"]
    r = await c.on_customer("haan")
    assert r.end_call and rec.sub_outcome == "Call Back - Interested"


async def test_a_callback_without_a_time_asks_for_one():
    c, rec, lines, r = await at("वो घर पर नहीं हैं", "baad mein call karna, wo shaam ko aate hain")
    assert rec.outcome == Outcome.CALLBACK and ids(r)[0] in ("ask_callback_time", "callback_confirm")


@pytest.mark.parametrize("second", ["ye galat number hai", "ye number kisi aur ka nahi hai", "koi Rahul nahi jaanta yahan"])
async def test_an_explicit_wrong_number_after_who_is_speaking_ends_the_call(second):
    c, rec, lines, r = await at("मेरा नाम राहुल नहीं है", second)
    assert r.end_call and rec.outcome == Outcome.WRONG_NUMBER and ids(r) == ["wrong_number_close"]


async def test_a_no_to_the_other_persons_interest_is_a_wrong_number():
    c, rec, lines, r = await at("मेरा नाम राहुल नहीं है", "Suresh", "nahi nahi mujhe nahi chahiye")
    assert r.end_call and rec.outcome == Outcome.WRONG_NUMBER


async def test_no_name_given_but_willing_uses_the_other_ok_line():
    c, rec, lines, r = await at("मेरा नाम राहुल नहीं है", "haan boliye main unka bhai hoon")
    assert ids(r) == ["identity_other_ok"] and rec.fields["spoke_with"] == "other" and "contact_name" not in rec.fields


async def test_without_the_new_lines_the_old_ones_still_work():
    c, rec, lines, r = await at("मेरा नाम राहुल नहीं है", missing={"ask_who_speaking"})
    assert ids(r) == ["identity_again"]
    c, rec, lines, r = await at("मेरा नाम राहुल नहीं है", "Suresh", missing={"ask_other_interest"})
    assert ids(r) == ["identity_other_ok"] and rec.fields["contact_name"] == "Suresh"


async def test_dnc_still_ends_it_at_once():
    c, rec, lines, r = await at("मेरा नाम राहुल नहीं है", "call mat karo")
    assert r.end_call and rec.outcome == Outcome.DO_NOT_CALL


# ============================================================ feedback and a yes in the same breath

async def test_feedback_with_the_consent_takes_the_consent_and_moves_on():
    c, rec, lines, r = await at("haan", "हाँ, अभी ठीक है, लेकिन pause नहीं लिया आपने")
    assert ids(r) == ["feedback_ack", "ask_open"] and rec.fields["consent"] is True and rec.fields["feedback"]
    assert "intro" not in [i for i in lines.moods if lines.moods[i][1:]]  # the intro was said once, not replayed


async def test_feedback_with_a_yes_at_the_identity_question_goes_on_to_the_intro():
    c, rec, lines, r = await at("हाँ बोलिए, लेकिन pronunciation गलत है")
    assert ids(r) == ["feedback_ack", "intro"] and rec.fields["identity_ok"] is True


async def test_feedback_with_a_yes_at_the_permission_goes_on_to_the_questions():
    c, rec, lines, r = await at("haan", "haan", "haan", "हाँ पूछिए पर धीरे बोलिए")
    assert ids(r) == ["feedback_ack", "ask_bill"] and rec.fields["permission"] is True


async def test_feedback_alone_still_asks_the_same_question_again():
    c, rec, lines, r = await at("haan", "pause नहीं लिया आपने")
    assert ids(r) == ["feedback_ack", "intro"] and "consent" not in rec.fields
