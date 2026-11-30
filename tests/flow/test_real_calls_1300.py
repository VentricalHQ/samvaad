"""Ashwin's real calls (20261126-1300..1310)."""
import random

import pytest

from voice_agent.flow.controller import Controller, Utterance
from voice_agent.flow.record import CallRecord, Outcome
from voice_agent.nlu.types import Intent, Interpretation

TO_BILL = ["haan", "haan", "haan", "haan"]
LONG_FEEDBACK = "3 से 4000 लेकिन आप 'अच्छा जी' 'कोई बात नहीं जी' ये सब का काफी ज्यादा उपयोग कर रही हैं इसकी जरूरत नहीं है"
PRONUNCIATION = "आपका pronunciation गलत है। solar नहीं, solar के बारे में"


class Lines:
    ACKS = {"ack_1": "अच्छा", "ack_2": "जी, ठीक है", "ack_3": "बढ़िया", "ack_5": "अच्छा जी", "ack_7": "कोई बात नहीं जी", "ack_short_1": "जी"}

    def __init__(self, missing=(), blank=()):
        self.moods, self.values, self.missing, self.blank = {}, {}, set(missing), set(blank)

    def line(self, line_id, mood="normal", **values):
        if line_id in ("ack_bill", "ack_city", "summary_before_slots") or line_id in self.missing:
            raise KeyError(line_id)
        self.moods.setdefault(line_id, []).append(mood)
        self.values[line_id] = values
        text = self.ACKS.get(line_id, "" if (line_id, mood) in self.blank else line_id)
        return Utterance(line_id, text, "warm", None)

    def pool(self, prefix):
        return sorted(i for i in self.ACKS if i.startswith(prefix))


def make(answers=None, ack_rate=0.0, **kw):
    answers = answers or {}

    async def interpret(text, record):
        return answers.get(text, Interpretation(Intent.OTHER, {}, source="llm"))

    rec = CallRecord(call_id="c1", lead_name="Pankaj", started_at=0.0)
    lines = Lines(**kw)
    return Controller(rec, lines, interpret, rng=random.Random(1), ack_rate=ack_rate), rec, lines


def ids(reply):
    return [u.line_id for u in reply.utterances if not u.line_id.startswith("ack_")]


async def at(*texts, **kw):
    c, rec, lines = make(**kw)
    c.start()
    r = None
    for t in texts:
        r = await c.on_customer(t)
    return c, rec, lines, r


# ============================================================ 1 + 2. a comment on the bot's speech is not a refusal

async def test_feedback_with_a_bill_in_it_keeps_the_bill_acknowledges_the_feedback_and_goes_on():
    c, rec, lines, r = await at(*TO_BILL, LONG_FEEDBACK)
    assert not r.end_call and rec.outcome is None and "nq_close" not in lines.moods and "rebuttal_not_interested" not in lines.moods
    assert rec.fields["bill_amount"] == 3000 and rec.fields["feedback"] == [LONG_FEEDBACK]
    assert ids(r) == ["feedback_ack", "ask_meter"]


async def test_feedback_without_an_answer_is_acknowledged_and_the_same_question_is_asked_again():
    c, rec, lines, r = await at(*TO_BILL, PRONUNCIATION)
    assert ids(r) == ["feedback_ack", "ask_bill"] and not r.end_call and rec.attempts.get("bill", 0) == 0
    assert rec.fields["feedback"] == [PRONUNCIATION] and rec.outcome is None


@pytest.mark.parametrize("text", ["robot जैसा लग रहा है", "धीरे बोलिए", "pause नहीं लिया आपने", "आप 'अच्छा जी' बहुत use कर रही हैं"])
async def test_the_other_remarks_about_the_speech_are_feedback_too(text):
    c, rec, lines, r = await at(*TO_BILL, text)
    assert ids(r) == ["feedback_ack", "ask_bill"] and rec.fields["feedback"] == [text]


async def test_the_llm_calling_a_remark_feedback_counts_too_and_a_refusal_label_is_overridden():
    c, rec, lines, r = await at(*TO_BILL, "ये तो अजीब तरीके से बोल रही हैं आप", answers={
        "ये तो अजीब तरीके से बोल रही हैं आप": Interpretation(Intent.FEEDBACK, {}, source="llm")})
    assert ids(r) == ["feedback_ack", "ask_bill"]
    c, rec, lines, r = await at(*TO_BILL, PRONUNCIATION, answers={PRONUNCIATION: Interpretation(Intent.NOT_INTERESTED, {}, source="llm")})
    assert ids(r) == ["feedback_ack", "ask_bill"] and rec.outcome is None  # the parser knows it is a comment on the speech


async def test_feedback_without_the_line_just_asks_again():
    c, rec, lines, r = await at(*TO_BILL, PRONUNCIATION, missing={"feedback_ack"})
    assert ids(r) == ["ask_bill"]


# ============================================================ 3. someone else on the line is not a wrong number

async def test_a_wrong_name_then_someone_willing_to_talk_continues_with_them():
    c, rec, lines, r = await at("नहीं, मेरा नाम राहुल नहीं है")
    assert ids(r) == ["ask_who_speaking"]
    r = await c.on_customer("नहीं, मेरे से बात हो सकती है")
    assert ids(r) == ["identity_other_ok"] and not r.end_call and rec.outcome is None
    assert rec.fields["spoke_with"] == "other" and rec.fields["identity_ok"] is True and rec.stage == "opening"
    r = await c.on_customer("haan")  # the consent question was in that line
    assert ids(r) == ["ask_open"] and rec.fields["consent"] is True


@pytest.mark.parametrize("text", ["main unka bhai hoon", "main ghar se bol raha hoon bolo", "मैं उनका बेटा बोल रहा हूँ"])
async def test_someone_at_home_who_says_so_at_the_first_answer_goes_straight_on(text):
    c, rec, lines, r = await at(text)
    assert ids(r) == ["identity_other_ok"] and rec.fields["spoke_with"] == "other"


async def test_without_the_other_ok_line_the_intro_is_used():
    c, rec, lines, r = await at("main unka bhai hoon", missing={"identity_other_ok"})
    assert ids(r) == ["intro"] and rec.fields["spoke_with"] == "other"


async def test_a_clear_wrong_number_is_still_a_wrong_number():
    c, rec, lines, r = await at("नहीं, मेरा नाम राहुल नहीं है", "galat number hai")
    assert r.end_call and rec.outcome == Outcome.WRONG_NUMBER
    c, rec, lines, r = await at("koi Rahul nahi yahan", "koi Rahul nahi jaanta")
    assert r.end_call and rec.outcome == Outcome.WRONG_NUMBER


# ============================================================ 4. an exclamation does not repeat an FAQ, and a prefix never plays alone

async def test_an_exclamation_is_filler_and_never_an_faq_repeat():
    faq = Interpretation(Intent.QUESTION, {}, faq_id="visit_free", source="llm")
    c, rec, lines, r = await at(*TO_BILL, "visit free hai kya?", answers={"visit free hai kya?": faq, "अरे माँ कसम": faq, "अरे देख": faq})
    assert ids(r) == ["faq_visit_free", "ask_bill"]
    for text in ("अरे माँ कसम", "अरे देख"):
        r = await c.on_customer(text)
        assert not any(i.startswith("faq_") for i in ids(r)) and not r.end_call  # an exclamation is no FAQ: it is one of the unclear tries


async def test_the_again_prefix_is_never_played_without_the_answer_after_it():
    faq = Interpretation(Intent.QUESTION, {}, faq_id="visit_free", source="llm")
    c, rec, lines, r = await at(*TO_BILL, "visit free hai kya?", answers={"visit free hai kya?": faq, "phir se visit free?": faq},
                                blank={("faq_visit_free", "short")})
    assert ids(r) == ["faq_visit_free", "ask_bill"]
    r = await c.on_customer("phir se visit free?")
    assert ids(r)[-1].startswith("ask_bill") and "faq_again_prefix" not in [u.line_id for u in r.utterances] and not r.end_call


# ============================================================ 5. "call cut" is not a stop request

async def test_call_chatter_the_llm_took_for_dnc_does_not_end_the_call():
    dnc = Interpretation(Intent.DNC, {}, source="llm")
    c, rec, lines, r = await at(*TO_BILL, "Call cut कर दिया भाई", answers={"Call cut कर दिया भाई": dnc})
    assert not r.end_call and rec.outcome is None and ids(r)[-1].startswith("ask_bill")


async def test_an_explicit_stop_request_from_the_llm_still_ends_the_call():
    dnc = Interpretation(Intent.DNC, {}, source="llm")
    c, rec, lines, r = await at(*TO_BILL, "mujhe pareshan mat karo call karke yaar", answers={"mujhe pareshan mat karo call karke yaar": dnc})
    assert r.end_call and rec.outcome == Outcome.DO_NOT_CALL


# ============================================================ 6. fewer, varied acks

def test_the_pooled_ack_rate_is_lower_still():
    assert Controller(CallRecord("c", "P", 0.0), Lines(), None).ack_rate == 0.25


async def test_no_pooled_ack_is_said_twice_in_a_call_and_koi_baat_nahi_is_never_a_generic_ack():
    spoken = []
    for seed in range(15):
        async def interpret(text, record):
            return Interpretation(Intent.OTHER, {}, source="llm")

        rec = CallRecord("c", "P", 0.0)
        lines = Lines()
        c = Controller(rec, lines, interpret, rng=random.Random(seed), ack_rate=1.0)
        c.start()
        texts = []
        for t in TO_BILL + ["3000", "haan hai", "lanter 400 sqft", "independent house", "411038"]:
            r = await c.on_customer(t)
            texts += [u.text for u in r.utterances if u.line_id.startswith("ack_")]
        assert len(texts) == len(set(texts)), (seed, texts)
        assert "कोई बात नहीं जी" not in texts
        spoken += texts
    assert "अच्छा जी" in spoken  # it is still used: once per call


async def test_an_llm_ack_with_koi_baat_nahi_is_dropped():
    answer = Interpretation(Intent.ANSWER, {"bill_amount": 3000}, ack="कोई बात नहीं जी", source="llm")
    c, rec, lines, r = await at(*TO_BILL, "3000 hai", answers={"3000 hai": answer})
    assert "ack" not in [u.line_id for u in r.utterances]
