from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal


class Intent(StrEnum):
    ANSWER = "answer"
    QUESTION = "question"
    CALLBACK = "callback"
    ASK_FAMILY = "ask_family"
    BUSY = "busy"
    NOT_INTERESTED = "not_interested"
    WRONG_NUMBER = "wrong_number"
    DNC = "dnc"
    CONFUSED = "confused"
    OBJECTION = "objection"  # "mehenga hoga", "baad mein sochenge": a concern to answer, not a refusal
    DONT_KNOW = "dont_know"  # "नहीं पता": a valid answer (verify at the visit), never noise
    HOLD = "hold"  # "ek minute, dekh ke batata hoon": give me a moment, the answer is coming
    ISSUE = "issue"  # an existing-customer problem ("pehle visit hui thi koi nahi aaya")
    LANGUAGE = "language"  # "I don't understand Hindi", "English please", "Marathi mein bolo": needs another language
    FEEDBACK = "feedback"  # a comment on how the bot talks ("pronunciation galat hai", "robot jaisa lag raha hai"): acknowledged, never a refusal
    HURRY = "hurry"  # "jaldi bataiye, time nahi hai": go ahead, but briefly (not a refusal, not a question)
    COMPLAINT = "complaint"  # "आप बहुत सवाल पूछ रहे हैं": annoyed at the call, not a refusal
    REPEAT = "repeat"  # "kya bola?", "phir se boliye": say the last question again
    ALREADY_INSTALLED = "already_installed"
    COMPETITOR = "competitor"
    OTHER = "other"


class Sentiment(StrEnum):
    POSITIVE = "positive"
    NEUTRAL = "neutral"
    CONFUSED = "confused"
    BUSY = "busy"
    IRRITATED = "irritated"


@dataclass
class Interpretation:
    intent: Intent
    fields: dict[str, Any] = field(default_factory=dict)
    sentiment: Sentiment = Sentiment.NEUTRAL
    faq_id: str | None = None
    ack: str | None = None
    source: Literal["parser", "llm"] = "parser"
    bridge: str | None = None  # short natural phrase linking the customer's answer to the next topic (last, so positional callers keep working)


# The only fields the system accepts. bool/int/str are types; a set is the allowed values.
FIELD_DOMAINS: dict[str, Any] = {
    "consent": bool,
    "interested": bool,
    "identity_ok": bool,  # "is that {name}?"
    "language": str,  # the language the customer asked for ("english", "marathi"...)
    "spoke_with": {"self", "other"},  # who is on the line: the lead, or someone at home willing to talk
    "slot_pref": str,  # the day and time of day the customer named early ("कल दोपहर"), in their words
    "permission": bool,  # "may I ask 4-5 short questions?"
    "bill_amount": int,
    "bill_over_1500": bool,
    "meter_status": {"self", "family", "other_name", "not_sure", "none", "temporary", "applied", "will_apply"},
    "meter_present": bool,  # "is there a government meter at the house?" answered yes
    "roof_type": {"rcc", "tin_square", "tin_round", "tin_unknown", "rbc", "gattarpatti", "pakki", "other"},  # "pakki": only "pakki" was said, which kind is not known
    "roof_area_sqft": int,
    "property_type": {"independent", "apartment", "society", "commercial"},
    "noc_ok": bool,
    "name_match": {"self", "family", "other"},
    "discom": str,
    "city": str,
    "pincode": str,
    "timeline": str,
    "loan_interest": bool,
    "subsidy_interest": bool,
    "slot": {1, 2, 3},
    "slot_none_suits": bool,
    "callback_time": str,
    "objection_type": {"price", "monsoon", "maintenance", "roof_safety", "think_later", "ask_family", "competitor",
                       "trust", "not_interested"},
    "preferred_day": str,  # the day phrase in the customer's own words ("parso", "Sunday")
}
