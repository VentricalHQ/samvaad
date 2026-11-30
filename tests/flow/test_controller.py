import pytest

from voice_agent.flow.controller import Controller, Utterance, ack_allowed
from voice_agent.flow.record import CallRecord, Outcome, Turn
from voice_agent.nlu.types import Intent, Interpretation, Sentiment


class FakeLines:
    def line(self, line_id, mood="normal", **values):
        if line_id in ("ack_bill", "ack_city", "summary_before_slots"):
            raise KeyError(line_id)  # optional naturalness lines: covered by test_naturalness.py
        return Utterance(line_id, line_id, "warm", None)


def make(interpret=None, name="Pankaj"):
    async def other(text, record):
        return Interpretation(Intent.OTHER, {}, source="llm")

    rec = CallRecord(call_id="c1", lead_name=name, started_at=0.0)
    return Controller(rec, FakeLines(), interpret or other), rec


def ids(reply):
    return [u.line_id for u in reply.utterances]


async def say(c, *texts):
    reply = None
    for t in texts:
        reply = await c.on_customer(t)
    return reply


# Every stage is parser-solvable, so the whole flow runs without the LLM.
HAPPY = ["haan", "haan", "haan", "haan", "3000", "haan hai", "lanter", "400 sqft", "independent house",
         "411038", "doosra"]


async def test_happy_path_qualifies():
    c, rec = make()
    assert ids(c.start()) == ["greet_identity"]
    reply = await say(c, *HAPPY)
    assert ids(reply) == ["close_recap_2", "any_questions"]
    reply = await c.on_customer("nahi")
    assert ids(reply) == ["goodbye"] and reply.end_call
    assert rec.outcome == Outcome.QUALIFIED and rec.sub_outcome == "Meeting Scheduled"
    assert rec.fields["bill_amount"] == 3000 and rec.fields["roof_type"] == "rcc"
    assert rec.fields["roof_area_sqft"] == 400 and rec.fields["slot"] == 2
    assert rec.stage == "ended" and rec.ended_at is not None


async def test_skips_already_answered_stage():
    c, rec = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan")  # opening, interest, pitch -> asks bill
    reply = await c.on_customer("bill 3000 hai, lanter ki chhat")
    assert rec.fields["bill_amount"] == 3000 and rec.fields["roof_type"] == "rcc"
    assert ids(reply) == ["ask_roof_area"]  # roof_type skipped; the roof is what they talked about, so its size comes before the meter
    reply = await c.on_customer("400 sqft")
    assert ids(reply) == ["ask_meter"]


async def test_bill_below_threshold_ends_nq():
    c, rec = make()
    c.start()
    reply = await say(c, "haan", "haan", "haan", "haan", "1000 rupaye")
    assert ids(reply) == ["nq_close"] and reply.end_call
    assert rec.outcome == Outcome.NOT_QUALIFIED
    assert rec.sub_outcome == "Non Qualified - Bill Amount Insufficient"


@pytest.mark.parametrize("upto", [2, 8, 13])  # during pitch, roof_area, slot
async def test_dnc_from_any_stage(upto):
    c, rec = make()
    c.start()
    await say(c, *HAPPY[:upto])
    reply = await c.on_customer("please call mat karo")
    assert ids(reply) == ["dnc_close"] and reply.end_call
    assert rec.outcome == Outcome.DO_NOT_CALL


async def test_ask_family_becomes_callback():
    c, rec = make()
    c.start()
    reply = await say(c, "haan", "haan", "beta se puchna padega")
    assert ids(reply) == ["rebuttal_ask_family", "pitch_short", "ask_permission"] and not reply.end_call  # first: answer the concern
    reply = await c.on_customer("nahi beta se hi puchna padega pehle")
    assert ids(reply) == ["ask_callback_time"] and not reply.end_call  # second: a callback
    reply = await c.on_customer("kal shaam 5 baje")
    assert ids(reply) == ["callback_confirm"] and not reply.end_call  # the time is confirmed back first
    reply = await c.on_customer("haan")
    assert ids(reply) == ["any_questions"] and not reply.end_call  # questions before the callback close
    reply = await c.on_customer("nahi bas")
    assert ids(reply) == ["callback_close"] and reply.end_call
    assert rec.outcome == Outcome.CALLBACK and rec.sub_outcome == "Call Back - Interested"
    assert rec.fields["callback_time"] == "kal shaam 5 baje"


async def test_two_unclear_tries_move_on_and_never_hand_over():
    c, rec = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r1 = await c.on_customer("arre yeh sab kya chal raha hai bhai")
    assert ids(r1) == ["reask_prefix", "ask_bill_over_1500"] and not r1.end_call  # one re-ask, with a reason; the unknown bill gets the binary question
    r2 = await c.on_customer("arre yeh sab kya chal raha hai bhai")
    assert ids(r2) == ["skip_kind", "ask_meter"] and not r2.handover and not r2.end_call
    assert rec.outcome is None and "bill_unknown" in rec.flags


async def test_rephrase_on_first_failure():
    c, rec = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan", "3000", "haan hai")  # now at roof_type
    r = await c.on_customer("arre yeh sab kya chal raha hai bhai")
    assert ids(r) == ["reask_prefix", "ask_roof_type"]
    assert rec.attempts["roof_type"] == 1


async def test_three_silences_end_as_callback():
    c, rec = make()
    c.start()
    r1 = c.on_silence()
    assert ids(r1) == ["reprompt", "greet_identity"] and not r1.end_call
    assert ids(c.on_silence()) == ["silence_callback_offer"]  # the second: offer a callback
    r3 = c.on_silence()
    assert ids(r3) == ["silence_close"] and r3.end_call
    assert rec.outcome == Outcome.CALLBACK and rec.sub_outcome == "No response"


async def test_faq_then_reask():
    async def faq(text, record):
        return Interpretation(Intent.QUESTION, {}, faq_id="visit_free", source="llm")

    c, rec = make(faq)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")  # at bill
    r = await c.on_customer("visit ka koi charge lagta hai kya?")
    assert ids(r) == ["faq_visit_free", "ask_bill"]
    assert rec.attempts.get("bill", 0) == 0  # a question is not a failed answer


async def test_a_repeated_faq_gets_the_again_prefix():
    async def faq(text, record):
        return Interpretation(Intent.QUESTION, {}, faq_id="visit_free", source="llm")

    c, rec = make(faq)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    await say(c, "q1")
    r = await c.on_customer("q2")  # the same FAQ again: "as I said", and it is not a new FAQ toward the limit
    assert ids(r) == ["faq_again_prefix", "faq_visit_free", "ask_bill"]
    assert rec.attempts["faq"] == 1


@pytest.mark.parametrize("ack,text,ok", [
    ("Achha, 3000 ka bill, theek hai.", "bill 3000 hai", True),   # echoes the customer's own digits
    ("Achha, 3000 ka bill", "teen hazaar", False),                # digits the customer never said
    ("Achha, 5000 ka bill", "bill 3000 hai", False),
    ("Free mein ho jayega", "haan", False),
    ("Achha, subsidy mil jayegi", "haan", False),
    ("Achha, theek hai", "haan", True),
])
def test_ack_allowed(ack, text, ok):
    assert ack_allowed(ack, text) is ok


async def test_ack_with_banned_term_dropped():
    async def interp(text, record):
        return Interpretation(Intent.ANSWER, {"bill_amount": 3000}, ack="Free mein ho jayega", source="llm")

    c, rec = make(interp)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r = await c.on_customer("My bill is around three thousand")
    assert ids(r) == ["ask_meter"]  # answer used, banned ack not spoken


async def test_clean_ack_is_spoken_first():
    async def interp(text, record):
        return Interpretation(Intent.ANSWER, {"bill_amount": 3000}, ack="Achha, theek hai", source="llm")

    c, rec = make(interp)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r = await c.on_customer("My bill is around three thousand")
    assert ids(r) == ["ack", "ask_meter"] and r.utterances[0].text == "Achha, theek hai"


async def test_not_interested_rebuttal_then_end():
    c, rec = make()
    c.start()
    await say(c, "haan", "haan")
    r = await c.on_customer("interested nahi hoon")
    assert ids(r) == ["rebuttal_not_interested", "pitch_short", "ask_permission"]
    r = await c.on_customer("nahi chahiye")  # a no after a rebuttal: the callback is offered once
    assert ids(r) == ["ask_callback_time"] and not r.end_call
    r = await c.on_customer("nahi, rakho")
    assert ids(r) == ["nq_close"] and r.end_call
    assert rec.outcome == Outcome.NOT_QUALIFIED and rec.sub_outcome == "Not Interested"


async def test_already_installed_ends_at_once():
    c, rec = make()
    c.start()
    await c.on_customer("haan")
    r = await c.on_customer("already laga hua hai")
    assert r.end_call and rec.sub_outcome == "Already Installed" and rec.outcome == Outcome.NOT_QUALIFIED


async def test_a_competitor_gets_a_rebuttal_first_and_a_respectful_close_the_second_time():
    c, rec = make()
    c.start()
    await say(c, "haan", "haan")
    r = await c.on_customer("tata power se baat ho gayi")
    assert ids(r) == ["rebuttal_competitor", "pitch_short", "ask_permission"] and not r.end_call
    r = await c.on_customer("tata power se baat ho gayi")
    assert r.end_call and rec.sub_outcome == "Lost to Competitor" and rec.outcome == Outcome.NOT_QUALIFIED


async def test_irritated_answers_are_kept_and_never_hand_over_but_complaints_without_answers_do_after_three():
    async def irritated(text, record):
        return Interpretation(Intent.ANSWER, {"bill_amount": 3000}, sentiment=Sentiment.IRRITATED, source="llm")

    c, rec = make(irritated)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    for _ in range(3):
        r = await c.on_customer("yeh kya hai 3000")  # irritated, but each turn is an answer
        assert not r.handover
    assert rec.fields["bill_amount"] == 3000 and rec.outcome is None

    async def complaining(text, record):
        return Interpretation(Intent.OTHER, {}, sentiment=Sentiment.IRRITATED, source="llm")

    c, rec = make(complaining)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    assert not (await c.on_customer("yeh kya hai")).handover and not (await c.on_customer("yeh kya hai")).handover
    r = await c.on_customer("yeh kya hai")
    assert not r.handover and not r.end_call and rec.outcome == Outcome.CALLBACK and rec.sub_outcome == "Call Back - Expert"  # (no live transfer: an expert callback, never a hang-up)
    c.live_transfer = True
    c2, rec2 = make(complaining)
    c2.live_transfer = True
    c2.start()
    await say(c2, "haan", "haan", "haan", "haan")
    await c2.on_customer("yeh kya hai"), await c2.on_customer("yeh kya hai")
    assert (await c2.on_customer("yeh kya hai")).handover and rec2.outcome == Outcome.HANDOVER


async def test_a_society_flat_is_asked_the_noc_never_routed():
    c, rec = make()
    c.start()
    r = await say(c, "haan", "haan", "haan", "haan", "3000", "haan hai", "lanter", "400 sqft", "society hai")
    assert ids(r) == ["ask_noc"] and not r.end_call and rec.outcome is None
    r = await c.on_customer("nahi mil sakta")
    assert ids(r) == ["confirm_no_noc"]  # (an ownership "no" is always confirmed)
    await c.on_customer("haan")
    assert rec.sub_outcome == "Non Qualified - No NOC / Roof Ownership Issue"


async def test_a_commercial_property_is_routed():
    c, rec = make()
    c.start()
    r = await say(c, "haan", "haan", "haan", "haan", "3000", "haan hai", "lanter", "400 sqft", "commercial hai")
    assert ids(r) == ["any_questions"] and not r.end_call
    r = await c.on_customer("nahi")
    assert ids(r) == ["routed_close"] and r.end_call
    assert rec.outcome == Outcome.CALLBACK and rec.sub_outcome == "Routed - Society/Commercial"


async def test_apartment_without_noc():
    c, rec = make()
    c.start()
    r = await say(c, "haan", "haan", "haan", "haan", "3000", "haan hai", "lanter", "400 sqft", "apartment flat hai")
    assert ids(r) == ["ask_noc"]
    r = await c.on_customer("nahi")
    assert ids(r) == ["confirm_no_noc"] and rec.outcome is None  # a roof-ownership disqualification is always confirmed
    r = await c.on_customer("haan sahi hai")
    assert ids(r) == ["nq_close"]
    assert rec.sub_outcome == "Non Qualified - No NOC / Roof Ownership Issue"


async def test_slot_none_suits_is_callback():
    c, rec = make()
    c.start()
    await say(c, *HAPPY[:10])

    async def interp(text, record):
        return Interpretation(Intent.ANSWER, {"slot_none_suits": True}, source="llm")
    c.interpret = interp
    r = await c.on_customer("koi slot theek nahi")
    assert ids(r) == ["ask_callback_time"]
    r = await c.on_customer("parso subah")
    assert ids(r) == ["callback_confirm"]
    r = await c.on_customer("haan")
    assert ids(r) == ["any_questions"]
    r = await c.on_customer("nahi")
    assert ids(r) == ["callback_close"]
    assert rec.outcome == Outcome.CALLBACK and rec.sub_outcome == "Call Back - Interested"


async def test_interpreter_crash_is_didnt_understand():
    async def boom(text, record):
        raise RuntimeError("llm down")

    c, rec = make(boom)
    c.start()
    await c.on_customer("haan")
    r = await c.on_customer("blah blah blah blah blah")
    assert ids(r) == ["intro"] and not r.end_call


async def test_unparsed_info_answer_is_kept_as_raw_text():
    c, rec = make()
    c.start()
    await say(c, *HAPPY[:9])  # the location question is next; the offline interpreter returns OTHER
    r = await c.on_customer("jab budget ban jayega")
    assert rec.fields["city"] == "jab budget ban jayega" and "raw_city" in rec.flags
    assert ids(r) == ["close_offer"]


class RecordingLines(FakeLines):
    def __init__(self):
        self.values, self.moods = {}, {}

    def line(self, line_id, mood="normal", **values):
        if line_id in ("ack_bill", "ack_city", "summary_before_slots"):
            raise KeyError(line_id)  # optional naturalness lines: covered by test_naturalness.py
        self.values[line_id] = values
        self.moods.setdefault(line_id, []).append(mood)
        return super().line(line_id, mood, **values)


def make_recording():
    lines = RecordingLines()
    rec = CallRecord(call_id="c1", lead_name="Pankaj", started_at=0.0)

    async def other(text, record):
        return Interpretation(Intent.OTHER, {})

    return Controller(rec, lines, other), rec, lines


async def test_greeting_is_live_with_the_name_then_the_static_opening():
    c, rec, lines = make_recording()
    assert ids(c.start()) == ["greet_identity"]
    assert lines.values["greet_identity"]["name"] == "Pankaj"


@pytest.mark.parametrize("slot,word", [(1, "pehla"), (2, "doosra"), (3, "teesra")])
async def test_close_recap_uses_a_static_line_per_slot_and_keeps_the_label(slot, word):
    c, rec, lines = make_recording()
    c.start()
    r = await say(c, *HAPPY[:10], word)
    assert ids(r) == [f"close_recap_{slot}", "any_questions"]
    assert "slot" not in lines.values[f"close_recap_{slot}"]  # no placeholder: the audio is pre-generated
    assert rec.fields["slot_label"] == {1: "9:30–11:30 AM", 2: "12:30–2:30 PM", 3: "4–6 PM"}[slot]


@pytest.mark.parametrize("text,city", [("Pune 411001", "Pune"), ("मेरा शहर पुणे है 411038", "पुणे"),
                                       ("pincode 411038 hai", None), ("411038", None)])
async def test_pincode_with_city_words_also_stores_city(text, city):
    c, rec = make()
    c.start()
    await say(c, *HAPPY[:9])  # location is next
    await c.on_customer(text)
    assert rec.fields["pincode"] in ("411001", "411038")
    assert rec.fields.get("city") == city
    assert ("raw_city" in rec.flags) == (city is not None)


async def test_question_that_also_answers_does_not_defer():
    # the LLM sometimes tags a plain answer as "question" and returns no faq_id
    async def interp(text, record):
        return Interpretation(Intent.QUESTION, {"bill_amount": 3000}, faq_id=None, source="llm")

    c, rec = make(interp)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r = await c.on_customer("arre bhai it is three thousand, kya farak padta hai")
    assert ids(r) == ["ask_meter"] and rec.fields["bill_amount"] == 3000


async def test_question_without_answer_or_faq_is_noted_for_the_expert():
    async def interp(text, record):
        return Interpretation(Intent.QUESTION, {}, faq_id=None, source="llm")

    c, rec = make(interp)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r = await c.on_customer("aapki company kab shuru hui?")
    assert ids(r) == ["question_noted", "ask_bill"] and rec.attempts.get("bill", 0) == 0
    assert rec.fields["questions"] == ["aapki company kab shuru hui"]


async def test_no_ack_before_a_faq_answer():
    async def interp(text, record):
        return Interpretation(Intent.QUESTION, {}, faq_id="visit_free", ack="visit ka koi charge lagta hai?", source="llm")

    c, rec = make(interp)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r = await c.on_customer("visit ka koi charge lagta hai kya?")
    assert ids(r) == ["faq_visit_free", "ask_bill"]


async def test_no_ack_when_customer_is_irritated():
    async def interp(text, record):
        return Interpretation(Intent.OTHER, {}, sentiment=Sentiment.IRRITATED,
                              ack="arre kitni baar phone karoge", source="llm")

    c, rec = make(interp)
    c.start()
    await c.on_customer("haan")
    r = await c.on_customer("arre kitni baar phone karoge, pareshan kar diya")
    assert "ack" not in ids(r) and ids(r) == ["intro"]  # empathetic re-ask, nothing echoed back


async def test_refusal_while_asked_for_callback_time_is_not_a_callback():
    # "rehne dijiye" can be read as a callback request; a clear refusal afterwards must not be stored as the time
    async def busy(text, record):
        return Interpretation(Intent.BUSY, {}, source="llm")

    c, rec = make(busy)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r = await c.on_customer("filhaal rehne dijiye, dhanyavaad")
    assert ids(r) == ["ask_callback_time"]
    r = await c.on_customer("nahi nahi, mujhe is mein interest nahi hai")
    assert ids(r) == ["nq_close"] and r.end_call
    assert rec.outcome == Outcome.NOT_QUALIFIED and rec.sub_outcome == "Not Interested"
    assert "callback_time" not in rec.fields


async def test_llm_number_the_customer_never_said_is_dropped():
    # the LLM once invented bill_amount=1500 (exactly the threshold) for an answer with no figure in it
    async def liar(text, record):
        return Interpretation(Intent.ANSWER, {"bill_amount": 1500, "roof_area_sqft": 900}, source="llm")

    c, rec = make(liar)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r = await c.on_customer("har mahine alag aata hai, garmi mein AC chalta hai toh kaafi badh jata hai")
    assert "bill_amount" not in rec.fields and "roof_area_sqft" not in rec.fields
    assert ids(r) == ["reask_prefix", "ask_bill_over_1500"] and rec.attempts["bill"] == 1


async def test_llm_number_is_kept_when_the_customer_said_one():
    async def interp(text, record):
        return Interpretation(Intent.ANSWER, {"bill_amount": 3000}, source="llm")

    c, rec = make(interp)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    await c.on_customer("My monthly electricity bill is around three thousand rupees")
    assert rec.fields["bill_amount"] == 3000


# ---- greetings, fillers and interrupted lines are not failed answers (live bug from the first real call)

async def test_two_namastes_at_the_opening_lead_to_the_interest_question_not_handover():
    c, rec = make()
    c.start()
    assert ids(await c.on_customer("नमस्ते")) == ["intro"]  # it answers "is that Pankaj?"
    r = await c.on_customer("नमस्ते")
    assert ids(r) == ["ask_open"] and rec.fields["consent"] is True
    r = await c.on_customer("नमस्ते")  # the open question is asked once: on to the pitch
    assert ids(r) == ["pitch_short", "ask_permission"] and not r.handover and not r.end_call
    assert rec.attempts.get("interest", 0) == 0 and rec.outcome is None


@pytest.mark.parametrize("text", ["boliye", "namaste", "Hello", "हेलो", "haan ji boliye", "ji boliye",
                                  "हाँ जी बोलिए", "हेलो हेलो बोलिए"])
async def test_pickup_words_at_the_opening_count_as_consent(text):
    c, rec = make()
    c.start()
    await c.on_customer("haan")
    r = await c.on_customer(text)
    assert rec.fields["consent"] is True and ids(r) == ["ask_open"]


@pytest.mark.parametrize("text", ["हम्म", "hmm", "kya?", "क्या?", "sorry", "ji", "haan ji boliye", "hello"])
async def test_filler_at_a_later_stage_repeats_the_question_without_counting(text):
    c, rec = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan")  # at bill
    r = await c.on_customer(text)
    if text in ("kya?", "क्या?", "sorry"):  # "what?": a request to repeat, not a failed try
        assert ids(r) == ["ask_bill"] and rec.attempts.get("bill", 0) == 0
    else:
        assert ids(r) == ["reask_prefix", "ask_bill_over_1500"] and not r.end_call and not r.handover  # one of the two tries
        assert rec.attempts.get("bill", 0) == 1


async def test_short_non_filler_reply_is_not_counted_either():
    c, rec = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r = await c.on_customer("arre bhai")
    assert ids(r) == ["reask_prefix", "ask_bill_over_1500"] and rec.attempts.get("bill", 0) == 1


async def test_reply_after_an_interrupted_line_replays_it_without_counting():
    c, rec = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan")  # at bill
    rec.turns.append(Turn("bot", "आपका average monthly bill", 1.0, line_id="ask_bill", interrupted=True))
    rec.turns.append(Turn("customer", "arre yeh sab kya chal raha hai bhai", 2.0))
    r = await c.on_customer("arre yeh sab kya chal raha hai bhai")
    assert ids(r) == ["ask_bill"] and rec.attempts.get("bill", 0) == 0
    # the replayed line is heard in full this time, so the same junk now counts
    rec.turns.append(Turn("bot", "आपका average monthly bill", 3.0, line_id="ask_bill"))
    r = await c.on_customer("arre yeh sab kya chal raha hai bhai")
    assert ids(r) == ["reask_prefix", "ask_bill_over_1500"] and rec.attempts["bill"] == 1


async def test_substantive_failures_count_and_the_question_is_left_for_the_visit_on_the_second():
    c, rec = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r1 = await c.on_customer("arre yeh sab kya chal raha hai bhai")
    assert ids(r1) == ["reask_prefix", "ask_bill_over_1500"] and rec.attempts["bill"] == 1
    r2 = await c.on_customer("arre yeh sab kya chal raha hai bhai")
    assert not r2.handover and rec.outcome is None and ids(r2)[0] == "skip_kind"


async def test_opening_never_hands_over_it_ends_as_callback_no_response():
    c, rec, lines = make_recording()
    c.start()
    await c.on_customer("haan")
    junk = "arre yeh sab kya chal raha hai bhai"
    r1 = await c.on_customer(junk)
    assert ids(r1) == ["intro"] and lines.moods["intro"][-1] == "empathetic"  # replay only the intro
    r2 = await c.on_customer(junk)
    assert ids(r2) == ["silence_close"] and r2.end_call and not r2.handover
    assert rec.outcome == Outcome.CALLBACK and rec.sub_outcome == "No response"


async def test_endless_filler_eventually_counts_so_the_call_cannot_loop_forever():
    c, rec = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    assert ids(await c.on_customer("hmm")) == ["reask_prefix", "ask_bill_over_1500"]  # the one re-ask
    assert ids(await c.on_customer("hmm")) == ["skip_kind", "ask_meter"]  # left for the visit
    assert ids(await c.on_customer("hmm")) == ["noisy_line_close"]  # the third in a row: offer a callback
    assert ids(await c.on_customer("nahi")) == ["ask_meter"]  # "no": one more try
    assert ids(await c.on_customer("hmm")) == ["reask_prefix", "ask_meter"]
    assert ids(await c.on_customer("hmm"))[0] == "skip_kind"  # every question has at most two tries: the call cannot loop forever


# ---- naturalness: acknowledge answers from a pre-generated pool, honest "are you an AI?" answers, used_llm

import random


class PoolLines(FakeLines):
    """FakeLines plus the ack pools Track B's LineLibrary exposes as pool(prefix)."""
    IDS = ["ack_1", "ack_2", "ack_3", "ack_4", "ack_5", "ack_6", "ack_7", "ack_8", "ack_short_1", "ack_short_2"]

    def pool(self, prefix):
        return sorted(i for i in self.IDS if i.startswith(prefix))


def make_pool(interpret=None, seed=1):
    async def other(text, record):
        return Interpretation(Intent.OTHER, {})

    rec = CallRecord(call_id="c1", lead_name="Pankaj", started_at=0.0)
    return Controller(rec, PoolLines(), interpret or other, rng=random.Random(seed), ack_rate=1.0), rec


def is_ack(line_id):
    return line_id.startswith("ack_")


async def test_valid_answer_gets_a_pooled_ack_before_the_next_question():
    c, rec = make_pool()
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r = await c.on_customer("3000")
    assert len(r.utterances) == 2 and is_ack(ids(r)[0]) and ids(r)[1] == "ask_meter"
    assert not ids(r)[0].startswith("ack_short_")


async def test_the_same_ack_is_never_used_twice_in_a_row():
    for seed in range(20):
        c, rec = make_pool(seed=seed)
        c.start()
        acks = []
        for text in HAPPY[:10]:
            r = await c.on_customer(text)
            acks += [i for i in ids(r) if is_ack(i)]
        assert len(acks) >= 4
        assert all(a != b for a, b in zip(acks, acks[1:])), (seed, acks)


async def test_no_pooled_ack_for_refusals_questions_irritation_or_failed_answers():
    async def irritated(text, record):
        return Interpretation(Intent.ANSWER, {"bill_amount": 3000}, sentiment=Sentiment.IRRITATED, source="llm")

    async def faq(text, record):
        return Interpretation(Intent.QUESTION, {"bill_amount": 3000}, faq_id="visit_free", source="llm")

    async def nothing(text, record):
        return Interpretation(Intent.OTHER, {}, source="llm")

    for interp, text in ((irritated, "arre bhai three thousand"), (faq, "arre bhai three thousand, visit free hai kya"),
                         (nothing, "arre yeh sab kya chal raha hai bhai")):
        c, rec = make_pool(interp)
        c.start()
        await say(c, "haan", "haan", "haan", "haan")
        r = await c.on_customer(text)
        assert not any(is_ack(i) for i in ids(r)), (text, ids(r))
    c, rec = make_pool()
    c.start()
    await say(c, "haan", "haan")
    r = await c.on_customer("interested nahi hoon")  # refusal: rebuttal, no ack
    assert ids(r) == ["rebuttal_not_interested", "pitch_short", "ask_permission"]


async def test_the_llm_ack_replaces_the_pooled_one():
    async def interp(text, record):
        return Interpretation(Intent.ANSWER, {"bill_amount": 3000}, ack="Achha, theek hai", source="llm")

    c, rec = make_pool(interp)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r = await c.on_customer("My bill is around three thousand")
    assert ids(r) == ["ack", "ask_meter"]


async def test_brisk_callers_get_the_shortest_ack():
    async def busy(text, record):
        return Interpretation(Intent.ANSWER, {"bill_amount": 3000}, sentiment=Sentiment.BUSY, source="llm")

    for seed in range(10):
        c, rec = make_pool(busy, seed)
        c.start()
        await say(c, "haan", "haan", "haan", "haan")
        r = await c.on_customer("My bill is around three thousand")
        assert ids(r)[0].startswith("ack_short_"), (seed, ids(r))


async def test_no_pool_no_ack():
    c, rec = make()  # FakeLines has no pool(): the controller must simply skip acks
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    assert ids(await c.on_customer("3000")) == ["ask_meter"]


@pytest.mark.parametrize("text", ["aap robot ho kya?", "kya aap AI ho", "ye AI hai kya", "रोबोट हो क्या", "aap bot ho",
                                  "computer se baat ho rahi hai?", "machine ho kya", "recorded hai kya ye", "कंप्यूटर है क्या",
                                  "insaan ho ya", "real person se baat karni hai", "आप बॉट हैं क्या", "एआई हो क्या"])
def test_are_you_ai_is_a_global_parse(text):
    from voice_agent.nlu.parsers import parse_for_stage, parse_global

    assert parse_global(text) == Intent.QUESTION
    for stage in ("opening", "bill", "roof_area", "slot", "close"):
        r = parse_for_stage(stage, text)
        assert r.intent == Intent.QUESTION and r.faq_id == "are_you_ai", (stage, text)


@pytest.mark.parametrize("text", [
    "main human resources mein kaam karta hoon",
    "computer engineer hoon",
    "bot wala app use karta hoon",
    "mere ghar mein computer hai",
    "machine se kapde dhulte hain",
    "ek robot vacuum hai humare ghar mein",
    "AI ke baare mein padha hai maine",
    "main insaan hoon, galti ho jaati hai",
])
def test_ai_words_in_an_ordinary_sentence_do_not_trigger_the_ai_answer(text):
    from voice_agent.nlu.parsers import parse_for_stage, parse_global

    assert parse_global(text) != Intent.QUESTION
    r = parse_for_stage("bill", text)
    assert r is None or r.faq_id != "are_you_ai"


@pytest.mark.parametrize("text", ["you are a robot?", "are you a bot", "is this a machine", "tum robot ho", "आप कंप्यूटर हो",
                                  "ye robot hai kya", "recorded hai", "asli insaan se baat karao", "real insaan hai?"])
def test_more_ways_to_ask_if_it_is_an_ai(text):
    from voice_agent.nlu.parsers import parse_global

    assert parse_global(text) == Intent.QUESTION


def test_are_you_ai_does_not_beat_stop_requests_and_is_not_triggered_by_normal_answers():
    from voice_agent.nlu.parsers import parse_global

    assert parse_global("robot ho kya, call mat karo") == Intent.DNC
    for text in ("3000", "lanter ki chhat", "haan ji boliye", "main apne ghar ka bill bharta hoon"):
        assert parse_global(text) is None


async def test_robot_question_at_bill_stage_answers_then_asks_the_bill_again():
    c, rec = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r = await c.on_customer("aap robot ho kya?")
    assert ids(r) == ["faq_are_you_ai", "ask_bill"] and not r.end_call
    assert rec.attempts.get("bill", 0) == 0 and rec.attempts.get("faq", 0) == 0  # not an FAQ toward the limit


async def test_are_you_ai_never_runs_into_the_faq_limit_and_other_faqs_still_work():
    async def faq(text, record):
        return Interpretation(Intent.QUESTION, {}, faq_id="visit_free", source="llm")

    c, rec = make(faq)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    assert ids(await c.on_customer("aap AI ho kya")) == ["faq_are_you_ai", "ask_bill"]
    for _ in range(3):  # asked again and again: "as I said" + the short answer, never "noted"
        assert ids(await c.on_customer("aap AI ho kya")) == ["faq_again_prefix", "faq_are_you_ai", "ask_bill"]
    assert rec.attempts.get("faq", 0) == 0  # none of it counted toward the limit
    assert ids(await c.on_customer("q1")) == ["faq_visit_free", "ask_bill"]


async def test_answer_and_ai_question_in_one_breath_keeps_the_answer():
    c, rec = make()
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r = await c.on_customer("aap robot ho kya, bill teen hazaar aata hai")
    assert rec.fields["bill_amount"] == 3000 and ids(r) == ["faq_are_you_ai", "ask_meter"]


async def test_ai_question_at_the_close_does_not_use_up_the_question_limit():
    c, rec = make()
    c.start()
    await say(c, *HAPPY)
    for i in range(3):
        r = await c.on_customer("aap robot ho kya")
        want = ["faq_are_you_ai"] if i == 0 else ["faq_again_prefix", "faq_are_you_ai"]
        assert ids(r) == want + ["any_questions"] and not r.end_call
    assert rec.attempts.get("close_q", 0) == 0


async def test_used_llm_is_set_only_when_the_interpreter_was_needed():
    async def interp(text, record):
        return Interpretation(Intent.ANSWER, {"timeline": "is mahine"}, source="llm")

    c, rec = make(interp)
    c.start()
    r = await say(c, "haan")
    assert r.used_llm is False  # parser
    await say(c, "haan", "haan", "3000", "haan hai", "lanter", "400 sqft", "independent house", "mere naam par",
              "411038")
    r = await c.on_customer("jab budget ban jayega tab")  # nothing the timeline parser recognises
    assert r.used_llm is True
    assert (await c.on_customer("haan")).used_llm is False


class OpenerLines(PoolLines):
    """ask_meter's chosen variant starts with an opener word, like several rewritten lines do."""
    OPENER = {"ask_meter": "अच्छा, आपके घर में सरकारी meter लगा है?", "ask_roof_type": "ji, chhat kaisi hai?",
              "ask_roof_area": "ठीक है, छत कितनी बड़ी है?", "ask_roof_combo": "ji, chhat kaisi hai aur kitni badi?", "ask_property": "बढ़िया! घर independent है या flat?"}

    def line(self, line_id, mood="normal", **values):
        if line_id in ("ack_bill", "ack_city", "summary_before_slots"):
            raise KeyError(line_id)  # optional naturalness lines: covered by test_naturalness.py
        u = super().line(line_id, mood, **values)
        return Utterance(line_id, self.OPENER.get(line_id, u.text), u.tone, None)


@pytest.mark.parametrize("answers,next_line", [
    (["3000"], "ask_meter"),
    (["3000", "haan hai"], "ask_roof_combo"),
    (["3000", "haan hai", "lanter"], "ask_roof_area"),
    (["3000", "haan hai", "lanter", "400 sqft"], "ask_property"),
])
async def test_no_pooled_ack_when_the_next_line_starts_with_an_opener(answers, next_line):
    rec = CallRecord(call_id="c1", lead_name="Pankaj", started_at=0.0)

    async def other(text, record):
        return Interpretation(Intent.OTHER, {})

    c = Controller(rec, OpenerLines(), other, rng=random.Random(1), ack_rate=1.0)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    r = None
    for a in answers:
        r = await c.on_customer(a)
    assert ids(r) == [next_line]  # no "अच्छा। अच्छा, ..." stutter


async def test_pooled_ack_still_plays_before_lines_without_an_opener():
    rec = CallRecord(call_id="c1", lead_name="Pankaj", started_at=0.0)

    async def other(text, record):
        return Interpretation(Intent.OTHER, {})

    c = Controller(rec, OpenerLines(), other, rng=random.Random(1), ack_rate=1.0)
    c.start()
    await say(c, "haan", "haan", "haan", "haan", "3000", "haan hai", "lanter")
    r = await c.on_customer("500 sqft")  # next is ask_property -> opener; use a later one without opener
    r = await say(c, "independent house")  # next is the location question: plain text
    assert len(ids(r)) == 2 and is_ack(ids(r)[0]) and ids(r)[1] == "ask_location"


async def test_filler_only_reply_does_not_cost_an_llm_call():
    calls = []

    async def spy(text, record):
        calls.append(text)
        return Interpretation(Intent.OTHER, {}, source="llm")

    c, rec = make(spy)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")  # at bill
    for filler in ("हम्म", "sorry"):  # (a third in a row would offer a callback)
        r = await c.on_customer(filler)
        assert r.used_llm is False
    assert calls == []
    await c.on_customer("blah blah blah blah blah")  # a real sentence still goes to the interpreter
    assert len(calls) == 1


# ---- a wrong LLM guess must never disqualify a lead: confirm first when only the LLM said so

PRE = {
    "bill": ["haan", "haan", "haan", "haan"],
    "meter": ["haan", "haan", "haan", "haan", "3000"],
    "roof_type": ["haan", "haan", "haan", "haan", "3000", "haan hai"],
    "roof_area": ["haan", "haan", "haan", "haan", "3000", "haan hai", "lanter"],
    "noc": ["haan", "haan", "haan", "haan", "3000", "haan hai", "lanter", "400 sqft", "apartment flat hai"],
}
# stage, the unparseable thing the customer says, what the (wrong) LLM extracts, confirm line, outcome if confirmed
GATES = [
    ("bill", "around one thousand a month", {"bill_amount": 1000}, "confirm_bill_low", "Non Qualified - Bill Amount Insufficient"),
    ("meter", "connection ki baat hi kuch aur hai", {"meter_status": "none"}, "confirm_no_meter", "Non Qualified - No Govt Meter"),
    ("roof_type", "upar ek purana kamra hai chhat par", {"roof_type": "rbc"}, "confirm_roof_brick", "Non Qualified - Roof Type Not Suitable"),
    ("roof_type", "upar ek purana dhancha hai", {"roof_type": "gattarpatti"}, "confirm_roof_brick", "Non Qualified - Roof Type Not Suitable"),
    ("roof_type", "upar ek naya dhancha hai", {"roof_type": "tin_round"}, "confirm_roof_round_pipe", "Non Qualified - Tin Shed Round Pipe"),
    ("roof_area", "about hundred square feet maybe", {"roof_area_sqft": 100}, "confirm_area_small", "Non Qualified - Roof Area Below 250 sqft"),
    ("noc", "kisi ne permission paper diya hi hota toh dikhata", {"noc_ok": False}, "confirm_no_noc", "Non Qualified - No NOC / Roof Ownership Issue"),
]


def make_llm_guess(fields):
    calls = []

    async def interp(text, record):
        calls.append(text)
        return Interpretation(Intent.ANSWER, dict(fields), source="llm")

    c, rec = make(interp)
    return c, rec, calls


@pytest.mark.parametrize("stage,text,guess,confirm_line,sub", GATES)
async def test_an_llm_only_failure_is_confirmed_before_the_call_ends(stage, text, guess, confirm_line, sub):
    c, rec, calls = make_llm_guess(guess)
    c.start()
    await say(c, *PRE[stage])
    r = await c.on_customer(text)
    assert ids(r) == [confirm_line] and not r.end_call and rec.outcome is None and rec.stage == stage
    assert rec.attempts.get(stage, 0) == 0  # a confirmation is not a failed attempt
    n = len(calls)
    r = await c.on_customer("haan sahi hai")
    assert ids(r)[-1] == "nq_close" and r.end_call and r.used_llm is False and len(calls) == n  # no LLM for the yes (a roof close first gives its reason)
    assert rec.outcome == Outcome.NOT_QUALIFIED and rec.sub_outcome == sub


async def test_a_no_clears_the_guess_and_asks_the_gate_question_again():
    c, rec, calls = make_llm_guess({"bill_amount": 1000})
    c.start()
    await say(c, *PRE["bill"])
    await c.on_customer("around one thousand a month")
    r = await c.on_customer("nahi")
    assert ids(r) == ["ask_bill"] and "bill_amount" not in rec.fields and rec.attempts.get("bill", 0) == 0
    assert not r.end_call and rec.outcome is None


async def test_a_correction_replaces_the_guess_and_the_call_carries_on():
    c, rec, calls = make_llm_guess({"bill_amount": 1000})
    c.start()
    await say(c, *PRE["bill"])
    await c.on_customer("around one thousand a month")
    r = await c.on_customer("nahi, teen hazaar aata hai")
    assert rec.fields["bill_amount"] == 3000 and ids(r) == ["ask_meter"] and rec.attempts.get("bill", 0) == 0


async def test_a_correction_that_also_fails_ends_the_call_without_asking_again():
    c, rec, calls = make_llm_guess({"bill_amount": 1000})
    c.start()
    await say(c, *PRE["bill"])
    await c.on_customer("around one thousand a month")
    r = await c.on_customer("nahi, 1200 aata hai")  # the customer's own words: no second confirmation needed
    assert ids(r) == ["nq_close"] and rec.sub_outcome == "Non Qualified - Bill Amount Insufficient"


async def test_an_unclear_reply_repeats_the_confirmation_once_then_never_disqualifies():
    c, rec, calls = make_llm_guess({"bill_amount": 1000})
    c.start()
    await say(c, *PRE["bill"])
    await c.on_customer("around one thousand a month")
    r = await c.on_customer("dekhte hain aage kya hota hai")
    assert ids(r) == ["confirm_bill_low"] and not r.end_call
    r = await c.on_customer("dekhte hain aage kya hota hai")
    assert ids(r) == ["ask_bill"] and "bill_amount" not in rec.fields and rec.outcome is None


async def test_parser_sourced_failures_still_end_immediately():
    c, rec = make()
    c.start()
    r = await say(c, *PRE["roof_type"], "brick slab")
    assert ids(r) == ["nq_reason_roof_type", "nq_close"] and rec.sub_outcome == "Non Qualified - Roof Type Not Suitable"


async def test_a_stop_request_during_a_confirmation_is_honoured():
    c, rec, calls = make_llm_guess({"bill_amount": 1000})
    c.start()
    await say(c, *PRE["bill"])
    await c.on_customer("around one thousand a month")
    r = await c.on_customer("please call mat karo")
    assert ids(r) == ["dnc_close"] and rec.outcome == Outcome.DO_NOT_CALL


async def test_silence_during_a_confirmation_repeats_the_confirmation():
    c, rec, calls = make_llm_guess({"bill_amount": 1000})
    c.start()
    await say(c, *PRE["bill"])
    await c.on_customer("around one thousand a month")
    assert ids(c.on_silence()) == ["reprompt", "confirm_bill_low"]


async def test_a_value_the_parser_gave_is_not_treated_as_an_llm_guess_even_if_the_llm_repeats_it():
    # the LLM echoes collected fields back; a parser-sourced value stays parser-sourced
    async def echo(text, record):
        return Interpretation(Intent.OTHER, dict(record.fields), source="llm")

    c, rec = make(echo)
    c.start()
    await say(c, *PRE["roof_type"], "tin shed", "round")  # parser: tin_round
    assert rec.outcome == Outcome.NOT_QUALIFIED


async def test_no_ack_in_front_of_a_confirmation():
    async def guess(text, record):
        return Interpretation(Intent.ANSWER, {"bill_amount": 1000}, ack="Achha, theek hai", source="llm")

    c, rec = make_pool(guess)
    c.start()
    await say(c, *PRE["bill"])
    r = await c.on_customer("around one thousand a month")
    assert ids(r) == ["confirm_bill_low"]  # neither the LLM's ack nor a pooled "बढ़िया" before a bad-news question


# ---- a wrong LLM guess of a pending meter must not end the call as a Future Follow Up either

METER_TEXT = "connection ki process abhi chal rahi hai"  # no parser wording: only the LLM reads it


@pytest.mark.parametrize("status", ["temporary", "applied", "will_apply"])
async def test_an_llm_only_pending_meter_is_confirmed_before_a_future_follow_up(status):
    c, rec, calls = make_llm_guess({"meter_status": status})
    c.start()
    await say(c, *PRE["meter"])
    r = await c.on_customer(METER_TEXT)
    assert ids(r) == ["confirm_meter_pending"] and not r.end_call and rec.outcome is None
    assert rec.attempts.get("meter", 0) == 0
    n = len(calls)
    r = await c.on_customer("haan sahi hai")
    assert ids(r) == ["any_questions"] and r.used_llm is False and len(calls) == n  # questions before the close
    r = await c.on_customer("nahi bas")
    assert ids(r) == ["callback_close"] and r.end_call
    assert rec.outcome == Outcome.CALLBACK and rec.sub_outcome == "Future Follow Up"


async def test_pending_meter_no_clears_the_guess_and_asks_about_the_meter_again():
    c, rec, calls = make_llm_guess({"meter_status": "will_apply"})
    c.start()
    await say(c, *PRE["meter"])
    await c.on_customer(METER_TEXT)
    r = await c.on_customer("nahi")
    assert ids(r) == ["ask_meter"] and "meter_status" not in rec.fields and rec.outcome is None


async def test_pending_meter_correction_carries_the_call_on():
    c, rec, calls = make_llm_guess({"meter_status": "will_apply"})
    c.start()
    await say(c, *PRE["meter"])
    await c.on_customer(METER_TEXT)
    r = await c.on_customer("nahi, papa ke naam pe hai")
    assert rec.fields["meter_status"] == "family" and ids(r) == ["ask_roof_combo"] and rec.attempts.get("meter", 0) == 0


async def test_parser_sourced_pending_meter_still_ends_immediately():
    c, rec = make()
    c.start()
    r = await say(c, *PRE["meter"], "temporary meter hai")
    assert ids(r) == ["any_questions"] and rec.sub_outcome == "Future Follow Up"  # no confirmation, straight to questions
    assert ids(await c.on_customer("nahi")) == ["callback_close"]


async def test_pending_meter_correction_with_the_present_wording_is_accepted():
    c, rec, calls = make_llm_guess({"meter_status": "will_apply"})
    c.start()
    await say(c, *PRE["meter"])
    await c.on_customer("kuch alag hi baat hai connection ki")
    r = await c.on_customer("nahi, mera meter chalu hai")
    assert rec.fields["meter_status"] == "self" and ids(r) == ["ask_roof_combo"] and rec.outcome is None


# ---- real-call fixes: fillers with punctuation, raw fallback, repeat requests, sentiment on LLM turns

async def at_discom():
    c, rec = make()
    c.start()
    await say(c, *HAPPY[:9])
    return c, rec


@pytest.mark.parametrize("text", ["जी।", "हाँ।", "हम्म...", "ok", "ji", "हाँ", "!", "ह", "।"])
@pytest.mark.parametrize("stage_index,line,key", [(9, "ask_location", "city")])
async def test_a_filler_is_never_stored_as_a_raw_value(text, stage_index, line, key):
    c, rec = make()
    c.start()
    await say(c, *HAPPY[:stage_index])
    r = await c.on_customer(text)
    assert key not in rec.fields and not any(f.startswith("raw_") for f in rec.flags), (text, rec.fields)
    assert ids(r) == ["reask_prefix", line] and not r.end_call  # the question is asked once more, with a reason


async def test_a_real_unparsed_answer_is_still_kept_as_raw_text():
    c, rec = make()
    c.start()
    await say(c, *HAPPY[:9])
    await c.on_customer("jab budget ban jayega।")
    assert rec.fields["city"] == "jab budget ban jayega" and "raw_city" in rec.flags  # trailing danda dropped


async def test_the_llm_cannot_put_a_filler_into_a_text_field_either():
    async def liar(text, record):
        return Interpretation(Intent.ANSWER, {"discom": "जी", "city": "हाँ", "timeline": "ok"}, source="llm")

    c, rec = make(liar)
    c.start()
    await say(c, *HAPPY[:9])
    await c.on_customer("achha toh woh wali company hai jo bill bhejti hai")
    # the LLM's filler values are dropped; the customer's real words are kept as raw text instead
    assert rec.fields.get("city", "").startswith("achha toh woh") and "raw_city" in rec.flags
    assert "discom" not in rec.fields and "timeline" not in rec.fields


@pytest.mark.parametrize("stage_index,line", [(4, "ask_bill"), (9, "ask_location")])
async def test_a_repeat_request_replays_the_last_question_with_no_ack_and_no_attempt(stage_index, line):
    c, rec = make_pool()
    c.start()
    await say(c, *HAPPY[:stage_index])
    for phrase in ("क्या बोला आपने?", "phir se boliye"):  # (a third in a row would offer a callback)
        r = await c.on_customer(phrase)
        assert ids(r) == [line] and r.used_llm is False and not r.end_call
    assert not any(k for k in rec.attempts if k == line.replace("ask_", "")) and rec.attempts.get("faq", 0) == 0


async def test_repeating_the_pitch_replays_the_pitch_and_its_question():
    c, rec = make()
    c.start()
    await say(c, "haan", "haan", "haan")
    r = await c.on_customer("kya bola")
    assert ids(r) == ["pitch_short", "ask_permission"]


async def test_a_repeat_request_is_not_taken_as_a_callback_time_or_a_close_answer():
    c, rec = make()
    c.start()
    await c.on_customer("abhi busy hoon")  # callback flow asks for a time
    r = await c.on_customer("क्या बोला आपने?")
    assert ids(r) == ["ask_callback_time"] and "callback_time" not in rec.fields and rec.outcome == Outcome.CALLBACK
    c2, rec2 = make()
    c2.start()
    await say(c2, *HAPPY)
    r = await c2.on_customer("dobara boliye")
    assert ids(r) == ["any_questions"] and not r.end_call


async def test_a_repeat_request_during_a_confirmation_repeats_the_confirmation():
    c, rec, calls = make_llm_guess({"bill_amount": 1000})
    c.start()
    await say(c, *PRE["bill"])
    await c.on_customer("around one thousand a month")
    r = await c.on_customer("kya bola")
    assert ids(r) == ["confirm_bill_low"] and not r.end_call


async def test_the_llm_can_report_a_repeat_request_too():
    async def repeat(text, record):
        return Interpretation(Intent.REPEAT, {}, source="llm")

    c, rec = make(repeat)
    c.start()
    await say(c, *PRE["bill"])
    r = await c.on_customer("arre bhai thoda saaf boliye na aap")
    assert ids(r) == ["ask_bill"] and rec.attempts.get("bill", 0) == 0


async def test_sentiment_lands_on_the_customer_turn_even_if_a_bot_turn_is_added_meanwhile():
    # the session plays a thinking filler (a bot turn) while the interpreter is working
    async def slow(text, record):
        record.turns.append(Turn("bot", "ek second", 2.0, line_id="filler_1"))
        return Interpretation(Intent.ANSWER, {"bill_amount": 3000}, sentiment=Sentiment.IRRITATED, source="llm")

    c, rec = make(slow)
    c.start()
    await say(c, "haan", "haan", "haan", "haan")
    rec.turns.append(Turn("customer", "My bill is around three thousand", 1.0))
    mine = rec.turns[-1]
    await c.on_customer("My bill is around three thousand")
    assert mine.sentiment == "irritated"
    assert rec.turns[-1].speaker == "bot" and rec.turns[-1].sentiment is None
