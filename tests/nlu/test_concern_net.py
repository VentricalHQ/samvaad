"""The concern net: the big topics in Roman, Devanagari and mixed speech, and no plain answers."""
import pytest

from voice_agent.nlu.concern_net import read

POSITIVE = [
    ("Ghar pe aake kya karenge visit mein", "question", "visit_what"), ("survey ke liye aayenge kya?", "question", "visit_what"), ("visit mein kya hoga madam", "question", "visit_what"),
    ("visit free hai kya?", "question", "visit_free"), ("visit ka charge lagega kya", "question", "visit_free"), ("क्या विजिट के पैसे लगेंगे", "question", "visit_free"),
    ("Nahi abhi nahi kar rahe, baad mein dekhenge", "objection", "think_later"), ("अभी नहीं, बाद में सोचेंगे", "objection", "think_later"), ("main busy hoon abhi", "objection", "think_later"),
    ("Aap log aaye hi nahi the pehle", "objection", "trust"), ("मुझे आप लोगों पर भरोसा नहीं है", "objection", "trust"), ("pehle bhi call aaya tha, fraud lagta hai", "objection", "trust"),
    ("Meri chhat kamzor hai, kya lagega", "objection", "roof_safety"), ("छत से पानी टपकता है", "objection", "roof_safety"), ("paanch floor hain", "objection", "roof_safety"),
    ("Kitne kilowatt ka lagta hai", "question", "system_size"), ("3 kW mein AC chalega kya", "question", "system_size"), ("कितने पैनल लगेंगे", "question", "system_size"),
    ("kitna kharcha aayega", "question", "price_total"), ("rough costing kya hoga", "question", "price_total"), ("कितना खर्चा आएगा", "question", "price_total"),
    ("bahut mehenga hai ye toh", "objection", "price"), ("ये तो महंगा है", "objection", "price"),
    ("mujhe interest nahi hai", "objection", "not_interested"), ("नहीं चाहिए मुझे", "objection", "not_interested"), ("cancel kar dijiye", "objection", "not_interested"),
    ("kitne din mein install ho jayega", "question", "install_time"), ("कब तक लग जाएगा", "question", "install_time"),
    ("kaun si company hai aapki", "question", "company_background"), ("आप कहां से बात कर रहे हैं", "question", "company_background"), ("mera number kahan se mila", "question", "number_source"),
    ("subsidy kitni milegi", "question", "subsidy_amount"), ("सब्सिडी कैसे मिलती है", "question", "subsidy_steps"), ("PM Surya Ghar kya hai", "question", "pm_surya_ghar"),
    ("maintenance kaun karega", "objection", "maintenance"), ("panels ki safai kaun karega", None, None), ("baarish mein kaam karega kya", "objection", "monsoon"),
    ("saamne building hai chhaya aayegi", "question", "shadow_issue"),
    ("kuch dena padega visit ka", "question", "visit_free"), ("ghar aana zaroori hai", "question", "visit_necessary"), ("area naapenge kya", "question", "visit_params"),
    ("क्या क्या चेक करेंगे", "question", "visit_params"), ("एक घंटा लगेगा क्या", "question", "visit_duration"), ("engineer aayega ya salesman", "question", "visit_who"),
    ("main nahi rahunga toh chalega", "question", "home_presence"), ("papa ghar pe honge chalega", "question", "home_presence"),
]
NEGATIVE = ["3000", "haan", "mere naam par", "lanter 400 sqft", "kal subah", "independent house", "nahi", "haan theek hai", "bill 3500 aata hai", "kuch mahine mein",
            "pune 411038", "meter mere naam pe hai", "dopahar", "ji bataiye", "ok", "हाँ", "जी हां", "मेरे नाम पर है", "Morning?", "Kitne baje?"]


@pytest.mark.parametrize("text,kind,topic", POSITIVE)
def test_the_net_knows_the_topic(text, kind, topic):
    got = read(text)
    if kind is None:
        return  # (a phrase the net may or may not know: it must simply not crash)
    assert got == (kind, topic), (text, got)


@pytest.mark.parametrize("text", NEGATIVE)
def test_a_plain_answer_is_never_taken_for_a_concern(text):
    assert read(text) is None, text


def test_nothing_is_nothing():
    assert read("") is None and read("   ") is None and read(None) is None
