"""Ashwin's real call 20261126-103607: a qualified lead lost the slot booking to a mis-heard callback."""
import pytest

from datetime import datetime

from voice_agent.flow.controller import STAGES, Controller, Utterance
from voice_agent.flow.days import IST
from voice_agent.flow.record import CallRecord, Outcome
from voice_agent.nlu.types import Intent, Interpretation

# the loan question is asked only for a customer who raised price: after the required items, before the visit offer
TO_FINANCE = ["haan", "haan", "solar toh mehenga hota hai", "haan", "3000", "haan hai", "lanter", "400 sqft", "independent house",
              "411038"]
TRANSCRIPT_1 = "अ नहीं, अभी तो नहीं। इसके बारे में बाद में discuss करते हैं जब आपका agent घर पे आके visit करेगा"
TRANSCRIPT_2 = "नहीं, मैंने कहा कि अभी loan के बारे में discuss नहीं करना है"


class Lines:
    def __init__(self, missing=()):
        self.values, self.moods, self.missing = {}, {}, set(missing)

    def line(self, line_id, mood="normal", **values):
        if line_id in ("ack_bill", "ack_city", "summary_before_slots"):
            raise KeyError(line_id)  # optional naturalness lines: covered by test_naturalness.py
        if line_id in self.missing:
            raise KeyError(line_id)
        self.values[line_id] = values
        self.moods.setdefault(line_id, []).append(mood)
        return Utterance(line_id, line_id, "warm", None)


def make(answers=None, lines=None):
    answers = answers or {}
    calls = []

    async def interpret(text, record):
        calls.append(text)
        return answers.get(text, Interpretation(Intent.OTHER, {}, source="llm"))

    rec = CallRecord(call_id="c1", lead_name="Pankaj", started_at=0.0)
    lines = lines or Lines()
    return Controller(rec, lines, interpret, now=lambda: datetime(2026, 11, 26, 10, 0, tzinfo=IST)), rec, lines, calls


def ids(reply):
    return [u.line_id for u in reply.utterances]


async def say(c, *texts):
    r = None
    for t in texts:
        r = await c.on_customer(t)
    return r


async def at_finance(**kw):
    c, rec, lines, calls = make(**kw)
    c.start()
    r = await say(c, *TO_FINANCE)
    assert ids(r) == ["ask_finance"]
    return c, rec, lines, calls


# ============================================================ 1. the transcript

async def test_not_now_at_the_loan_question_is_an_answer_and_the_slots_are_offered():
    c, rec, lines, calls = await at_finance()
    r = await c.on_customer(TRANSCRIPT_1)
    assert ids(r) == ["close_offer"] and not r.end_call and rec.outcome is None
    assert rec.fields["loan_interest"] is False and "callback_time" not in rec.fields
    r = await c.on_customer("doosra")
    assert ids(r) == ["close_recap_2", "any_questions"]
    assert rec.outcome == Outcome.QUALIFIED and rec.sub_outcome == "Meeting Scheduled"


async def test_the_second_sentence_is_a_no_loan_answer_too():
    c, rec, lines, calls = await at_finance()
    r = await c.on_customer(TRANSCRIPT_2)
    assert ids(r) == ["close_offer"] and rec.fields["loan_interest"] is False


async def test_a_real_callback_request_followed_by_the_correction_returns_to_the_loan_question_and_books_the_slot():
    """The old flow: "baad mein" -> asked for a time -> the customer's correction was STORED as the time -> ended as a
    callback with no slot. Now a reply that is not a time is a normal turn at the stage we left."""
    c, rec, lines, calls = await at_finance()
    r = await c.on_customer("abhi busy hoon, baad mein call karna")
    assert ids(r) == ["ask_callback_time"] and rec.outcome == Outcome.CALLBACK
    r = await c.on_customer(TRANSCRIPT_2)  # not a time: a correction
    assert ids(r) == ["close_offer"] and not r.end_call
    assert rec.outcome is None and rec.sub_outcome is None  # no longer a callback
    assert rec.fields["loan_interest"] is False and "callback_time" not in rec.fields
    r = await c.on_customer("pehla")
    assert ids(r) == ["close_recap_1", "any_questions"] and rec.outcome == Outcome.QUALIFIED
    assert ids(await c.on_customer("nahi bas")) == ["goodbye"]


# ============================================================ (c) a callback time looks like a time

@pytest.mark.parametrize("text", ["kal shaam 5 baje", "2 ghante baad", "thodi der baad", "कल शाम", "parso subah", "somvar ko"])
async def test_a_time_is_accepted_as_the_callback_time(text):
    c, rec, lines, calls = await at_finance()
    await c.on_customer("abhi busy hoon, baad mein call karna")
    r = await c.on_customer(text)
    assert ids(r) == ["callback_confirm"] and rec.fields["callback_time"] == text  # confirmed back before closing
    r = await c.on_customer("haan")
    assert ids(r) == ["callback_close"] and r.end_call  # a busy caller is not asked for questions
    assert rec.outcome == Outcome.CALLBACK


async def test_a_filler_or_a_bare_yes_at_the_time_prompt_asks_again_once_then_closes_without_a_time():
    c, rec, lines, calls = await at_finance()
    await c.on_customer("abhi busy hoon, baad mein call karna")
    assert ids(await c.on_customer("haan")) == ["ask_callback_time"]
    r = await c.on_customer("hmm")
    assert ids(r) == ["callback_close"] and r.end_call and "callback_time" not in rec.fields
    assert rec.outcome == Outcome.CALLBACK


async def test_a_number_that_is_not_a_time_does_not_become_the_callback_time():
    c, rec, lines, calls = await at_finance()
    await c.on_customer("abhi busy hoon, baad mein call karna")
    r = await c.on_customer("nahi loan ke baare mein 3000 se zyada nahi dena")  # money, not a time
    assert "callback_time" not in rec.fields and rec.outcome is None and ids(r)[-1] in ("close_offer", "ask_finance")  # (back to the stage it was at)


async def test_a_correction_after_a_callback_request_at_an_earlier_stage_returns_there():
    c, rec, lines, calls = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan")  # at bill
    await c.on_customer("abhi busy hoon, baad mein call karna")
    r = await c.on_customer("nahi nahi, mujhe bill batana hai, teen hazaar aata hai")
    assert rec.fields["bill_amount"] == 3000 and rec.outcome is None and ids(r) == ["ask_meter"]


async def test_the_callback_time_prompt_still_ends_on_stop_requests_and_refusals():
    c, rec, lines, calls = await at_finance()
    await c.on_customer("abhi busy hoon, baad mein call karna")
    assert ids(await c.on_customer("please call mat karo")) == ["dnc_close"]
    c, rec, lines, calls = await at_finance()
    await c.on_customer("abhi busy hoon, baad mein call karna")
    r = await c.on_customer("interest nahi hai mujhe")
    assert r.end_call and rec.sub_outcome == "Not Interested"


# ============================================================ 2. the city

async def test_the_city_is_the_place_not_the_sentence():
    c, rec, lines, calls = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan", "3000", "haan hai", "lanter", "400 sqft", "independent house")
    r = await c.on_customer("मैं Bangalore में रहता हूँ और PIN 560093।")
    assert rec.fields["pincode"] == "560093" and rec.fields["city"] == "Bangalore" and "raw_city" in rec.flags
    assert ids(r)[-1] == "close_offer"


async def test_a_city_without_a_pincode_is_still_just_the_city():
    c, rec, lines, calls = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan", "3000", "haan hai", "lanter", "400 sqft", "independent house")
    await c.on_customer("मैं Bangalore में रहता हूँ")
    assert rec.fields["city"] == "Bangalore" and "pincode" not in rec.fields


@pytest.mark.parametrize("text", ["हाँ।", "ji", "मैं यहीं रहता हूँ और है"])
async def test_no_city_is_made_of_fillers_and_the_question_is_asked_again(text):
    c, rec, lines, calls = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan", "3000", "haan hai", "lanter", "400 sqft", "independent house")
    r = await c.on_customer(text)
    assert "city" not in rec.fields and ids(r) == ["reask_prefix", "ask_location"]


# ============================================================ 4. location before discom, and a city-appropriate example

def test_the_city_is_asked_before_the_electricity_company():
    assert STAGES.index("location") < STAGES.index("discom") < STAGES.index("timeline")


# ============================================================ a DISCOM named at the city question is a DISCOM, not a city

BEFORE_LOCATION = ["haan", "haan", "haan", "haan", "3000", "haan hai", "lanter", "400 sqft", "independent house"]


@pytest.mark.parametrize("text,discom", [("MSEDCL", "MSEDCL"), ("BESCOM hai", "BESCOM"), ("Tata Power", "Tata Power"),
                                        ("mahavitaran", "MSEDCL"), ("Adani", "ADANI"), ("BSES", "BSES")])
async def test_a_discom_at_the_location_question_is_stored_as_the_discom_and_the_city_is_asked_again(text, discom):
    c, rec, lines, calls = make()
    c.start()
    await say(c, *BEFORE_LOCATION)
    r = await c.on_customer(text)
    assert rec.fields["discom"] == discom and "city" not in rec.fields and "raw_city" not in rec.flags
    assert ids(r) == ["ask_location"]
    r = await c.on_customer("Pune 411001")  # the city arrives; the DISCOM question is skipped
    assert rec.fields["city"] == "Pune" and ids(r)[-1] == "close_offer"


async def test_a_city_and_a_discom_in_one_reply_fill_both():
    c, rec, lines, calls = make()
    c.start()
    await say(c, *BEFORE_LOCATION)
    r = await c.on_customer("Whitefield, BESCOM wale hain, pin 560066")
    assert rec.fields["pincode"] == "560066" and rec.fields["discom"] == "BESCOM"
    assert rec.fields["city"] == "Whitefield"  # not "Whitefield BESCOM"
    assert ids(r)[-1] == "close_offer"
