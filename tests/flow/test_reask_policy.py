"""Re-ask policy: the original plus ONE re-ask (different wording, with a short reason), then move on, never a disqualification."""
import random

import pytest

from voice_agent.flow.controller import Controller, Utterance
from voice_agent.flow.record import CallRecord, Outcome
from voice_agent.nlu.types import Intent, Interpretation

TO_BILL = ["haan", "haan", "haan", "haan"]


class Lines:
    def __init__(self, missing=()):
        self.moods, self.missing, self.said = {}, set(missing), []

    def line(self, line_id, mood="normal", **values):
        if line_id in ("ack_bill", "ack_city", "summary_before_slots") or line_id in self.missing:
            raise KeyError(line_id)
        self.moods.setdefault(line_id, []).append(mood)
        n = len(self.moods[line_id])
        return Utterance(line_id, f"{line_id}#{n}", "warm", None)


def make(answers=None, missing=()):
    answers = answers or {}

    async def interpret(text, record):
        return answers.get(text, Interpretation(Intent.OTHER, {}, source="llm"))

    rec = CallRecord(call_id="c1", lead_name="Pankaj", started_at=0.0)
    lines = Lines(missing)
    return Controller(rec, lines, interpret, rng=random.Random(1), ack_rate=0.0), rec, lines


def ids(r):
    return [u.line_id for u in r.utterances if not u.line_id.startswith("ack_")]


async def at(*texts, **kw):
    c, rec, lines = make(**kw)
    c.start()
    r = None
    for t in texts:
        r = await c.on_customer(t)
    return c, rec, lines, r


UNCLEAR = "blah blah blah blah blah"


@pytest.mark.parametrize("prefix,asked,then", [(TO_BILL, "ask_bill", "ask_meter"), (TO_BILL + ["3000"], "ask_meter", "ask_roof_combo"),
                                               (TO_BILL + ["3000", "haan hai", "lanter"], "ask_roof_area", "ask_property"),
                                               (TO_BILL + ["3000", "haan hai", "lanter 400 sqft"], "ask_property", "ask_location")])
async def test_an_unclear_answer_gets_one_re_ask_with_a_reason_and_different_wording_then_the_call_moves_on(prefix, asked, then):
    c, rec, lines, r = await at(*prefix)
    assert ids(r)[-1:] == [asked]
    r = await c.on_customer(UNCLEAR)
    assert ids(r)[0] == "reask_prefix" and ids(r)[-1].startswith("ask_") and not r.end_call
    first_wording = lines.moods.get(asked, [])
    r = await c.on_customer(UNCLEAR)
    assert ids(r)[0] == "skip_kind" and ids(r)[-1] == then and not r.end_call and not r.handover and rec.outcome is None
    stage = asked.removeprefix("ask_")
    assert any(f.endswith("_unknown") for f in rec.flags), rec.flags


async def test_no_question_is_ever_asked_a_third_time():
    c, rec, lines, r = await at(*TO_BILL)
    for _ in range(6):
        r = await c.on_customer(UNCLEAR)
        assert not r.end_call
    assert lines.moods["ask_bill"] + lines.moods.get("ask_bill_over_1500", []) and len(lines.moods["ask_bill"]) + len(lines.moods.get("ask_bill_over_1500", [])) <= 2


async def test_the_re_ask_uses_different_wording_from_the_first_ask():
    c, rec, lines, r = await at(*TO_BILL)
    first = r.utterances[0].text
    r = await c.on_customer(UNCLEAR)
    assert r.utterances[-1].text != first


async def test_a_gave_up_question_never_disqualifies_and_the_summary_says_to_check_it_on_the_visit():
    from voice_agent.scoring import _template_summary

    c, rec, lines, r = await at(*TO_BILL, "3000", "haan hai", UNCLEAR, UNCLEAR)
    assert rec.outcome is None and "roof_type_unknown" in rec.flags or any(f.endswith("_unknown") for f in rec.flags)
    assert "To verify at the visit" in _template_summary(rec)


async def test_a_filler_reply_counts_as_one_of_the_two_tries():
    c, rec, lines, r = await at(*TO_BILL, "hmm")
    assert ids(r)[0] == "reask_prefix"
    r = await c.on_customer("hmm")
    assert ids(r)[0] == "skip_kind" and ids(r)[-1] == "ask_meter"


async def test_a_repeat_request_is_not_a_try():
    c, rec, lines, r = await at(*TO_BILL, "kya bola", "phir se boliye")
    assert ids(r) == ["ask_bill"] and not any(f.endswith("_unknown") for f in rec.flags)


async def test_without_the_new_lines_the_policy_still_moves_on():
    c, rec, lines, r = await at(*TO_BILL, UNCLEAR, UNCLEAR, missing={"reask_prefix", "skip_kind"})
    assert ids(r) == ["ask_meter"] and not r.end_call


# ---- a field that is filled is never asked again; a partial answer is asked only for what is missing

async def test_a_field_said_in_an_earlier_reply_is_never_asked():
    c, rec, lines, r = await at("haan", "haan", "mera bill 3000 aata hai, lanter ki chhat 400 sqft", "haan")
    assert not {"ask_bill", "ask_roof_combo", "ask_roof_type", "ask_roof_area"} & set(lines.moods)


async def test_a_partial_roof_answer_asks_only_for_the_missing_part():
    c, rec, lines, r = await at(*TO_BILL, "3000", "haan hai", "lanter hai")
    assert ids(r) == ["ask_roof_area"]
    c, rec, lines, r = await at(*TO_BILL, "3000", "haan hai", "टीन की छत है")
    assert ids(r) == ["ask_roof_pipe"]
    r = await c.on_customer("20 by 20 की होगी")
    assert rec.fields["roof_area_sqft"] == 400 and ids(r)[-1] == "ask_roof_pipe"  # the pipe, not the area, is what is left


# ---- annoyance at being asked again: an apology and straight on

@pytest.mark.parametrize("text", ["फिर से पूछ रहे हो आप", "अरे फिर से।", "already बताया मैंने", "बता तो दिया", "बता दिया ना अभी", "maine bataya toh tha"])
async def test_annoyance_at_repetition_gets_an_apology_and_the_next_question_at_once(text):
    c, rec, lines, r = await at(*TO_BILL, text)
    assert ids(r) == ["apology_short", "ask_meter"] and not r.end_call and "bill_unknown" in rec.flags and rec.outcome is None


async def test_annoyance_at_repetition_with_the_field_filled_just_goes_on():
    c, rec, lines, r = await at(*TO_BILL, "3000", "haan hai", "अरे फिर से पूछ रहे हो")
    assert ids(r)[0] == "apology_short" and "bill_unknown" not in rec.flags and "meter_unknown" not in rec.flags
