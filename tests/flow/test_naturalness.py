"""Script-mode naturalness: acknowledge about 60% of answers, speak back what we heard, summarise before the slots."""
import random

import pytest

from voice_agent.flow.controller import Controller, Utterance, is_locked
from voice_agent.flow.record import CallRecord
from voice_agent.nlu.types import Intent, Interpretation

HAPPY = ["haan", "haan", "haan", "haan", "3000", "haan hai", "lanter", "400 sqft", "independent house", "mere naam par",
         "411038", "doosra"]


class Lines:
    IDS = ["ack_1", "ack_2", "ack_3", "ack_4", "ack_5", "ack_6", "ack_7", "ack_8", "ack_short_1", "ack_short_2", "ack_short_3"]

    def __init__(self, missing=()):
        self.values, self.moods, self.missing = {}, {}, set(missing)

    def pool(self, prefix):
        return sorted(i for i in self.IDS if i.startswith(prefix))

    def line(self, line_id, mood="normal", **values):
        if line_id in self.missing:
            raise KeyError(line_id)
        self.values[line_id] = values
        self.moods.setdefault(line_id, []).append(mood)
        return Utterance(line_id, line_id, "warm", None)


def make(seed=1, ack_rate=0.6, missing=()):
    async def interpret(text, record):
        return Interpretation(Intent.OTHER, {}, source="llm")

    rec = CallRecord(call_id="c1", lead_name="Pankaj", started_at=0.0)
    lines = Lines(missing)
    return Controller(rec, lines, interpret, rng=random.Random(seed), ack_rate=ack_rate), rec, lines


def ids(reply):
    return [u.line_id for u in reply.utterances]


def is_ack(line_id):
    return line_id.startswith("ack_")


async def say(c, *texts):
    r = None
    for t in texts:
        r = await c.on_customer(t)
    return r


# ============================================================ about 60% of answers get an acknowledgement

async def test_about_sixty_percent_of_answers_are_acknowledged_and_a_skip_never_repeats():
    answered = acked = 0
    for seed in range(40):
        c, rec, lines = make(seed=seed)
        c.start()
        await say(c, "haan", "haan", "haan", "haan")
        for text in HAPPY[4:9]:  # the answered turns (bill ... timeline)
            r = await c.on_customer(text)
            has_ack = any(is_ack(i) or i in ("ack_city", "ack_bill") for i in ids(r))
            answered += 1
            acked += has_ack
    rate = acked / answered
    assert 0.5 <= rate <= 0.85, rate  # 60% pooled acks, plus the contextual ones that always play


async def test_two_unacknowledged_answers_never_follow_each_other():
    for seed in range(60):
        c, rec, lines = make(seed=seed, missing={"ack_city", "ack_bill"})  # pooled acks only
        c.start()
        await say(c, "haan", "haan", "haan", "haan")
        flags = []
        for text in HAPPY[4:9]:
            r = await c.on_customer(text)
            flags.append(any(is_ack(i) for i in ids(r)))
        assert not any(not a and not b for a, b in zip(flags, flags[1:])), (seed, flags)


async def test_a_skipped_ack_uses_the_continue_wording_of_the_next_question():
    seen_continue = seen_normal = 0
    for seed in range(30):
        c, rec, lines = make(seed=seed, missing={"ack_city", "ack_bill"})
        c.start()
        await say(c, "haan", "haan", "haan", "haan")
        c._ack_skipped = False  # a fresh roll (after a skip the next ack is forced)
        r = await c.on_customer("3000")  # next question: ask_meter
        mood = lines.moods["ask_meter"][-1]
        if any(is_ack(i) for i in ids(r)):
            assert mood == "normal"
            seen_normal += 1
        else:
            assert mood == "continue"  # "और आपके घर में meter..." instead of an acknowledgement
            seen_continue += 1
    assert seen_continue > 5 and seen_normal > 5


async def test_a_busy_mood_is_not_replaced_by_the_continue_wording():
    async def irritated(text, record):
        from voice_agent.nlu.types import Sentiment

        return Interpretation(Intent.ANSWER, {"bill_amount": 3000}, sentiment=Sentiment.BUSY, source="llm")

    rec = CallRecord(call_id="c1", lead_name="Pankaj", started_at=0.0)
    lines = Lines(missing={"ack_bill", "ack_city"})  # no contextual ack: the pooled-ack roll decides (rate 0: always skip)
    c = Controller(rec, lines, irritated, rng=random.Random(0), ack_rate=0.0)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    await c.on_customer("My bill is three thousand")
    assert lines.moods["ask_meter"][-1] == "brisk"


async def test_an_ack_rate_of_one_always_acknowledges():
    c, rec, lines = make(ack_rate=1.0, missing={"ack_city", "ack_bill"})
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    for text in HAPPY[4:9]:
        assert any(is_ack(i) for i in ids(await c.on_customer(text))), text


# ============================================================ contextual acknowledgements

async def test_the_bill_is_said_back_in_number_words():
    c, rec, lines = make(ack_rate=0.0)  # a contextual ack plays even where a pooled one would be skipped
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r = await c.on_customer("3000")
    assert ids(r) == ["ack_bill", "ask_meter"] and lines.values["ack_bill"]["amount"] == "तीन हज़ार"


@pytest.mark.parametrize("text,amount", [("3500", "साढ़े तीन हज़ार"), ("1500", "डेढ़ हज़ार"), ("approximately 3 से 4000", "तीन हज़ार"),
                                         ("do hazaar paanch sau", "ढाई हज़ार"), ("4200", "चार हज़ार दो सौ")])
async def test_bill_amounts_are_spoken_naturally(text, amount):
    c, rec, lines = make(ack_rate=0.0)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    await c.on_customer(text)
    assert lines.values["ack_bill"]["amount"] == amount


async def test_the_city_is_not_acknowledged_in_front_of_the_close_offer():
    c, rec, lines = make(ack_rate=0.0)
    c.start()
    await say(c, "haan", "haan", "haan", "haan", "3000", "haan hai", "lanter", "400 sqft", "independent house")
    r = await c.on_customer("मैं Bangalore में रहता हूँ और PIN 560093।")
    assert ids(r)[-1] == "close_offer" and "ack_city" not in ids(r)  # no ack in front of the close offer: the summary says the city


async def test_no_contextual_ack_for_a_city_or_bill_that_came_earlier_in_a_longer_reply():
    c, rec, lines = make(ack_rate=0.0)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    await c.on_customer("3000 aata hai, Pune mein hain")  # the city arrives with the bill
    await say(c, "haan hai", "lanter", "400 sqft", "independent house", "mere naam par")
    assert "ack_city" not in lines.values


async def test_contextual_acks_are_skipped_if_the_lines_are_not_in_the_library_yet():
    c, rec, lines = make(ack_rate=1.0, missing={"ack_city", "ack_bill"})
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r = await c.on_customer("3000")
    assert is_ack(ids(r)[0]) and ids(r)[0] != "ack_bill" and ids(r)[-1] == "ask_meter"


async def test_no_contextual_ack_on_an_objection_or_a_question():
    c, rec, lines = make(ack_rate=0.0)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r = await c.on_customer("solar toh bahut mehenga hota hai")
    assert "ack_bill" not in ids(r) and ids(r)[0] == "rebuttal_price"


# ============================================================ the summary before the slots

async def test_what_we_heard_is_summarised_before_the_slots_are_offered():
    c, rec, lines = make(ack_rate=0.0)
    c.start()
    await say(c, "haan", "haan", "haan", "haan", "3000", "haan hai", "lanter", "400 sqft", "independent house")
    r = await c.on_customer("Pune 411001")  # the last required item answered
    assert ids(r)[-2:] == ["summary_before_slots", "close_offer"]
    assert lines.values["summary_before_slots"]["summary"] == (
        "आपका bill लगभग तीन हज़ार आता है, छत लेंटर वाली और लगभग चार सौ square feet की है और आप Pune में हैं")


async def test_the_summary_is_said_once_and_not_when_the_slots_are_repeated():
    c, rec, lines = make(ack_rate=0.0)
    c.start()
    await say(c, *HAPPY[:10])
    assert ids(await c.on_customer("kya bola")) == ["close_offer"]  # a repeat request: no second summary
    assert len(lines.moods["summary_before_slots"]) == 1


async def test_without_two_facts_or_without_the_line_there_is_no_summary():
    c, rec, lines = make(ack_rate=0.0, missing={"summary_before_slots"})
    c.start()
    r = await say(c, *HAPPY[:10])
    assert ids(r)[-1] == "close_offer" and "summary_before_slots" not in ids(r)


def test_the_summary_states_facts_so_it_is_verbatim():
    assert is_locked("summary_before_slots")
