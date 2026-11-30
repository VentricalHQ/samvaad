import pytest

from voice_agent.nlu.parsers import parse_for_stage, parse_global
from voice_agent.nlu.types import Intent


@pytest.mark.parametrize("text", [
    "pehle bhi visit hui thi koi nahi aaya", "pehle visit hui thi par koi aaya hi nahi", "koi nahi aaya abhi tak", "meri shikayat hai",
    "complaint kiya tha koi response nahi mila", "mere panel kharab ho gaye hain", "inverter kharab hai", "panel kaam nahi kar rahe",
    "service nahi mili installation ke baad", "aapke engineer ne theek se nahi kiya", "ticket raise kiya tha koi jawab nahi",
    "पहले भी visit हुई थी कोई नहीं आया", "मेरी शिकायत है", "पैनल खराब हो गए हैं", "इन्वर्टर काम नहीं कर रहा", "कोई नहीं आया",
])
def test_an_existing_customers_problem_is_an_issue_at_any_question(text):
    assert parse_global(text) == Intent.ISSUE
    assert parse_for_stage("bill", text).intent == Intent.ISSUE


@pytest.mark.parametrize("text,intent", [
    ("maintenance kaun karega", Intent.OBJECTION), ("chhat leak ho jayegi", Intent.OBJECTION),
    ("already solar lagwa liya hai", Intent.ALREADY_INSTALLED), ("3000 aata hai", None), ("haan boliye", None),
])
def test_questions_and_installed_statements_are_not_issues(text, intent):
    assert parse_global(text) == intent
