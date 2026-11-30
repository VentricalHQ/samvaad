"""Ashwin's script call 20261126-111704: "नहीं पता" three times was treated as noise and the lead was lost.
"I don't know" is an ANSWER; and a complaint about the questions is not a refusal."""
import pytest

from voice_agent.nlu.parsers import parse_for_stage, parse_global
from voice_agent.nlu.types import Intent, Sentiment

DONT_KNOW = ["वो तो मुझे नहीं पता", "नहीं पता", "यह भी नहीं पता", "पता नहीं", "मालूम नहीं", "मुझे नहीं मालूम", "पता नही",
             "pata nahi", "pata nhi", "mujhe nahi pata", "nahi pata", "maloom nahi", "malum nahi", "don't know", "I don't know",
             "dont know", "no idea", "idea nahi hai", "nahi jaanta", "jaankari nahi hai", "wo bhi nahi pata", "आइडिया नहीं है"]


@pytest.mark.parametrize("text", DONT_KNOW)
def test_dont_know_is_a_global_intent(text):
    assert parse_global(text) == Intent.DONT_KNOW


@pytest.mark.parametrize("stage", ["roof_type", "roof_area", "bill", "discom", "location", "timeline", "property", "noc", "interest", "pitch"])
@pytest.mark.parametrize("text", ["वो तो मुझे नहीं पता", "नहीं पता", "pata nahi", "I don't know"])
def test_dont_know_at_every_stage(stage, text):
    r = parse_for_stage(stage, text)
    assert r.intent == Intent.DONT_KNOW and r.fields == {}


def test_at_the_meter_question_it_is_still_the_meter_answer_not_sure():
    assert parse_for_stage("meter", "pata nahi").fields == {"meter_status": "not_sure"}
    assert parse_for_stage("meter", "मुझे नहीं पता").fields == {"meter_status": "not_sure"}


@pytest.mark.parametrize("stage,text,fields", [
    ("bill", "pata nahi, shayad 3000 hoga", {"bill_amount": 3000}),
    ("roof_type", "pata nahi par lanter hai shayad", {"roof_type": "rcc"}),
    ("roof_area", "नहीं पता, 400 sqft hoga", {"roof_area_sqft": 400}),
])
def test_an_answer_given_with_the_hedge_wins(stage, text, fields):
    assert parse_for_stage(stage, text).fields == fields


@pytest.mark.parametrize("text,intent", [
    ("pata nahi aap genuine ho ya fraud", Intent.OBJECTION), ("पता नहीं ये सब सही है या नहीं, भरोसा नहीं", Intent.OBJECTION),
    ("beta se puchna padega, mujhe nahi pata", Intent.ASK_FAMILY),
])
def test_a_concern_beats_dont_know(text, intent):
    assert parse_global(text) == intent


@pytest.mark.parametrize("text", ["haan pata hai", "address pata hai mujhe", "3000", "mujhe pata hai ye kya hai", "kya pata hai aapko"])
def test_knowing_is_not_dont_know(text):
    assert parse_global(text) != Intent.DONT_KNOW


# ---- a complaint about the questions

@pytest.mark.parametrize("text", ["आप बहुत सवाल पूछ रहे हैं", "bahut sawal puch rahe ho", "itne sawal kyun", "kitne sawal puchoge",
                                  "इतने सवाल क्यों", "pareshan kar rakha hai", "बहुत परेशान कर रहे हो", "kitne sawal hain abhi aur",
                                  "aap bahut zyada sawal puchte ho"])
def test_a_complaint_about_the_questions(text):
    assert parse_global(text) == Intent.COMPLAINT
    r = parse_for_stage("roof_type", text)
    assert r.intent == Intent.COMPLAINT and r.sentiment == Sentiment.IRRITATED


@pytest.mark.parametrize("text", ["mera ek sawal hai", "koi sawal nahi", "ek sawal puchna tha", "कोई सवाल नहीं", "sawal ka jawab dijiye"])
def test_asking_or_not_asking_a_question_is_not_a_complaint(text):
    assert parse_global(text) != Intent.COMPLAINT


# ---- live-eval fixes (3a): at the timeline question, "sochenge" and "later" are the TIMELINE answer

@pytest.mark.parametrize("text", [
    "agle saal tak sochenge", "do teen mahine baad lagwane ka sochenge", "abhi nahi, diwali ke baad dekhenge", "sochenge kuch mahine baad",
    "is saal ke end tak karwa lenge", "2 mahine mein", "agle mahine", "अगले साल देखेंगे", "दिवाली के बाद", "teen saal baad", "jaldi hi",
    "next year", "within a few months", "monsoon ke baad",
])
def test_a_timeline_at_the_timeline_question(text):
    r = parse_for_stage("timeline", text)
    assert r.intent == Intent.ANSWER and r.fields == {"timeline": text.strip()}


@pytest.mark.parametrize("text", ["haan", "hmm", "pata nahi", "kya matlab", "solar mehenga hai"])
def test_not_everything_at_the_timeline_question_is_a_timeline(text):
    r = parse_for_stage("timeline", text)
    assert r is None or r.intent != Intent.ANSWER or "timeline" not in r.fields


# ---- (3b) thinking it over is not a callback request

@pytest.mark.parametrize("text", ["thoda time dijiye sochne ke liye", "main sochkar call karunga", "सोचकर कॉल करूँगा", "kal sochkar bataunga",
                                  "sochke batata hoon", "मुझे सोचने का time दीजिए", "sochna padega call karunga"])
def test_thinking_it_over_is_think_later_even_with_call_wording(text):
    assert parse_global(text) == Intent.OBJECTION
    assert parse_for_stage("interest", text).fields == {"objection_type": "think_later"}


@pytest.mark.parametrize("text", ["kal call karna", "baad mein call karna", "busy hoon, call back karo", "shaam ko phone kijiye"])
def test_callback_wording_without_thinking_is_still_a_callback(text):
    assert parse_global(text) == Intent.BUSY


# ---- (3c) a concern phrased as a question is still that concern

@pytest.mark.parametrize("text,kind", [
    ("panels ko saaf kaun karega", "maintenance"), ("पैनल को साफ कौन करेगा", "maintenance"), ("safai kaun karega roz", "maintenance"),
    ("kya guarantee hai ki aap real ho", "trust"), ("aap log real ho kya", "trust"), ("are you real or a scam", "trust"),
    ("aap asli ho na", "trust"),
])
def test_concerns_asked_as_questions(text, kind):
    from voice_agent.nlu.parsers import parse_objection

    assert parse_objection(text) == kind
