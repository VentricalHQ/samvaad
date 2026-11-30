"""From Ashwin's replay: the pipe asked four times, and a garble that filled the roof before its question."""
import random

import pytest

from voice_agent.flow.controller import Controller, Utterance
from voice_agent.flow.record import CallRecord, Outcome
from voice_agent.nlu.types import Intent, Interpretation

TO_BILL = ["haan", "haan", "haan", "haan"]
TO_ROOF = TO_BILL + ["3000", "haan hai"]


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

    rec = CallRecord(call_id="c1", lead_name="Pankaj", started_at=0.0)
    lines = Lines(missing)
    return Controller(rec, lines, interpret, rng=random.Random(1), ack_rate=0.0), rec, lines


def ids(r):
    return [u.line_id for u in r.utterances if not u.line_id.startswith("ack_")]


def raw(r):
    return [u.line_id for u in r.utterances]


async def at(*texts, **kw):
    c, rec, lines = make(**kw)
    c.start()
    r = None
    for t in texts:
        r = await c.on_customer(t)
    return c, rec, lines, r


# ============================================================ 1. the pipe is never heard a third time

async def test_the_exact_replay_moves_on_after_the_say_back_instead_of_asking_the_pipe_again():
    c, rec, lines, r = await at(*TO_ROOF, "छत टीन की है और लगभग.")
    assert ids(r) == ["ask_roof_pipe"]
    r = await c.on_customer("इस तरफ।")
    assert ids(r) == ["reask_prefix", "ask_roof_pipe"]
    r = await c.on_customer("20 by 20 की होगी।")
    assert raw(r) == ["say_back_roof_size", "skip_kind", "ask_property"] and "roof_pipe_unknown" in rec.flags and rec.fields["roof_area_sqft"] == 400
    assert len(lines.moods["ask_roof_pipe"]) == 2 and rec.outcome is None


async def test_dont_know_at_the_pipe_is_left_for_the_visit_at_once():
    c, rec, lines, r = await at(*TO_ROOF, "छत टीन की है")
    assert ids(r) == ["ask_roof_pipe"]
    r = await c.on_customer("पता नहीं")
    assert ids(r) == ["skip_kind", "ask_roof_area"] and "roof_pipe_unknown" in rec.flags and len(lines.moods["ask_roof_pipe"]) == 1
    assert rec.outcome is None and not r.end_call


@pytest.mark.parametrize("prefix,asked,flag,then", [
    (TO_ROOF + ["lanter"], "ask_roof_area", "roof_area_unknown", "ask_property"),
    (TO_ROOF + ["lanter 400 sqft"], "ask_property", "property_unknown", "ask_location"),
    (TO_ROOF + ["lanter 400 sqft", "independent house"], "ask_location", "city_unknown", "close_offer")])
async def test_dont_know_on_a_required_question_skips_it_with_a_kind_line_and_never_asks_again(prefix, asked, flag, then):
    c, rec, lines, r = await at(*prefix)
    assert ids(r)[-1:] == [asked]
    r = await c.on_customer("पता नहीं")
    assert ids(r) == ["skip_kind", then] and flag in rec.flags and rec.outcome is None and len(lines.moods[asked]) == 1


async def test_dont_know_on_the_meter_is_the_not_sure_answer_and_flagged_for_the_visit():
    c, rec, lines, r = await at(*TO_BILL, "3000")
    r = await c.on_customer("पता नहीं")
    assert rec.fields["meter_status"] == "not_sure" and "meter_unknown" in rec.flags and ids(r) == ["ask_roof_combo"]


async def test_dont_know_on_the_bill_still_gets_the_binary_question_once_then_is_left_for_the_visit():
    c, rec, lines, r = await at(*TO_BILL)
    assert ids(await c.on_customer("पता नहीं")) == ["ask_bill_over_1500"]
    r = await c.on_customer("पता नहीं")
    assert ids(r)[-1] == "ask_meter" and "bill_unknown" in rec.flags and rec.outcome is None


async def test_no_question_is_ever_heard_more_than_twice_whatever_the_customer_says_in_between():
    junk = ["blah blah blah blah blah", "इस तरफ।", "20 by 20 की होगी।", "hmm", "ek aur baat", "पता नहीं", "400 sqft", "kuch aur", "haan", "tin ki hai"]
    for seed in range(8):
        rnd = random.Random(seed)
        c, rec, lines, r = await at(*TO_ROOF)
        for _ in range(14):
            if r.end_call:
                break
            r = await c.on_customer(rnd.choice(junk))
        for line_id, moods in lines.moods.items():
            if line_id.startswith("ask_") and line_id not in ("ask_callback_time", "ask_preferred_day"):
                assert len(moods) <= 2, (seed, line_id, moods)


# ============================================================ 2. a garble never fills the roof before its question

@pytest.mark.parametrize("before", [[], ["haan"]])
async def test_a_lone_roof_word_at_the_identity_or_intro_stage_is_ignored_entirely(before):
    c, rec, lines, r = await at(*before, "लेंटी में से करा।")
    assert "roof_type" not in rec.fields and "roof_area_sqft" not in rec.fields and rec.outcome is None


async def test_a_bundle_of_facts_at_the_intro_is_still_kept():
    c, rec, lines, r = await at("haan", "haan", "mera bill 3000 aata hai, lanter ki chhat 400 sqft hai")
    assert rec.fields["roof_type"] == "rcc" and rec.fields["roof_area_sqft"] == 400 and rec.fields["bill_amount"] == 3000


async def test_a_lone_roof_word_heard_elsewhere_is_confirmed_when_the_roof_question_comes_up():
    c, rec, lines, r = await at(*TO_BILL, "लेंटी में से करा।")
    assert rec.fields.get("roof_type") == "rcc"  # kept, but not trusted
    await c.on_customer("3000")
    r = await c.on_customer("haan hai")  # the meter: next is the roof
    assert ids(r) == ["confirm_roof_loose"] and lines.values["confirm_roof_loose"]["roof"] and "ask_roof_combo" not in lines.moods
    r = await c.on_customer("haan sahi hai")
    assert ids(r) == ["ask_roof_area"] and rec.fields["roof_type"] == "rcc"


async def test_a_no_to_the_confirmation_clears_the_roof_and_asks_it_properly():
    c, rec, lines, r = await at(*TO_BILL, "लेंटी में से करा।", "3000", "haan hai")
    r = await c.on_customer("nahi, tin ka hai")
    assert rec.fields.get("roof_type") == "tin_unknown" or "roof_type" not in rec.fields
    assert ids(r)[-1] in ("ask_roof_pipe", "ask_roof_type", "ask_roof_combo")


async def test_the_confirmation_is_also_there_for_an_area_and_without_the_line_nothing_blocks():
    c, rec, lines, r = await at(*TO_BILL, "chhat 400 sqft ki hai", "lanter", "3000", "haan hai")  # (the roof was the topic, so its type came first)
    assert ids(r) == ["confirm_area_loose"] and lines.values["confirm_area_loose"]["area"]
    r = await c.on_customer("haan 400 hi hai")
    assert rec.fields["roof_area_sqft"] == 400 and ids(r)[-1] == "ask_property"
    c, rec, lines, r = await at(*TO_BILL, "लेंटी में से करा।", "3000", "haan hai", missing={"confirm_roof_loose"})
    assert ids(r) == ["ask_roof_area"]
