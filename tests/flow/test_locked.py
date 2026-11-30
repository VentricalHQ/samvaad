"""Reply.locked: any utterance that must be spoken verbatim (never reworded by the Natural-mode responder)."""
import pytest

from voice_agent.flow.controller import Controller, Reply, Utterance, is_locked
from voice_agent.flow.record import CallRecord
from voice_agent.nlu.types import Intent, Interpretation

LOCKED = ["greet_identity", "identity_again", "intro", "recording_note", "confirm_bill_low", "confirm_no_meter", "confirm_roof_brick", "confirm_roof_round_pipe",
          "confirm_area_small", "confirm_no_noc", "confirm_meter_pending", "callback_confirm", "ask_callback_clarify", "summary_before_slots", "close_recap_1", "close_recap_2",
          "close_recap_3", "close_recap_day", "dnc_close", "wrong_number_close", "faq_are_you_ai", "noisy_line_close",
          "handover", "nq_close", "routed_close", "callback_close", "goodbye"]
UNLOCKED = ["ask_open", "pitch", "ask_visit_ok", "ask_bill", "ask_meter", "ask_roof_type", "ask_roof_area", "ask_property",
            "ask_name_match", "ask_house_name", "ask_location", "ask_discom", "ask_discom_city", "ask_timeline", "ask_finance",
            "close_offer", "offer_slots_day", "any_questions", "any_more_questions", "ask_callback_time", "ask_preferred_day",
            "rebuttal_price", "reassure_price", "steer_visit", "faq_visit_free", "faq_again_prefix", "question_noted", "reprompt",
            "ack", "ack_1", "bridge"]


@pytest.mark.parametrize("line_id", LOCKED)
def test_these_lines_are_verbatim(line_id):
    assert is_locked(line_id)


@pytest.mark.parametrize("line_id", UNLOCKED)
def test_everything_else_may_be_reworded(line_id):
    assert not is_locked(line_id)


class Lines:
    def line(self, line_id, mood="normal", **values):
        return Utterance(line_id, line_id, "warm", None)


def make():
    async def interpret(text, record):
        return Interpretation(Intent.OTHER, {}, source="llm")

    rec = CallRecord(call_id="c1", lead_name="Pankaj", started_at=0.0)
    return Controller(rec, Lines(), interpret), rec


async def say(c, *texts):
    r = None
    for t in texts:
        r = await c.on_customer(t)
    return r


def test_a_reply_is_locked_if_any_utterance_in_it_is():
    c, rec = make()
    assert c.start().locked is True  # the identity question is verbatim
    assert Reply().locked is False


async def test_ordinary_questions_are_unlocked_and_the_verbatim_moves_are_locked():
    c, rec = make()
    c.start()
    r = await say(c, "haan", "haan")  # the open question
    assert [u.line_id for u in r.utterances] == ["ask_open"] and r.locked is False
    r = await c.on_customer("haan")  # pitch + permission
    assert [u.line_id for u in r.utterances] == ["pitch_short", "ask_permission"] and r.locked is False
    r = await c.on_customer("haan")
    assert [u.line_id for u in r.utterances] == ["ask_bill"] and r.locked is False
    r = await c.on_customer("1000")  # not qualified
    assert [u.line_id for u in r.utterances] == ["nq_close"] and r.locked is True


async def test_a_mixed_reply_is_locked_as_a_whole():
    c, rec = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan", "3000", "haan hai", "lanter", "400 sqft", "independent house", "411038")
    r = await c.on_customer("doosra")  # close_recap_2 + any_questions
    assert [u.line_id for u in r.utterances] == ["close_recap_2", "any_questions"] and r.locked is True
    r = await c.on_customer("aap robot ho kya")  # the honest AI answer + the questions prompt
    assert r.locked is True
    r = await c.on_customer("nahi bas")
    assert [u.line_id for u in r.utterances] == ["goodbye"] and r.locked is True


async def test_silence_and_confirmations_are_flagged_too():
    c, rec = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    assert c.on_silence().locked is False  # reprompt + ask_bill
    c.on_silence()
