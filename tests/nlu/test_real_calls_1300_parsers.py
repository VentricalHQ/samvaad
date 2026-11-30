"""Ashwin's real calls (20261126-1300..1310): a bad experience, each failure a test."""
import pytest

from voice_agent.nlu.parsers import (is_feedback, is_side_remark, looks_like_stop_request, parse_for_stage, parse_global)
from voice_agent.nlu.types import Intent

LONG_FEEDBACK = "3 से 4000 लेकिन आप 'अच्छा जी' 'कोई बात नहीं जी' ये सब का काफी ज्यादा उपयोग कर रही हैं इसकी जरूरत नहीं है"
PRONUNCIATION = "आपका pronunciation गलत है। solar नहीं, solar के बारे में"


def test_a_long_sentence_with_a_bill_and_feedback_is_an_answer_not_a_refusal():
    assert parse_global(LONG_FEEDBACK) != Intent.NOT_INTERESTED
    r = parse_for_stage("bill", LONG_FEEDBACK)
    assert r.intent == Intent.ANSWER and r.fields == {"bill_amount": 3000}


@pytest.mark.parametrize("text", [PRONUNCIATION, "आप बहुत use कर रही हैं अच्छा जी, इसकी जरूरत नहीं है", "pause नहीं लिया आपने, इसकी जरूरत नहीं है ऐसे बोलने की"])
def test_comments_about_the_bots_speech_are_never_a_refusal(text):
    assert parse_global(text) != Intent.NOT_INTERESTED
    assert parse_for_stage("bill", text).intent != Intent.NOT_INTERESTED


@pytest.mark.parametrize("text", ["solar nahi chahiye", "interested nahi hoon", "mujhe nahi chahiye", "nahi chahiye", "जरूरत नहीं है", "not interested",
                                  "visit nahi chahiye", "रुचि नहीं है"])
def test_a_plain_refusal_is_still_a_refusal(text):
    assert parse_global(text) == Intent.NOT_INTERESTED


@pytest.mark.parametrize("text", ["हमें इसकी जरूरत नहीं है ऐसा मैंने सोचा था पर अब देखते हैं कि क्या हो सकता है", "मुझे नहीं चाहिए ऐसा कुछ भी नहीं है वैसे तो लेकिन बताइए क्या है पूरा मामला"])
def test_a_long_sentence_is_never_ended_by_a_single_parser_hit(text):
    assert parse_global(text) != Intent.NOT_INTERESTED  # more than eight words: the LLM decides


@pytest.mark.parametrize("text", [PRONUNCIATION, "आप 'अच्छा जी' बहुत use कर रही हैं", "pause नहीं लिया आपने", "robot जैसा लग रहा है", "धीरे बोलिए",
                                  "आप बहुत तेज़ बोल रही हैं", "आपकी आवाज़ robot जैसी है", "speak slowly please", "you sound like a robot", LONG_FEEDBACK])
def test_feedback_about_the_bots_speech_is_recognised(text):
    assert is_feedback(text)
    assert parse_global(text) == Intent.FEEDBACK


@pytest.mark.parametrize("text", ["3000 aata hai", "haan boliye", "mujhe robot nahi chahiye", "kya aap robot ho", "solar kaise kaam karta hai", "धीरे धीरे बिल बढ़ रहा है"])
def test_ordinary_answers_and_questions_are_not_feedback(text):
    assert not is_feedback(text)


@pytest.mark.parametrize("text", ["अरे माँ कसम", "अरे देख", "arre yaar", "ओह", "अरे सुनो ज़रा", "अबे चुप"])
def test_exclamations_and_side_remarks_are_recognised(text):
    assert is_side_remark(text)


@pytest.mark.parametrize("text", ["अरे हाँ 3000 आता है", "अरे यह कैसे काम करता है?", "haan", "अरे मैंने बताया था कि bill 3000 आता है और घर independent है"])
def test_a_remark_that_carries_an_answer_or_a_question_is_not_a_side_remark(text):
    assert not is_side_remark(text)


@pytest.mark.parametrize("text", ["call mat karo", "dobara call mat karna", "number hata do", "phone mat kijiye", "mujhe pareshan mat karo call karke", "don't call me",
                                  "मुझे फोन मत करना", "stop calling me"])
def test_an_explicit_stop_request_aimed_at_the_caller(text):
    assert looks_like_stop_request(text)


@pytest.mark.parametrize("text", ["Call cut कर दिया भाई", "call cut ho gayi thi", "अरे call कट गया था", "call kab aayi thi", "phone neeche rakh diya"])
def test_call_chatter_is_not_a_stop_request(text):
    assert not looks_like_stop_request(text)
    assert parse_global(text) != Intent.DNC


@pytest.mark.parametrize("text", ["नहीं, मेरे से बात हो सकती है", "mere se baat ho sakti hai", "main unka bhai hoon", "मैं उनका बेटा बोल रहा हूँ", "main ghar se bol raha hoon bolo",
                                  "main unki wife bol rahi hoon", "haan bolo main unka beta hoon"])
def test_someone_else_willing_to_talk_is_not_a_wrong_number(text):
    r = parse_for_stage("identity", text)
    assert r.intent == Intent.ANSWER and r.fields == {"identity_ok": True, "spoke_with": "other"}


@pytest.mark.parametrize("text,ok", [("नहीं, मेरा नाम राहुल नहीं है", False), ("koi Rahul nahi", False), ("galat number hai", None), ("haan boliye", True),
                                     ("मुझे नहीं पता कौन राहुल", False)])
def test_a_clear_no_is_still_a_no(text, ok):
    r = parse_for_stage("identity", text)
    if ok is None:
        assert r.intent == Intent.WRONG_NUMBER
    else:
        assert r.fields.get("identity_ok") is ok and "spoke_with" not in r.fields
