"""Objection keywords: a concern to answer (price, monsoon, ...), not a refusal and not a stop request."""
import pytest

from voice_agent.nlu.parsers import parse_for_stage, parse_global, parse_objection
from voice_agent.nlu.types import Intent


@pytest.mark.parametrize("text,kind", [
    # price
    ("solar toh bahut mehenga hota hai", "price"), ("ye costly lagta hai", "price"), ("महंगा है ये", "price"),
    ("budget nahi hai abhi", "price"), ("itna paisa nahi hai mere paas", "price"), ("it's too expensive", "price"),
    ("paise nahi hain abhi", "price"), ("afford nahi kar sakte", "price"),
    # monsoon
    ("baarish mein kaam karta hai kya?", "monsoon"), ("barish ke time kya hoga", "monsoon"), ("बारिश में दिक्कत होगी", "monsoon"),
    ("monsoon mein bijli banegi?", "monsoon"), ("cloudy mausam mein kya", "monsoon"),
    # maintenance
    ("maintenance kaun karega", "maintenance"), ("safai karni padegi roz", "maintenance"), ("मेंटेनेंस का क्या", "maintenance"),
    ("देखभाल कौन करेगा", "maintenance"),
    # roof safety
    ("chhat kharab ho jayegi", "roof_safety"), ("chhat leak ho jayegi", "roof_safety"), ("छत खराब हो जाएगी", "roof_safety"),
    ("leakage ka darr hai", "roof_safety"), ("chhat purani hai", "roof_safety"), ("छत टपकती है", "roof_safety"),
    # think later
    ("soch ke batata hoon", "think_later"), ("sochna padega thoda", "think_later"), ("soch kar bataunga", "think_later"),
    ("I will think about it", "think_later"), ("let me think", "think_later"), ("सोच के बताता हूँ", "think_later"),
    ("sochenge hum", "think_later"),
    # trust
    ("pata nahi aap genuine ho ya fraud", "trust"), ("bharosa nahi hota in companies pe", "trust"), ("scam toh nahi hai na", "trust"),
    ("भरोसा नहीं है", "trust"), ("dhokha ho jata hai aise", "trust"), ("fake company lagti hai", "trust"),
])
def test_objection_keywords(text, kind):
    assert parse_objection(text) == kind
    assert parse_global(text) == Intent.OBJECTION
    r = parse_for_stage("meter", text)
    assert r.intent == Intent.OBJECTION and r.fields == {"objection_type": kind}


@pytest.mark.parametrize("text", ["3000", "haan", "lanter ki chhat hai", "teen hazaar", "soch raha tha pehle bhi", "400 sqft"])
def test_ordinary_answers_are_not_objections(text):
    assert parse_global(text) != Intent.OBJECTION


@pytest.mark.parametrize("text", ["bill bahut mehenga aata hai", "bijli mehengi hai isliye solar dekh raha hoon", "बिजली महंगी है",
                                  "electricity expensive hai"])
def test_an_expensive_electricity_bill_is_the_reason_to_buy_not_a_price_objection(text):
    assert parse_objection(text) is None


@pytest.mark.parametrize("stage,text,field", [
    ("bill", "3000 aata hai par solar mehenga lagta hai", {"bill_amount": 3000}),
    ("roof_type", "upar pakka lenter hai baarish mein tapakta nahi", {"roof_type": "rcc"}),
    ("meter", "meter papa ke naam pe hai, maintenance ki tension hai", {"meter_status": "family"}),
])
def test_an_answer_to_the_question_wins_over_an_objection_keyword(stage, text, field):
    r = parse_for_stage(stage, text)
    assert r.intent == Intent.ANSWER and r.fields == field


@pytest.mark.parametrize("text,intent", [
    ("ghar walon se puchna padega", Intent.ASK_FAMILY), ("family se baat karni padegi", Intent.ASK_FAMILY),
    ("parivar se puchh kar bataunga", Intent.ASK_FAMILY), ("beta se puchna padega", Intent.ASK_FAMILY),
    ("already quote mil gaya hai", Intent.COMPETITOR), ("dusri company se baat chal rahi hai", Intent.COMPETITOR),
    ("another company ne quote diya", Intent.COMPETITOR), ("tata power wale aaye the", Intent.COMPETITOR),
    ("interested nahi hoon", Intent.NOT_INTERESTED),
])
def test_family_competitor_and_refusal_keep_their_own_intents(text, intent):
    assert parse_global(text) == intent


@pytest.mark.parametrize("text,intent", [
    ("please call mat karo", Intent.DNC), ("abhi busy hoon, baad mein baat karte hain", Intent.BUSY),
    ("wrong number hai", Intent.WRONG_NUMBER), ("mehenga hai, call mat karo", Intent.DNC),
])
def test_stop_requests_and_busy_still_come_first(text, intent):
    assert parse_global(text) == intent


@pytest.mark.parametrize("text", ["agle saal tak sochenge", "sochenge kuch mahine baad", "soch raha hoon is saal"])
def test_thinking_it_over_is_a_timeline_answer_at_the_timeline_question(text):
    r = parse_for_stage("timeline", text)
    assert r.intent == Intent.ANSWER and r.fields == {"timeline": text}  # the answer to "when?", not an objection


@pytest.mark.parametrize("text", ["dekhiye main thoda soch raha tha, filhaal rehne dijiye, dhanyavaad", "thoda soch raha tha pehle"])
def test_a_polite_refusal_with_thoda_soch_is_not_a_think_later_objection(text):
    assert parse_global(text) != Intent.OBJECTION


# ---- found by the objection dataset (evals/objections.jsonl)

@pytest.mark.parametrize("text", ["mujhe nahi lena", "naa, nahi karna hai", "mujhe nahi karwana", "नहीं लेना है", "नहीं करना है मुझे",
                                  "no thanks, not for me", "no thank you", "nahi lagwana mujhe", "yeh nahi karna hai"])
def test_more_ways_to_refuse(text):
    assert parse_global(text) == Intent.NOT_INTERESTED


@pytest.mark.parametrize("text", ["loan nahi lena hai", "mujhe loan nahi chahiye", "loan nahi karna"])
def test_not_wanting_a_loan_is_a_loan_answer_not_a_refusal(text):
    r = parse_for_stage("finance", text)
    assert r.intent == Intent.ANSWER and r.fields == {"loan_interest": False}


@pytest.mark.parametrize("text", ["कंपनी सही है ये कैसे मानें", "kaise maanu ki aap sahi ho", "kaise manu aapki baat", "aapko kaise maane"])
def test_how_do_i_believe_you_is_a_trust_concern(text):
    assert parse_objection(text) == "trust"
    assert parse_for_stage("interest", text).intent == Intent.OBJECTION  # not a "sahi" = yes


@pytest.mark.parametrize("text", ["अकेले decide नहीं कर सकता, घरवालों से पूछूँगा", "gharwalon se puchna hai", "ghar walon se baat karni hai",
                                  "घर वालों से पूछना पड़ेगा", "gharwale puchenge", "घरवालों से बात करूँगा"])
def test_family_with_or_without_a_space(text):
    assert parse_global(text) == Intent.ASK_FAMILY


@pytest.mark.parametrize("text", ["sahi hai", "haan theek hai", "bilkul sahi", "kaise ho aap", "ghar wale kaise hain"])
def test_the_new_wording_does_not_catch_ordinary_replies(text):
    assert parse_global(text) not in (Intent.OBJECTION, Intent.NOT_INTERESTED, Intent.ASK_FAMILY)
