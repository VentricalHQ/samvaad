"""Failures the simulated customers found in the call logic."""
import pytest

from voice_agent.nlu.parsers import looks_like_question, parse_for_stage


async def _answer_at_roof_area(text):
    from voice_agent.flow.controller import Controller, Utterance
    from voice_agent.flow.record import CallRecord
    from voice_agent.nlu.types import Intent, Interpretation

    class Lines:
        def line(self, line_id, mood="normal", **values):
            if line_id in ("ack_bill", "ack_city", "summary_before_slots"):
                raise KeyError(line_id)
            return Utterance(line_id, line_id, "warm", None)

    async def llm(t, rec):
        raise AssertionError("a bare number needs no LLM")

    rec = CallRecord("c", "P", 0.0)
    c = Controller(rec, Lines(), llm, ack_rate=0.0)
    c.start()
    for t in ["haan", "haan", "haan", "haan", "3000", "haan hai", "lanter"]:
        await c.on_customer(t)
    assert rec.stage == "roof_area"
    await c.on_customer(text)
    return rec


@pytest.mark.parametrize("text,area", [("400", 400), ("लगभग 400", 400), ("around 450", 450), ("500 hoga", 500), ("1200", 1200)])
async def test_a_bare_number_at_the_roof_size_question_is_the_size(text, area):
    assert (await _answer_at_roof_area(text)).fields["roof_area_sqft"] == area


async def test_the_bill_is_not_taken_for_a_roof_size_elsewhere():
    rec = await _answer_at_roof_area("400")
    assert rec.fields["bill_amount"] == 3000 and rec.fields["roof_area_sqft"] == 400


@pytest.mark.parametrize("text", ["society mein flat hai", "flat hai society mein", "हमारी society में flat है", "society ke andar apartment"])
def test_a_flat_in_a_society_is_a_society(text):
    assert parse_for_stage("property", text).fields == {"property_type": "society"}


@pytest.mark.parametrize("text", ["apartment hai", "flat hai", "independent house", "commercial shop hai"])
def test_the_plain_answers_are_unchanged(text):
    assert parse_for_stage("property", text).fields["property_type"] in ("apartment", "independent", "commercial")


@pytest.mark.parametrize("text", ["sure go ahead", "go ahead", "sure", "alright", "absolutely", "fine go on"])
def test_english_yes_words_answer_the_permission_question(text):
    assert parse_for_stage("pitch", text).fields == {"permission": True}


@pytest.mark.parametrize("text", ["my bill is around 5000", "the meter is in my name", "RCC roof, around 600 sqft", "this is my house", "I am in Pune"])
def test_an_english_statement_with_is_or_am_is_not_a_question(text):
    assert looks_like_question(text) is False


@pytest.mark.parametrize("text", ["is it free", "what is net metering", "does it work in rain", "can I get a loan", "how does solar work", "do you give warranty"])
def test_english_questions_still_are(text):
    assert looks_like_question(text) is True
