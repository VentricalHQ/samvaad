"""Script v2 (content/v2/lead_qualification.yaml): the intro ends with an enquiry hook that replaces the consent and the open question; the
pitch is the reason for the call and the first question follows in the same reply; the motive picks the first question."""
from pathlib import Path

import pytest
import yaml

from voice_agent.flow.record import Outcome
from voice_agent.lines import LineLibrary, content_file
from voice_agent.textsim import TextCall, offline_interpret


def v2_lines(tmp_path):
    return LineLibrary.load(content_file("v2/lead_qualification.yaml"), "t", tmp_path)


def texts(lines, line_id, mood):
    return {v for v in lines._entries[line_id]["text"][mood]}


def make(tmp_path):
    lines = v2_lines(tmp_path)
    return TextCall("Pankaj", lines, offline_interpret), lines


async def go(call, *said):
    call.start()
    r = None
    for t in said:
        r = await call.say(t)
    return r


def ids(r):
    return [u.line_id for u in r.utterances]


def spoken(call):
    return [t.line_id for t in call.record.turns if t.speaker == "bot"]


async def test_the_v2_script_is_recognised_by_its_version(tmp_path):
    call, lines = make(tmp_path)
    call.start()
    assert lines.script["version"].startswith("2.") and call.controller._v2 is True


async def test_a_yes_to_the_hook_is_consent_and_interest_then_the_pitch_and_the_first_question_in_one_reply(tmp_path):
    call, lines = make(tmp_path)
    r = await go(call, "haan", "haan boliye")
    f = call.record.fields
    assert ids(r) == ["pitch_visit", "ask_bill"]
    assert f["consent"] is True and f["interested"] is True and f["permission"] is True
    assert {"ask_open", "ask_permission", "pitch_short", "recording_note"}.isdisjoint(spoken(call))
    assert call.record.stage == "bill"


async def test_a_motive_in_the_hook_answer_picks_the_pitch_variant_and_the_first_question(tmp_path):
    cases = [("haan, bill bahut aata hai isliye", "motive_bill", "ask_bill"),
             ("haan, subsidy ke liye pucha tha", "motive_subsidy", "ask_meter"),
             ("haan, naya ghar bana rahe hain", "motive_house", "ask_roof_combo"),
             ("haan, padosi ne lagwaya hai to socha", "motive_referral", "ask_roof_combo"),
             ("haan, light bahut jaati hai isliye", "motive_powercut", "ask_bill")]
    for said, variant, question in cases:
        call, lines = make(tmp_path)
        r = await go(call, "haan", said)
        assert ids(r) == ["pitch_visit", question], said
        assert r.utterances[0].text in texts(lines, "pitch_visit", variant), said
        assert call.record.fields["interest_note"] == said.strip()


async def test_no_motive_uses_the_plain_pitch(tmp_path):
    call, lines = make(tmp_path)
    r = await go(call, "haan", "haan")
    assert r.utterances[0].text in texts(lines, "pitch_visit", "normal")


async def test_the_enquirer_being_family_is_noted_and_the_pitch_says_so(tmp_path):
    call, lines = make(tmp_path)
    r = await go(call, "haan", "mere bete ne pucha tha")
    assert ids(r) == ["pitch_visit", "ask_bill"] and call.record.fields["spoke_with"] == "family"
    assert r.utterances[0].text in texts(lines, "pitch_visit", "after_family")


async def test_a_no_to_the_hook_is_checked_once_then_a_second_no_is_a_wrong_number_never_a_callback(tmp_path):
    call, lines = make(tmp_path)
    r = await go(call, "haan", "nahi maine nahi pucha")
    assert ids(r) == ["enquiry_check"] and call.record.outcome is None
    r = await call.say("nahi")
    assert ids(r) == ["enquiry_denied_close"] and r.end_call
    assert call.record.outcome == Outcome.WRONG_NUMBER and call.record.sub_outcome == "Wrong Number"


async def test_a_yes_after_the_enquiry_check_goes_on_with_the_pitch(tmp_path):
    call, lines = make(tmp_path)
    r = await go(call, "haan", "nahi maine nahi pucha", "haan soch raha hoon")
    assert ids(r) == ["pitch_visit", "ask_bill"] and call.record.fields["consent"] is True and call.record.outcome is None


async def test_not_now_gets_one_gentle_rebuttal_and_a_question_to_carry_on(tmp_path):
    call, lines = make(tmp_path)
    r = await go(call, "haan", "haan pucha tha par abhi nahi chahiye")
    assert ids(r) == ["rebuttal_hook_later", "ask_continue_ok"]
    assert call.record.fields["objections"] == ["think_later"]
    r = await call.say("haan poochh lo")
    assert ids(r)[-1] == "ask_bill" and "pitch_visit" not in ids(r)  # the rebuttal already said what the visit is


async def test_not_now_then_no_is_a_callback_with_a_time_asked(tmp_path):
    call, lines = make(tmp_path)
    r = await go(call, "haan", "haan pucha tha par abhi nahi chahiye", "nahi rehne do")
    assert ids(r) == ["ask_callback_time"] and call.record.stage == "callback_time"


async def test_a_hold_at_the_hook_means_yes_and_the_pitch_comes_when_they_are_back(tmp_path):
    call, lines = make(tmp_path)
    r = await go(call, "haan", "ek minute ruko")
    assert call.record.hold and call.record.fields["consent"] is True
    r = await call.say("haan boliye")
    assert ids(r) == ["pitch_visit", "ask_bill"]


async def test_a_hurry_at_the_hook_gets_the_brisk_pitch_and_the_brisk_question(tmp_path):
    call, lines = make(tmp_path)
    r = await go(call, "haan", "haan jaldi boliye")
    assert ids(r) == ["pitch_visit", "ask_bill"]
    assert r.utterances[0].text in texts(lines, "pitch_visit", "brisk") and r.utterances[1].text in texts(lines, "ask_bill", "brisk")


async def test_a_busy_customer_at_the_hook_is_still_offered_a_callback(tmp_path):
    call, lines = make(tmp_path)
    r = await go(call, "haan", "abhi busy hoon baad mein baat karte hain")
    assert call.record.outcome == Outcome.CALLBACK or call.record.stage == "callback_time"


async def test_facts_in_the_hook_answer_are_kept_and_not_asked_again(tmp_path):
    call, lines = make(tmp_path)
    r = await go(call, "haan", "haan, bill 3000 aata hai")
    assert call.record.fields["bill_amount"] == 3000 and ids(r)[0] == "pitch_visit" and "ask_bill" not in ids(r)


def with_bank(tmp_path):
    from voice_agent.objections import ObjectionLibrary

    lines = v2_lines(tmp_path)
    bank = ObjectionLibrary(tmp_path / "bank", seed_path=content_file("objections.yaml"), questions_seed_path=content_file("questions.yaml"),
                            extra_seed_paths=[content_file("v2/objections.yaml")], extra_questions_paths=[content_file("v2/questions.yaml")])
    return TextCall("Pankaj", lines, offline_interpret, objections=bank), lines


async def test_a_reason_given_at_the_hook_is_not_answered_as_a_question(tmp_path):
    """Call 4647: "my bill, how can it come down" got a deferral FAQ and the intro asked again; it is the motive."""
    call, lines = with_bank(tmp_path)
    text = "कि मेरी बिजली का bill कैसे घटे और I need to see how can we reduce the cost."
    r = await go(call, "haan", text)
    assert ids(r) == ["pitch_visit", "ask_bill"] and r.utterances[0].text in texts(lines, "pitch_visit", "motive_bill")
    assert call.record.fields["interest_note"] == text.strip(".")


async def test_a_real_question_with_a_mark_at_the_hook_is_still_answered(tmp_path):
    call, lines = with_bank(tmp_path)
    r = await go(call, "haan", "panels कितने साल चलते हैं?")
    assert ids(r)[0].startswith("qa_")
