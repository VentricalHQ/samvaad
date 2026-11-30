import pytest

from voice_agent.nlu.parsers import parse_for_stage, parse_global
from voice_agent.nlu.types import Intent


@pytest.mark.parametrize("text", [
    "ek minute", "ek second ruko", "ruko zara", "rukiye", "ruk jaiye main dekhta hoon", "dekh ke batata hoon", "dekh kar bataati hoon",
    "check karke batata hoon", "check kar ke bataungi", "bill nikalta hoon", "ek minute bill nikalta hoon", "hold kijiye", "hold on",
    "abhi dekhta hoon", "wait", "wait a minute", "just a moment", "एक मिनट", "एक सेकंड रुकिए", "रुकिए मैं देखता हूँ", "रुको ज़रा",
    "देख के बताता हूँ", "चेक करके बताती हूँ", "बिल निकालता हूँ", "होल्ड कीजिए", "अभी देखता हूँ",
])
def test_hold_phrases_are_a_hold_at_any_question(text):
    assert parse_global(text) == Intent.HOLD
    for stage in ("bill", "roof_area", "location"):
        r = parse_for_stage(stage, text)
        assert r.intent == Intent.HOLD and r.fields == {}


@pytest.mark.parametrize("text,intent", [
    ("soch ke batata hoon", Intent.OBJECTION), ("abhi busy hoon, baad mein call karna", Intent.BUSY),
    ("papa se puchke batata hoon", Intent.ASK_FAMILY), ("call mat karo", Intent.DNC),
])
def test_other_wait_phrases_keep_their_own_meaning(text, intent):
    assert parse_global(text) == intent


def test_an_answer_that_comes_with_the_hold_wins():
    assert parse_for_stage("location", "ek minute, 411038 hai").fields == {"pincode": "411038"}
    assert parse_for_stage("bill", "ruko, bill 3000 ka hai").fields == {"bill_amount": 3000}


@pytest.mark.parametrize("text", ["3000 aata hai", "haan", "kya bola", "400 sqft"])
def test_ordinary_answers_are_not_a_hold(text):
    assert parse_global(text) != Intent.HOLD
