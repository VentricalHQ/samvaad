import pytest

from voice_agent.flow.record import CallRecord, Outcome, Turn
from voice_agent.scoring import lead_score, summarize


def rec(fields=None, outcome=Outcome.QUALIFIED, flags=None, turns=None):
    return CallRecord("c1", "Pankaj", 0.0, fields=fields or {}, flags=flags or [], turns=turns or [], outcome=outcome)


def test_score_happy_lead():
    r = rec({"bill_amount": 4000, "roof_type": "rcc", "roof_area_sqft": 400, "timeline": "is mahine", "slot": 1})
    assert lead_score(r) == 25 + 15 + 10 + 15 + 20 == 85


@pytest.mark.parametrize("outcome", [Outcome.NOT_QUALIFIED, Outcome.WRONG_NUMBER, Outcome.DO_NOT_CALL])
def test_score_zero_for_nq(outcome):
    r = rec({"bill_amount": 9000, "roof_type": "rcc", "slot": 1}, outcome=outcome)
    assert lead_score(r) == 0


@pytest.mark.parametrize("bill,pts", [(8000, 30), (4000, 25), (2500, 20), (1500, 12), (1499, 0)])
def test_bill_bands(bill, pts):
    assert lead_score(rec({"bill_amount": bill}, outcome=Outcome.CALLBACK)) == pts + 5  # + unknown roof area (5)


def test_estimated_bill_scores_ten():
    r = rec({"bill_over_1500": True}, outcome=Outcome.CALLBACK, flags=["bill_estimated"])
    assert lead_score(r) == 10 + 5


@pytest.mark.parametrize("area,pts", [(500, 15), (250, 10), (None, 5)])
def test_area_bands(area, pts):
    f = {"bill_amount": 1500, **({"roof_area_sqft": area} if area else {})}
    assert lead_score(rec(f, outcome=Outcome.CALLBACK)) == 12 + pts


@pytest.mark.parametrize("timeline,pts", [("abhi turant", 15), ("1 mahine mein", 15), ("is mahine", 15),
                                          ("3 mahine baad", 10), ("agle saal", 5), ("11 mahine", 5),
                                          # the LLM sometimes translates the customer's words
                                          ("this month", 15), ("right now", 15), ("immediately", 15),
                                          ("within 1 month", 15), ("in 3 months", 10), ("three months", 10),
                                          ("next year", 5), ("13 months", 5)])
def test_timeline_bands(timeline, pts):
    r = rec({"bill_amount": 1500, "roof_area_sqft": 250, "timeline": timeline}, outcome=Outcome.CALLBACK)
    assert lead_score(r) == 12 + 10 + pts


def test_roof_loan_and_irritation():
    base = {"bill_amount": 1500, "roof_area_sqft": 250}
    plain = lead_score(rec({**base, "roof_type": "tin_square", "loan_interest": True}, outcome=Outcome.CALLBACK))
    assert plain == 12 + 10 + 10 + 5
    turns = [Turn("customer", "x", 0.0, sentiment="irritated")] * 2
    assert lead_score(rec({**base, "roof_type": "tin_square", "loan_interest": True}, outcome=Outcome.CALLBACK,
                          turns=turns)) == plain - 10


def test_score_clamped():
    assert lead_score(rec({}, outcome=Outcome.HANDOVER, turns=[Turn("customer", "x", 0.0, sentiment="irritated")] * 3)) == 0
    r = rec({"bill_amount": 9000, "roof_type": "rcc", "roof_area_sqft": 900, "timeline": "abhi",
             "loan_interest": True, "slot": 1})
    assert lead_score(r) == 100


async def test_summarize_sends_transcript_and_returns_text():
    seen = {}

    def chat(messages):
        seen["messages"] = messages
        return "  Interested lead, no objections, positive tone.  "

    r = rec({"bill_amount": 3000}, turns=[Turn("bot", "Namaste", 0.0), Turn("customer", "teen hazaar ka bill", 1.0)])
    out = await summarize(r, chat)
    assert out == "Interested lead, no objections, positive tone."
    text = " ".join(m["content"] for m in seen["messages"])
    assert "teen hazaar ka bill" in text and "60 words" in text


def test_score_zero_when_call_never_connected():
    assert lead_score(rec({"bill_amount": 9000}, outcome=Outcome.CALL_NOT_CONNECTED)) == 0


def test_score_zero_for_handover_without_bill_info():
    assert lead_score(rec({}, outcome=Outcome.HANDOVER)) == 0
    assert lead_score(rec({"timeline": "abhi"}, outcome=Outcome.HANDOVER)) == 0


def test_handover_with_bill_info_still_scores():
    assert lead_score(rec({"bill_amount": 4000}, outcome=Outcome.HANDOVER)) == 25 + 5
    assert lead_score(rec({"bill_over_1500": True}, outcome=Outcome.HANDOVER, flags=["bill_estimated"])) == 10 + 5


async def test_summarize_renders_a_json_reply_as_readable_english():
    chat = lambda m: '{"interested": true, "objections": ["unavailable tomorrow", "no loan info needed now"]}'
    out = await summarize(rec({}, turns=[Turn("customer", "x", 0.0)]), chat)
    assert out == "Interested: yes. Objections: unavailable tomorrow; no loan info needed now."


async def test_summarize_renders_other_json_shapes():
    chat = lambda m: ('```json\n{"summary": "Keen but busy.", "interest_level": "high", "interested": false, '
                      '"objections": [], "sentiment": null}\n```')
    out = await summarize(rec({}), chat)
    assert out == "Keen but busy. Interest level: high. Interested: no."


@pytest.mark.parametrize("reply", ["Interested lead, no objections.", '"just a string"'])
async def test_summarize_leaves_plain_text_alone(reply):
    assert await summarize(rec({}), lambda m: reply) == reply.strip()


# ---- the summary is never junk: a bad reply becomes a template built from the call's own record

JUNK = '{"review":true,"debug": {"transcription_callback":null,"asr_text":"x"},"status":"ok"}'


def full_record():
    from voice_agent.flow.record import CallRecord, Outcome

    return CallRecord("c1", "Pankaj", 0.0, outcome=Outcome.QUALIFIED, sub_outcome="Meeting Scheduled",
                      fields={"interested": True, "bill_amount": 3000, "roof_type": "rcc", "roof_area_sqft": 400, "city": "Pune",
                              "discom": "MSEDCL", "slot": 2, "slot_label": "12:30–2:30 PM", "visit_date": "2026-11-27",
                              "objections": ["price", "trust"], "questions": ["panel kitne saal chalte hain"]},
                      flags=["roof_type_unknown", "bill_estimated"],
                      turns=[Turn("customer", "x", 0.0)])


@pytest.mark.parametrize("reply", [JUNK, '{"foo": 1}', '{"interested": ', "not json {at all", "x" * 10 + " {}", "", "   ", "[1, 2]",
                                   "word " * 150])
async def test_a_bad_summary_reply_becomes_the_template(reply):
    out = await summarize(full_record(), lambda m: reply)
    assert out.startswith("Interested: yes.") and "Outcome: qualified (Meeting Scheduled)" in out
    assert "{" not in out and "debug" not in out and "review" not in out


async def test_the_template_has_the_facts_the_objections_the_questions_and_what_to_verify():
    out = await summarize(full_record(), lambda m: JUNK)
    assert "bill about ₹3000" in out and "RCC roof" in out and "400 sq ft" in out and "Pune" in out and "MSEDCL" in out
    assert "12:30–2:30 PM" in out and "2026-11-27" in out
    assert "Objections raised: price, trust" in out
    assert "panel kitne saal chalte hain" in out
    assert "verify at the visit" in out.lower() and "roof type" in out and "bill" in out


async def test_the_template_for_a_callback_and_a_not_interested_call():
    from voice_agent.flow.record import CallRecord, Outcome

    cb = CallRecord("c2", "A", 0.0, outcome=Outcome.CALLBACK, sub_outcome="Call Back - Interested",
                    fields={"callback_label": "कल शाम पाँच बजे", "callback_at": "2026-11-27T17:00:00+05:30"})
    out = await summarize(cb, lambda m: JUNK)
    assert "Outcome: callback (Call Back - Interested)" in out and "कल शाम पाँच बजे" in out
    ni = CallRecord("c3", "B", 0.0, outcome=Outcome.NOT_QUALIFIED, sub_outcome="Not Interested", fields={"objections": ["not_interested"]})
    out = await summarize(ni, lambda m: JUNK)
    assert out.startswith("Interested: no.") and "not interested" in out.lower()
    empty = CallRecord("c4", "C", 0.0)
    assert (await summarize(empty, lambda m: JUNK)).startswith("Interested: unclear.")


async def test_a_good_reply_is_still_used_and_a_chat_failure_also_gives_the_template():
    assert await summarize(full_record(), lambda m: "Keen lead, worried about price, wants a visit tomorrow.") == \
        "Keen lead, worried about price, wants a visit tomorrow."
    assert await summarize(full_record(), lambda m: '{"interested": true, "objections": ["price"]}') == "Interested: yes. Objections: price."

    def boom(m):
        raise RuntimeError("llm down")

    assert (await summarize(full_record(), boom)).startswith("Interested: yes.")
