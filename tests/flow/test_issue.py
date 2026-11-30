"""An existing customer reports a problem instead of answering: acknowledge, route to a human, end as a callback (unless they want solar)."""
import random

from voice_agent.flow.controller import Controller, Utterance
from voice_agent.flow.record import CallRecord, Outcome
from voice_agent.nlu.types import Intent, Interpretation

PROBLEM = "pehle bhi visit hui thi koi nahi aaya"


class Lines:
    def line(self, line_id, mood="normal", **values):
        if line_id in ("ack_bill", "ack_city", "summary_before_slots"):
            raise KeyError(line_id)
        return Utterance(line_id, line_id, "warm", None)


def make(answers=None):
    answers = answers or {}

    async def interpret(text, record):
        return answers.get(text, Interpretation(Intent.OTHER, {}, source="llm"))

    rec = CallRecord(call_id="c1", lead_name="Pankaj", started_at=0.0)
    return Controller(rec, Lines(), interpret, rng=random.Random(1), ack_rate=0.0), rec


def ids(reply):
    return [u.line_id for u in reply.utterances]


async def say(c, *texts):
    r = None
    for t in texts:
        r = await c.on_customer(t)
    return r


async def test_an_issue_is_acknowledged_routed_to_a_human_and_the_call_ends_as_a_callback():
    c, rec = make()
    c.start()
    await say(c, "haan", "haan")
    r = await c.on_customer(PROBLEM)
    assert ids(r) == ["issue_ack", "issue_route", "goodbye"] and r.end_call and not r.handover
    assert rec.outcome == Outcome.CALLBACK and rec.sub_outcome == "Issue - routed"
    assert rec.fields["issues"] == [PROBLEM] and rec.attempts == {}


async def test_an_issue_is_handled_at_any_question():
    c, rec = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan", "3000")
    r = await c.on_customer("mere panel kharab ho gaye hain")
    assert rec.sub_outcome == "Issue - routed" and r.end_call


async def test_the_llm_can_report_an_issue_too():
    c, rec = make({"kuch aur hi problem hai meri": Interpretation(Intent.ISSUE, {}, source="llm")})
    c.start()
    await say(c, "haan", "haan")
    r = await c.on_customer("kuch aur hi problem hai meri")
    assert rec.sub_outcome == "Issue - routed" and rec.fields["issues"] == ["kuch aur hi problem hai meri"]


async def test_a_customer_who_also_wants_solar_is_routed_and_the_call_goes_on():
    c, rec = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r = await c.on_customer("pehle wali service ki shikayat hai, par mujhe naya solar bhi lagwana hai")
    assert ids(r) == ["issue_ack", "issue_route", "ask_bill"] and not r.end_call and rec.outcome is None
    assert "issue_routed" in rec.flags and len(rec.fields["issues"]) == 1


async def test_the_identity_question_is_not_an_issue_stage():
    c, rec = make()
    c.start()
    r = await c.on_customer("haan boliye")
    assert ids(r) == ["intro"]
