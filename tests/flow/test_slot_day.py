"""Flexible slot day: if tomorrow does not suit, find out which day, then offer that day's time windows."""
from datetime import date, datetime, timedelta, timezone

import pytest

from voice_agent.flow.controller import Controller, Utterance
from voice_agent.flow.record import CallRecord, Outcome
from voice_agent.nlu.types import Intent, Interpretation

TODAY = date(2026, 11, 26)  # a Thursday
BEFORE_SLOT = ["haan", "haan", "haan", "haan", "3000", "haan hai", "lanter", "400 sqft", "independent house", "mere naam par",
               "411038"]  # next: offer_slots (tomorrow)


class Lines:
    def __init__(self):
        self.values, self.moods = {}, {}

    def line(self, line_id, mood="normal", **values):
        if line_id in ("ack_bill", "ack_city", "summary_before_slots"):
            raise KeyError(line_id)  # optional naturalness lines: covered by test_naturalness.py
        self.values[line_id] = values
        self.moods.setdefault(line_id, []).append(mood)
        return Utterance(line_id, line_id, "warm", None)


def make(answers=None, today=TODAY, started_at=0.0):
    answers = answers or {}
    calls = []

    async def interpret(text, record):
        calls.append(text)
        return answers.get(text, Interpretation(Intent.OTHER, {}, source="llm"))

    rec = CallRecord(call_id="c1", lead_name="Pankaj", started_at=started_at)
    lines = Lines()
    return Controller(rec, lines, interpret, today=today), rec, lines, calls


def ids(reply):
    return [u.line_id for u in reply.utterances]


async def say(c, *texts):
    r = None
    for t in texts:
        r = await c.on_customer(t)
    return r


async def at_slot(answers=None, **kw):
    c, rec, lines, calls = make(answers, **kw)
    c.start()
    r = await say(c, *BEFORE_SLOT)
    assert ids(r) == ["close_offer"]
    calls.clear()  # only the interpreter calls made from here on
    return c, rec, lines, calls


SPOKEN = {1: "सुबह साढ़े नौ से साढ़े ग्यारह", 2: "दोपहर साढ़े बारह से ढाई", 3: "शाम चार से छह"}


# ============================================================ asking for another day

@pytest.mark.parametrize("text", ["kal nahi", "kal available nahi hai", "कल नहीं", "kal free nahi hoon", "tomorrow not possible"])
async def test_if_tomorrow_does_not_suit_the_preferred_day_is_asked(text):
    c, rec, lines, calls = await at_slot()
    r = await c.on_customer(text)
    assert ids(r) == ["ask_preferred_day"] and not r.end_call and r.used_llm is False and calls == []
    assert rec.stage == "slot" and rec.outcome is None  # the console still shows the slot stage


async def test_a_day_then_a_time_of_day_books_that_day():
    c, rec, lines, calls = await at_slot()
    await c.on_customer("kal nahi")
    r = await c.on_customer("parso")
    assert ids(r) == ["offer_slots_day"] and lines.values["offer_slots_day"]["day"] == "परसों"
    assert rec.fields["visit_date"] == "2026-11-28" and rec.fields["visit_day_label"] == "परसों"
    r = await c.on_customer("shaam")
    assert ids(r) == ["close_recap_day", "any_questions"]
    assert lines.values["close_recap_day"] == {"name": "Pankaj", "agent": "Pari", "day": "परसों", "slot": SPOKEN[3]}
    assert rec.fields["slot"] == 3 and rec.fields["slot_label"] == "4–6 PM"
    assert rec.outcome == Outcome.QUALIFIED and rec.sub_outcome == "Meeting Scheduled"
    r = await c.on_customer("nahi bas")
    assert ids(r) == ["goodbye"] and r.end_call


@pytest.mark.parametrize("text,label,iso", [
    ("somvar", "सोमवार, 30 नवंबर", "2026-11-30"), ("Monday", "सोमवार, 30 नवंबर", "2026-11-30"),
    ("5 tarikh", "शनिवार, 5 दिसंबर", "2026-12-05"), ("teen din baad", "रविवार, 29 नवंबर", "2026-11-29"),
    ("agle hafte", "सोमवार, 30 नवंबर", "2026-11-30"), ("weekend", "परसों", "2026-11-28"),
    ("28 November", "परसों", "2026-11-28"), ("narso", "रविवार, 29 नवंबर", "2026-11-29"),
])
async def test_the_day_is_spoken_in_hindi_with_the_weekday_and_date(text, label, iso):
    c, rec, lines, _ = await at_slot()
    await c.on_customer("kal nahi")
    r = await c.on_customer(text)
    assert ids(r) == ["offer_slots_day"] and lines.values["offer_slots_day"]["day"] == label
    assert rec.fields["visit_date"] == iso and rec.fields["visit_day_label"] == label


async def test_a_day_with_a_time_books_directly():
    c, rec, lines, _ = await at_slot()
    await c.on_customer("kal nahi")
    r = await c.on_customer("somvar subah")
    assert ids(r) == ["close_recap_day", "any_questions"]
    assert lines.values["close_recap_day"]["day"] == "सोमवार, 30 नवंबर" and lines.values["close_recap_day"]["slot"] == SPOKEN[1]
    assert rec.fields["slot"] == 1 and rec.fields["slot_label"] == "9:30–11:30 AM" and rec.fields["visit_date"] == "2026-11-30"


async def test_naming_another_day_straight_away_needs_no_extra_question():
    c, rec, lines, calls = await at_slot()
    r = await c.on_customer("parso shaam ko")
    assert ids(r) == ["close_recap_day", "any_questions"] and calls == []
    assert rec.fields["slot"] == 3 and rec.fields["visit_day_label"] == "परसों"
    c, rec, lines, calls = await at_slot()
    r = await c.on_customer("kal nahi, shanivar dopahar")
    assert ids(r)[0] == "close_recap_day" and rec.fields["slot"] == 2 and rec.fields["visit_date"] == "2026-11-28"
    c, rec, lines, calls = await at_slot()
    assert ids(await c.on_customer("somvar")) == ["offer_slots_day"]  # a day without a time: offer the windows


async def test_asking_for_tomorrow_after_all_goes_back_to_tomorrows_slots():
    c, rec, lines, _ = await at_slot()
    await c.on_customer("kal nahi")
    r = await c.on_customer("achha kal hi theek hai")
    assert ids(r) == ["close_offer"] and rec.fields["visit_date"] == "2026-11-27" and rec.fields["visit_day_label"] == "कल"
    r = await c.on_customer("pehla")
    assert ids(r) == ["close_recap_1", "any_questions"]  # the static tomorrow recap


async def test_tomorrow_bookings_also_store_the_visit_date_and_label():
    c, rec, lines, _ = await at_slot()
    r = await c.on_customer("doosra")
    assert ids(r) == ["close_recap_2", "any_questions"]
    assert rec.fields["visit_date"] == "2026-11-27" and rec.fields["visit_day_label"] == "कल"
    assert rec.fields["slot"] == 2 and rec.fields["slot_label"] == "12:30–2:30 PM"


async def test_choosing_a_tomorrow_slot_while_mentioning_kal_is_a_normal_booking():
    c, rec, lines, calls = await at_slot()
    r = await c.on_customer("kal shaam wala")
    assert ids(r) == ["close_recap_3", "any_questions"] and rec.fields["visit_day_label"] == "कल"


# ============================================================ the allowed window: 1 to 14 days

async def test_fourteen_days_ahead_is_the_limit():
    c, rec, lines, _ = await at_slot()
    await c.on_customer("kal nahi")
    r = await c.on_customer("14 din baad")
    assert ids(r) == ["offer_slots_day"] and rec.fields["visit_date"] == "2026-12-10"


@pytest.mark.parametrize("text", ["15 din baad", "20 din baad", "28 december", "3 hafte baad", "5 january"])
async def test_beyond_fourteen_days_becomes_a_future_follow_up_with_the_day_text(text):
    c, rec, lines, _ = await at_slot()
    await c.on_customer("kal nahi")
    r = await c.on_customer(text)
    assert ids(r) == ["any_questions"] and not r.end_call
    assert rec.outcome == Outcome.CALLBACK and rec.sub_outcome == "Future Follow Up"
    assert rec.fields["preferred_day"] == text and "slot" not in rec.fields and "visit_date" not in rec.fields
    r = await c.on_customer("nahi bas")
    assert ids(r) == ["callback_close"] and r.end_call and rec.outcome == Outcome.CALLBACK


async def test_a_vague_answer_is_asked_again_and_twice_becomes_a_future_follow_up():
    c, rec, lines, _ = await at_slot()
    await c.on_customer("kal nahi")
    r = await c.on_customer("pata nahi")
    assert ids(r) == ["ask_preferred_day"] and not r.end_call
    r = await c.on_customer("dekhte hain kab free hoon")
    assert ids(r) == ["any_questions"] and rec.sub_outcome == "Future Follow Up"
    assert rec.fields["preferred_day"] == "dekhte hain kab free hoon"


async def test_today_is_not_a_bookable_day():
    c, rec, lines, _ = await at_slot()
    await c.on_customer("kal nahi")
    assert ids(await c.on_customer("aaj")) == ["ask_preferred_day"]


# ============================================================ the LLM fallback

async def test_the_llm_preferred_day_is_reparsed_with_parse_day():
    answers = {"jis din chhutti hoti hai": Interpretation(Intent.ANSWER, {"preferred_day": "Sunday ko"}, source="llm")}
    c, rec, lines, calls = await at_slot(answers)
    await c.on_customer("kal nahi")
    r = await c.on_customer("jis din chhutti hoti hai")
    assert calls == ["jis din chhutti hoti hai"] and r.used_llm is True
    assert ids(r) == ["offer_slots_day"] and rec.fields["visit_date"] == "2026-11-29"


async def test_an_unparseable_llm_day_counts_as_vague():
    answers = {"jab bhi samay mile": Interpretation(Intent.ANSWER, {"preferred_day": "jab bhi samay mile"}, source="llm")}
    c, rec, lines, calls = await at_slot(answers)
    await c.on_customer("kal nahi")
    assert ids(await c.on_customer("jab bhi samay mile")) == ["ask_preferred_day"]


async def test_the_llm_saying_none_suits_because_of_the_day_asks_for_a_day_but_a_time_reason_still_asks_for_a_callback():
    answers = {"din mein toh office rehta hai": Interpretation(Intent.ANSWER, {"slot_none_suits": True}, source="llm"),
               "koi slot theek nahi": Interpretation(Intent.ANSWER, {"slot_none_suits": True}, source="llm")}
    c, rec, lines, calls = await at_slot(answers)
    assert ids(await c.on_customer("din mein toh office rehta hai")) == ["ask_preferred_day"]
    c, rec, lines, calls = await at_slot(answers)
    assert ids(await c.on_customer("koi slot theek nahi")) == ["ask_callback_time"]  # unchanged behaviour


# ============================================================ edges

async def test_a_stop_request_while_asking_for_the_day_is_honoured():
    c, rec, lines, _ = await at_slot()
    await c.on_customer("kal nahi")
    r = await c.on_customer("please call mat karo")
    assert ids(r) == ["dnc_close"] and rec.outcome == Outcome.DO_NOT_CALL


async def test_a_repeat_request_and_silence_replay_the_day_question():
    c, rec, lines, _ = await at_slot()
    await c.on_customer("kal nahi")
    assert ids(await c.on_customer("kya bola")) == ["ask_preferred_day"]
    assert ids(c.on_silence()) == ["reprompt", "ask_preferred_day"]


async def test_the_day_offer_is_replayed_as_the_day_offer():
    c, rec, lines, _ = await at_slot()
    await c.on_customer("kal nahi")
    await c.on_customer("somvar")
    assert ids(await c.on_customer("kya bola")) == ["offer_slots_day"]
    assert lines.values["offer_slots_day"]["day"] == "सोमवार, 30 नवंबर"


async def test_the_call_date_is_taken_in_india_not_utc():
    # 23:30 UTC on 26 Nov is already 05:00 on 27 Nov in India: "kal" is the 28th, not the 27th
    started = datetime(2026, 11, 26, 23, 30, tzinfo=timezone.utc).timestamp()
    c, rec, lines, _ = await at_slot(today=None, started_at=started)
    await c.on_customer("kal nahi")
    await c.on_customer("parso")
    assert rec.fields["visit_date"] == "2026-11-29" and rec.fields["visit_day_label"] == "परसों"
    c, rec, lines, _ = await at_slot(today=None, started_at=started)
    await c.on_customer("doosra")
    assert rec.fields["visit_date"] == "2026-11-28"  # tomorrow, in India


async def test_a_genuinely_vague_day_is_asked_again_gently_and_nothing_vague_is_stored():
    answers = {"jis din chhutti hoti hai": Interpretation(Intent.ANSWER, {"preferred_day": "jis din chhutti hoti hai"}, source="llm")}
    c, rec, lines, calls = await at_slot(answers)
    await c.on_customer("kal nahi")
    r = await c.on_customer("jis din chhutti hoti hai")
    assert ids(r) == ["ask_preferred_day"] and not r.end_call
    assert lines.moods["ask_preferred_day"][-1] == "empathetic"  # "कौन सा दिन होता है वो, जैसे रविवार?"
    assert "visit_date" not in rec.fields and "preferred_day" not in rec.fields and "visit_day_label" not in rec.fields
    r = await c.on_customer("ravivar")  # the clarification works
    assert ids(r) == ["offer_slots_day"] and rec.fields["visit_date"] == "2026-11-29"
