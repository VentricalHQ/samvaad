"""Conversation flow: questions before closing, no repeated questions, noisy-line fallback, FAQ handling."""
import pytest

from voice_agent.flow.controller import Controller, Utterance
from voice_agent.flow.record import CallRecord, Outcome
from voice_agent.nlu.types import Intent, Interpretation

HAPPY = ["haan", "haan", "haan", "haan", "3000", "haan hai", "lanter", "400 sqft", "independent house", "mere naam par",
         "411038", "doosra"]  # ends at the close, any_questions pending


class Lines:
    def __init__(self):
        self.moods = {}

    def line(self, line_id, mood="normal", **values):
        if line_id in ("ack_bill", "ack_city", "summary_before_slots"):
            raise KeyError(line_id)  # optional naturalness lines: covered by test_naturalness.py
        self.moods.setdefault(line_id, []).append(mood)
        return Utterance(line_id, line_id, "warm", None)


def make(answers=None):
    """answers: customer text -> Interpretation (what the LLM would say). Anything else: OTHER."""
    answers = answers or {}
    calls = []

    async def interpret(text, record):
        calls.append(text)
        return answers.get(text, Interpretation(Intent.OTHER, {}, source="llm"))

    rec = CallRecord(call_id="c1", lead_name="Pankaj", started_at=0.0)
    lines = Lines()
    return Controller(rec, lines, interpret), rec, lines, calls


def q(faq_id=None):
    return Interpretation(Intent.QUESTION, {}, faq_id=faq_id, source="llm")


def ids(reply):
    return [u.line_id for u in reply.utterances]


async def say(c, *texts):
    reply = None
    for t in texts:
        reply = await c.on_customer(t)
    return reply


async def at_close(answers=None):
    c, rec, lines, calls = make(answers)
    c.start()
    r = await say(c, *HAPPY)
    assert ids(r) == ["close_recap_2", "any_questions"]
    return c, rec, lines


# ============================================================ 1. questions before closing

async def test_a_no_at_the_questions_prompt_ends_a_booked_call():
    for reply in ("nahi", "nahi bas", "bas", "that's all", "no that is all, thank you", "कोई सवाल नहीं"):
        c, rec, _ = await at_close()
        r = await c.on_customer(reply)
        assert ids(r) == ["goodbye"] and r.end_call, reply
        assert rec.outcome == Outcome.QUALIFIED and rec.sub_outcome == "Meeting Scheduled"


async def test_a_no_with_a_question_in_it_is_not_taken_as_no_questions():
    c, rec, _ = await at_close({"nahi, ek sawal hai": q("visit_free")})
    r = await c.on_customer("nahi, ek sawal hai")
    assert ids(r) == ["faq_visit_free", "any_more_questions"] and not r.end_call


async def test_each_answered_question_is_followed_by_any_more_questions_up_to_three_then_goodbye():
    c, rec, _ = await at_close({"q1": q("visit_free"), "q2": q("visit_process"), "q3": q("emi_available")})
    assert ids(await c.on_customer("q1")) == ["faq_visit_free", "any_more_questions"]
    assert ids(await c.on_customer("q2")) == ["faq_visit_process", "any_more_questions"]
    r = await c.on_customer("q3")
    assert ids(r) == ["faq_emi_available", "questions_cap_close", "goodbye"] and r.end_call  # the third is answered, a polite line, then the goodbye
    assert rec.outcome == Outcome.QUALIFIED


async def test_a_no_after_some_questions_ends_the_call():
    c, rec, _ = await at_close({"q1": q("visit_free")})
    await c.on_customer("q1")
    r = await c.on_customer("nahi bas")
    assert ids(r) == ["goodbye"] and r.end_call


async def test_a_question_without_an_approved_answer_is_noted_for_the_expert():
    c, rec, _ = await at_close({"kya mere ghar ki chhat par panel lag sakta hai": q(None)})
    r = await c.on_customer("kya mere ghar ki chhat par panel lag sakta hai")
    assert ids(r) == ["question_noted", "any_more_questions"] and not r.end_call
    assert rec.fields["questions"] == ["kya mere ghar ki chhat par panel lag sakta hai"]


async def test_the_midcall_two_faq_limit_does_not_apply_at_the_close():
    answers = {"a": q("visit_free"), "b": q("visit_process"), "c": q("monsoon"), "d": q("maintenance")}
    c, rec, lines, calls = make(answers)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")  # at bill
    assert ids(await c.on_customer("a")) == ["faq_visit_free", "ask_bill"]
    assert ids(await c.on_customer("b")) == ["faq_visit_process", "ask_bill"]
    await say(c, "3000", "haan hai", "lanter", "400 sqft", "independent house", "mere naam par", "411038",
              "is mahine", "haan", "doosra")
    assert ids(await c.on_customer("c")) == ["faq_monsoon", "any_more_questions"]  # answered, not "noted"
    assert ids(await c.on_customer("d")) == ["faq_maintenance", "any_more_questions"]


async def test_are_you_ai_at_the_close_does_not_use_up_a_question():
    c, rec, _ = await at_close({"q1": q("visit_free"), "q2": q("visit_process"), "q3": q("monsoon")})
    assert ids(await c.on_customer("aap robot ho kya")) == ["faq_are_you_ai", "any_questions"]  # none counted yet
    assert ids(await c.on_customer("aap robot ho kya")) == ["faq_again_prefix", "faq_are_you_ai", "any_questions"]
    assert ids(await c.on_customer("q1")) == ["faq_visit_free", "any_more_questions"]
    assert ids(await c.on_customer("aap AI ho kya?"))[:2] == ["faq_again_prefix", "faq_are_you_ai"]
    assert ids(await c.on_customer("q2")) == ["faq_visit_process", "any_more_questions"]
    assert ids(await c.on_customer("q3")) == ["faq_monsoon", "questions_cap_close", "goodbye"]


async def test_a_repeat_request_at_the_close_replays_the_right_prompt():
    c, rec, _ = await at_close({"q1": q("visit_free")})
    assert ids(await c.on_customer("kya bola")) == ["any_questions"]
    await c.on_customer("q1")
    assert ids(await c.on_customer("kya bola")) == ["any_more_questions"]


async def test_silence_at_the_close_ends_with_the_real_outcome_not_no_response():
    c, rec, _ = await at_close()
    assert ids(c.on_silence()) == ["reprompt", "any_questions"]
    r = c.on_silence()
    assert ids(r) == ["goodbye"] and r.end_call
    assert rec.outcome == Outcome.QUALIFIED and rec.sub_outcome == "Meeting Scheduled"


# ---- callbacks ask for questions too, then close with callback_close / routed_close

async def test_a_callback_asks_for_questions_before_callback_close():
    c, rec, lines, _ = make()
    c.start()
    await say(c, "haan", "haan")
    assert ids(await c.on_customer("beta se puchna padega")) == ["rebuttal_ask_family", "pitch_short", "ask_permission"]
    assert ids(await c.on_customer("beta se puchna padega")) == ["ask_callback_time"]  # the second time: a callback
    assert ids(await c.on_customer("kal shaam 5 baje")) == ["callback_confirm"]
    r = await c.on_customer("haan")
    assert ids(r) == ["any_questions"] and not r.end_call
    assert rec.outcome == Outcome.CALLBACK and rec.fields["callback_time"] == "kal shaam 5 baje"
    r = await c.on_customer("nahi bas")
    assert ids(r) == ["callback_close"] and r.end_call
    assert rec.outcome == Outcome.CALLBACK and rec.sub_outcome == "Call Back - Interested"


async def test_a_callback_can_answer_questions_and_ends_with_callback_close_after_three():
    c, rec, lines, _ = make({"q1": q("visit_free"), "q2": q("monsoon"), "q3": q(None)})
    c.start()
    await say(c, "haan", "beta se puchna padega", "beta se puchna padega", "kal shaam 5 baje", "haan")
    assert ids(await c.on_customer("q1")) == ["faq_visit_free", "any_more_questions"]
    assert ids(await c.on_customer("q2")) == ["faq_monsoon", "any_more_questions"]
    r = await c.on_customer("q3")
    assert ids(r) == ["question_noted", "questions_cap_close", "callback_close"] and r.end_call
    assert rec.fields["questions"] == ["q3"]


async def test_a_busy_customer_is_not_asked_for_questions():
    c, rec, lines, _ = make()
    c.start()
    await c.on_customer("abhi busy hoon")
    assert ids(await c.on_customer("kal subah 10 baje")) == ["callback_confirm"]
    r = await c.on_customer("haan")
    assert ids(r) == ["callback_close"] and r.end_call and rec.outcome == Outcome.CALLBACK


async def test_a_pending_meter_future_follow_up_asks_for_questions_first():
    c, rec, lines, _ = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan", "3000")
    r = await c.on_customer("temporary meter hai")
    assert ids(r) == ["any_questions"] and rec.outcome == Outcome.CALLBACK and rec.sub_outcome == "Future Follow Up"
    r = await c.on_customer("nahi")
    assert ids(r) == ["callback_close"] and r.end_call


async def test_routing_asks_for_questions_before_routed_close():
    c, rec, lines, _ = make()
    c.start()
    r = await say(c, "haan", "haan", "haan", "haan", "3000", "haan hai", "lanter", "400 sqft", "commercial hai")
    assert ids(r) == ["any_questions"] and rec.sub_outcome == "Routed - Society/Commercial"
    r = await c.on_customer("nahi")
    assert ids(r) == ["routed_close"] and r.end_call and rec.outcome == Outcome.CALLBACK


async def test_no_questions_for_dnc_wrong_number_or_not_qualified():
    c, rec, lines, _ = make()
    c.start()
    assert ids(await say(c, "wrong number hai", "wrong number hai")) == ["wrong_number_close"]  # (asked once more first)
    c, rec, lines, _ = make()
    c.start()
    assert ids(await say(c, "haan", "haan", "haan", "haan", "1000")) == ["nq_close"]
    c, rec, lines, _ = make()
    c.start()
    assert ids(await c.on_customer("please call mat karo")) == ["dnc_close"]


# ============================================================ FAQ handling mid-call

async def test_a_question_without_an_approved_faq_is_noted_not_deferred():
    c, rec, lines, _ = make({"aapki company kab shuru hui?": q(None)})
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r = await c.on_customer("aapki company kab shuru hui?")
    assert ids(r) == ["question_noted", "ask_bill"]
    assert rec.fields["questions"] == ["aapki company kab shuru hui"]  # edge punctuation dropped
    assert rec.attempts.get("bill", 0) == 0


async def test_questions_beyond_the_midcall_faq_limit_are_noted_with_their_text():
    c, rec, lines, _ = make({"a": q("visit_free"), "b": q("emi_available"), "c here": q("warranty_general")})
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    await say(c, "a", "b")
    r = await c.on_customer("c here")
    assert ids(r) == ["question_noted", "ask_bill"] and rec.fields["questions"] == ["c here"]


async def test_the_same_faq_a_second_time_gets_the_again_prefix_and_the_short_variant():
    c, rec, lines, _ = make({"a": q("visit_free"), "a again": q("visit_free")})
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    assert ids(await c.on_customer("a")) == ["faq_visit_free", "ask_bill"]
    r = await c.on_customer("a again")
    assert ids(r) == ["faq_again_prefix", "faq_visit_free", "ask_bill"]
    assert lines.moods["faq_visit_free"][-1] == "short"
    assert rec.attempts["faq"] == 1  # a repeat is not a new FAQ toward the limit


async def test_asking_if_it_is_an_ai_twice_also_gets_the_again_prefix():
    c, rec, lines, _ = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    assert ids(await c.on_customer("aap robot ho kya?")) == ["faq_are_you_ai", "ask_bill"]
    assert ids(await c.on_customer("sach mein aap AI ho kya?")) == ["faq_again_prefix", "faq_are_you_ai", "ask_bill"]


# ============================================================ 2. no repeated questions

async def test_when_the_meter_is_in_a_family_members_name_only_the_house_is_asked_about_after_the_location():
    c, rec, lines, _ = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan", "3000")
    assert ids(await c.on_customer("papa ke naam pe hai")) == ["ask_roof_combo"]
    await say(c, "lanter", "400 sqft")
    r = await c.on_customer("independent house")
    assert ids(r) == ["ask_location"]
    r = await c.on_customer("411038")
    assert ids(r) == ["ask_house_name"] and rec.fields["meter_status"] == "family"  # not the meter again
    r = await c.on_customer("haan")
    assert rec.fields["name_match"] == "self" and ids(r) == ["close_offer"]


@pytest.mark.parametrize("meter_answer", ["mere hi naam pe hai", "मेरे ही नाम पे है"])
async def test_when_the_meter_is_in_their_own_name_nothing_about_names_is_asked(meter_answer):
    c, rec, lines, _ = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan", "3000", meter_answer, "lanter", "400 sqft", "independent house")
    r = await c.on_customer("411038")
    assert ids(r) == ["close_offer"] and "ask_house_name" not in lines.moods and "ask_name_match" not in lines.moods


async def test_the_full_name_question_is_asked_when_the_meter_owner_is_not_the_customer():
    c, rec, lines, _ = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan", "3000", "meter kisi aur ke naam par hai", "lanter", "400 sqft", "independent house",
              "411038")
    assert rec.stage == "name_match" and c._question("name_match")[0].line_id == "ask_name_match"


@pytest.mark.parametrize("answer,owner", [
    ("ghar aur meter dono mere naam par hai", "self"),
    ("meter aur ghar dono papa ke naam pe hain", "family"),
    ("घर और मीटर दोनों मेरे नाम पर हैं", "self"),
])
async def test_an_answer_that_covers_house_and_meter_skips_the_name_question(answer, owner):
    c, rec, lines, _ = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan", "3000")
    await c.on_customer(answer)
    assert rec.fields["name_match"] == owner
    r = await say(c, "lanter", "400 sqft", "independent house")
    assert ids(r) == ["ask_location"]  # neither ask_name_match nor ask_house_name
    assert "ask_house_name" not in lines.moods and "ask_name_match" not in lines.moods


async def test_the_house_question_is_replayed_as_the_house_question():
    c, rec, lines, _ = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan", "3000", "papa ke naam pe hai", "lanter", "400 sqft", "independent house", "411038")
    assert ids(await c.on_customer("kya bola")) == ["ask_house_name"]


# ============================================================ 3. noisy line

async def test_three_turns_in_a_row_without_a_usable_answer_offer_a_callback():
    c, rec, lines, calls = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan")  # at bill
    assert ids(await c.on_customer("hmm")) == ["reask_prefix", "ask_bill_over_1500"]
    assert ids(await c.on_customer("hmm")) == ["skip_kind", "ask_meter"]
    r = await c.on_customer("hmm")
    assert ids(r) == ["noisy_line_close"] and not r.end_call and calls == []


@pytest.mark.parametrize("reply,time", [("haan", None), ("ji haan call kar lijiye", None), ("kal shaam 5 baje", "kal shaam 5 baje")])
async def test_yes_or_a_time_to_the_noisy_offer_becomes_a_noisy_line_callback(reply, time):
    c, rec, lines, _ = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan", "hmm", "hmm", "hmm")
    r = await c.on_customer(reply)
    assert ids(r) == ["callback_close"] and r.end_call
    assert rec.outcome == Outcome.CALLBACK and rec.sub_outcome == "Noisy line"
    assert rec.fields.get("callback_time") == time


async def test_no_to_the_noisy_offer_is_one_more_try_and_it_is_offered_only_once():
    c, rec, lines, _ = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan", "hmm", "hmm", "hmm")
    r = await c.on_customer("nahi")
    assert ids(r) == ["ask_meter"] and not r.end_call and rec.outcome is None  # (the bill was left for the visit after two tries)
    await say(c, "hmm", "hmm")  # the noise goes on: the usual escalation applies, but no second offer
    assert lines.moods["noisy_line_close"] == ["normal"]


async def test_a_usable_answer_resets_the_streak():
    c, rec, lines, _ = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan", "hmm", "hmm")
    await c.on_customer("haan hai")  # progress (the meter)
    await say(c, "hmm", "hmm")
    assert "noisy_line_close" not in lines.moods


async def test_repeat_requests_count_toward_the_noisy_line():
    c, rec, lines, _ = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    await say(c, "kya bola", "phir se boliye")
    r = await c.on_customer("samjha nahi")
    assert ids(r) == ["noisy_line_close"]


async def test_fillers_llm_non_answers_and_repeat_requests_all_feed_the_same_streak():
    c, rec, lines, calls = make()  # the LLM returns OTHER for anything it does not know
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    assert ids(await c.on_customer("hmm")) == ["reask_prefix", "ask_bill_over_1500"]  # filler
    assert ids(await c.on_customer("arre yeh sab kya chal raha hai bhai")) == ["skip_kind", "ask_meter"]  # the LLM said OTHER
    assert calls == ["arre yeh sab kya chal raha hai bhai"]
    r = await c.on_customer("kya bola")  # the third in a row
    assert ids(r) == ["noisy_line_close"]


async def test_a_stop_request_during_the_noisy_offer_is_honoured():
    c, rec, lines, _ = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan", "hmm", "hmm", "hmm")
    assert ids(await c.on_customer("please call mat karo")) == ["dnc_close"] and rec.outcome == Outcome.DO_NOT_CALL


async def test_a_real_answer_after_the_noisy_offer_is_just_processed():
    c, rec, lines, _ = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan", "hmm", "hmm", "hmm")
    r = await c.on_customer("mere naam par hai")  # the line cleared up (the bill was left for the visit)
    assert rec.fields["meter_status"] == "self" and ids(r) == ["ask_roof_combo"] and rec.outcome is None


async def test_the_noisy_offer_works_at_the_opening_too():
    c, rec, lines, _ = make()
    c.start()
    await say(c, "kya?", "kya?")
    assert ids(await c.on_customer("kya?")) == ["noisy_line_close"]
