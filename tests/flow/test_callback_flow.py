"""Callback time: validated, put in the calling window, confirmed back, and never made of a correction."""
from datetime import datetime

import pytest

from voice_agent.flow.controller import Controller, Utterance
from voice_agent.flow.days import IST
from voice_agent.flow.record import CallRecord, Outcome
from voice_agent.nlu.types import Intent, Interpretation

NOW = datetime(2026, 11, 26, 10, 0, tzinfo=IST)  # Thursday 10:00
TO_FINANCE = ["haan", "haan", "haan", "haan", "3000", "haan hai", "lanter", "400 sqft", "independent house", "mere naam par",
              "411038"]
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


def make(now=NOW, missing=(), answers=None):
    answers = answers or {}

    async def interpret(text, record):
        return answers.get(text, Interpretation(Intent.OTHER, {}, source="llm"))

    rec = CallRecord(call_id="c1", lead_name="Pankaj", started_at=0.0)
    lines = Lines(missing)
    return Controller(rec, lines, interpret, now=lambda: now), rec, lines


def ids(reply):
    return [u.line_id for u in reply.utterances]


async def say(c, *texts):
    r = None
    for t in texts:
        r = await c.on_customer(t)
    return r


async def busy_at_finance(**kw):
    c, rec, lines = make(**kw)
    c.start()
    await say(c, *TO_FINANCE)
    r = await c.on_customer("abhi busy hoon, baad mein call karna")
    assert ids(r) == ["ask_callback_time"]
    return c, rec, lines


# ============================================================ a time is confirmed back, then the call closes

async def test_a_valid_time_is_confirmed_back_with_the_spoken_time_then_the_call_closes():
    c, rec, lines = await busy_at_finance()
    r = await c.on_customer("kal shaam 5 baje")
    assert ids(r) == ["callback_confirm"] and not r.end_call
    assert lines.values["callback_confirm"]["when"] == "कल शाम पाँच बजे"
    assert rec.fields["callback_at"] == "2026-11-27T17:00:00+05:30" and rec.fields["callback_label"] == "कल शाम पाँच बजे"
    assert rec.fields["callback_time"] == "kal shaam 5 baje"  # the raw words, kept for audit
    r = await c.on_customer("haan theek hai")
    assert ids(r) == ["callback_close"] and r.end_call  # a busy caller is not asked for questions
    assert rec.outcome == Outcome.CALLBACK and rec.sub_outcome == "Call Back - Interested"


async def test_a_non_busy_callback_asks_for_questions_after_the_confirmation():
    c, rec, lines = make()
    c.start()
    await c.on_customer("haan")
    await say(c, "beta se puchna padega", "beta se puchna padega")  # second time: a callback
    assert ids(await c.on_customer("kal shaam 5 baje")) == ["callback_confirm"]
    r = await c.on_customer("haan")
    assert ids(r) == ["any_questions"] and not r.end_call
    assert ids(await c.on_customer("nahi bas")) == ["callback_close"]


@pytest.mark.parametrize("text", ["haan", "ji", "theek hai", "bilkul", "हाँ ठीक है", "haan sahi hai"])
async def test_a_yes_closes_it(text):
    c, rec, lines = await busy_at_finance()
    await c.on_customer("parso subah 11 baje")
    r = await c.on_customer(text)
    assert ids(r) == ["callback_close"] and rec.fields["callback_label"] == "परसों सुबह ग्यारह बजे"


# ============================================================ a correction re-parses; a plain no asks again

async def test_a_correction_is_parsed_and_confirmed_again():
    c, rec, lines = await busy_at_finance()
    await c.on_customer("kal shaam 5 baje")
    r = await c.on_customer("nahi nahi, kal subah 10 baje")
    assert ids(r) == ["callback_confirm"] and lines.values["callback_confirm"]["when"] == "कल सुबह दस बजे"
    assert rec.fields["callback_at"] == "2026-11-27T10:00:00+05:30" and rec.outcome == Outcome.CALLBACK
    assert ids(await c.on_customer("haan")) == ["callback_close"]


async def test_the_same_time_repeated_confirms_it():
    c, rec, lines = await busy_at_finance()
    await c.on_customer("kal shaam 5 baje")
    assert ids(await c.on_customer("haan kal shaam 5 baje hi")) == ["callback_close"]


async def test_a_plain_no_asks_for_the_time_again_and_forgets_the_wrong_one():
    c, rec, lines = await busy_at_finance()
    await c.on_customer("kal shaam 5 baje")
    r = await c.on_customer("nahi")
    assert ids(r) == ["ask_callback_time"] and not r.end_call
    assert not {"callback_at", "callback_label", "callback_time"} & set(rec.fields)
    assert ids(await c.on_customer("parso dopahar")) == ["callback_confirm"]


async def test_an_unclear_answer_to_the_confirmation_is_asked_once_more_then_accepted():
    c, rec, lines = await busy_at_finance()
    await c.on_customer("kal shaam 5 baje")
    assert ids(await c.on_customer("hmm dekhte hain")) == ["callback_confirm"]
    r = await c.on_customer("hmm")
    assert ids(r) == ["callback_close"] and rec.fields["callback_label"] == "कल शाम पाँच बजे"


async def test_a_repeat_request_silence_and_a_stop_request_during_the_confirmation():
    c, rec, lines = await busy_at_finance()
    await c.on_customer("kal shaam 5 baje")
    assert ids(await c.on_customer("kya bola")) == ["callback_confirm"]
    assert ids(c.on_silence()) == ["reprompt", "callback_confirm"]
    assert ids(await c.on_customer("please call mat karo")) == ["dnc_close"] and rec.outcome == Outcome.DO_NOT_CALL


# ============================================================ vague: ask once, then store the words and close

async def test_a_vague_answer_is_asked_to_be_specific_then_a_clear_time_is_confirmed():
    c, rec, lines = await busy_at_finance()
    r = await c.on_customer("baad mein, jab free hoon")
    assert ids(r) == ["ask_callback_clarify"] and not r.end_call
    r = await c.on_customer("kal shaam")
    assert ids(r) == ["callback_confirm"] and lines.values["callback_confirm"]["when"] == "कल शाम पाँच बजे"


async def test_two_vague_answers_store_the_words_flag_it_and_close():
    c, rec, lines = await busy_at_finance()
    await c.on_customer("kabhi bhi")
    r = await c.on_customer("jab time mile")
    assert ids(r) == ["callback_close"] and r.end_call
    assert rec.fields["callback_time"] == "jab time mile" and "callback_time_vague" in rec.flags
    assert "callback_at" not in rec.fields and rec.outcome == Outcome.CALLBACK


# ============================================================ the calling window: 09:00-20:00 IST, within 14 days

@pytest.mark.parametrize("text,label,iso", [
    ("kal raat 10 baje", "कल रात आठ बजे", "2026-11-27T20:00:00+05:30"),  # after 20:00: the nearest allowed time
    ("kal raat 11 baje", "कल रात आठ बजे", "2026-11-27T20:00:00+05:30"),
    ("kal subah 7 baje", "कल सुबह नौ बजे", "2026-11-27T09:00:00+05:30"),  # before 09:00
    ("kal 8 baje", "कल सुबह नौ बजे", "2026-11-27T09:00:00+05:30"),
    ("kal shaam 8 baje", "कल रात आठ बजे", "2026-11-27T20:00:00+05:30"),  # 20:00 exactly is allowed, and it is "raat"
    ("kal shaam 5 baje", "कल शाम पाँच बजे", "2026-11-27T17:00:00+05:30"),
    ("14 din baad shaam 5 baje", "गुरुवार, 10 दिसंबर शाम पाँच बजे", "2026-12-10T17:00:00+05:30"),
])
async def test_outside_calling_hours_the_nearest_allowed_time_is_offered(text, label, iso):
    c, rec, lines = await busy_at_finance()
    r = await c.on_customer(text)
    assert ids(r) == ["callback_confirm"] and rec.fields["callback_at"] == iso
    assert lines.values["callback_confirm"]["when"] == rec.fields["callback_label"]


async def test_a_time_today_that_is_past_the_window_rolls_to_9am_tomorrow():
    c, rec, lines = await busy_at_finance(now=datetime(2026, 11, 26, 20, 30, tzinfo=IST))
    await c.on_customer("aaj raat 10 baje")  # 22:00 today -> 20:00 has passed -> tomorrow 09:00
    assert rec.fields["callback_at"] == "2026-11-27T09:00:00+05:30"


async def test_a_relative_time_inside_hours_keeps_its_wording():
    c, rec, lines = await busy_at_finance()
    await c.on_customer("2 ghante baad")
    assert lines.values["callback_confirm"]["when"] == "दो घंटे बाद" and rec.fields["callback_at"] == "2026-11-26T12:00:00+05:30"


@pytest.mark.parametrize("text", ["20 din baad", "15 din baad", "28 december", "5 january ko"])
async def test_beyond_fourteen_days_is_a_future_follow_up_with_the_words_kept(text):
    c, rec, lines = await busy_at_finance()
    r = await c.on_customer(text)
    assert ids(r) == ["callback_close"] and r.end_call  # (busy: no questions)
    assert rec.outcome == Outcome.CALLBACK and rec.sub_outcome == "Future Follow Up"
    assert rec.fields["callback_time"] == text and "callback_at" not in rec.fields


# ============================================================ a reply that is not a time is never stored

async def test_the_loan_sentence_regression_still_books_the_slot():
    c, rec, lines = await busy_at_finance()
    r = await c.on_customer(TRANSCRIPT_2)
    assert ids(r) == ["close_offer"] and rec.outcome is None
    assert not {"callback_at", "callback_label", "callback_time"} & set(rec.fields)
    assert ids(await c.on_customer("doosra")) == ["close_recap_2", "any_questions"]


@pytest.mark.parametrize("text", ["3000", "nahi loan nahi chahiye", "mujhe discuss nahi karna"])
async def test_numbers_refusals_and_sentences_are_not_times(text):
    c, rec, lines = await busy_at_finance()
    await c.on_customer(text)
    assert not {"callback_at", "callback_label"} & set(rec.fields)


# ============================================================ the new lines are not in the library yet: the old behaviour

async def test_without_the_confirmation_line_a_valid_time_closes_as_before():
    c, rec, lines = await busy_at_finance(missing={"callback_confirm"})
    r = await c.on_customer("kal shaam 5 baje")
    assert ids(r) == ["callback_close"] and r.end_call and rec.fields["callback_at"] == "2026-11-27T17:00:00+05:30"


async def test_without_the_clarify_line_a_vague_answer_just_asks_for_the_time_again():
    c, rec, lines = await busy_at_finance(missing={"ask_callback_clarify"})
    assert ids(await c.on_customer("kabhi bhi")) == ["ask_callback_time"]


# ---- found by the simulated customers: a busy customer who names the time in the same breath is not asked for it again

async def test_busy_with_a_time_in_the_same_sentence_goes_straight_to_the_confirmation():
    c, rec, lines, *_ = make()
    c.start()
    await c.on_customer("haan")
    r = await c.on_customer("abhi busy hoon, shanivar shaam ko 6 baje call karna")
    assert [u.line_id for u in r.utterances] == ["callback_confirm"] and rec.fields["callback_label"]
    r = await c.on_customer("haan")
    assert r.end_call and rec.outcome.value == "callback" and rec.sub_outcome == "Call Back - Interested"


async def test_busy_without_a_time_is_still_asked_for_one():
    c, rec, lines, *_ = make()
    c.start()
    await c.on_customer("haan")
    r = await c.on_customer("abhi busy hoon, baad mein call karna")
    assert [u.line_id for u in r.utterances] == ["ask_callback_time"]
