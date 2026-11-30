"""The call engine: turns what the customer said into the next approved line(s). All SOP decisions live here."""
import random
import re
import time
from datetime import date, datetime, time as clock_time, timedelta
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Protocol

from voice_agent.flow import days, rules
from voice_agent.nlu import concern_net
from voice_agent.flow.cities import discom_example, extract_city, find_city
from voice_agent.flow.spoken import hindi_number, spoken_amount, summary_text
from voice_agent.flow.record import CallRecord, Outcome
from voice_agent.nlu.parsers import (
    CallbackTime, asks_for_human, cant_do_tomorrow, is_feedback, is_side_remark, is_repetition_annoyance, parse_contact_name, has_yes_word, is_pickup, parse_language, looks_like_stop_request, explicit_meter_owner, explicit_property, explicit_timeline, find_discom, has_number,
    house_and_meter_owner, explicit_meter_present, looks_like_question, mentions_day, normalize, parse_number, parse_callback, parse_day_slot, parse_for_stage, strip_yes_no,
    substantive_words, yes_no, parse_phone, spoken_digits, parse_global,
)
from voice_agent.nlu.types import FIELD_DOMAINS, Intent, Interpretation, Sentiment

# The call is a conversation: identity ("is that Pankaj?"), the intro and consent, one open question, a short pitch and the
# permission to ask a few things, then the required items in a topic-aware order, and an assumptive close.
STAGES = ["identity", "opening", "interest", "pitch", "bill", "meter_present", "meter", "roof_type", "roof_pipe", "roof_area",
          "property", "noc", "location", "name_match", "discom", "timeline", "finance", "slot",
          "close", "callback_time", "ended"]
# Never asked as a question of their own: captured when volunteered (look-ahead / LLM). name_match is asked only when the meter
# is in someone else's name, finance only when price or budget came up.
OPTIONAL_STAGES = ("name_match", "discom", "timeline", "finance")
# Required information stages the next question may be picked from by topic (the SOP order is the fallback).
TOPICAL = ("bill", "meter", "roof_type", "roof_pipe", "roof_area", "property", "noc", "location")
NO_ACK_STAGES = ("interest", "pitch", "slot")  # no "achha" in front of the open question, the permission or the close offer


@dataclass
class Utterance:
    line_id: str
    text: str
    tone: str
    audio_path: Path | None


@dataclass
class Reply:
    utterances: list[Utterance] = field(default_factory=list)
    end_call: bool = False
    handover: bool = False
    used_llm: bool = False  # the turn needed the interpreter, so the session may play a "thinking" filler
    locked: bool = False  # some utterance must be spoken verbatim: Natural mode must not reword this reply
    branch: str = ""  # which kind of move this reply is: hook, ask, re-ask, faq, faq-miss, rebuttal, close, callback, hold, silent, end:<outcome>
    candidates: list[str] = field(default_factory=list)  # approved line ids the controller could say now: what it said, then the questions still pending
    decided_by: str = "script"  # "samvad" when the reply chooser's pick replaced the controller's question (Samvaad-led mode)


class Unsure:
    """What the assist hook returns when Samvaad is not sure (precision-first): the model's top two readings, [{label, intent, detected, confidence}], best first."""

    def __init__(self, candidates: list[dict]):
        self.candidates = candidates


CLARIFY_NEVER = {"dnc", "wrong_person", "language", "other", "answer"}  # the rules and the model decide these, never a question to the customer


@dataclass
class _Closing:
    """How the call ends once the customer has no more questions."""
    outcome: Outcome
    sub: str
    final: str  # the closing line: goodbye, callback_close or routed_close


@dataclass
class _Confirm:
    gate: rules.GateResult
    stage: str
    line: str
    fields: list[str]


# Lines that are never reworded (Natural mode): the recording notice, confirmations, the bookings and every closing.
_LOCKED_IDS = {"language_english_close", "language_other_close", "greet_identity", "identity_again", "intro", "recording_note", "dnc_close", "wrong_number_close", "faq_are_you_ai", "noisy_line_close", "handover",
               "nq_close", "routed_close", "callback_close", "goodbye", "callback_confirm", "ask_callback_clarify", "summary_before_slots",
               "close_whatsapp", "enquiry_denied_close"}
_LOCKED_PREFIXES = ("confirm_", "close_recap")


# Built-in lines an approved library reply may stand in for, by the library type the line answers (the bank's "rebuttal" of that type). Locked lines never appear here: the DNC
# wording, the honest "are you an AI" answer, the handover and every closing are fixed (see _LOCKED_IDS), whatever the bank holds.
BANK_TYPE_OF_LINE = {"hold_ok": "hold", "off_topic": "off_topic", "ask_competitor": "already_installed", "ask_owner_permission": "tenant", "ask_rent_permission": "tenant"}


def is_locked(line_id: str) -> bool:
    return line_id in _LOCKED_IDS or line_id.startswith(_LOCKED_PREFIXES)


class LineLibrary(Protocol):
    def line(self, line_id: str, mood: str = "normal", **values: Any) -> Utterance: ...

    # optional: pool(prefix) -> sorted line ids starting with prefix (the ack_* pools); without it there are no pooled acks


GENERIC_BANNED = ("कोई बात नहीं", "koi baat nahi")  # an apology-worthy moment only (a don't-know, a busy caller, a refusal), never a generic ack
BANNED_ACK_TERMS = (*GENERIC_BANNED, "₹", "rupaye", "रुपये", "discount", "subsidy", "सब्सिडी", "GST", "free", "guarantee", "गारंटी", "%")
SLOT_LABELS = {1: "9:30–11:30 AM", 2: "12:30–2:30 PM", 3: "4–6 PM"}  # shown in the console / record
QUESTION_LINE = {
    "identity": "greet_identity", "opening": "intro", "interest": "ask_open", "pitch": "ask_permission", "bill": "ask_bill",
    "meter_present": "ask_meter_present", "meter": "ask_meter", "roof_type": "ask_roof_type", "roof_pipe": "ask_roof_pipe",
    "roof_area": "ask_roof_area", "property": "ask_property", "noc": "ask_noc",
    "name_match": "ask_name_match", "discom": "ask_discom", "location": "ask_location",
    "timeline": "ask_timeline", "finance": "ask_finance", "slot": "close_offer",
    "close": "any_questions", "callback_time": "ask_callback_time",
}
SCAN = [x for x in STAGES[: STAGES.index("slot") + 1] if x != "meter_present"]  # (meter_present is asked only by a script whose flow.order lists it)
INFO_STAGES = {"name_match", "discom", "location", "timeline", "finance"}  # skipped, never a handover
# What the customer just talked about, by stage: the next question is the missing item closest to it.
_TOPIC_WORDS = {
    "bill": re.compile(r"\b(bill|bijli|electricity|units?)\b|बिल|बिजली"),
    "meter": re.compile(r"\bmeter\b|मीटर"),
    "roof_type": re.compile(r"\b(chhat|chat|roof|terrace|lanter|lenter|tin|shed|pakki|rcc)\b|छत|लेंटर|टीन|पक्की"),
    "roof_area": re.compile(r"\b(chhat|chat|roof|terrace|sqft|feet|size)\b|छत|फीट"),
    "property": re.compile(r"\b(makaan|flat|apartment|society|independent|kiraye|rent|kirayedar)\b|मकान|फ्लैट|सोसाइटी|किराये|किराए"),
    "location": re.compile(r"\b(shehar|sheher|city|pincode|pin|sector|colony)\b|शहर|पिन|कॉलोनी"),
}
# "I don't know" is an answer. Info questions are skipped with a flag; the others get one rephrase, then a safe default that
# the visit verifies. Never a disqualification, never a counted attempt.
DONT_KNOW_SKIP = {"name_match": "name_match_unknown", "location": "city_unknown", "discom": "discom_unknown",
                  "timeline": "timeline_unknown", "finance": "loan_unknown"}
DONT_KNOW_DEFAULT = {"roof_type": ({"roof_type": "other"}, "roof_type_unknown"), "roof_area": ({}, "roof_area_unknown"),
                     "bill": ({"bill_over_1500": True}, "bill_unknown"), "property": ({"property_type": "independent"}, "property_unknown"),
                     "noc": ({"noc_ok": True}, "noc_unknown")}
# "Ek minute, dekh ke batata hoon": the questions that wait on a fact the customer has to look up
EARLY_STAGES = ("identity", "opening", "interest", "pitch")  # before the facts: a hold or a hurry there means "yes, go on"
FACT_FIELDS = {"bill_amount", "bill_over_1500", "meter_status", "meter_present", "roof_type", "roof_area_sqft", "property_type", "noc_ok", "name_match", "discom",
               "city", "pincode", "timeline", "loan_interest", "subsidy_interest"}  # what counts as "they went to the substance"
STAGE_FIELDS = {"bill": {"bill_amount", "bill_over_1500"}, "meter_present": {"meter_present", "meter_status"}, "meter": {"meter_status"}, "roof_type": {"roof_type"}, "roof_pipe": {"roof_type"},
                "roof_area": {"roof_area_sqft"}, "property": {"property_type"}, "noc": {"noc_ok"}, "location": {"city", "pincode"}}
ROOF_STAGES = ("roof_type", "roof_pipe", "roof_area")
CHECKED = {"roof_type": "roof_type", "roof_area": "roof_area_sqft"}  # stage -> the field that is confirmed when it was heard alone elsewhere
ROOF_WORD = {"rcc": "लेंटर वाली", "tin_square": "टीन की", "tin_round": "टीन की", "tin_unknown": "टीन की"}
_SELF_WORDS = {"hoon", "hun", "हूँ", "हूं", "speaking", "mai", "main", "मैं", "मै", "bol", "बोल", "bolo", "boliye", "बोलिए", "बोलो", "bataiye", "बताइए", "ji", "जी"}
NQ_REASON = {"Non Qualified - Tin Shed Round Pipe": "nq_reason_round_pipe", "Non Qualified - Roof Type Not Suitable": "nq_reason_roof_type",
             "Non Qualified - Roof Area Below 250 sqft": "nq_reason_area", "Non Qualified - Bill Amount Insufficient": "nq_reason_bill",
             "Non Qualified - No Govt Meter": "nq_reason_meter", "Non Qualified - No NOC / Roof Ownership Issue": "nq_reason_noc"}  # one kind reason before the close (the rule itself is unchanged)
_BILL_SAVING = re.compile(r"(bill|बिल|bijli|बिजली).{0,40}(घट|कम|reduce|save|lower|cut)|(reduce|save|lower|cut|घट|कम).{0,40}(bill|बिल|cost|खर्च)", re.I)
_SIZE_BY = re.compile(r"\d+(?:\.\d+)?\s*(?:by|x|बाय|×)\s*\d+(?:\.\d+)?", re.I)
NOT_HOLDABLE = ("callback_time", "close", "ended")
UNVERIFIED_FLAGS = {"bill_unknown": "bill", "bill_estimated": "bill", "roof_type_unknown": "roof_type", "roof_area_unknown": "roof_area", "roof_area_estimated": "roof_area",
                    "meter_present_unknown": "meter"}  # the answers a booked visit still has to verify: flag -> the item
NEW_NQ_REASONS = {"nq_reason_bill", "nq_reason_meter", "nq_reason_noc"}  # (spoken only where the script really has them)
SOP_REASK = ("meter_present", "roof_type", "roof_area")  # an "I don't know" here gets ONE simpler question, then the call goes on with the item unverified
GUARDED = TOPICAL + ("meter_present", "name_match", "finance")  # the questions that may be given up on
MAX_STAGE_ASKS = 2  # the original plus ONE re-ask (other wording, with a short reason): never a third time, it is left for the visit
MAX_COMPLAINTS = 3  # complaints without any answer in them before a human takes over
ITEM_WORDS = {"bill": "bill", "meter_present": "meter", "meter": "meter", "roof_type": "छत के type", "roof_pipe": "टीन के pipe", "roof_area": "छत के size",
              "property": "घर", "noc": "society की permission", "location": "pincode", "name_match": "नाम", "finance": "loan"}
_WANTS_SOLAR = re.compile(r"\b(naya|nayi|new|dusra|aur\s+ek)\s+(solar|plant|panel|connection)|solar\s+(bhi\s+)?(lagwa|lagwan|chahiye)|(लगवाना|लगवा)\s+(है|हूँ)")
# A concern asked as a question ("maintenance kaun karega?") gets that concern's rebuttal, once.
CONCERN_FAQ = {"maintenance": "maintenance", "monsoon": "monsoon", "roof_safety": "roof_safety", "why_solarsquare": "trust"}
FAQ_FOR_CONCERN = {v: k for k, v in CONCERN_FAQ.items()}  # at the close the same words are a real question: the real answer
RAW_FIELD = {"discom": "discom", "location": "city", "timeline": "timeline"}
# A next line that already opens with one of these needs no ack in front of it ("अच्छा। अच्छा, और...").
_OPENERS = {"अच्छा", "जी", "ठीक", "बढिया", "ओके", "ok", "okay", "achha", "accha", "ji", "theek", "thik", "badhiya", "great"}
# A wrong LLM guess must never disqualify a lead. When a gate fails and the deciding field came only from the LLM,
# the bot confirms first (also before a Future Follow Up). gate sub-outcome -> (confirmation line, fields that decide the gate, question stage)
CONFIRM = {
    "Non Qualified - Bill Amount Insufficient": ("confirm_bill_low", ("bill_amount", "bill_over_1500"), "bill"),
    "Non Qualified - No Govt Meter": ("confirm_no_meter", ("meter_status",), "meter"),
    rules.FUTURE_FOLLOW_UP: ("confirm_meter_pending", ("meter_status",), "meter"),  # temporary / applied / will apply
    "Non Qualified - Tin Shed Round Pipe": ("confirm_roof_round_pipe", ("roof_type",), "roof_type"),
    "Non Qualified - Roof Type Not Suitable": ("confirm_roof_brick", ("roof_type",), "roof_type"),
    "Non Qualified - Roof Area Below 250 sqft": ("confirm_area_small", ("roof_area_sqft",), "roof_area"),
    "Non Qualified - No NOC / Roof Ownership Issue": ("confirm_no_noc", ("noc_ok",), "noc"),
}
ARE_YOU_AI = "are_you_ai"  # honest answer to "are you a robot?"; never counts toward the FAQ limit
_UNSET = object()
MAX_FREE_REPEATS = 3  # fillers / short replies repeat the question this many times before they count
MAX_MIDCALL_FAQS = 2  # approved FAQ answers during the qualification questions; more are noted for the expert
FOLLOW_UP_SCORE = 0.5  # a question matching a bank topic less well than this, and pointing back, stays on the last topic
_CORRECTION = re.compile(r"(पूछ|puch|pooch|puchh)\w*\s+(रहा|रही|raha|rahi|rha|rhi)?\s*(था|thi|tha|थी)\b|पूछा\s+था|\bpucha\s+tha\b")
_FOLLOW_UP = re.compile(r"\b(ye|yeh|is|iska|isme|isko)\s+(process|kaise|sab)\b|(ये|यह|इस|इसका|इसमें)\s+(process|प्रोसेस|कैसे|सब)|help\s+करेग|मदद\s+करेग|help\s+karega|madad\s+karega")
_LOAN_WORDS = re.compile(r"\bloan\b|\bemi\b|लोन|finance|फाइनेंस")
_SUBSIDY_WORDS = re.compile(r"subsidy|सब्सिडी|सब्सिडि")
# Script v2: what the customer's answer to the enquiry hook says about why they are calling (first match wins), the questions that motive opens with
_MOTIVES = (
    ("subsidy", re.compile(r"subsid|सब्सिडी|सब्सिडि|surya\s*ghar|सूर्य\s*घर")),
    ("house", re.compile(r"naya\s+(ghar|makan)|नया\s+(घर|मकान)|ghar\s+ban|घर\s+बन|construction|कंस्ट्रक्शन")),
    ("referral", re.compile(r"(padosi|पड़ोसी|rishtedar|रिश्तेदार|dost|दोस्त|friend|neighbou?r|relative).*(lagwa|लगव|laga|लगा|install)")),
    ("powercut", re.compile(r"(light|bijli|लाइट|बिजली)\s+(\w+\s+)?(jaati|chali|cut|जाती|चली|कट)|power\s*cut|backup|बैकअप|कट\s+लगते")),
    ("bill", re.compile(r"\bbill\b|बिल|kharch|खर्च|bachat|बचत")),
)
_MOTIVE_TOPICS = {"subsidy": {"meter"}, "house": {"roof_type"}, "referral": {"roof_type"}}
_ENQUIRER_FAMILY = re.compile(r"(bete|beti|papa|husband|bhai|mummy|maa|bahan|biwi|wife)\s+ne\s+(pu+ch|enquiry|inquiry)|"
                              r"(बेटे|बेटी|पापा|पति|पत्नी|भाई|मम्मी|माँ|बहन|बीवी)\s+ने\s+(पूछ|पुछ|enquiry)")
_RENT = re.compile(r"\bkiraa?y\w*|\brent(ed)?\b|किराए|किराये|किरायेदार|किराया|\blandlord\b|\bhouse\s*owner\b|\b(?:makaa?n|ghar)\s+(?:ke\s+)?malik\b|मकान\s*मालिक|घर\s*के\s*मालिक")
_ACK_ONLY = re.compile(r"^(?:जी\s+)?(?:ठीक\s*है|ठीक\s*है\s*जी|ठीक|ओके|ok(?:ay)?|अच्छा|achha|accha|theek\s*hai|thik\s*hai|theek|thik|बढ़िया|badhiya)(?:\s+जी)?$")  # a plain "ठीक है" at the close is no request to ask: it is the end
_I_AM_THE_OWNER = re.compile(r"(?:मैं|मै|\bmain|\bmai)\s+(?:ही\s+|hi\s+)?(?:मकान\s*मालिक|landlord|house\s*owner|makaa?n\s+malik)|(?:मकान\s*मालिक|landlord|house\s*owner|makaa?n\s+malik)\s+(?:मैं|मै|main\b|mai\b)")  # "मकान मालिक मैं ही हूँ": not a tenant
# No roof ownership, no government meter: asked again before they end a call, whichever way they were heard (a "nahi," or a "na" in a sentence
# about something else is not worth a wrongly lost lead)
ALWAYS_CONFIRM = {"Non Qualified - No NOC / Roof Ownership Issue", "Non Qualified - No Govt Meter"}
_NOT_NOW = re.compile(r"(abhi|अभी)\s+(nahi|nhi|नहीं)\s+(chahiye|lena|चाहिए|लेना)|\babhi\s+nahi\b|अभी\s+नहीं(?!\s+(बात|टाइम|समय))")
_DID_NOT_ASK = re.compile(r"(maine|मैंने)\s+(nahi|nhi|नहीं)\s+(pu+ch|पूछ|पुछ)|kisne\s+(pu|enq)|किसने\s+(पूछ|पुछ)|(nahi|नहीं)\s+(pucha|puchha|पूछा|पुछा)")
# Script v2: a bot turn is at most two utterances, the question and one thing in front of it. When more compete the highest priority stays.
_TURN_PRIORITY = (("faq_again_prefix", 0), ("ack_", 1), ("bridge", 1), ("say_back_", 2), ("skip_kind", 3), ("apology_short", 3), ("feedback_ack", 3),
                  ("reask_prefix", 3))
_POOLED_ACK = re.compile(r"^ack_\d+$|^ack_short_|^bridge$")
_ECHO_ACK = ("ack_bill", "ack_city", "ack_roof")


def _turn_priority(line_id: str) -> int:
    if _POOLED_ACK.match(line_id):
        return 1
    if line_id in _ECHO_ACK or line_id.startswith("say_back_"):
        return 2
    return next((p for prefix, p in _TURN_PRIORITY if line_id.startswith(prefix)), 4)  # a detour answer, a rebuttal, the pitch...


_JI = re.compile(r"(?:^|[\s,।.!?])(?:जी|ji)(?=$|[\s,।.!?])", re.IGNORECASE)


def has_ji(text: str) -> bool:
    """Does the text say the honorific "जी" as a word?"""
    return bool(_JI.search(text))


def guard_ji(reply: "Reply", previous_had_ji: bool) -> tuple["Reply", bool]:
    """Pari said "जी" in 30% of her lines, humans in 9%. An acknowledgement (pooled or echoed) that says it is dropped when another line of the reply
    does, or when the previous reply did: the question and any answer stay. Returns the reply and whether it now says "जी"."""
    items = reply.utterances
    if not reply.end_call and len(items) > 1:
        kept = []
        for n, item in enumerate(items):
            is_ack = (item.line_id.startswith(("ack_", "say_back_")) and item.line_id != "ack_negative") or item.line_id == "bridge"  # (ack_negative is an answer to a worry)
            others = any(has_ji(o.text) for m, o in enumerate(items) if m != n)
            if is_ack and has_ji(item.text) and (others or previous_had_ji):
                continue
            kept.append(item)
        reply.utterances = kept
    return reply, any(has_ji(x.text) for x in reply.utterances)


def cap_turn(reply: "Reply") -> "Reply":
    """At most two utterances in a turn that goes on: the last one (the question) and the best of what leads it (detour answer > skip_kind or
    apology > echo of what they said > pooled ack > "as I said"). A turn that ends the call is left alone, and so are two answers in a row
    (loan and subsidy, asked together)."""
    items = reply.utterances
    if reply.end_call or len(items) <= 2:
        return reply
    *lead, last = items
    top = max(_turn_priority(u.line_id) for u in lead)
    if top == 4 and sum(_turn_priority(u.line_id) == 4 for u in lead) > 1 and last.line_id.startswith("any_"):
        return reply  # a chained answer at the close
    keep = next(u for u in lead if _turn_priority(u.line_id) == top)
    reply.utterances = [keep, last]
    return reply


_BRANCHES = (("qa_", "faq"), ("faq_", "faq"), ("rebuttal_", "rebuttal"), ("reassure_", "rebuttal"), ("question_noted", "faq-miss"),
             ("pitch_visit", "hook"), ("enquiry_", "hook"), ("close_recap", "close"), ("close_whatsapp", "close"), ("callback", "callback"),
             ("ask_callback", "callback"), ("hold_", "hold"))


def branch_of(reply: "Reply") -> str:
    """The kind of move a reply is, from the lines it says (an ending is named by the controller, which knows the outcome)."""
    ids = [u.line_id for u in reply.utterances]
    if not ids:
        return "silent"
    if "reask_prefix" in ids:
        return "re-ask"
    for line_id in ids:
        for prefix, branch in _BRANCHES:
            if line_id.startswith(prefix):
                return branch
    return "ask" if ids[-1].startswith(("ask_", "close_offer", "any_", "intro", "greet_", "confirm_")) else "other"


AFTER_KEY = {"roof_type": "roof", "roof_area": "roof", "roof_pipe": "roof", "opening": "pitch", "identity": "pitch", "timeline": "timeline_finance"}
_TIME_PHRASE = re.compile(r"\b(din|dino|hafte|hafta|mahine|mahina|saal|sal|jaldi|abhi|turant|agle|next|month|week|year|days)\b|दिन|हफ्ते|हफ़्ते|महीने|महीना|साल|जल्दी|अभी|तुरंत|अगले")
_FINANCE_WORD = re.compile(r"\b(emi|loan|finance|financing|subsidy|kist)\b|ईएमआई|लोन|फाइनेंस|सब्सिडी|किस्त")
_NEGATIVE = re.compile(r"\b(nahi|nhi|nahin|mat|no|not)\b|नहीं|नही|मत")  # prev stage -> after_<key>


def semver_major(version: str) -> int:
    try:
        return int(str(version).split(".")[0])
    except ValueError:
        return 0


# What a script's `flow:` header may turn on: each flag is a behaviour the code has, off unless the script asks for it, so an older script keeps its
# behaviour. Changing the block needs a new major version (it is flow, not wording).
FLOW_FLAGS = {"ack_rate": float,           # the share of answered turns that get a pooled ack (default 0.25)
              "house_after_meter": bool,   # the house-name question comes straight after a meter in someone else's name
              "bank_two_words": bool,      # a Q&A bank match needs two shared content words, not one
              "note_questions": bool,      # a question nothing matches is noted for the expert and the call goes on (not a "didn't hear" re-ask)
              "rent_check": bool,          # rent words ("kiraaye") ask the owner-permission question once
              "tenant_flow": bool,         # a tenant: the owner's permission, can they get it, confirm, then the owner's name and number for a referral lead
              "negative_ack": bool,        # an irritated customer, or a second objection of another type, gets an acknowledgement and the next question, not a rebuttal
              "order": list,               # the stages in the order they are asked (each asked strictly in this order); must hold "slot"; stages after it are asked once the slot is chosen
              "pitch_own_turn": bool,      # the pitch is a turn of its own ending with its check ("ठीक रहेगा?"); the first question waits for the reply
              "timeline_alone": bool,      # the timeline is asked on its own (ask_timeline), not together with finance (ask_timeline_finance)
              "price_ladder": bool,        # a cost question is never dodged twice: the size bridge through the bill, then a quote callback, then an expert callback
              "concern_net": bool,         # a keyword net under the interpreters: an objection or question about a known topic is never left as OTHER (and so never skipped for the next question)
              "concern_ladder": bool,      # a concern that comes back climbs a ladder: the usual reply, a deeper one (deep_<topic>), an expert callback; never the same reply twice
              "pitch_two_turns": bool,     # the pitch is two turns: part 1 (pitch_visit) alone, the customer's reply, then part 2 with the check (pitch_visit_2)
              "price_deflect_first": bool, # (6.1.0 order) 1st cost ask: the quote is in the first visit; 2nd: the factors and the bill for the size; 3rd: a quote callback; then the expert callback. No subsidy figure
              "subsidy_cap": str,          # (price_ladder) the subsidy ceiling as it is spoken, e.g. "अठहत्तर हज़ार रुपये": the script's own, approved with its content
              "questions_loop": bool}      # at the close: every question is answered and "और कुछ पूछना है?" asked again, until a clear no; a bare yes is invited ("जी, पूछिए")


REQUIRED_LINES = {"pitch_two_turns": ("pitch_visit_2",),
                  "price_ladder": ("price_bridge_ask", "price_size_estimate", "price_quote_callback", "price_handover_offer"),
                  "price_deflect_first": ("price_deflect", "price_factors", "price_factors_ask", "price_size_only", "price_quote_callback", "expert_callback_offer"),
                  "tenant_flow": ("ask_owner_permission", "ask_can_get_permission", "confirm_no_permission", "ask_owner_name", "ask_owner_phone",
                                  "confirm_owner_phone", "owner_referral_close")}  # a flag whose behaviour speaks these lines: the script must have them


def flow_problems(flow: dict) -> list[str]:
    """Why a `flow:` header cannot be used (an unknown flag, a value of the wrong type), as short sentences."""
    problems = []
    for key, value in (flow or {}).items():
        if key not in FLOW_FLAGS:
            problems.append(f"unknown flow flag {key!r}")
        elif FLOW_FLAGS[key] is float and not (isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 1):
            problems.append(f"flow flag {key} must be a number from 0 to 1")
        elif FLOW_FLAGS[key] is str and not (isinstance(value, str) and value.strip()):
            problems.append(f"flow flag {key} must be a non-empty text")
        elif FLOW_FLAGS[key] is bool and not isinstance(value, bool):
            problems.append(f"flow flag {key} must be true or false")
        elif FLOW_FLAGS[key] is list:
            unknown = [x for x in value if x not in STAGES] if isinstance(value, list) else None
            if unknown is None or not value or len(set(value)) != len(value):
                problems.append(f"flow flag {key} must be a list of distinct stages")
            elif unknown:
                problems.append(f"flow flag {key} has unknown stages {unknown}")
            elif "slot" not in value:
                problems.append(f"flow flag {key} must include slot")
    if flow and flow.get("price_ladder") is True and not str(flow.get("subsidy_cap") or "").strip():
        problems.append("flow flag price_ladder needs subsidy_cap (the subsidy ceiling as spoken)")
    if flow and flow.get("price_ladder") is True and flow.get("price_deflect_first") is True:
        problems.append("flow flags price_ladder and price_deflect_first are two orders of the same ladder: use one")
    return problems


_PRICE_TOPIC = re.compile(r"\b(cost|price|kharcha|kharch|estimate|kitne\s+ka|kitna\s+(lagta|lagega|padega|paisa|kharcha|kharch)|paisa\s+kitna|rate)\b|"
                          r"कीमत|क़ीमत|खर्च|दाम|कितना\s+(लगता|लगेगा|पैसा)|कितने\s+का|पैसा\s+कितना|कॉस्ट|प्राइस|एस्टिमेट")  # a question about what it costs
PRICE_FAQS = {"price_total", "emi_amount"}
LADDER_FAQ_TOPIC = {  # Q&A bank topic -> the family whose deep_<topic> line is its second step
    "subsidy_amount": "subsidy", "subsidy_steps": "subsidy", "pm_surya_ghar": "subsidy", "loan_process": "emi", "emi_available": "emi", "low_upfront": "emi",
    "visit_free": "visit", "visit_what": "visit", "warranty_general": "warranty", "panel_life": "warranty", "install_time": "install_time",
    "company_background": "company", "number_source": "company", "city_coverage": "company"}
_STAGE_OF_LINE = {line: stage for stage, line in QUESTION_LINE.items() if stage not in ("identity", "opening", "interest", "pitch", "slot", "close", "callback_time")}
_STAGE_OF_LINE.update({"ask_roof_combo": "roof_type", "ask_house_name": "name_match", "ask_bill_over_1500": "bill", "ask_timeline_finance": "timeline"})
_CONFUSED = re.compile(r"मतलब|क्या\s*पूछ|आपने\s*क्या|समझ\s*नहीं|पहले\s*(?:मेरे|मेरी)\s*(?:सवाल|question|बात)|kya\s*matlab|matlab|kya\s*puch|samajh\s*nahi")  # "bill मतलब?", "आपने क्या पूछा?"
_ASK_OWNER = re.compile(r"(?:उनसे|उन्हें|मालिक\s*से|owner\s*se|unse|unhe|malik\s*se).{0,25}(?:पूछ|puch|pooch)|(?:पूछना|puchna|poochna|puchhna)\s*(?:पड़ेगा|होगा|padega|hoga)")  # "वो तो उनसे पूछना पड़ेगा": not yet, the owner has to be asked
_UNCERTAIN_ACK = re.compile(r"शायद|shayad|maybe|perhaps|हो\s*सकता|पता\s*नहीं")  # an ack never echoes a customer's uncertainty
_TENTATIVE = re.compile(r"शायद|shayad|हो\s*सकता|ho\s*sakta|हो\s*सकती|ho\s*sakti|maybe|perhaps")  # "हाँ शायद": a tentative yes
_BARE_YES_WORDS = {"हाँ", "हां", "हा", "haan", "han", "ha", "haa", "yes", "ji", "जी", "ji", "जी", "ok", "ओके"}  # "हाँ" / "जी हाँ" alone
_MAT_KIJIYE = re.compile(r"मत\s*(?:कीजिए|कीजिये|करना|करो|करिए|कीजिएगा)|\bmat\s+(?:kijiye|kijiyega|karna|karo|kariye)|call\s*मत|please\s*(?:नहीं|nahi)")  # "मत कीजिए please": at a callback offer, a stop
_UNDERSTOOD_ACK = re.compile(r"समझ\s*(?:गई|गयी|गया|गए)|samajh\s*(?:gayi|gaya|gaye)")  # "समझ गई" as a filler is not said
_SLOT_WHY = re.compile(r"किस\s*लिए|किसलिए|kis\s*liye|kisliye|क्यों\s*पूछ|kyun\s*puch")  # "किस लिए पूछ रही हैं?" at the slot
_OFF_TOPIC = re.compile(r"मौसम|\bweather\b|\bipl\b|आईपीएल|क्रिकेट|\bcricket\b|\bmatch\b|मैच|चुनाव|\belection\b|\bmodi\b|मोदी|राजनीति|\bmovie\b|फिल्म|\bfilm\b|\bnews\b|खबर|"
                        r"पेट्रोल|petrol|\bgold\b|सोना|शेयर|\bshare\s+market\b|\bbitcoin\b|खाना|\bjoke\b|चुटकुला|गाना|\bsong\b")  # nothing to do with solar or this call
_SLOT_ANNOYED = re.compile(r"सुन\s*ही\s*नहीं|सुन\s*नहीं\s*रह|बात\s*पूरी\s*सुन|पहले\s*(?:मेरी\s*)?बात\s*सुन|sun\s*hi\s*nahi|baat\s*puri\s*sun|sunte\s*hi\s*nahi")  # annoyed that the slot offer ignores what they said
_STRONG_NO = re.compile(r"रखो|रख\s*दो|रख\s*रहा|फोन\s*रख|फ़ोन\s*रख|फोन\s*मत|फ़ोन\s*मत|मत\s*करो|बंद\s*करो|परेशान\s*मत|भी\s*बोला\s*था|बोला\s*ना|नहीं\s*करना\s*कुछ|काट\s*दो|"
                        r"\brakho\b|\brakh\s+do\b|phone\s+rakh|\bmat\s+karo\b|pareshan\s+mat")  # a clear no that is not a first "not interested": no rebuttal after it, one callback offer, then goodbye
_WRONG_SIGNAL = re.compile(r"गलत\s*(?:नंबर|नम्बर)|wrong\s+number|मैंने\s+(?:कोई\s+)?(?:solar|सोलर|इंक्वायरी|enquiry)?.{0,12}नहीं\s+(?:पूछा|किया)|नंबर\s+(?:गलत|wrong)|galat\s+number|maine\s+(?:koi\s+)?(?:solar\s+)?(?:ke\s+liye\s+)?nahi\s+(?:pucha|poocha|puchha|kiya)|number\s+galat")  # "wrong number", "I never asked"
_CALL_LATER = re.compile(r"call\s+(karna|karo|kijiye|kariye|later)|baad\s+mein\s+(call|baat)|बाद\s+में\s+(call|कॉल|बात)|कॉल\s+(करना|करिए|कीजिए)|(abhi|अभी)\s+(baat|बात)\s+(nahi|नहीं)|\blater\b|phir\s+call|फिर\s+(call|कॉल)")  # an explicit "call me later"
_OTHER_DAY = re.compile(r"(koi|कोई)\s+(aur|और|doosra|दूसरा)\s+(date|din|दिन|tarikh|तारीख|दिनांक)|(doosra|dusra|दूसरा)\s+(din|दिन|date)|other\s+day|another\s+(day|date)|अलग\s+(दिन|date)")  # "कोई और date"
_ROOF_PAKKA_Q = re.compile(r"(apartment|flat|society|अपार्टमेंट|फ्लैट|सोसाइटी).{0,45}(chhat|छत|roof).{0,30}(pakki|पक्की|rcc|lentor|लेंटर|lanter)|"
                           r"(chhat|छत|roof).{0,20}(pakki|पक्की).{0,12}(hi|ही).{0,14}(hogi|होगी|hoti|होती|hogi\s+na|होगी\s+ना)")  # "apartment है तो छत पक्की ही होगी ना?"
_NAMES_METER = re.compile(r"\b(meter|metar|bijli)\b|मीटर|बिजली")
_NAMES_HOUSE = re.compile(r"\b(ghar|house|makaan|makan|property)\b|घर|मकान")
_NAMES_BOTH = re.compile(r"\b(dono|dono\s+hi|sab|sabhi|saara|sara|everything|both)\b|दोनों|सब|सभी|सारा|सारे")  # "दोनों मेरे नाम पे", "सब मेरे नाम पे है"
_PHONE_WORDS = re.compile(r"(number|नंबर|नम्बर|phone|फोन|fone|mobile|मोबाइल).{0,30}(kahan|कहां|कहाँ|kisne|किसने|kaise|कैसे|mila|मिला|diya|दिया|pata|पता|liya|लिया)|"
                          r"(kahan|कहां|कहाँ|kisne|किसने|kaise|कैसे).{0,30}(number|नंबर|नम्बर|phone|फोन|mobile|मोबाइल)|call\s+(kyun|kyu|kisliye|kis\s+liye)|कॉल\s+क्यों|फोन\s+क्यों")  # words that really ask where the number came from
_ADDRESS = re.compile(r"\b(gali|gaali|road|marg|nagar|colony|sector|chowk|mohalla|landmark|near|ke\s+(paas|samne|peeche|aage)|opposite|street|lane|mandir|masjid|station|pin\s*code)\b|"
                      r"गली|रोड|मार्ग|नगर|कॉलोनी|सेक्टर|चौक|मोहल्ला|के\s+(पास|सामने|पीछे|आगे)|मंदिर|मस्जिद|स्टेशन|लैंडमार्क|नियर|ओपोजिट|पिन\s*कोड")  # directions or an address, not a kind of home
_REFUSES = re.compile(r"बात\s+(?:नहीं|नही)\s+करनी|\bbaat\s+(?:nahi|nhi)\s+karni\b|रहने\s+दो|\b(?:rehne|rahne)\s+do\b")  # "मुझे बात नहीं करनी", "रहने दो"
_THAT_IS_ALL = re.compile(r"\b(?:bas|बस|nothing|कुछ नहीं|kuch nahi)\b")  # "ठीक है बस": a yes word, but it is the end
MAX_BARE_YES = 3  # (questions_loop) "yes, I have a question" said this many times without asking one: the call closes
MAX_CLOSE_QUESTIONS = 3  # questions answered at the end of the call, then a warm goodbye
NOISY_STREAK = 3  # consecutive turns without a usable answer before we offer to call back
MAX_CALLBACK_DAYS = 14  # a callback can be set up to two weeks ahead; later is a Future Follow Up
CALL_WINDOW = (clock_time(9, 0), clock_time(20, 0))  # we only call between 09:00 and 20:00 India time
MAX_REBUTTALS = 3  # rebuttals + reassurances in a whole call; after that the customer's decision is accepted
OBJECTION_TYPES = FIELD_DOMAINS["objection_type"]
REASSURE_TYPES = {"price", "monsoon", "maintenance", "roof_safety", "trust"}  # these get a second, shorter reassurance
NUMERIC_FIELDS = {"bill_amount", "roof_area_sqft", "pincode"}
CROSS_STAGES = ("bill", "roof_type", "roof_area", "location")  # also tried on later stages' answers
CALLBACK_INTENTS = {Intent.BUSY, Intent.ASK_FAMILY, Intent.CALLBACK}
_TIME_WORDS = ("kal", "parso", "subah", "shaam", "dopahar", "raat", "baje", "कल", "परसों", "सुबह", "शाम", "दोपहर", "रात", "बजे",
               "tomorrow", "tonight", "evening", "morning", "afternoon")

def ack_allowed(ack: str, customer_text: str) -> bool:
    """An ack may only echo the customer's own facts: no banned claim words, no digits they did not say."""
    low = ack.lower()
    if any(term.lower() in low for term in BANNED_ACK_TERMS):
        return False
    said = set(re.findall(r"\d+", normalize(customer_text)))
    return all(d in said for d in re.findall(r"\d+", normalize(ack)))


_EDGE_PUNCTUATION = " \t\n।॥.,!?;:-"
_TEXT_FIELDS = {"discom", "city", "timeline"}


def _meaningful(text: str) -> bool:
    """At least two characters of real words: not "जी", "हाँ।", "ok" or bare punctuation."""
    return len("".join(substantive_words(text))) >= 2


def _valid(key: str, value: Any) -> bool:
    dom = FIELD_DOMAINS.get(key)
    if dom is None:
        return False
    if key in _TEXT_FIELDS and not (isinstance(value, str) and _meaningful(value)):
        return False  # never store a filler as a discom/city/timeline, whoever said it
    if dom is bool:
        return isinstance(value, bool)
    if dom is int:
        return isinstance(value, int) and not isinstance(value, bool)
    if dom is str:
        ok = isinstance(value, str) and bool(value.strip())
        return ok and (re.fullmatch(r"\d{6}", value) is not None if key == "pincode" else True)
    return not isinstance(value, bool) and value in dom


class Controller:
    def __init__(self, record: CallRecord, lines: LineLibrary,
                 interpret: Callable[[str, CallRecord], Awaitable[Interpretation]], agent_name: str = "Pari",
                 rng: random.Random | None = None, today: date | None = None, now: Callable[[], datetime] | None = None,
                 ack_rate: float = 0.25, objections=None):
        self.record = record
        self.objections = objections  # the objections library: approved rebuttal text is spoken (live TTS) in place of the built-in line
        self.lines = lines
        self.interpret = interpret
        self.agent_name = agent_name
        self._rng = rng or random.Random()
        self._last_ack: str | None = None
        self.ack_rate = ack_rate  # share of answered turns that get a pooled "achha"; the rest flow straight on ("और...")
        self._ack_skipped = False  # the last pooled-ack roll was a skip: never skip twice in a row
        self._summarized = False  # the "so you have..." summary before the slots is said once
        self._used_llm = False
        self._today = today  # the call date in India; default: the day the call started
        self._now_fn = now  # India time "now" (tests inject it); default: the real clock
        self._cb_pending: tuple[datetime, str] | None = None  # a callback time waiting for the customer's yes
        self._asking_day = False  # waiting for "which day suits you?"
        self._callback_from: str | None = None  # the stage we were at when a callback was asked for
        self._llm_fields: set[str] = set()  # fields whose current value came only from the interpreter
        self._confirm: _Confirm | None = None  # a disqualifying LLM guess awaiting the customer's yes/no
        self._closing: _Closing | None = None  # set when the questions-before-closing phase starts
        self._skip_questions = False  # a busy caller's callback closes without asking for questions
        self._faqs_given: set[str] = set()  # for "as I said" when the same FAQ is asked again
        self._noise_streak = 0  # consecutive turns with no usable answer
        self._turn_noise = False
        self._noisy_offered = False  # offered at most once per call
        self._noisy_pending = False  # waiting for the answer to "shall I call back later?"
        self._objections: dict[str, int] = {}  # how often each kind of objection has come up
        self._rebuttals = 0  # rebuttal + reassurance lines played in this call
        self._who: str | None = None  # a wrong person: "asked_who" (who is speaking?) then "asked_interest" (are you interested?)
        self._identity_retry = False  # "is that Pankaj?" got a no: asked once more before it is a wrong number
        self._topics: set[str] = set()  # stages the customer's last turn was about
        self._uncertain: set[str] = set()  # a roof type or size heard alone outside its question: kept, but confirmed when its question comes up
        self._check: tuple[str, str] | None = None  # (stage, field) of such a confirmation waiting for the answer
        self._kind_pending = False  # a question was just left for the visit: the next reply starts with the kind line
        self._loose: set[str] = set()  # fields heard outside their own question: they fill the form but never disqualify without a confirmation
        self._bill_saving = False  # the open-question answer was about cutting the bill
        self._acks_said: set[str] = set()  # what was said as an ack in this call: never the same words twice
        self._side_remark = False  # this turn was an exclamation or a remark to someone else
        self._brisk = False  # the customer is in a hurry: brisk wording to the end of the call
        self._complaints = 0  # complaints with no answer in them
        self._apologised = False  # the short apology is made once per call
        self._stage_asks: dict[str, int] = {}  # how often each question has been asked (not counting re-asks after a question or a worry)
        self._turn_excused = False  # this turn was a question / worry / repeat request: asking again is not a loop
        self._slot_pref: tuple[date, int] | None = None  # a day and time of day named early ("कल दोपहर")
        self._pref_pending = False  # "so tomorrow afternoon, shall I book it?" waits for the answer
        self._pref_tried = False
        self._ji_said = False  # the last reply said "जी" (the greeting is not counted)
        self._qa_turn = self._qa_now = False  # the last finished customer turn / this one was answered from the Q&A bank
        self._last_qa: str | None = None  # the Q&A topic answered last, for a follow-up that points back at it
        self._open_asked = False  # ask_open is said at most once per call
        self._flow: dict = {}  # the script's flow flags (FLOW_FLAGS)
        self._min_shared = 1  # shared content words a Q&A match needs
        self._tenant: str | None = None  # the tenant sub-flow: obtain | owner_name | owner_phone | owner_phone_confirm
        self._obtain_asked = False  # "can you get the owner's permission?" was asked (once)
        self._owner_dq: rules.GateResult | None = None  # the ownership disqualification the owner questions follow
        self._owner_phone: str | None = None  # a number heard, waiting to be confirmed
        self._owner_phone_tries = 0
        self._owner_unclear = 0
        self._major = 1
        self._v2 = False  # the script is version 2.x: the hook replaces the consent and the open question, the pitch carries the first question
        self._pitched = False  # v2: pitch_visit has been said (or its job done)
        self._pitch_lead: list[Utterance] | None = None  # v2: the pitch, said in front of the first question
        self._scan, self._ordered, self._loop, self._pitch_open = list(SCAN), False, False, False
        self._later_pending = self._later_asked = False  # "can I call you some time later?" asked after a second not-interested (once), and waiting for the answer
        self.live_transfer = False  # a real transfer to a person exists (LIVE_TRANSFER): until then a "handover" is an expert callback, never a hang-up
        self.assist = None  # Samvaad-led mode: (text, stage) -> an Interpretation for a remark the rules and the language model left as OTHER, or None
        self.decider = None  # Samvaad-led mode: reply -> the chooser's reading of the controller's candidates (or None); the controller applies it within its guardrails
        self.decide_threshold = 0.7  # the chooser's top score needed to replace the controller's question
        self._turn_prev = "identity"
        self._unsure, self._clarified = None, set()  # Samvaad's last "not sure" reading, and the topics already asked about (once each)
        self._refusal_offered, self._wrong_signals, self._turn_text = False, 0, ""  # a clear no: the callback is offered once; "wrong number" said so far
        self._concern_now: tuple[str, int] | None = None  # (concern topic, how many times) when this turn's reply is a concern's reply
        self._deep_said: set[str] = set()  # concern topics whose deeper reply was already said (chosen as the first reply)
        self._pitch_part = 1  # (pitch_two_turns) which part of the pitch is being said
        self._house_pending = self._meter_only = False  # the ownership answer named only the meter (the house is left) or only the house (the meter is left)
        self._close_offer_pending = False  # an expert-call offer made in the questions loop, waiting for the answer
        self._ladder: dict[str, int] = {}  # (concern_ladder) how many times each concern topic has come up in this call
        self._price_asks, self._price_step, self._price_bill_pending = 0, None, False  # (price_ladder) cost asks so far, the offer waiting for a reply, the bill asked for the size  # (start() takes the script's own order)
        self._after_key: str | None = None  # v2: the topic the next question follows ("pitch" right after the pitch)
        self._ctx_mood: str | None = None  # v2: after_<topic> / return, tried for the question being built
        self._motive: str | None = None  # v2: why they enquired (a key of _MOTIVES), from the hook answer
        self._offer_cb: tuple[datetime, str] | None = None  # v2: "shall I call at 6 this evening?" waits for a yes, a no or another time
        self._go_ahead_said = False  # a yes to "any questions?" was answered with "go ahead" (once)
        self._returning = False  # v2: a detour (answer, rebuttal, feedback) was just handled: the pending question comes back in its "return" wording
        self._family_enquirer = False  # v2: someone in the family made the enquiry
        self._enquiry_pending = False  # v2: "you did enquire, didn't you?" was asked after a no at the hook
        self._continue_pending = False  # v2: "shall I ask two or three things?" was asked after "not now" at the hook
        self._skip_pitch = False  # a hurry: no pitch, straight to the permission
        self._offer_pending = False  # "shall we go on and you tell me later?" was offered during a hold
        self._waived: set[str] = set()  # stages put aside during a hold: not asked until the re-ask before the summary
        self._pending: list[str] = []  # ... and the order they will be asked again
        self._reask: str | None = None  # the pending stage asked again right now
        self._dont_know: dict[str, int] = {}  # "I don't know" answers per stage (not attempts)
        self._skipped: set[str] = set()  # stages given up on after "I don't know"
        self._sop = False
        self._competitor_pending = False  # already installed: "which company?" was asked
        self._repeat_turn = False
        self._q_run: tuple[str | None, int] = (None, 0)  # the pending question the last bot turns ended with, and for how many turns in a row
        self._explained: set[str] = set()  # stages whose question was re-explained in plainer words once
        self._slot_offers = 0  # slot offers made without a booking (after two the customer is asked for any date and time instead)
        self._free_slot = False  # "आप कोई भी date और time बता दीजिए" was asked: the next reply is taken as it is
        self._area_help = False  # the roof size was just asked in its simpler "bigger than 250 sq ft?" form: a yes or a no is the answer
        self._area_guess: int | None = None  # the roof size taken from that yes / no (not measured)

    @property
    def now(self) -> datetime:
        return self._now_fn() if self._now_fn else datetime.now(days.IST)

    @property
    def today(self) -> date:
        if self._today:
            return self._today
        return self.now.date() if self._now_fn else days.ist_date(self.record.started_at)

    # ------------------------------------------------------------ public

    def start(self) -> Reply:
        self.record.stage = "identity"
        self._stamp_script()
        info = getattr(self.lines, "script", None)
        self._flow = dict(getattr(self.lines, "flow", None) or {}) if not flow_problems(getattr(self.lines, "flow", None) or {}) else {}
        if "ack_rate" in self._flow:
            self.ack_rate = float(self._flow["ack_rate"])
        has_line = getattr(self.lines, "has_line", None)
        for flag, needed in REQUIRED_LINES.items():  # a flag whose lines the script lacks is left off, not a crash in the middle of a call
            if self._flow.get(flag) and has_line is not None and not all(has_line(i) for i in needed):
                self._flow.pop(flag)
        self._scan = [*(x for x in SCAN[:3] if x not in self._flow.get("order", ())), *(self._flow.get("order") or SCAN[3:])]  # (the greeting stages always come first)  # an ordered script is asked strictly in that order (no topic-following)
        self._ordered = "order" in self._flow
        self._sop = "meter_present" in (self._flow.get("order") or ())
        if self._sop:
            self.ack_rate = min(self.ack_rate, 0.2)  # fewer fillers in the SOP flow  # the SOP-aligned flow: the govt-meter gate, a type-only roof question, simpler re-asks for what they do not know
        self._loop = bool(self._flow.get("questions_loop"))
        self._min_shared = 2 if self._flow.get("bank_two_words") else 1
        self._major = semver_major(info["version"]) if info else 1  # which script's rebuttals and answers apply (the banks are versioned)
        self._v2 = self._major >= 2
        hour = self.now.hour  # the salutation follows the clock (IST): morning before 12, afternoon before 17, else evening; a script without that mood on the line says its normal one
        mood = next((m for m in ("morning" if hour < 12 else "afternoon" if hour < 17 else "evening",) if self._script_has_mood("greet_identity", m)), "normal")
        return self._lock(Reply([self._u("greet_identity", mood)]))  # live: it has the name

    # ------------------------------------------------------------ script v2: the hook

    def _pitch_utt(self) -> Utterance:
        mood = "brisk" if self._brisk else "after_family" if self._family_enquirer else f"motive_{self._motive}" if self._motive else "normal"
        if self._flow.get("pitch_own_turn") and self._ctx_mood in ("return", "repeat") and not self._brisk:
            mood = "normal"  # back to the pitch's check after a detour: its return wording, not the motive one
        if self._pitch_part == 2:
            return self._u("pitch_visit_2", mood if mood == "brisk" and self._script_has_mood("pitch_visit_2", "brisk") else "normal")  # (part 2 of a two-turn pitch: its own wording; return comes from the context)
        return self._u("pitch_visit", mood)

    def _begin_pitch(self) -> None:
        self._pitched = True
        self.record.fields["permission"] = True  # the pitch is a statement now: nothing is asked before the first question
        self._pitch_lead = [self._pitch_utt()]
        self._after_key = "pitch"
        if topics := _MOTIVE_TOPICS.get(self._motive or ""):
            self._topics = set(topics)  # the motive picks the first question

    def _on_hook(self, intent: Intent, interp: Interpretation, text: str) -> Reply | None:
        """The answer to "you asked about solar, didn't you?". Handles what the consent question never had to: "not now", "I didn't ask", an
        enquiry made by someone else, and the reason they enquired (which picks the first question). None = an ordinary yes or fact."""
        t = normalize(text)
        r = self.record
        if _NOT_NOW.search(t) and intent not in (Intent.BUSY, Intent.CALLBACK, Intent.DNC, Intent.WRONG_NUMBER):
            self._turn_excused = True
            self._continue_pending = True
            r.fields["consent"] = True
            seen = r.fields.setdefault("objections", [])
            if "think_later" not in seen:
                seen.append("think_later")
            self._objections["think_later"] = self._objections.get("think_later", 0) + 1
            self._rebuttals += 1
            return Reply([self._u("rebuttal_hook_later"), self._u("ask_continue_ok")])
        if intent in (Intent.ANSWER, Intent.OTHER) and not has_yes_word(text) and (_DID_NOT_ASK.search(t) or yes_no(text) is False):
            self._turn_excused = True
            if not self._enquiry_pending and not r.attempts.get("enquiry_check"):
                r.attempts["enquiry_check"] = 1
                self._enquiry_pending = True
                return Reply([self._u("enquiry_check")])
        said_yes = interp.fields.get("consent") is True
        talks = False
        if intent == Intent.ANSWER and _ENQUIRER_FAMILY.search(t):
            self._family_enquirer = talks = True
            r.fields["spoke_with"] = "family"
        elif intent in (Intent.ANSWER, Intent.OTHER, Intent.QUESTION) and len(substantive_words(text)) >= 3:
            self._motive = next((kind for kind, rx in _MOTIVES if rx.search(t)), None)
            if intent != Intent.QUESTION:
                talks = True
                r.fields["interest_note"] = text.strip(_EDGE_PUNCTUATION)  # what they said, for the expert
        if talks and not said_yes:  # a real reply to the hook with no "haan" in it, and not a no: they are talking about it, so that is a yes
            r.fields["consent"] = True
            self._capture("opening", text, interp)
            return self._advance("opening", "normal")
        return None

    def _timeline_line(self) -> str:
        return "ask_timeline" if self._flow.get("timeline_alone") else "ask_timeline_finance"

    def _timeline_finance_fields(self, text: str) -> dict[str, Any]:
        """The answer to "when are you thinking of it, and do you want EMI information?": a time only from a time phrase, finance only from an
        explicit EMI / loan / subsidy word with its yes or no. A bare "haan" or "nahi" is ambiguous (which of the two?): it sets neither."""
        t = normalize(text)
        fields: dict[str, Any] = {}
        day, _ = parse_day_slot(text, self.today)
        if day is not None and 2 <= (day - self.today).days <= days.MAX_DAYS_AHEAD:
            self._set_visit_day(day)  # "सोमवार को", "3 दिन बाद": that is the day they want the visit, so the offer that follows is for that day
        if _TIME_PHRASE.search(t) or day is not None:
            fields["timeline"] = text.strip(_EDGE_PUNCTUATION)
        if _FINANCE_WORD.search(t):
            fields["loan_interest"] = not _NEGATIVE.search(t)
        if not fields and (yes_no(text) is not None):
            self._flag("timeline_finance_ambiguous")
        return fields

    # ------------------------------------------------------------ the tenant flow (script 4)

    def _mask_last_customer_turn(self, placeholder: str) -> None:
        """What a tenant says about the owner (a name, a number) is operational data: the transcript keeps a placeholder, the value goes to the fields."""
        turn = next((t for t in reversed(self.record.turns) if t.speaker == "customer"), None)
        if turn is not None:
            turn.text, turn.sensitive = placeholder, True

    def _on_tenant(self, text: str) -> Reply:
        r = self.record
        self._turn_excused = True
        state = self._tenant
        yn = yes_no(text)
        found = parse_for_stage("confirm", text)
        if found is not None and found.intent == Intent.DNC:
            self._tenant = None
            return self._end(Outcome.DO_NOT_CALL, "Do Not Call", ["dnc_close"])
        if state == "obtain":
            if yn is True:
                self._tenant = None
                r.fields["noc_ok"] = r.fields["noc_to_obtain"] = True  # not in hand yet: the visit team confirms it
                self._flag("noc_to_obtain")
                return self._advance("noc", "normal")
            if yn is False or self._owner_unclear:
                self._tenant = None
                r.fields["noc_ok"] = False  # the ownership gate follows, and asks for a confirmation
                return self._advance("noc", "normal")
            self._owner_unclear += 1
            return Reply([self._u("ask_can_get_permission")])
        phone = parse_phone(text)
        if state == "owner_name":
            if phone:  # "Suresh Patil, 98765 43210": the number came with the name
                r.fields["owner_name"] = self._owner_name(text)
                return self._read_back(phone)
            if self._declines(text, yn):
                return self._ask_owner_phone()
            r.fields["owner_name"] = self._owner_name(text)
            self._mask_last_customer_turn("[owner name]")
            return self._ask_owner_phone()
        if state == "owner_phone":
            if phone:
                return self._read_back(phone)
            if self._declines(text, yn) or self._owner_phone_tries >= 1:
                return self._finish_tenant()
            self._owner_phone_tries += 1  # not ten digits: one more try
            if yn is True and (go := self._try_line("owner_phone_go_ahead")):
                return Reply([go])  # "हाँ ज़रूर": said yes, the number is next: "जी, बता दीजिए।", not the question again
            return Reply([self._u("ask_owner_phone")])
        if state == "owner_phone_confirm":
            if phone and phone != self._owner_phone:  # a corrected number
                return self._read_back(phone)
            if yn is True:
                r.fields["owner_phone"], self._owner_phone = self._owner_phone, None
                return self._finish_tenant()
            if self._owner_phone_tries >= 1:
                self._owner_phone = None
                return self._finish_tenant()
            self._owner_phone_tries += 1
            self._tenant, self._owner_phone = "owner_phone", None
            return Reply([self._u("ask_owner_phone")])
        return self._finish_tenant()

    @staticmethod
    def _declines(text: str, yn: bool | None) -> bool:
        return yn is False or (bool(re.search(r"\b(nahi|nahin|nhi|mat)\b|नहीं|नही|मत", normalize(text))) and len(text.split()) <= 6)

    @staticmethod
    def _owner_name(text: str) -> str:
        t = re.sub(r"[\d\s\-+()]{8,}", " ", text)  # a number said with the name is not part of it
        t = re.sub(r"(?i)\b(unka|uska|mere|malik|maalik|owner|ka|ki|naam|name|hai|hain|ye|yeh|ji)\b|उनका|उसका|मालिक|का|नाम|है|हैं|जी", " ", t)
        return " ".join(t.split()).strip(" ,.-।?")[:80]

    def _read_back(self, phone: str) -> Reply:
        """The number heard, read back once in two groups of five to be confirmed."""
        self._mask_last_customer_turn("[owner phone]")
        self._tenant, self._owner_phone = "owner_phone_confirm", phone
        spoken = f"{spoken_digits(phone[:5])}, {spoken_digits(phone[5:])}"
        return Reply([self._u("confirm_owner_phone", phone=spoken)])

    def _ask_owner_phone(self) -> Reply:
        self._tenant = "owner_phone"
        return Reply([self._u("ask_owner_phone")])

    def _finish_tenant(self) -> Reply:
        """The tenant's call ends as the ownership gate says; it closes with the owner line when there is something to follow up."""
        r, g = self.record, self._owner_dq
        self._tenant = None
        gave = bool(r.fields.get("owner_name") or r.fields.get("owner_phone"))
        if gave:
            r.fields["owner_referral"] = True
        sub = g.sub_outcome if g else "Non Qualified - No NOC / Roof Ownership Issue"
        return self._end(Outcome.NOT_QUALIFIED, sub, ["owner_referral_close" if gave else "nq_close"])

    def _on_enquiry(self, text: str) -> Reply:
        """After "this number enquired about solar; are you thinking of it for a house?": a yes carries on, a second no ends the call."""
        self._enquiry_pending = False
        self._turn_excused = True
        found = parse_for_stage("consent", text)
        if found is not None and found.intent == Intent.DNC:
            return self._end(Outcome.DO_NOT_CALL, "Do Not Call", ["dnc_close"])
        said = normalize(text)
        if (_STRONG_NO.search(said) or re.search(r"नहीं\s*चाहिए|नहीं\s*करना|इंटरेस्ट\s*नहीं|nahi\s+chahiye|interest\s+nahi", said)) and not re.search(r"\d", text):
            return self._clear_no("opening", text)  # "रखो फोन", "नहीं चाहिए": not "I never enquired": no pitch; a wrong number said before is a wrong-number close, else one callback offer
        if yes_no(text) is False or (found is not None and found.intent == Intent.NOT_INTERESTED):
            if self._wrong_signals:  # "wrong number" was said: the call ends as one
                return self._end(Outcome.WRONG_NUMBER, "Wrong Number", ["enquiry_denied_close"])
            return self._clear_no("opening", text)  # a plain "नहीं" is not interested (one callback offer, then goodbye), not "wrong number"
        self.record.fields["consent"] = True
        return self._advance("opening", "normal")

    def _on_continue_ok(self, text: str) -> Reply:
        """After "shall I ask two or three things?" (the customer said "not now"): yes goes on, no is a callback."""
        self._continue_pending = False
        self._turn_excused = True
        found = parse_for_stage("consent", text)
        if found is not None and found.intent == Intent.DNC:
            return self._end(Outcome.DO_NOT_CALL, "Do Not Call", ["dnc_close"])
        if yes_no(text) is False or (found is not None and found.intent in (Intent.NOT_INTERESTED, Intent.BUSY, Intent.CALLBACK)):
            return self._start_callback({}, busy=False, text=text)
        self._pitched = True  # the rebuttal already said what the visit is
        self._after_key = "pitch"
        return self._advance("opening", "normal")

    def _label(self, reply: "Reply") -> None:
        """What kind of move this reply is and which approved lines could have been said (for the shadow reply chooser; changes nothing)."""
        reply.branch = f"end:{self.record.sub_outcome}" if reply.end_call else branch_of(reply)
        reply.candidates = self.candidate_lines(reply)

    # ------------------------------------------------------------ price ladder (flag price_ladder): a cost question is never dodged twice

    def _is_price_ask(self, intent: Intent, interp: Interpretation, text: str) -> bool:
        """A question about what the solar will cost: its FAQ, or cost words in a question or an objection; or a complaint that it is not being answered once one is open."""
        if self._price_asks and (intent == Intent.COMPLAINT or (intent == Intent.OTHER and interp.sentiment == Sentiment.IRRITATED)):
            return True  # "आप मेरी बात का जवाब नहीं दे रही": the cost they asked for is the unanswered thing
        if intent == Intent.QUESTION and interp.faq_id in PRICE_FAQS:
            return True
        return intent in (Intent.QUESTION, Intent.OBJECTION, Intent.OTHER, Intent.COMPLAINT) and bool(_PRICE_TOPIC.search(normalize(text)))

    def _price_estimate(self) -> Utterance:
        """The size the bill points to and the subsidy ceiling, never a price. Under ₹1,500 (no published example) the size is not said."""
        f = self.record.fields
        bill = f.get("bill_amount")
        if self._flow.get("price_deflect_first"):  # the 6.1.0 order: the size from the bill and no subsidy figure
            if not isinstance(bill, int) or bill < 1500:
                return self._u("price_size_only", "no_kw")
            return self._u("price_size_only", "normal", bill=spoken_amount(bill), kw=hindi_number(3 if bill < 2500 else 4 if bill <= 4000 else 5))
        cap = str(self._flow["subsidy_cap"])
        if not isinstance(bill, int) or bill < 1500:
            return self._u("price_size_estimate", "no_kw", subsidy_cap=cap)
        kw = 3 if bill < 2500 else 4 if bill <= 4000 else 5
        return self._u("price_size_estimate", "normal", bill=spoken_amount(bill), kw=hindi_number(kw), subsidy_cap=cap)

    async def _on_price_ask(self, prev: str, interp: Interpretation, text: str) -> Reply:
        """1st ask: bill unknown, the bill is asked for the size (the answer gets the size and subsidy line); bill known, that line now and the pending question.
        2nd: an expert callback with the quote. 3rd: a call from an expert at a time. After that the callback is arranged. Never the same reply twice."""
        r = self.record
        self._price_asks += 1
        self._turn_excused = True
        n = self._price_asks
        if self._flow.get("price_deflect_first"):
            return self._on_price_ask_deflect_first(prev, n, text)
        if n == 1:
            if "bill_amount" in r.fields:
                reply = self._advance(prev, "normal")
                if not reply.end_call:
                    question = [u for u in reply.utterances if not u.line_id.startswith(("ack_", "say_back_"))][-1:]
                    reply.utterances = [self._price_estimate(), *question]
                return reply
            self._price_bill_pending = True
            r.stage = "bill"
            self._stage_asks["bill"] = self._stage_asks.get("bill", 0) + 1
            return Reply([self._u("price_bridge_ask")])
        if n == 2:
            self._price_step = "quote"
            return Reply([self._u("price_quote_callback")])
        if n == 3:
            self._price_step = "offer"
            return Reply([self._u("price_handover_offer")])
        return self._handover(text)

    def _ladder_topic(self, intent: Intent, interp: Interpretation) -> str | None:
        """The topic of a concern for the ladder: an objection type, a Q&A topic family, a family or hurry remark. Cost has its own ladder, not-interested its offer."""
        if intent == Intent.OBJECTION:
            kind = self._objection_type(intent, interp)
            return kind if kind in ("trust", "think_later", "roof_safety", "maintenance", "monsoon", "competitor") else None
        if intent == Intent.QUESTION and interp.faq_id:
            return LADDER_FAQ_TOPIC.get(interp.faq_id.removeprefix("qa:"))
        return {Intent.ASK_FAMILY: "ask_family", Intent.HURRY: "hurry"}.get(intent)

    def _ladder_reply(self, topic: str, text: str) -> "Reply | None":
        """1st time a concern comes up: None (the usual reply). 2nd: a different, deeper reply (deep_<topic>) and the pending question in its return wording.
        3rd: an expert callback (and after that the callback is simply arranged). A topic with no deep line goes straight from the 1st to the callback."""
        n = self._ladder[topic] = self._ladder.get(topic, 0) + 1
        self._concern_now = (topic, n)
        if n == 1:
            return None
        if n == 2 and topic in self._deep_said:
            return None  # the deeper reply was said first (Samvaad's choice): the usual one now, never the same twice
        deep = f"deep_{topic}"
        if n == 2 and self._script_has(deep):
            self._turn_excused = True
            self._returning = True
            return Reply([self._u(deep), *self._question(self.record.stage)])
        self._flag(f"concern_unresolved:{topic}")
        return self._handover(text)

    def _on_price_ask_deflect_first(self, prev: str, n: int, text: str) -> Reply:
        """The 6.1.0 order. 1st: the quote is in the first visit, then the pending question. 2nd: the size from the bill (asked for, or already known), no subsidy.
        3rd: an expert callback with the quote. After that: the callback is arranged."""
        r = self.record
        if n == 1 or ("bill_amount" in r.fields and n == 2):
            reply = self._advance(prev, "normal")
            line = self._u("price_deflect") if n == 1 else self._price_estimate()
            if not reply.end_call:
                question = [u for u in reply.utterances if not u.line_id.startswith(("ack_", "say_back_"))][-1:]
                if n == 1 and question and question[0].line_id.startswith("ask_bill"):
                    question = []  # the bill is invited by the 2nd ask's factors line: it is not asked as a dodge-and-ask first
                    self._stage_asks["bill"] = max(0, self._stage_asks.get("bill", 0) - 1)
                reply.utterances = [line, *question]
            return reply
        if n == 2:
            self._price_bill_pending = True
            r.stage = "bill"
            self._stage_asks["bill"] = self._stage_asks.get("bill", 0) + 1
            return Reply([self._u("price_factors"), self._u("price_factors_ask")])  # (the factors, then the first-visit estimate and the bill invite: two utterances, never an ack in front)
        if n == 3:
            self._price_step = "quote"
            return Reply([self._u("price_quote_callback")])
        return self._handover(text)

    def _clarify(self, prev: str) -> "Reply | None":
        """Samvaad is not sure what the customer meant: ONE short question built from its top two readings ("आप price के बारे में पूछ रहे हैं या visit के?"), at most once per topic.
        Never on a clear no, abuse, a wrong number, a stop request or a language request (the rules decide those before this point and win), never in the middle of a confirmation,
        tenant flow, hold, callback, close or the pitch. The customer's answer is then read as usual."""
        from voice_agent.train.samvad import CLARIFY_TOPIC

        r, unsure = self.record, self._unsure
        if r.stage in ("close", "callback_time", "ended", "identity", "opening") or self._confirm or self._tenant or r.hold or self._pitch_open or self._cb_pending:
            return None
        labels = [c["label"] for c in unsure.candidates[:2]]
        if len(labels) < 2 or any(label in CLARIFY_NEVER or label not in CLARIFY_TOPIC for label in labels) or labels[0] in self._clarified:
            return None
        self._clarified.add(labels[0])
        self._turn_excused = True
        text = f"माफ़ कीजिए, आप {CLARIFY_TOPIC[labels[0]]} के बारे में पूछ रहे हैं या {CLARIFY_TOPIC[labels[1]]} के?"
        self._flag("clarified:" + labels[0])
        return Reply([Utterance("clarify_two", text, "warm", None)])

    def _refuse_line(self) -> str:
        return "refuse_close" if self._script_has("refuse_close") else "nq_close"  # the polite close for a refusal, where the script has one

    def _clear_no(self, prev: str, text: str) -> Reply:
        """A clear no. A wrong number (said before) is a wrong-number close. Otherwise: no rebuttal, no pitch, no next question: the callback is offered ONCE, and if the
        customer refuses again, a polite goodbye."""
        r = self.record
        if self._wrong_signals and prev in ("identity", "opening", "interest"):
            return self._end(Outcome.WRONG_NUMBER, "Wrong Number", ["wrong_number_close"])
        self._flag("refused_to_talk")
        if self._refusal_offered or r.outcome == Outcome.CALLBACK:
            return self._refused_close()
        self._refusal_offered = True
        self._turn_excused = True
        if self._script_has("offer_callback_later") and (offer := self._try_line("offer_callback_later", "empathetic")):
            self._later_asked = self._later_pending = True
            return Reply([offer])
        return self._start_callback({}, text=text)

    def _refused_close(self) -> Reply:
        """A plain "not interested" (not a request to stop calling): a kind close with no promise about calls. Where the script has the newer closes it is a Future Follow Up in
        90 days (fields.follow_up_on); older scripts end it as "Not Interested"."""
        if self._script_has("ask_competitor") and not self._refusal_offered:  # (a customer who refused the offered callback gets no follow-up)
            self.record.fields["follow_up_on"] = (self.today + timedelta(days=90)).isoformat()
            return self._end(Outcome.CALLBACK, rules.FUTURE_FOLLOW_UP, [self._refuse_line()])
        return self._end(Outcome.NOT_QUALIFIED, "Not Interested", [self._refuse_line()])

    def _break_repeat(self, reply: "Reply", text: str) -> "Reply":
        """The same pending question must not end more than two bot turns in a row (answers to detours keep pushing it back). On the third: a confused customer ("X मतलब?",
        "आपने क्या पूछा?") gets the question once in plainer words; otherwise it is put aside (asked once more before the visit) and the next question is asked."""
        r = self.record
        if self._repeat_turn or not self._script_has("slot_noted"):  # (only the scripts with the newer lines: 10.2.0 and later)
            return reply
        q = next((u for u in reversed(reply.utterances) if u.line_id in _STAGE_OF_LINE), None) if not reply.end_call else None
        if q is None or reply.utterances[-1] is not q:
            self._q_run = (None, 0)
            return reply
        run = self._q_run[1] + 1 if self._q_run[0] == q.line_id else 1
        self._q_run = (q.line_id, run)
        stage = _STAGE_OF_LINE[q.line_id]
        if run < 3 or stage not in self._scan or self._confirm or self._tenant:
            return reply
        lead = [u for u in reply.utterances if u is not q]
        if _CONFUSED.search(normalize(text)) and stage not in self._explained:
            self._explained.add(stage)
            self._ctx_mood = "repeat"  # the plainer wording
            try:
                plain = self._question_line(stage, "normal")
            finally:
                self._ctx_mood = None
            reply.utterances = [*lead, *plain]
            self._q_run = (plain[-1].line_id, 1)
            return reply
        if stage in GUARDED or stage in INFO_STAGES or stage in OPTIONAL_STAGES:
            self._waived.add(stage)  # put aside: asked once more before the visit
            if stage not in self._pending:
                self._pending.append(stage)
            onward = self._advance(stage, "continue")
            if not onward.end_call:
                reply.utterances = [*lead, *(u for u in onward.utterances if not u.line_id.startswith(("ack_", "say_back_")))]
                reply.candidates = onward.candidates or reply.candidates
                self._q_run = (reply.utterances[-1].line_id, 1)
        return reply

    def _unverified(self) -> list[str]:
        """The items the visit must verify: not heard (don't know), estimated, or only tentatively said ("हाँ शायद")."""
        flags = self.record.flags
        return sorted({item for flag, item in UNVERIFIED_FLAGS.items() if flag in flags} | {flag[: -len("_tentative")] for flag in flags if flag.endswith("_tentative")})

    def _ask_any_date_time(self, apology: Utterance | None = None) -> Reply:
        """The slot offer is not working (offered twice, or the customer is annoyed by it): any date and time is asked for, once."""
        self._free_slot, self._asking_day, self._turn_excused = True, False, True
        self.record.stage = "slot"
        return Reply([*([apology] if apology else []), self._u("ask_any_date_time", "empathetic")])

    async def _on_free_slot(self, text: str) -> Reply:
        """The reply to "any date and time?": taken as it is (the words, and the day and time when they can be read). The visit is booked as noted: the team confirms the
        time on WhatsApp. A stop, a no or a callback is handled as anywhere else."""
        r = self.record
        self._free_slot = False
        p = parse_for_stage("preferred_day", text)
        intent = p.intent if p else None
        if intent == Intent.DNC:
            return self._end(Outcome.DO_NOT_CALL, "Do Not Call", ["dnc_close"])
        if intent == Intent.WRONG_NUMBER:
            return self._end(Outcome.WRONG_NUMBER, "Wrong Number", ["wrong_number_close"])
        if intent == Intent.NOT_INTERESTED:
            return self._not_interested("slot")
        if intent in CALLBACK_INTENTS and _CALL_LATER.search(normalize(text)):
            return self._start_callback({}, busy=intent == Intent.BUSY)
        day, slot = parse_day_slot(text, self.today)
        if day is not None and (day - self.today).days >= 1:
            r.fields["preferred_date"] = day.isoformat()
            return self._take_day(day, slot, text)  # a clear date, any distance ahead: with a time it is booked, without one only the time is asked
        return self._note_slot_text(text)

    def _note_slot_text(self, text: str) -> Reply:
        """No bookable time was named: what the customer said is kept as it is (fields.preferred_date_text) and the visit is noted; the team confirms on WhatsApp."""
        r = self.record
        self._asking_day = self._free_slot = False
        said = text.strip(_EDGE_PUNCTUATION)
        if _meaningful(said):
            r.fields["preferred_date_text"] = said[:120]
        r.fields["slot_unconfirmed"] = True  # booked as noted: the team confirms the time on WhatsApp
        self._flag("slot_unconfirmed")
        reply = self._advance("slot", "normal")
        if not reply.end_call and (noted := self._try_line("slot_noted")):
            reply.utterances.insert(0, noted)  # "noted, the team confirms on WhatsApp", then the next question
        return reply

    def _on_competitor(self, text: str) -> Reply:
        """The answer to "which company did you get it from?": kept as fields.competitor unless they would rather not say. Then a polite goodbye, never a pitch."""
        self._competitor_pending = False
        if looks_like_stop_request(text):
            return self._end(Outcome.DO_NOT_CALL, "Do Not Call", ["dnc_close"])
        said = text.strip(_EDGE_PUNCTUATION)
        declined = yes_no(text) is False or parse_global(text) in (Intent.DONT_KNOW, Intent.NOT_INTERESTED) or not _meaningful(said)
        if not declined:
            self.record.fields["competitor"] = said[:80]
        return self._end(Outcome.NOT_QUALIFIED, "Already Installed", ["goodbye"])

    def _on_later(self, text: str) -> Reply:
        """The answer to "can I call you some time later?" after a second not-interested: a yes (or a time) is a callback; anything else is a polite close."""
        self._later_pending = False
        if looks_like_stop_request(text) or _MAT_KIJIYE.search(normalize(text)):
            return self._end(Outcome.DO_NOT_CALL, "Do Not Call", ["dnc_close"])
        if yes_no(text) is True or has_yes_word(text):
            return self._start_callback({}, text=text)
        return self._refused_close()

    def _on_price_offer(self, text: str) -> "Reply | None":
        """The reply to the quote callback offer ("expert से call करवा दूँ?") or the expert-call offer. None = let the turn go through the usual flow (another cost ask climbs the ladder)."""
        step, self._price_step = self._price_step, None
        if step == "quote":
            if yes_no(text) is True and not _PRICE_TOPIC.search(normalize(text)):
                return self._handover(text)
            if yes_no(text) is False and not _PRICE_TOPIC.search(normalize(text)) and self.record.stage == "bill" and self._script_has("slot_noted"):
                self.record.attempts.pop("bill", None)  # "नहीं, visit ही रख दीजिए": the callback is declined; the bill was only offered, it is asked now as a fresh question
                self._stage_asks.pop("bill", None)
                self._turn_excused = True
                return self._advance("bill", "continue")
            return None
        if yes_no(text) is False:
            return None
        return self._handover(text)  # a time, a yes, "abhi": the callback is arranged (no live transfer)

    def _handover(self, text: str | None = None) -> "Reply":
        """The customer needs a person (asked for one, or is fed up). With a live transfer: the handover and the call ends. Without one (the default) that would be
        a lie and a hang-up: the expert is arranged by callback instead, and the call goes on until the customer gives a time or says goodbye."""
        if self.live_transfer:
            return self._end(Outcome.HANDOVER, "Handover", ["handover"], handover=True)
        self._flag("expert_callback")
        self.record.fields["expert_callback"] = True
        reply = self._start_callback({}, text=text)
        self.record.sub_outcome = "Call Back - Expert"
        if not reply.end_call and self.record.stage == "callback_time" and (offer := self._try_line("expert_callback_offer")) and reply.utterances \
                and reply.utterances[-1].line_id == "ask_callback_time":
            reply.utterances[-1] = offer
        return reply

    def _pending_asks(self) -> dict[str, str]:
        """{question line id: stage} for every item still to be asked (read-only): what Samvaad may pick between. Never the pitch."""
        r, f, out = self.record, self.record.fields, {}
        flags = list(r.flags)
        try:
            for stage in self._scan:
                if stage in ("identity", "opening", "interest", "pitch") or self._status(stage) != "ask":  # (the greeting and the pitch are never Samvaad's)
                    continue
                if stage in ("roof_type", "roof_area") and "roof_type" not in f and "roof_area_sqft" not in f:
                    out["ask_roof_combo"] = "roof_type"
                elif stage == "timeline" and self._v2:
                    out[self._timeline_line()] = stage
                elif stage == "name_match" and f.get("meter_status") in ("self", "family"):
                    out["ask_house_name"] = stage
                elif line := QUESTION_LINE.get(stage):
                    out[line] = stage
        finally:
            r.flags[:] = flags
        return out

    def _take_pick(self, reply: "Reply") -> "Reply":
        """Samvaad-led mode: wherever the flow has a choice between approved lines, Samvaad's pick is APPLIED when it clears the threshold and margin (Track B's decide()):
        - the next question: any other pending item (a detour answer, a concern reply or a ladder step is followed by the pending question too);
        - a concern's reply: the usual answer or its deeper one (deep_<topic>), never one already said.
        Below the threshold the script's own reply stands and the reading says why (blocked_by). The hard rules stay above Samvaad: only lines that exist in the script for this
        state; never in the middle of a confirmation, tenant flow, hold, day question or the pitch; a slot in progress stays a slot and the visit is not offered before the gates
        are through; the callback, handover, disqualification, refusal and goodbye lines are never Samvaad's to pick; the booking is never at risk."""
        r = self.record
        if reply.end_call or self._confirm or self._tenant or r.hold or self._asking_day or self._pitch_open or self._cb_pending or not self._v2:
            return reply
        question = next((u.line_id for u in reversed(reply.utterances) if not u.line_id.startswith(("ack_", "say_back_"))), None)
        options = self._pending_asks() if r.stage not in ("close", "callback_time", "ended", "slot") else {}
        can_swap_question = question in options and len(options) >= 2 and options[question] != "slot"
        alternatives = set(options) if can_swap_question else set()
        deep = None
        if self._concern_now and self._concern_now[1] == 1 and self._concern_now[0] not in self._deep_said and self._script_has(f"deep_{self._concern_now[0]}"):
            deep = f"deep_{self._concern_now[0]}"  # the concern's first reply is the usual one; its deeper reply is a choice too
            usual = next((u.line_id for u in reply.utterances if u.line_id != question and not u.line_id.startswith(("ack_", "say_back_", "skip_kind"))), None)
            if usual is not None:
                alternatives |= {deep, usual}
                reply.candidates = list(dict.fromkeys([*reply.candidates, deep]))
        if len(alternatives) < 2:
            if len(reply.candidates) >= 2:  # no real choice here (the close, a callback or ladder rung): Samvaad is asked for the log only
                try:
                    self.decider(reply)
                    self._mark_pick(False, "no_alternative", counted=False)
                except Exception:
                    pass
            return reply
        reading = self.decider(reply)
        if not reading or not reading.get("ranked"):
            return reply
        if reading.get("guess"):
            self._mark_pick(False, "samvad_below_threshold" if reading.get("reason") in (None, "below_threshold", "low_margin", "label_unseen", "no_label") else reading["reason"])
            return reply
        top = reading["ranked"][0]
        tied = {x["id"] for x in reading["ranked"] if x["score"] == top["score"]}
        if top["score"] < self.decide_threshold:
            self._mark_pick(False, "samvad_below_threshold")
            return reply
        default = reply.candidates[0] if reply.candidates else question
        if top["id"] == default or default in tied or top["id"] == question:
            self._mark_pick(False, "same_as_script")
            return reply
        if top["id"] not in alternatives or top["id"] not in reply.candidates:
            self._mark_pick(False, "not_an_alternative_here")
            return reply
        if top["id"] == deep:
            lead = [u for u in reply.utterances if u.line_id.startswith(("ack_", "say_back_", "skip_kind"))]
            tail = [u for u in reply.utterances if u.line_id == question]
            reply.utterances = [*lead, self._u(deep), *tail]
            self._deep_said.add(self._concern_now[0])
            if self._concern_now[0] in self._objections:  # the deeper reply stood in for the usual one: the objection's own count does not move on
                self._objections[self._concern_now[0]] = max(0, self._objections[self._concern_now[0]] - 1)
        else:
            stage = options[top["id"]]
            if stage == "slot" and not self._gates_passed():
                self._mark_pick(False, "gates_not_passed")  # the visit is never offered before everything it needs is settled
                return reply
            if not self._turn_excused:  # the controller's question is not asked after all: it does not count as heard
                for key in (("roof_type", "roof_area") if question == "ask_roof_combo" else (r.stage,)):
                    if self._stage_asks.get(key, 0) > 0:
                        self._stage_asks[key] -= 1
            asked = self._ask_stage(stage, self._turn_prev, "normal")
            lead = []
            for u in reply.utterances:
                if u.line_id == question:
                    break
                lead.append(u)
            reply.utterances = [*lead, *asked.utterances]
        reply.decided_by = "samvad"
        self._label(reply)
        self._mark_pick(True, None)
        return reply

    def _mark_pick(self, applied: bool, blocked_by: str | None, counted: bool = True) -> None:
        """On the customer turn's chooser reading: was Samvaad's pick applied, and if not, which guardrail or rule held it back (for the console). A turn with a real choice counts
        toward the call's share of decisions Samvaad made (record.samvad)."""
        turn = next((t for t in reversed(self.record.turns) if t.speaker == "customer"), None)
        if turn is not None and isinstance(turn.chooser, dict):
            turn.chooser["applied"], turn.chooser["blocked_by"] = applied, blocked_by
        if counted:
            stats = self.record.samvad or {"choices": 0, "applied": 0}
            stats["choices"] += 1
            stats["applied"] += 1 if applied else 0
            stats["share"] = round(stats["applied"] / stats["choices"], 3)
            self.record.samvad = stats

    def candidate_lines(self, reply: "Reply | None" = None) -> list[str]:
        """Approved line ids the controller could say at this point, most likely first: what `reply` said, then the question of every item still
        pending (in the order the scan would take them), or the closing moves when the call is at the close. Read-only: the call is not changed."""
        r = self.record
        out = [u.line_id for u in (reply.utterances if reply else []) if not u.line_id.startswith(("ack_", "say_back_")) and u.line_id != "bridge"]  # (an echo is not a move)
        if r.stage == "close":
            out += ["any_more_questions", "goodbye"]
        elif r.stage == "callback_time":
            out.append("ask_callback_time")
        elif r.stage != "ended":
            flags = list(r.flags)
            try:
                f = r.fields
                for stage in self._scan:
                    if self._status(stage) != "ask":
                        continue
                    if stage in ("roof_type", "roof_area") and "roof_type" not in f and "roof_area_sqft" not in f:
                        out.append("ask_roof_combo")
                    elif stage == "timeline" and self._v2:
                        out.append(self._timeline_line())
                    elif stage == "name_match" and f.get("meter_status") in ("self", "family"):
                        out.append("ask_house_name")
                    elif stage == "pitch" and self._v2:
                        out.append("pitch_visit")
                    elif line := QUESTION_LINE.get(stage):
                        out.append(line)
            finally:
                r.flags[:] = flags  # (a gate check may flag; looking must not)
        return list(dict.fromkeys(out))

    def _stamp_script(self) -> None:
        """Which script and which banks this call ran on, so versions can be compared on real calls."""
        info = getattr(self.lines, "script", None)
        if info:
            banks = self.objections.bank_hashes() if self.objections else {}
            self.record.script = {"version": info["version"], "hash": info["hash"],
                                  **{f"{k}_hash": v for k, v in banks.items()}}

    @staticmethod
    def _lock(reply: Reply) -> Reply:
        reply.locked = any(is_locked(u.line_id) for u in reply.utterances)
        return reply

    def on_hold_tick(self, level: int) -> Reply | None:
        """The customer has been quiet for a while during a hold. 1 (about 25 s): a light check-in. 2 (about 50 s): offer to go on
        and take the answer later. 3 (about 90 s): offer a callback. Nothing when there is no hold."""
        r = self.record
        if not r.hold:
            return None
        if level <= 1:
            return self._lock(Reply([self._u("hold_checkin")]))
        if level == 2:
            self._offer_pending = True
            return self._lock(Reply([self._u("hold_continue_offer")]))
        r.hold, self._offer_pending = None, False
        return self._lock(self._start_callback({}, busy=False))

    def on_silence(self) -> Reply:
        return self._lock(self._on_silence())

    def _note_slot_pref(self, prev: str, text: str, interp: Interpretation) -> None:
        """A day and a time of day named early ("कल दोपहर का time सही रहेगा") is remembered: at the close it is confirmed, not asked."""
        if prev in ("slot", "close", "callback_time") or self._slot_pref:
            return
        day, slot = parse_day_slot(interp.fields.get("slot_pref") or text, self.today)
        if day is not None and slot and 1 <= (day - self.today).days <= days.MAX_DAYS_AHEAD:
            self._slot_pref = (day, slot)

    def _plausible_question(self, text: str, faq_id: str) -> bool:
        """Does `text` look like a question about this FAQ? A question word or a "?", or (when the library describes the FAQ) a word in common."""
        if looks_like_question(text):
            return True
        index = getattr(self.lines, "faq_index", None)
        description = index().get(faq_id) if index else None
        if description is None:
            return True  # nothing to compare with (a library without descriptions): the interpreter's word stands
        words = {w for w in normalize(text).split() if len(w) >= 3}
        return bool(words & {w for w in normalize(description).split() if len(w) >= 3})

    def _give_up(self, stage: str) -> Reply:
        """Two unclear tries: a kind line, the question is left for the visit (flagged unknown, it never disqualifies), and on."""
        self._waived.add(stage)
        self._flag("pincode_unknown" if stage == "location" and "city" in self.record.fields else self._unknown_flag(stage))
        reply = self._advance(stage, "continue")
        if not reply.end_call and (kind := self._try_line("skip_kind")):
            reply.utterances.insert(0, kind)
        return reply

    def _gates_passed(self) -> bool:
        """Everything the call must settle before the visit is settled, and no gate failed: the lead is qualified, only the slot is open."""
        return self.record.fields.get("permission") is True and all(
            self._status(stage) is None for stage in self._scan[: self._scan.index("slot")])

    def _on_silence(self) -> Reply:
        r = self.record
        if r.stage == "ended":
            return Reply([], end_call=True)
        n = self._bump("silence")
        if n == 1:
            again = [self._u(self._confirm.line)] if self._confirm else \
                [self._u("callback_confirm", when=self._cb_pending[1])] if self._cb_pending else \
                [self._u("ask_preferred_day")] if self._asking_day else self._question(r.stage)
            return Reply([self._u("reprompt"), *again])
        if r.stage == "close" and self._closing:  # the booking / callback stands; just close
            c = self._closing
            return self._end(c.outcome, c.sub, [c.final])
        if n == 2 and not self._noisy_offered:  # the second silence: offer to call back instead of giving up
            offer = self._try_line("silence_callback_offer") or self._try_line("noisy_line_close")
            if offer:
                self._noisy_offered = self._noisy_pending = True
                return Reply([offer])
        # the third: a callback, with everything collected kept. When every gate has passed it is a lead worth a quick call
        return self._end(Outcome.CALLBACK, "Qualified - slot pending" if self._gates_passed() else "No response", ["silence_close"])

    @property
    def current_topic(self) -> str:
        """What the call is about now: the Q&A topic answered on the last turn, else the stage."""
        return self._last_qa if self._qa_turn and self._last_qa else self.record.stage

    async def on_customer(self, text: str) -> Reply:
        self.record.attempts.pop("silence", None)  # they spoke: the silence count starts again
        self._turn_excused = False
        self._repeat_turn = False  # the customer asked to hear the question again: that is not the bot pushing it
        self._side_remark = False
        self._used_llm = False
        self._turn_noise = False
        if turn := next((t for t in reversed(self.record.turns) if t.speaker == "customer"), None):
            turn.stage, turn.topic = self.record.stage, self.current_topic  # the context this was said in, for training
        self._qa_now = False
        self._returning = False
        self._turn_prev = self.record.stage
        self._turn_text = text
        if _WRONG_SIGNAL.search(normalize(text)):
            self._wrong_signals += 1
        self._concern_now = None
        reply = await self._on_customer(text)
        reply = self._break_repeat(reply, text)
        self._qa_turn = self._qa_now  # kept until the next turn: the topic they were just answered about
        if self._v2:
            reply = cap_turn(reply)
        reply, self._ji_said = guard_ji(reply, self._ji_said)
        self._label(reply)
        if self.decider is not None:
            reply = self._take_pick(reply)
        self._noise_streak = self._noise_streak + 1 if self._turn_noise else 0
        reply.used_llm = self._used_llm
        return self._lock(reply)

    async def _on_customer(self, text: str) -> Reply:
        r = self.record
        if r.stage == "ended":
            return Reply([], end_call=True)
        if r.hold:
            return await self._on_held(text)
        if self._confirm:
            return self._on_confirm(text)
        if self._check:
            return await self._on_check(text)
        if self._cb_pending:
            return self._on_callback_confirm(text)
        if self._later_pending:
            return self._on_later(text)
        if self._competitor_pending:
            return self._on_competitor(text)
        if self._free_slot:
            return await self._on_free_slot(text)
        if self._price_step and not r.hold:
            if (reply := self._on_price_offer(text)) is not None:
                return reply
        if self._noisy_pending:
            return await self._on_noisy(text)
        if self._tenant:
            return self._on_tenant(text)
        if self._enquiry_pending:
            return self._on_enquiry(text)
        if self._continue_pending:
            return self._on_continue_ok(text)
        if self._offer_cb:
            return self._on_offer_cb(text)
        if self._asking_day:
            return await self._on_day(text)
        prev = r.stage
        fields_before = set(r.fields)
        second_noc = prev == "noc" and bool(r.fields.get("property_rented")) and r.fields.get("property_type") in ("apartment", "society") \
            and r.fields.get("noc_ok") is True and "society_noc_ok" not in r.fields
        reasked = prev == self._reask
        if topics := {stage for stage, rx in _TOPIC_WORDS.items() if rx.search(normalize(text))}:
            self._topics = topics  # kept over a turn that is only "haan"
        if prev == "slot" and self._pref_pending:
            self._pref_pending, self._pref_tried = False, True
            if yes_no(text) is True:  # "so tomorrow afternoon, shall I book it?" "haan": booked
                day, slot = self._slot_pref
                r.fields["slot"] = slot
                if day != self.today + timedelta(days=1):
                    self._set_visit_day(day)
                return self._advance("slot", "normal")
        if prev == "slot" and (day_reply := self._slot_day(text)) is not None:
            return day_reply
        # Remember THIS customer turn now: while the interpreter works the session may add a bot turn (the thinking
        # filler), so turns[-1] would no longer be it by the time the interpretation comes back.
        turn = next((t for t in reversed(r.turns) if t.speaker == "customer"), None)
        interp = await self._interpret(text)
        intent = interp.intent
        if turn is not None:
            turn.sentiment = interp.sentiment.value
            turn.intent, turn.source = intent.value, interp.source  # kept for the learning pass after the call
            turn.detected = self._objection_type(intent, interp) or interp.faq_id
        mood = self._mood(interp.sentiment)
        if self._brisk and mood == "normal":
            mood = "brisk"
        self._note_slot_pref(prev, text, interp)

        if intent == Intent.QUESTION and interp.source == "llm" and interp.faq_id and not self._plausible_question(text, interp.faq_id):
            intent, interp = Intent.OTHER, replace(interp, intent=Intent.OTHER, faq_id=None)  # a garbled reply is never a random FAQ
        if prev in (("interest", "opening") if self._v2 else ("interest",)) and intent == Intent.QUESTION and "?" not in text \
                and len(substantive_words(text)) >= 3:
            intent, interp = Intent.OTHER, replace(interp, intent=Intent.OTHER, faq_id=None)  # the reason they gave (to the open question, or v2's hook), not a question to us
        if intent == Intent.DNC and interp.source == "llm" and not looks_like_stop_request(text):
            intent = Intent.OTHER  # "call cut कर दिया भाई" is chatter about the call, not a request to stop calling

        # terminal intents, valid at any stage
        if intent == Intent.DNC:
            return self._end(Outcome.DO_NOT_CALL, "Do Not Call", ["dnc_close"])
        if _REFUSES.search(normalize(text)) and not re.search(r"\d", text) and prev not in ("callback_time", "close"):  # (not has_number: "दो" in "रहने दो" is the number two)
            self._flag("refused_to_talk")  # "बात नहीं करनी", "रहने दो": a polite close, never another question
            return self._refused_close()
        if _STRONG_NO.search(normalize(text)) and not re.search(r"\d", text) and prev not in ("callback_time", "close"):
            return self._clear_no(prev, text)  # "रखो फोन", "मत करो", "परेशान मत करो": no rebuttal, no pitch, no next question
        if prev == "noc" and r.fields.get("property_rented") and "noc_ok" not in r.fields and _ASK_OWNER.search(normalize(text)) and self._flow.get("tenant_flow"):
            r.fields["noc_ok"] = False  # "उनसे पूछना पड़ेगा": not yet. Not a family objection: can they get the owner's permission?
            self._turn_excused = True
            return self._advance(prev, "normal")
        if asks_for_human(text):
            return self._handover(text)
        if (self._flow.get("price_ladder") or self._flow.get("price_deflect_first")) and self._v2 and prev not in ("identity", "opening", "close", "callback_time") \
                and self._is_price_ask(intent, interp, text):
            return await self._on_price_ask(prev, interp, text)
        if prev in ("roof_type", "roof_area", "property", "noc") and "roof_type" not in r.fields and _ROOF_PAKKA_Q.search(normalize(text)) and self._v2:
            r.fields["roof_type"] = "pakki" if self._sop else "rcc"  # "अगर apartment है तो छत पक्की ही होगी ना?": the SOP flow: the team checks at the visit and which kind it is is asked (never filled in as RCC); older scripts say it back as likely
            if not self._sop:
                self._loose.add("roof_type")
            self._turn_excused = True
            reply = self._advance(prev, "normal")
            if (line := self._try_line("answer_roof_pakka")) is not None and not reply.end_call:
                reply.utterances.insert(0, line)
            return reply
        if self._flow.get("concern_ladder") and self._v2 and prev not in ("identity", "opening", "close", "callback_time") \
                and (topic := self._ladder_topic(intent, interp)) and (reply := self._ladder_reply(topic, text)) is not None:
            return reply
        if intent == Intent.LANGUAGE or (language := parse_language(text)):
            language = parse_language(text) or str(interp.fields.get("language") or "english").lower()
            r.fields["language"] = language  # needs another language: one line in English, then a callback from someone who speaks it
            if language == "english":
                return self._end(Outcome.CALLBACK, "Language Issue", ["language_english_close"])
            return self._end(Outcome.CALLBACK, "Language Issue", ["language_other_close"])
        if prev == "identity" and intent != Intent.REPEAT:
            captured = self._capture(prev, text, interp)  # what they volunteer in their very first answer is kept
            if (identity := self._on_identity(intent, interp, text, captured)) is not None:
                return identity  # "wrong number" here means "I am not Pankaj": one more try before it is a wrong number
        if intent == Intent.WRONG_NUMBER:
            return self._end(Outcome.WRONG_NUMBER, "Wrong Number", ["wrong_number_close"])
        if self._v2 and prev == "timeline" and intent == Intent.NOT_INTERESTED and _FINANCE_WORD.search(normalize(text)):
            intent, interp = Intent.ANSWER, replace(interp, intent=Intent.ANSWER)  # "EMI नहीं चाहिए" answers the finance half, it does not refuse solar
        if self._v2 and prev == "opening" and intent == Intent.ASK_FAMILY and _ENQUIRER_FAMILY.search(normalize(text)):
            intent, interp = Intent.ANSWER, replace(interp, intent=Intent.ANSWER)  # "mere bete ne pucha tha": who enquired, not "ask my family"
        if self._v2 and prev == "opening" and (hook := self._on_hook(intent, interp, text)) is not None:
            return hook
        rent_found = False
        if (self._flow.get("rent_check") or self._flow.get("tenant_flow")) and not r.fields.get("property_rented") and "noc_ok" not in r.fields and _RENT.search(normalize(text)) and not _I_AM_THE_OWNER.search(normalize(text)) \
                and prev not in ("identity", "opening", "close", "callback_time"):
            r.fields["property_rented"] = rent_found = True  # a house on rent: ask the owner-permission question, soon, once
            self._topics = {"noc"}
        if intent == Intent.ISSUE and prev != "identity":
            return self._on_issue(prev, text)
        if intent == Intent.REPEAT:  # "kya bola?": say the last question again (no ack, no attempt, no FAQ)
            self._turn_excused = self._repeat_turn = True
            if self._bump(f"repeat_req:{prev}") <= MAX_FREE_REPEATS:
                if offer := self._noise():
                    return offer
                if self._v2:
                    self._ctx_mood = "repeat"  # v2: a question asked to be said again has its plainer "repeat" wording when it has one
                try:
                    return Reply(self._question(prev, entering=prev == "pitch"))
                finally:
                    self._ctx_mood = None
            intent = Intent.OTHER  # keeps asking: from here it counts like any non-answer
        if intent == Intent.FEEDBACK or is_feedback(text):
            return self._on_feedback(prev, text, interp, mood)
        if prev == "callback_time" and intent == Intent.NOT_INTERESTED:
            # they were offered a callback (maybe by a loose reading of "rehne dijiye") and are now plainly refusing
            return self._refused_close()
        if prev == "callback_time" and _STRONG_NO.search(normalize(text)) and not re.search(r"\d", text):
            if self.record.outcome == Outcome.CALLBACK and not self._refusal_offered:  # they asked for the callback and now want to hang up: a warm goodbye, the callback stands
                return self._end(Outcome.CALLBACK, self.record.sub_outcome or "Call Back - Interested", ["callback_close"])
            return self._refused_close()
        if prev == "callback_time":
            callback = parse_callback(text, self.now)
            return self._take_callback(callback, text) if callback else await self._not_a_time(text)
        if prev == "close":
            return self._on_close(intent, interp, text)
        if intent == Intent.ALREADY_INSTALLED:
            if self._script_has("ask_competitor"):
                self._competitor_pending, self._turn_excused = True, True  # one optional question, then the goodbye
                r.outcome, r.sub_outcome = Outcome.NOT_QUALIFIED, "Already Installed"
                return Reply([self._u("ask_competitor")])
            return self._end(Outcome.NOT_QUALIFIED, "Already Installed", ["nq_close"])
        if intent in (Intent.BUSY, Intent.CALLBACK):
            return self._start_callback(interp.fields, busy=intent == Intent.BUSY, text=text)
        pre_merged = 0
        if intent in (Intent.HURRY, Intent.COMPLAINT) or (intent == Intent.OTHER and interp.sentiment == Sentiment.IRRITATED):
            pre_merged = self._capture(prev, text, interp)  # facts inside a complaint or a hurry are kept: it is an answer too
            if pre_merged:
                self._brisk = self._brisk or intent == Intent.HURRY
                intent = Intent.ANSWER
        if intent == Intent.HURRY:
            return self._on_hurry(prev)
        if intent == Intent.COMPLAINT or (intent == Intent.OTHER and interp.sentiment == Sentiment.IRRITATED):
            # "you ask too many questions" with no answer in it: a short apology (once) and the question again, softly. After the
            # third of these a person takes over; an answer inside a complaint is just an answer (below)
            self._complaints += 1
            self._turn_excused = True
            if self._complaints >= MAX_COMPLAINTS:
                return self._handover(text)
            if prev == "slot" and self._script_has("ask_any_date_time"):
                apology = None if self._apologised else self._try_line("apology_short", "empathetic")
                self._apologised = True
                return self._ask_any_date_time(apology)
            if prev not in ("identity", "opening"):
                if is_repetition_annoyance(text) and prev in GUARDED:  # "already बताया": sorry, and on to the next question at once
                    if self._status(prev) == "ask":
                        self._waived.add(prev)
                        self._flag(self._unknown_flag(prev))
                    reply = self._advance(prev, "empathetic")
                    if not reply.end_call and (apology := self._try_line("apology_short", "empathetic")):
                        reply.utterances.insert(0, apology)
                    return reply
                apology = None if self._apologised else self._try_line("apology_short", "empathetic")
                self._apologised = True
                return Reply(([apology] if apology else []) + self._question(prev, "empathetic"))
        if intent == Intent.HOLD:
            if prev not in NOT_HOLDABLE:
                return self._enter_hold(prev)
            intent = Intent.OTHER  # nothing waits on a fact here: the question is simply asked again
        if reasked and intent == Intent.DONT_KNOW:
            self._dont_know[prev] = max(self._dont_know.get(prev, 0), 1)  # asked again already: the second "I don't know" settles it
        if intent == Intent.DONT_KNOW and (dk := self._on_dont_know(prev)) is not None:
            return dk

        fields = interp.fields
        if self._v2 and prev == "timeline" and intent in (Intent.ANSWER, Intent.OTHER):
            fields = self._timeline_finance_fields(text)  # one question, two facts: only what was said, never a guess from a bare "haan"
        if interp.source == "llm" and not has_number(text):
            # the LLM once invented bill_amount=1500 for an answer with no figure; never trust a number nobody said
            fields = {k: v for k, v in fields.items() if k not in NUMERIC_FIELDS}
        merged = pre_merged + self._merge(fields, interp.source)
        merged += self._merge_cross_stage(prev, text)
        merged += self._look_ahead(prev, text)
        if self._area_guess is not None:
            if r.fields.get("roof_area_sqft") == self._area_guess:
                self._flag("roof_area_estimated")  # "बड़ी है" / "छोटी है": at least 250 (or below it) was said, not a size
                if self._area_guess < 250:
                    self._loose.add("roof_area_sqft")  # a small roof ends the call only after it is confirmed
            self._area_guess = None
        if prev == "location" and "discom" not in r.fields:  # an electricity company named at the city question is that
            found = parse_for_stage("discom", text)
            if found is not None and found.intent == Intent.ANSWER and found.fields.get("discom"):
                merged += self._merge(found.fields)
        if prev == "location" and "city" not in r.fields and "pincode" not in r.fields and (known := find_city(text)):
            merged += self._merge({"city": known[1]})  # "Bangalore है, BESCOM discom है": the city as well as the company
        if prev == "property" and "property_type" in r.fields and "property_type" in self._llm_fields and "property_type" not in fields_before \
                and explicit_property(text) is None and _ADDRESS.search(normalize(text)):
            r.fields.pop("property_type")  # "हरिधाम building के लेंटर गली में": where the house is, not what kind: the question is asked again (once), never the society NOC
            self._llm_fields.discard("property_type")
            merged -= 1
        if prev == "meter" and self._ordered and r.fields.get("meter_status") in ("self", "family", "other_name") and "name_match" not in r.fields and not self._house_pending:
            said = normalize(text)
            owner = {"self": "self", "family": "family", "other_name": "other"}[r.fields["meter_status"]]
            names_meter, names_house, both = _NAMES_METER.search(said), _NAMES_HOUSE.search(said), _NAMES_BOTH.search(said)
            if names_house and not names_meter and not both and not r.fields.get("property_rented"):
                r.fields["name_match"] = owner  # "घर मेरे नाम पे है": only the house was named; the meter is what is left
                r.fields.pop("meter_status")
                self._meter_only = True
            elif names_meter and not names_house and not both:
                self._house_pending = True  # "meter मेरे नाम पे है": only the meter was named; the house is what is left
            else:
                r.fields["name_match"] = owner  # "घर और meter किसके नाम पर हैं?" asked both: "मेरे नाम पे" or "दोनों" covers both
        if merged and prev in GUARDED and _TENTATIVE.search(normalize(text)):
            self._flag(f"{prev}_tentative")  # "हाँ शायद": accepted, but the visit verifies it
        if second_noc and "noc_ok" in r.fields:
            r.fields["society_noc_ok"] = bool(r.fields["noc_ok"])  # a tenant in a flat: this answer is the society's permission, the landlord's was yes
            r.fields["noc_ok"] = True
        new_facts = (set(r.fields) - fields_before) & FACT_FIELDS
        merged -= self._distrust(prev, fields_before)
        if rent_found and merged == 0:
            merged = 1  # the rent was something said: not an unclear answer to be asked again
        if new_facts and prev == "opening" and "consent" not in r.fields:
            r.fields["consent"] = True  # they went straight to the substance: that is a yes
        if new_facts and prev == "pitch" and "permission" not in r.fields:
            r.fields["permission"] = True
        if merged == 0 and intent in (Intent.OTHER, Intent.ANSWER) and prev in RAW_FIELD and _meaningful(text) and not (self._v2 and prev == "timeline"):
            key = RAW_FIELD[prev]  # not interpreted: keep the words and flag it
            value = (extract_city(text) if key == "city" else text).strip(_EDGE_PUNCTUATION)
            if _meaningful(value):
                r.fields[key] = value
                self._flag(f"raw_{key}")
                merged = 1
        if prev == "location" and "pincode" in r.fields and "city" not in r.fields:
            city = extract_city(text)  # "मैं Bangalore में रहता हूँ और PIN 560093": the place, not the sentence
            if _meaningful(city):
                r.fields["city"] = city
                self._flag("raw_city")
        if prev == "slot" and r.fields.get("slot_none_suits") and "slot" not in r.fields and mentions_day(text):
            r.fields.pop("slot_none_suits")  # "none of these suits" because of the DAY: ask which day instead of calling back
            return self._ask_day()
        if prev == "meter" and "name_match" not in r.fields and r.fields.get("meter_status") in ("self", "family"):
            owner = house_and_meter_owner(text)  # "ghar aur meter dono mere naam par": already said, don't ask again
            if owner:
                self._merge({"name_match": owner})
        if r.fields.get("name_match") == "other":
            self._flag("meter_other_name")
        if prev == "interest" and intent in (Intent.ANSWER, Intent.OTHER, Intent.QUESTION) and len(substantive_words(text)) >= 3:
            if _BILL_SAVING.search(text):
                self._bill_saving = True  # "mera bill kaise ghate": the main reason, said back once
            if "interested" not in r.fields:
                r.fields["interested"] = True  # they talked about solar: that answers the open question
                merged += 1
            if r.fields.get("interested") is True:
                r.fields["interest_note"] = text.strip(_EDGE_PUNCTUATION)  # what they said, for the expert
        for key in ("consent", "interested", "permission"):  # an explicit "no" to these questions
            if r.fields.get(key) is False:
                r.fields.pop(key)
                return self._start_callback({}, busy=True) if key == "consent" else self._not_interested(prev)

        if r.fields.get("meter_status") == "not_sure" and prev == "meter":
            self._flag("meter_unknown")
        kind = self._objection_type(intent, interp)
        if kind is None and intent == Intent.QUESTION and (concern := CONCERN_FAQ.get(interp.faq_id or "")):
            if self._objections.get(concern, 0) == 0 and self._rebuttals < MAX_REBUTTALS and prev != "close":
                kind = concern  # asked as a question, but it is that concern: its rebuttal, not a counted FAQ
        if kind:
            return self._on_objection(prev, kind, mood)  # a concern is answered; it is never a failed answer
        if intent == Intent.OBJECTION and merged == 0:
            return self._on_generic_concern(prev)

        if reasked:  # a pending item asked again before the summary: one try, then it is left for the visit
            self._reask = None
            if self._status(prev) == "ask":
                self._waived.add(prev)
                self._flag(self._unknown_flag(prev))
                return self._advance(prev, "continue")

        faq: list[Utterance] = []
        if intent == Intent.QUESTION and (interp.faq_id or merged == 0):
            # a "question" that also carried an answer (the LLM tags loosely) needs no "noted" line
            faq = self._answer_question(interp.faq_id, text, limited=True)

        if not faq and intent in (Intent.ANSWER, Intent.OTHER) and prev not in ("close", "interest") and self.objections:
            clauses = [c for c in re.split(r"[।?!.]", text) if c.strip()]
            for clause in clauses if (len(clauses) > 1 or "?" in text) else []:  # a question asked in the same breath as an answer ("haan, par pehle ye batao...")
                if looks_like_question(clause) and (asked := self.objections.match_question(clause, major=self._major, min_shared=self._min_shared)):
                    faq = self._answer_question(f"qa:{asked['answer_id']}", clause.strip(), limited=True)
                    break

        if self._flow.get("note_questions") and merged == 0 and not faq and "?" in text and len(substantive_words(text)) >= 3 \
                and intent in (Intent.ANSWER, Intent.OTHER, Intent.QUESTION) and prev not in ("identity", "opening", "close", "callback_time"):
            faq = self._answer_question(None, text, limited=True)  # nothing matches: noted for the expert, and the call goes on with the pending question
        if merged == 0 and not faq and self._v2 and prev == "timeline":
            return self._advance(prev, "continue")  # asked once and lightly: an unclear or bare yes/no answer is simply let go
        if merged == 0 and not faq and self._unsure is not None and (asked := self._clarify(prev)) is not None:
            return asked
        if merged == 0 and not faq and prev == "pitch" and self._flow.get("pitch_own_turn"):
            return self._advance(prev, "continue")  # the pitch's check: anything that is not a question or a no is let through, never a failed answer to hand over
        if merged == 0 and not faq:  # no usable answer
            # A greeting, filler, short reply or a reply to a line the customer talked over is not a failed answer:
            # say the question again. (Capped, so endless "hmm" cannot loop the call forever.)
            if prev in GUARDED and self._last_bot_interrupted() and self._bump(f"repeat:{prev}") <= 1:
                return self._noise() or Reply(self._question(prev))  # the question was talked over: it is replayed, and that is not a try
            if prev in GUARDED:  # the original plus ONE re-ask (a short reason, other wording); after two unclear tries move on, never disqualify
                self._bump(prev)
                if offer := self._noise():
                    return offer
                if self._bump(f"unclear:{prev}") == 1:
                    self._stage_asks[prev] = self._stage_asks.get(prev, 0) + 1  # the re-ask is the second hearing
                    reason = self._try_line("reask_prefix", "empathetic")
                    return Reply(([reason] if reason else []) + self._question(prev, "empathetic"))
                return self._give_up(prev)
            if (len(substantive_words(text)) <= 2 or self._last_bot_interrupted() or self._side_remark) \
                    and self._bump(f"repeat:{prev}") <= MAX_FREE_REPEATS:
                return self._noise() or Reply(self._question(prev))
            n = self._bump(prev)
            if offer := self._noise():  # the third turn in a row without an answer: offer a callback instead
                return offer
            if n == 1:
                return Reply(self._ack(interp, text) + self._question(prev, "empathetic"))
            if prev in ("identity", "opening"):  # never hand a call over before it has even started
                return self._end(Outcome.CALLBACK, "No response", ["silence_close"])
            if prev not in INFO_STAGES and prev != "roof_area":
                return self._handover(text)
            # info / roof area: given up, move on (roof area is flagged unknown by the rules)
        # acknowledgements: the interpreter's bridge/ack, else what we heard said back (city, bill), else a pooled "achha"
        # on about 60% of answers. When no pooled ack plays, the next question opens with "और..." ("continue" wording).
        pooled_ok = bool(merged) and not faq and intent != Intent.QUESTION and interp.sentiment != Sentiment.IRRITATED
        contextual = self._contextual_ack(prev, fields_before, text) if pooled_ok else []
        usable_llm = bool(self._bridge_text(interp, text, merged, faq) or self._ack(interp, text))  # after the claims filter
        rolled = pooled_ok and not usable_llm and not contextual
        play_pooled = rolled and (self._ack_skipped or self._rng.random() < self.ack_rate)
        reply = self._advance(prev, "continue" if mood == "normal" and rolled and not play_pooled else mood)
        # no cheerful ack in front of "so the bill is under 1500?", the open question, the permission or the close offer
        # (the session drops the ack when a thinking filler already played this turn)
        if not reply.end_call and not self._confirm and r.stage not in NO_ACK_STAGES:
            acks = self._bridge(interp, text, merged, faq, reply) or self._ack(interp, text) or contextual
            hesitant = bool(_NEGATIVE.search(normalize(text)) or _TENTATIVE.search(normalize(text)))
            acks = [a for a in acks if not _UNCERTAIN_ACK.search(a.text) and not (hesitant and a not in contextual)]  # never "अच्छा, शायद"; no cheerful ack after a no or a maybe
            if self._opens_with_opener(reply.utterances):
                acks = []  # the question opens with its own "अच्छा": no second one in front
            bare_yes = bool(normalize(text).split()) and set(normalize(text).split()) <= _BARE_YES_WORDS
            if not acks and play_pooled and not hesitant and not bare_yes and not self._opens_with_opener(reply.utterances):
                partial = r.stage == prev or (prev in ROOF_STAGES and r.stage in ROOF_STAGES)  # a part of the answer: a neutral "जी / अच्छा"
                acks = self._pooled_ack(mood, neutral=partial)  # a varied pre-generated one
            if rolled:
                self._ack_skipped = not acks
            self._acks_said.update(normalize(a.text) for a in acks)  # said now: not again in this call
            reply.utterances = acks + faq + reply.utterances
        elif not reply.end_call and not self._confirm:
            if r.stage in NO_ACK_STAGES:
                self._ack_skipped = False  # a deliberate no-ack turn is not a skipped roll
            reply.utterances = faq + reply.utterances
        if self._bill_saving and not reply.end_call:
            self._bill_saving = False
            if said := self._try_line("say_back_bill_saving"):
                reply.utterances.insert(0, said)
        if interp.sentiment == Sentiment.IRRITATED and merged and not self._apologised and not reply.end_call:
            self._apologised = True  # a complaint with answers in it: the answers are kept, one short apology, and on
            if apology := self._try_line("apology_short", "empathetic"):
                reply.utterances.insert(0, apology)
        return reply

    # ------------------------------------------------------------ flow

    def _advance(self, prev: str, mood: str) -> Reply:
        self._kind_pending = False
        reply = self._advance_scan(prev, mood)
        if self._price_bill_pending and "bill_amount" in self.record.fields and not reply.end_call:
            self._price_bill_pending = False  # the bill they were asked for the size is here: the size and the subsidy, then the next question
            question = [u for u in reply.utterances if not u.line_id.startswith(("ack_", "say_back_"))][-1:]
            reply.utterances = [self._price_estimate(), *question]
        if self._kind_pending and not reply.end_call and (kind := self._try_line("skip_kind")):
            reply.utterances.insert(0, kind)  # a question that was just left for the visit: said kindly, then the next one
        self._kind_pending = False
        if self._pitch_lead:
            lead, self._pitch_lead = self._pitch_lead, None
            if not reply.end_call:
                reply.utterances = [*lead, *reply.utterances]  # v2: the reason for the call, then the first question, in one turn
        return reply

    def _advance_scan(self, prev: str, mood: str) -> Reply:
        r = self.record
        if self._flow.get("tenant_flow") and r.fields.get("property_rented") and r.fields.get("noc_ok") is False and not self._obtain_asked:
            self._obtain_asked = True  # "no" to the owner's permission: can they get it? (once)
            r.fields.pop("noc_ok")
            self._tenant, r.stage = "obtain", "noc"
            self._turn_excused = True
            return Reply([self._u("ask_can_get_permission")])
        if self._pitch_open:  # (pitch_own_turn) the pitch's check is still unanswered: after a detour it is asked again, not the next question
            if self._returning:
                r.stage = "pitch"
                return Reply(self._question("pitch"))
            self._pitch_open = False
            if self._flow.get("pitch_two_turns") and self._pitch_part == 1:  # (pitch_two_turns) part 1 was heard: an ack, then part 2 with the check
                self._pitch_part, self._pitch_open = 2, True
                r.stage = "pitch"
                self._after_key = "pitch"
                return Reply([self._pitch_utt()])  # (no "जी / अच्छा" between the two parts of the pitch)
        if self._v2 and r.fields.get("consent") is True:
            r.fields.setdefault("interested", True)  # the hook was the interest question
        asks: list[str] = []  # required items still to ask: the next one is picked by topic
        for stage in self._scan:
            status = self._status(stage)
            if stage == "pitch" and self._v2 and status == "ask":
                self._begin_pitch()  # not a stage that waits: the pitch goes out with the first question
                if self._flow.get("pitch_own_turn") and not asks:
                    lead, self._pitch_lead, self._after_key = self._pitch_lead, None, "pitch"
                    r.stage, self._pitch_open = "pitch", True  # its own turn, ending with its check: the first question waits for the reply
                    return Reply(lead)
                continue
            if stage == "name_match" and status == "ask" and self._flow.get("house_after_meter"):
                asks.append(stage)  # not left for after the other required items: asked right after the meter that needs it
                continue
            if status is None:
                if not asks and stage in CHECKED and CHECKED[stage] in self._uncertain and (check := self._ask_check(stage)) is not None:
                    return check  # a roof type or size heard alone elsewhere: confirmed now, not skipped silently
                continue
            if isinstance(status, rules.GateResult):
                return self._confirmation_for(stage, status) or self._gate_failed(status)
            if stage in GUARDED and self._stage_asks.get(stage, 0) >= MAX_STAGE_ASKS:
                self._waived.add(stage)  # heard twice and still no answer: it is left for the visit, never a third time
                self._flag(self._unknown_flag(stage))
                self._kind_pending = True
                continue
            if stage in TOPICAL and not self._ordered:
                asks.append(stage)
                continue
            if asks:
                break  # the required items come before name match, finance and the visit
            if stage == "slot" and self._pending:  # right before the summary: what was put aside during a hold, once
                stage = self._pending.pop(0)
                self._waived.discard(stage)
                self._reask = stage
                return self._ask_pending(stage, mood)
            return self._ask_stage(stage, prev, mood)
        if asks:
            if "name_match" in asks and prev == "meter":
                return self._ask_stage("name_match", prev, mood)  # (flag house_after_meter)
            roofing = self._v2 and self._topics & {"roof_type", "roof_pipe", "roof_area"}  # v2: the roof is one topic: its type, pipe and size go together
            related = [stage for stage in asks if stage in self._topics or (stage == "roof_pipe" and "roof_type" in self._topics)
                       or (roofing and stage in ("roof_type", "roof_pipe", "roof_area"))]
            return self._ask_stage((related or asks)[0], prev, mood)
        if "slot" not in r.fields and r.fields.get("slot_none_suits"):
            return self._start_callback({})
        if "slot" not in r.fields and r.fields.get("slot_unconfirmed"):  # no time was settled: the visit is noted and the team confirms it on WhatsApp
            unverified = self._unverified()
            if unverified and self._sop:
                r.fields["unverified"] = unverified
            return self._ask_questions(Outcome.QUALIFIED, "Meeting Scheduled - unverified" if unverified and self._sop else "Meeting Scheduled", "goodbye", lead=[],
                                       closer="close_whatsapp" if self._v2 else "any_questions")
        slot = r.fields["slot"]
        tomorrow = self.today + timedelta(days=1)
        if "visit_date" not in r.fields:
            self._set_visit_day(tomorrow)
        r.fields["slot_label"] = SLOT_LABELS[slot]
        if r.fields["visit_date"] == tomorrow.isoformat():
            recap = self._u(f"close_recap_{slot}", mood)  # tomorrow: the static, pre-generated recap
        else:
            recap = self._u("close_recap_day", mood, day=r.fields["visit_day_label"], slot=days.SLOT_SPOKEN[slot])
        unverified = self._unverified()
        if unverified and self._sop:
            r.fields["unverified"] = unverified  # booked, but these answers were not heard: the visit verifies them
        return self._ask_questions(Outcome.QUALIFIED, "Meeting Scheduled - unverified" if unverified and self._sop else "Meeting Scheduled", "goodbye", lead=[recap],
                                   closer="close_whatsapp" if self._v2 else "any_questions")

    def _ask_stage(self, stage: str, prev: str, mood: str) -> Reply:
        """v2: the question is worded to follow what was just said (its after_<topic> variant) unless it is a re-ask or a hurry."""
        key = self._after_key or ("timeline" if prev == "timeline" and self._flow.get("timeline_alone") else AFTER_KEY.get(prev, prev))
        self._after_key = None
        use = self._v2 and stage != prev and not self._brisk and self._stage_asks.get(stage, 0) == 0
        if self._v2 and self._returning and not self._brisk:
            self._ctx_mood, self._returning = "return", False  # back from a detour: not a re-ask, so the asks are not counted twice
        else:
            self._ctx_mood = f"after_{key}" if use else None
        try:
            return self._ask_stage_inner(stage, prev, mood)
        finally:
            self._ctx_mood = None

    def _ask_stage_inner(self, stage: str, prev: str, mood: str) -> Reply:
        """The question for `stage`: the summary first before the visit offer, "type and size" together when neither is known."""
        r = self.record
        lead: list[Utterance] = []
        if stage == "slot" and stage != prev and not self._summarized and not self._v2:  # "so you have a 3000 bill, a lenter roof...": once (v2: no read-back)
            text = summary_text(r.fields)
            if text and (line := self._try_line("summary_before_slots", summary=text)):
                lead, self._summarized = [line], True
        f = r.fields
        if stage in ("roof_type", "roof_area") and "roof_type" not in f and "roof_area_sqft" not in f and "roof_area" not in self._skipped \
                and not {"roof_type", "roof_area"} & self._waived and not (self._sop and self._stage_asks.get("roof_type", 0) >= 1):
            if combo := self._try_line("ask_roof_combo", mood):
                r.stage = "roof_type"
                if not self._turn_excused:
                    for key in (("roof_type",) if self._sop else ("roof_type", "roof_area")):  # one question for both: heard once for each (the SOP flow's is the type only: the size is asked next)
                        self._stage_asks[key] = self._stage_asks.get(key, 0) + 1
                return Reply([combo])
        r.stage = stage
        if not self._turn_excused:
            self._stage_asks[stage] = self._stage_asks.get(stage, 0) + 1
        return Reply(lead + self._question(stage, mood, entering=stage != prev))

    def _status(self, stage: str) -> "None | str | rules.GateResult":
        """None = satisfied, 'ask' = needs asking, GateResult = failed gate."""
        f, r = self.record.fields, self.record
        if stage in self._waived:
            return None

        def gate(g: rules.GateResult):
            if g.passed is False:
                return g
            if g.flag:
                self._flag(g.flag)
            return None

        def info(filled: bool):
            return None if filled or stage in self._skipped or r.attempts.get(stage, 0) >= 2 else "ask"

        if stage == "identity":
            return None if f.get("identity_ok") is True else "ask"
        if stage == "opening":
            return None if f.get("consent") is True else "ask"
        if stage == "interest":
            return None if f.get("interested") is True or self._v2 else "ask"
        if stage == "pitch":
            if self._v2:
                return None if self._pitched else "ask"
            return None if f.get("permission") is True else "ask"
        if stage == "bill":
            g = rules.check_bill(f)
            return "ask" if g.passed is None else gate(g)
        if stage == "meter_present":
            g = rules.check_meter_present(f)
            return "ask" if g.passed is None else gate(g)
        if stage == "meter":
            g = rules.check_meter(f)
            return "ask" if g.passed is None else gate(g)
        if stage == "roof_type":
            g = rules.check_roof_type(f)
            if g.passed is None:
                return None if g.next_stage == "roof_pipe" else "ask"
            return gate(g)
        if stage == "roof_pipe":
            return "ask" if f.get("roof_type") == "tin_unknown" else None
        if stage == "roof_area":
            if "roof_area_sqft" in f or stage in self._skipped or r.attempts.get(stage, 0) >= 2:
                return gate(rules.check_roof_area(f))
            return "ask"
        if stage == "property":
            g = rules.check_property(f)
            if g.passed is None:
                return None if g.next_stage == "noc" else "ask"
            return gate(g)
        if stage == "noc":
            if f.get("property_rented") and f.get("property_type") in ("apartment", "society") and f.get("noc_ok") is True and "society_noc_ok" not in f:
                return "ask"  # a tenant in a flat: the landlord's permission was asked first, the society's is next
            return "ask" if (f.get("property_type") in ("apartment", "society") or f.get("property_rented")) and "noc_ok" not in f else None
        if stage == "name_match" and f.get("property_rented"):
            return None  # a tenant's meter is the landlord's: the owner's permission is what is asked, not whose name the house is in
        if stage == "name_match":  # needed for the SOP only when the meter is in someone else's name (or the answer named only the meter: then the house is what is left)
            if self._house_pending:
                return info("name_match" in f)
            return info("name_match" in f) if f.get("meter_status") in ("family", "other_name") else None
        if stage == "location":
            return info("pincode" in f or "city" in f)
        if self._v2 and stage == "finance":
            return None  # v2 asks timeline and finance in ONE turn, at the timeline stage
        if self._v2 and stage == "timeline":  # once, lightly, after the location; skipped when both were volunteered and in a hurry
            if self._returning and r.stage == "timeline" and "timeline" not in f and not self._brisk:
                return "ask"  # a question was answered in the middle of it: it is asked again, not counted as asked
            both = "timeline" in f and ("loan_interest" in f or "subsidy_interest" in f)
            return None if both or self._brisk or r.attempts.get(stage, 0) >= 1 or self._stage_asks.get(stage, 0) >= 1 else "ask"
        if stage == "finance":  # only for a customer who raised price or budget
            return info("loan_interest" in f or "subsidy_interest" in f) if "price" in f.get("objections", []) else None
        # discom and timeline are never asked: they are kept when volunteered
        if stage == "slot":
            return None if "slot" in f or f.get("slot_none_suits") or f.get("slot_unconfirmed") else "ask"
        return None

    def _confirmation_for(self, stage: str, g: rules.GateResult) -> Reply | None:
        """Ask "so that is really the case?" instead of ending the call, when only the LLM said so."""
        entry = CONFIRM.get(g.sub_outcome or "")
        if entry is None:
            return None
        line, names, stage = entry
        if self._flow.get("tenant_flow") and g.sub_outcome in ALWAYS_CONFIRM and self.record.fields.get("property_rented") and "noc_ok" in names \
                and self.record.fields.get("society_noc_ok") is not False:
            line = "confirm_no_permission"  # a tenant is asked about the owner, not about a society NOC
        # the gate may fail in an earlier scan stage than the question the customer answers
        f = self.record.fields
        deciding = [n for n in names if n in f]
        if "bill_amount" in deciding:
            deciding = ["bill_amount"]
        said = next((t.text for t in reversed(self.record.turns) if t.speaker == "customer"), "")
        always = g.sub_outcome in ALWAYS_CONFIRM or (g.sub_outcome == "Non Qualified - Bill Amount Insufficient" and deciding == ["bill_over_1500"]
                                                     and len(said.split()) > 3)  # a bare "nahi" is the answer; a longer reply that only contains a no ("...nahi aa raha hu") is confirmed
        if not deciding or (not always and not all(n in self._llm_fields or n in self._loose for n in deciding)):
            return None  # a clear answer to its own question decided it: no need to ask (ownership is always asked: a wrong "no" ends the call)
        self._confirm = _Confirm(g, stage, line, deciding)
        self.record.stage = stage
        return Reply([self._u(line)])

    def _on_confirm(self, text: str) -> Reply:
        """The customer's reply to a confirmation. Parsers only (no LLM): a yes ends the call as the gate says;
        a no or a correction clears the guess and asks the gate question again. Never counts as a failed attempt."""
        c, r = self._confirm, self.record
        assert c is not None
        p = parse_for_stage("confirm", text)
        intent = p.intent if p else None
        if intent == Intent.DNC:
            self._confirm = None
            return self._end(Outcome.DO_NOT_CALL, "Do Not Call", ["dnc_close"])
        if intent == Intent.WRONG_NUMBER:
            self._confirm = None
            return self._end(Outcome.WRONG_NUMBER, "Wrong Number", ["wrong_number_close"])
        if intent in CALLBACK_INTENTS:
            self._confirm = None
            return self._start_callback({}, busy=intent == Intent.BUSY)
        if intent == Intent.NOT_INTERESTED:
            self._confirm = None
            return self._not_interested(c.stage)
        if intent == Intent.REPEAT:
            return Reply([self._u(c.line)])
        if intent == Intent.QUESTION:  # "are you a robot?": answer, then ask the confirmation again
            return Reply([*self._answer_question(p.faq_id, text, limited=True), self._u(c.line)])
        answer = p.fields.get("confirm") if p and intent == Intent.ANSWER else None
        # a correction in the customer's own words; bare yes/no words are the answer to the confirmation, not a correction
        corrected = parse_for_stage(c.stage, strip_yes_no(text))
        fixed = corrected.fields if corrected and corrected.intent == Intent.ANSWER else {}
        if answer is True and not fixed:
            self._confirm = None
            return self._gate_failed(c.gate)
        if answer is None and not fixed and self._bump(f"confirm:{c.stage}") == 1:
            return Reply([self._u(c.line)])  # unclear: ask once more
        self._confirm = None  # no, a correction, or still unclear: never disqualify on a guess
        for name in c.fields:
            r.fields.pop(name, None)
            self._llm_fields.discard(name)
        if fixed:
            self._merge(fixed)
        return self._advance(c.stage, "normal")

    def _gate_failed(self, g: rules.GateResult) -> Reply:
        if g.sub_outcome == rules.FUTURE_FOLLOW_UP:
            return self._ask_questions(Outcome.CALLBACK, g.sub_outcome, "meter_pending_close" if self._script_has("meter_pending_close") else "callback_close")
        if g.sub_outcome == rules.ROUTED:
            return self._ask_questions(Outcome.CALLBACK, g.sub_outcome, "routed_close")
        if self._flow.get("tenant_flow") and self.record.fields.get("property_rented") and g.sub_outcome in ALWAYS_CONFIRM and self._tenant is None \
                and self._owner_dq is None and self.record.fields.get("noc_ok") is False:
            self._owner_dq, self._tenant = g, "owner_name"  # confirmed: before the call ends, the owner's name and number (once each; they may decline)
            self.record.stage = "noc"
            self._turn_excused = True
            return Reply([self._u("ask_owner_name")])
        reason = NQ_REASON.get(g.sub_outcome or "")
        lines = [reason] if reason and (self._script_has(reason) if reason in NEW_NQ_REASONS else self._try_line(reason)) else []
        return self._end(Outcome.NOT_QUALIFIED, g.sub_outcome, [*lines, "nq_close"])

    def _ask_questions(self, outcome: Outcome, sub: str, final: str, lead: list[Utterance] | None = None, closer: str = "any_questions") -> Reply:
        """Before closing (a booking, or a callback that is not a busy caller's): any questions?"""
        r = self.record
        r.outcome, r.sub_outcome, r.stage = outcome, sub, "close"
        self._closing = _Closing(outcome, sub, final)
        return Reply([*(lead or []), self._try_line(closer) or self._u("any_questions")])  # v2: close_whatsapp asks "any questions?" itself

    def _close_prompt(self) -> str:
        return "any_more_questions" if self.record.attempts.get("close_q", 0) else "any_questions"

    def _close_offer_answer(self, c: "_Closing", text: str) -> "Reply | None":
        """The reply to an expert-call offer made in the questions loop: a yes (or a time) is noted for the expert (the booking stands), and the call closes warmly."""
        self._close_offer_pending = False
        if yes_no(text) is False or self._is_price_ask(Intent.OTHER, Interpretation(Intent.OTHER, {}), text):
            return None
        self.record.fields["expert_callback"] = True
        self.record.fields["expert_call_when"] = text.strip(_EDGE_PUNCTUATION)
        self._flag("expert_callback")
        return self._end(c.outcome, c.sub, [c.final])

    def _close_ladder_line(self, c: "_Closing", seq: list[str], n: int) -> "Reply":
        """The n-th ask at the close, in the ladder's order: a statement then "और कुछ पूछना है?", or an expert-call offer; after the last rung the call closes warmly.
        The booking stands whatever is asked: nothing here starts a callback."""
        if n > len(seq):
            return self._end(c.outcome, c.sub, [c.final])
        rung = seq[n - 1]
        if rung == "size":
            line = self._price_estimate()
        else:
            line = self._try_line(rung) or self._try_line("expert_callback_offer")
        if line is None:
            return self._end(c.outcome, c.sub, [c.final])
        if rung in ("price_quote_callback", "price_handover_offer", "expert_callback_offer"):
            self._close_offer_pending = True
            return Reply([line])
        return Reply([line, self._u(self._close_prompt())])

    def _on_close(self, intent: Intent, interp: Interpretation, text: str) -> Reply:
        c = self._closing or _Closing(Outcome.QUALIFIED, "Meeting Scheduled", "goodbye")
        if self._close_offer_pending and (reply := self._close_offer_answer(c, text)) is not None:
            return reply
        mode = "deflect" if self._flow.get("price_deflect_first") else "ladder" if self._flow.get("price_ladder") else None
        if mode and self._is_price_ask(intent, interp, text):  # the cost ladders run in the questions loop too: never the same reply twice
            self._price_asks += 1
            seq = ["price_deflect", "size", "price_quote_callback", "price_handover_offer", "expert_callback_offer"] if mode == "deflect" \
                else ["size", "price_quote_callback", "price_handover_offer", "expert_callback_offer"]
            if mode == "ladder" and self._price_asks == 1 and "bill_amount" not in self.record.fields:
                seq[0] = "price_bridge_ask"
            return self._close_ladder_line(c, seq, self._price_asks)
        if self._flow.get("concern_ladder") and (topic := self._ladder_topic(intent, interp)):
            n = self._ladder[topic] = self._ladder.get(topic, 0) + 1
            if n >= 2:  # 1st: the usual reply (below). 2nd: the deeper one, or the expert-call offer. 3rd: a warm close (the booking stands)
                if n == 2 and self._script_has(f"deep_{topic}"):
                    return Reply([self._u(f"deep_{topic}"), self._u(self._close_prompt())])
                return self._close_ladder_line(c, ["expert_callback_offer"], 1) if n == 2 else self._end(c.outcome, c.sub, [c.final])
        if intent == Intent.OBJECTION and (kind := self._objection_type(intent, interp)) in FAQ_FOR_CONCERN:
            intent, interp = Intent.QUESTION, Interpretation(Intent.QUESTION, {}, faq_id=FAQ_FOR_CONCERN[kind], source=interp.source)
        if intent == Intent.OBJECTION and (kind := self._objection_type(intent, interp)) and self._rebuttals < MAX_REBUTTALS:
            seen = self.record.fields.setdefault("objections", [])  # a concern at the close is answered like a question
            if kind not in seen:
                seen.append(kind)
            self._rebuttals += 1
            line = self._rebuttal_line(kind)
            if not self._loop and self._bump("close_q") >= MAX_CLOSE_QUESTIONS:
                end = self._end(c.outcome, c.sub, [c.final])
                cap = self._try_line("questions_cap_close")
                end.utterances = [line, *([cap] if cap else []), *end.utterances]
                return end
            return Reply([line, self._u("any_more_questions")])
        if intent != Intent.QUESTION and yes_no(text) is True and not _ACK_ONLY.search(normalize(text)) and len(text.split()) <= 4 and (self._loop and not _THAT_IS_ALL.search(normalize(text)) and self._bump("bare_yes") <= MAX_BARE_YES or not self._loop and not self._go_ahead_said):
            self._go_ahead_said = True  # "कुछ पूछना है?" "जी हाँ": yes, I have a question: say go ahead, do not say goodbye (the loop: each time, a few times at most)
            line = (self._try_line("invite_question") if self._loop else None) or self._try_line("close_go_ahead") or self._u("any_more_questions")
            return Reply([line])
        if intent != Intent.QUESTION:  # "nahi", "bas", "that's all", or anything that is not a question
            return self._end(c.outcome, c.sub, [c.final])
        lines = self._answer_question(interp.faq_id, text, limited=False)
        if interp.faq_id == ARE_YOU_AI:  # "are you a robot?" is not one of their questions
            return Reply(lines + [self._u(self._close_prompt())])
        if not self._loop and self._bump("close_q") >= MAX_CLOSE_QUESTIONS:
            end = self._end(c.outcome, c.sub, [c.final])
            cap = self._try_line("questions_cap_close")
            end.utterances = lines + ([cap] if cap else []) + end.utterances  # a polite line first, then the close
            return end
        if self._loop:
            self._bump("close_q")  # (the capped close counted it above)
        return Reply(lines + [self._u("any_more_questions")])

    def _script_has_mood(self, line_id: str, mood: str) -> bool:
        has = getattr(self.lines, "has_mood", None)
        return bool(has is not None and has(line_id, mood))

    def _script_has(self, line_id: str) -> bool:
        """The script really has this line (a library that cannot say, such as a test double, is taken as not having it): for behaviour that exists only where the content does."""
        has = getattr(self.lines, "has_line", None)
        return bool(has is not None and has(line_id))

    def _try_line(self, line_id: str, mood: str = "normal", **values: Any) -> Utterance | None:
        """A line that may not be in the library yet (rollout): None instead of an error."""
        try:
            return self._u(line_id, mood, **values)
        except KeyError:
            return None

    def _allowed_callback(self, callback: CallbackTime) -> tuple[datetime, str] | None:
        """The time we will really call, inside 09:00-20:00 and two weeks (spoken label), or None if too far ahead."""
        now, at = self.now, callback.at
        if (at.date() - now.date()).days > MAX_CALLBACK_DAYS:
            return None
        opens, closes = CALL_WINDOW
        adjusted = at
        if at.time() < opens:
            adjusted = at.replace(hour=opens.hour, minute=0)
        elif at.time() > closes:
            adjusted = at.replace(hour=closes.hour, minute=0)
        if adjusted != at and adjusted < now + timedelta(minutes=30):  # that slot is gone today: tomorrow morning
            adjusted = (at + timedelta(days=1)).replace(hour=opens.hour, minute=0)
        if adjusted == at and callback.relative:
            return at, callback.label
        return adjusted, days.callback_label(adjusted, now)

    def _take_callback(self, callback: CallbackTime, text: str) -> Reply:
        """The customer named a time (or was vague about it). Check it, then confirm it back before closing."""
        r = self.record
        raw = text.strip(_EDGE_PUNCTUATION)
        if callback.vague:
            if self._bump("callback_clarify") == 1 and (line := self._try_line("ask_callback_clarify")):
                return Reply([line])  # "give me a specific day and time, like tomorrow evening?"
            if self.record.attempts["callback_clarify"] == 1:
                return Reply([self._u("ask_callback_time")])  # the clarify line is not in the library yet
            r.fields["callback_time"] = raw
            self._flag("callback_time_vague")
            return self._after_callback_time()
        r.fields["callback_time"] = raw
        allowed = self._allowed_callback(callback)
        if allowed is None:  # beyond two weeks: a follow-up later, with the customer's words kept
            return self._after_callback_time(sub=rules.FUTURE_FOLLOW_UP)
        at, label = allowed
        r.fields["callback_at"], r.fields["callback_label"] = at.isoformat(), label
        confirm = self._try_line("callback_confirm", when=label)
        if confirm is None:  # no confirmation line (yet): close as before
            return self._after_callback_time()
        self._cb_pending = (at, label)
        return Reply([confirm])

    def _on_callback_confirm(self, text: str) -> Reply:
        """"ठीक है, मैं कल शाम पाँच बजे call करती हूँ, ठीक रहेगा?": a yes closes, a different time is confirmed again,
        a plain no asks for the time again."""
        r = self.record
        at, label = self._cb_pending or (None, "")
        p = parse_for_stage("confirm", text)
        intent = p.intent if p else None
        if intent == Intent.DNC:
            self._cb_pending = None
            return self._end(Outcome.DO_NOT_CALL, "Do Not Call", ["dnc_close"])
        if intent == Intent.WRONG_NUMBER:
            self._cb_pending = None
            return self._end(Outcome.WRONG_NUMBER, "Wrong Number", ["wrong_number_close"])
        if intent == Intent.REPEAT:
            return Reply([self._u("callback_confirm", when=label)])
        newer = parse_callback(text, self.now)
        if newer is not None and not newer.vague:
            if (allowed := self._allowed_callback(newer)) is None:
                self._cb_pending = None
                r.fields["callback_time"] = text.strip(_EDGE_PUNCTUATION)
                return self._after_callback_time(sub=rules.FUTURE_FOLLOW_UP)
            if allowed[0] != at:  # a different time: confirm that one
                self._cb_pending = allowed
                r.fields["callback_time"] = text.strip(_EDGE_PUNCTUATION)
                r.fields["callback_at"], r.fields["callback_label"] = allowed[0].isoformat(), allowed[1]
                return Reply([self._u("callback_confirm", when=allowed[1])])
        answer = p.fields.get("confirm") if p and intent == Intent.ANSWER else None
        if answer is False and newer is None:
            self._cb_pending = None
            for key in ("callback_at", "callback_label", "callback_time"):
                r.fields.pop(key, None)
            return Reply([self._u("ask_callback_time")])
        if answer is None and newer is None and self._bump("callback_confirm") == 1:
            return Reply([self._u("callback_confirm", when=label)])  # unclear: ask once more
        self._cb_pending = None  # yes, the same time again, or still unclear: go with it
        return self._after_callback_time()

    async def _not_a_time(self, text: str) -> Reply:
        """A reply to "when should I call?" that is not a time. A bare yes or a filler: ask once more, then close without a
        time. A real sentence is a correction ("no, I said not now about the loan"): back to the stage we were at."""
        r = self.record
        if len(substantive_words(text)) <= 2:
            if self._bump("callback_time") >= 2:
                return self._after_callback_time()
            return Reply([self._u("ask_callback_time")])
        if self._callback_from:
            r.stage, r.outcome, r.sub_outcome = self._callback_from, None, None
            self._skip_questions = False
            return await self._on_customer(text)
        return self._after_callback_time()

    def _after_callback_time(self, sub: str | None = None) -> Reply:
        sub = sub or self.record.sub_outcome or "Call Back - Interested"
        if self._skip_questions:
            return self._end(Outcome.CALLBACK, sub, ["callback_close"])
        return self._ask_questions(Outcome.CALLBACK, sub, "callback_close")

    def _start_callback(self, fields: dict, busy: bool = False, text: str | None = None) -> Reply:
        """Start the callback flow. `text`: what the customer just said; if it already names a time ("kal shaam 5 baje call karna")
        that time is taken and confirmed instead of being asked for again."""
        r = self.record
        self._callback_from = r.stage if r.stage not in ("callback_time", "close", "ended") else None
        r.outcome, r.sub_outcome = Outcome.CALLBACK, "Call Back - Interested"
        self._skip_questions = busy  # someone in a hurry is not asked "any questions?"
        if _valid("callback_time", fields.get("callback_time")):
            r.fields["callback_time"] = fields["callback_time"]
            return self._after_callback_time()
        r.stage = "callback_time"
        if text and (named := parse_callback(text, self.now)) and not named.vague:
            return self._take_callback(named, text)
        if self._v2 and busy and (offer := self._offer_time()) is not None:
            return offer
        return Reply([self._u("ask_callback_time")])

    def _offer_time(self) -> Reply | None:
        """v2: a busy customer is offered a concrete time (6 this evening, else 11 tomorrow morning) instead of being asked for one."""
        if (line := self._try_line("callback_offer_time", when="x")) is None:
            return None
        now = self.now
        at = now.replace(hour=18, minute=0, second=0, microsecond=0) if now.time() < clock_time(16, 30) else \
            (now + timedelta(days=1)).replace(hour=11, minute=0, second=0, microsecond=0)
        allowed = self._allowed_callback(CallbackTime(at=at, label=days.callback_label(at, now)))
        if allowed is None:
            return None
        self._offer_cb = allowed
        return Reply([self._u("callback_offer_time", when=allowed[1])])

    def _on_offer_cb(self, text: str) -> Reply:
        """The answer to "shall I call at 6?": yes closes with that time, another time is confirmed, anything else asks for one."""
        r = self.record
        at, label = self._offer_cb or (None, "")
        self._offer_cb = None
        self._turn_excused = True
        p = parse_for_stage("confirm", text)
        if p is not None and p.intent == Intent.DNC:
            return self._end(Outcome.DO_NOT_CALL, "Do Not Call", ["dnc_close"])
        named = parse_callback(text, self.now)
        if named is not None and not named.vague:
            return self._take_callback(named, text)
        if p is not None and p.intent == Intent.ANSWER and p.fields.get("confirm") is True:
            r.fields["callback_time"] = label
            r.fields["callback_at"], r.fields["callback_label"] = at.isoformat(), label
            return self._after_callback_time()  # the offer was the confirmation: no second "is that right?"
        return Reply([self._u("ask_callback_time")])

    def _not_interested(self, prev: str) -> Reply:
        return self._on_objection(prev, "not_interested", "normal")

    def _capture(self, prev: str, text: str, interp: Interpretation) -> int:
        """Keep what the customer's words (and the interpreter) say about the facts, at any stage; returns how many were new."""
        fields = {k: v for k, v in interp.fields.items() if k not in ("identity_ok", "consent", "interested", "permission")}
        if interp.source == "llm" and not has_number(text):
            fields = {k: v for k, v in fields.items() if k not in NUMERIC_FIELDS}  # never trust a number nobody said
        before = set(self.record.fields)
        merged = self._merge(fields, interp.source)
        merged += self._merge_cross_stage(prev, text) + self._look_ahead(prev, text)
        return merged - self._distrust(prev, before)

    def _distrust(self, prev: str, before: set[str]) -> int:
        """What was heard in this turn that cannot be trusted yet. A lone roof type at the identity or intro stage (before the open question)
        is dropped entirely: it is almost always a garble. A roof type or size heard alone at any other question is kept but must be
        confirmed when its own question comes up. Returns how many captures were dropped."""
        r = self.record
        new = (set(r.fields) - before) & FACT_FIELDS
        if prev in ("identity", "opening") and new == {"roof_type"}:
            r.fields.pop("roof_type", None)
            self._llm_fields.discard("roof_type")
            self._loose.discard("roof_type")
            return 1
        if len(new) == 1 and prev not in ROOF_STAGES and (field := next(iter(new))) in CHECKED.values() and field in self._loose:
            self._uncertain.add(field)
        return 0

    def _ask_check(self, stage: str) -> Reply | None:
        """"आपने बताया छत लेंटर वाली है, सही?" for a roof type or size that was heard alone somewhere else. None if there is no such line."""
        r, field = self.record, CHECKED[stage]
        if field == "roof_type":
            line = self._try_line("confirm_roof_loose", roof=ROOF_WORD.get(r.fields["roof_type"], "टीन की"))
        else:
            line = self._try_line("confirm_area_loose", area=hindi_number(int(r.fields["roof_area_sqft"])))
        if line is None:
            self._uncertain.discard(field)  # no line (yet): the value stands, as before
            return None
        self._check = (stage, field)
        r.stage = stage
        return Reply([line])

    async def _on_check(self, text: str) -> Reply:
        r = self.record
        stage, field = self._check
        self._check = None
        self._uncertain.discard(field)
        parsed = parse_for_stage(stage, text)
        if parsed is not None and parsed.intent == Intent.ANSWER and parsed.fields:
            self._merge(parsed.fields)  # they simply answered the question: a clear answer to its own question
            self._loose.discard(field)
        elif yes_no(text) is True:
            self._loose.discard(field)  # "haan sahi hai": it stands
        else:
            r.fields.pop(field, None)  # a no, or unclear: it was not said: ask the question properly
            self._loose.discard(field)
            self._llm_fields.discard(field)
        return self._advance(stage, "normal")

    def _on_identity(self, intent: Intent, interp: Interpretation, text: str = "", captured: int = 0) -> Reply | None:
        """"Is that Pankaj?": yes, "boliye" or "who is this?" go on to the intro. A no (or "wrong number") gets one more try. Facts
        volunteered in the answer are already kept (`captured`), and a hold or a hurry here just means yes."""
        if self._who:
            return self._on_other_person(intent, interp, text)
        if intent in (Intent.BUSY, Intent.CALLBACK):
            return self._start_callback(interp.fields, busy=intent == Intent.BUSY, text=text)
        if self._side_remark:
            return Reply(self._question("identity"))  # an exclamation is not an answer: "is that Pankaj?" again
        if interp.fields.get("spoke_with") == "other":  # "mere se baat ho sakti hai", "main unka bhai hoon": willing, so go on with them
            self.record.fields.update(identity_ok=True, spoke_with="other")
            if line := self._try_line("identity_other_ok"):
                self.record.stage = "opening"  # the line asks the consent question itself
                return Reply([line])
            return self._advance("identity", "normal")
        if intent == Intent.HOLD:
            self.record.fields["identity_ok"] = True
            return self._enter_hold("identity")
        if intent == Intent.HURRY:
            self._brisk = True
            self.record.fields["identity_ok"] = True
            return self._advance("identity", "brisk")
        if intent not in (Intent.ANSWER, Intent.OTHER, Intent.QUESTION, Intent.WRONG_NUMBER, Intent.CONFUSED):
            return None  # a refusal, "already installed"...: the usual handling
        if intent == Intent.WRONG_NUMBER or interp.fields.get("identity_ok") is False:
            self._who = "asked_who"  # not them: no hang-up, ask who is speaking ("कोई बात नहीं जी, आप कौन बोल रहे हैं?")
            return Reply([self._try_line("ask_who_speaking") or self._u("identity_again")])
        if (intent == Intent.OTHER and not has_yes_word(text) and not is_pickup(text) and not _SELF_WORDS & set(normalize(text).split())
                and len(substantive_words(text)) >= 3 and not self._identity_retry and not captured):
            self._identity_retry = True  # neither a yes, a no, a name nor a greeting: ask "is that Pankaj?" once more, then go on
            return Reply([self._u("identity_again")])
        self.record.fields["identity_ok"] = True
        return self._advance("identity", "normal")

    def _on_other_person(self, intent: Intent, interp: Interpretation, text: str) -> Reply:
        """Someone other than the lead is on the line. Who is it (their name is kept), are they interested in solar for the house (then the
        call goes on with them), or is it a callback for the lead. Only an explicit wrong number, or a no to the interest, ends the call."""
        r = self.record
        if intent in (Intent.BUSY, Intent.CALLBACK):  # "Rahul unka bhai hai, baad mein call karo": a callback, with the time if they gave it
            r.fields["spoke_with"] = "other"
            self._who = None
            return self._start_callback(interp.fields, busy=intent == Intent.BUSY, text=text)
        refuses = intent in (Intent.WRONG_NUMBER, Intent.NOT_INTERESTED) or yes_no(text) is False
        if self._who == "asked_who":
            if intent == Intent.WRONG_NUMBER:  # "ye galat number hai": explicit, so it is over
                return self._end(Outcome.WRONG_NUMBER, "Wrong Number", ["wrong_number_close"])
            r.fields["spoke_with"] = "other"
            name = parse_contact_name(text)
            if name and (line := self._try_line("ask_other_interest", contact_name=name)):
                r.fields["contact_name"] = name
                self._who = "asked_interest"
                return Reply([line])
            if name:
                r.fields["contact_name"] = name
            self._who = None  # no name, or no such line: they are talking to us, so ask them the consent question
            r.fields["identity_ok"] = True
            if line := self._try_line("identity_other_ok"):
                r.stage = "opening"
                return Reply([line])
            return self._advance("identity", "normal")
        if refuses:  # asked_interest: a no
            return self._end(Outcome.WRONG_NUMBER, "Wrong Number", ["wrong_number_close"])
        self._who = None
        r.fields.update(identity_ok=True, consent=True)  # a yes: the intro is skipped, the open question follows
        return self._advance("identity", "normal")

    async def _on_held(self, text: str) -> Reply:
        """While the customer looks something up: an answer resumes the call, "go on" puts the item aside, and anything else
        (background talk, "hmm") is ignored: no attempt, no ack, no noisy line."""
        r = self.record
        stage = r.hold["stage"]
        if self._offer_pending and (said := yes_no(text)) is not None:
            self._offer_pending = False
            if said:  # go on: ask the next item, come back to this one before the summary
                r.hold = None
                if stage in EARLY_STAGES + ("slot",):
                    return self._advance(stage, "continue")  # nothing to put aside: just go on
                self._waived.add(stage)
                self._pending.append(stage)
                return self._advance(stage, "continue")
            return Reply([])  # they would rather wait
        found = parse_for_stage(stage, text)
        if found is not None and found.intent in (Intent.REPEAT, Intent.DNC, Intent.NOT_INTERESTED, Intent.COMPLAINT, Intent.LANGUAGE, Intent.BUSY,
                                                  Intent.CALLBACK, Intent.WRONG_NUMBER) \
                or (looks_like_question(text) and len(substantive_words(text)) >= 3 and "?" in text):
            r.hold, self._offer_pending = None, False  # not background talk: they are asking something or saying no, and are not looking for a bill any more
            return await self._on_customer(text)
        if not self._back_with_an_answer(stage, text):
            return Reply([])
        r.hold, self._offer_pending = None, False
        return await self._on_customer(text)

    @staticmethod
    def _back_with_an_answer(stage: str, text: str) -> bool:
        """Is this the answer they went to look for (the parsers only: background talk must not cost an LLM call)? Before the facts
        stage, any of the facts counts, and so does a plain "haan, boliye"."""
        parsed = parse_for_stage(stage, text)
        if parsed is not None and parsed.intent != Intent.HOLD:
            return True
        if stage in EARLY_STAGES + ("slot",):
            for other in ("bill", "meter", "roof_type", "roof_area", "property", "location"):
                found = parse_for_stage(other, text)
                if found is not None and found.intent == Intent.ANSWER and found.fields:
                    return True
        return False

    def _enter_hold(self, prev: str) -> Reply:
        """"Ek minute, bill dhoondh ke laata hoon": wait. Before the facts a hold also means yes to what was just asked, so the call
        waits at the next step and takes whatever they say when they are back."""
        r = self.record
        stage = prev
        if prev in EARLY_STAGES:
            key = {"identity": "identity_ok", "opening": "consent", "interest": "interested", "pitch": "permission"}[prev]
            r.fields.setdefault(key, True)
            stage = {"identity": "opening", "opening": "pitch" if self._v2 else "interest", "interest": "pitch"}.get(prev, prev)
            r.stage = stage
        r.hold, self._offer_pending = {"stage": stage, "since": time.time()}, False
        self._turn_excused = True
        return Reply([self._u("hold_ok")])

    def _on_hurry(self, prev: str) -> Reply:
        """"Jaldi bataiye, time nahi hai": go ahead, briefly. Before the facts it is a yes to whatever was asked, the open question and
        the pitch are skipped and the permission comes straight away; everywhere the wording turns brisk for the rest of the call."""
        r = self.record
        self._brisk = True
        self._turn_excused = True
        if prev == "identity":
            r.fields["identity_ok"] = True
        elif prev == "opening":
            r.fields["consent"] = True
            r.fields["interested"] = True  # the open question and the pitch are skipped
        elif prev == "interest":
            r.fields["interested"] = True
        elif prev == "pitch":
            r.fields["permission"] = True
        if prev in EARLY_STAGES:
            self._skip_pitch = not self._v2  # v2 keeps the (brisk) pitch: it is the reason for the call
            return self._advance(prev, "brisk")
        return Reply(self._question(prev, "brisk"))

    def _ask_pending(self, stage: str, mood: str) -> Reply:
        self.record.stage = stage
        if self._v2:
            self._returning = True  # the item put aside during a hold is asked in its "return" wording, without a prefix line
            return Reply(self._question(stage, mood))
        return Reply([self._u("ask_pending_prefix", mood, item=ITEM_WORDS.get(stage, stage)), *self._question(stage, mood)])

    @staticmethod
    def _unknown_flag(stage: str) -> str:
        return DONT_KNOW_SKIP.get(stage) or (DONT_KNOW_DEFAULT[stage][1] if stage in DONT_KNOW_DEFAULT else f"{stage}_unknown")

    def _on_feedback(self, prev: str, text: str, interp: Interpretation, mood: str) -> Reply:
        """A comment on how the bot talks ("pronunciation galat hai", "robot jaisa lagta hai"): thanked, kept for History, and the call goes
        on with the same question, taking any answer that came in the same sentence. Never a refusal, never an objection."""
        r = self.record
        r.fields.setdefault("feedback", []).append(text.strip(_EDGE_PUNCTUATION))
        self._turn_excused = True
        got = self._capture(prev, text, interp)
        yes_key = {"identity": "identity_ok", "opening": "consent", "interest": "interested", "pitch": "permission"}.get(prev)
        if yes_key and has_yes_word(text):  # "हाँ, ठीक है, लेकिन pause नहीं लिया": the yes counts, the call moves on
            r.fields[yes_key] = True
            got = got or 1
        ack = self._try_line("feedback_ack")
        self._returning = True
        reply = self._advance(prev, mood) if got and prev not in ("close", "callback_time") else Reply(self._question(prev, mood))
        if ack and not reply.end_call:
            reply.utterances.insert(0, ack)
        return reply

    def _on_issue(self, prev: str, text: str) -> Reply:
        """An existing customer's problem is for the support team: say so and end as a callback, unless the same breath asks for
        solar too (then it is noted and the call goes on)."""
        r = self.record
        r.fields.setdefault("issues", []).append(text.strip(_EDGE_PUNCTUATION))
        if _WANTS_SOLAR.search(normalize(text)) and prev not in ("close", "callback_time"):
            self._flag("issue_routed")
            reply = self._advance(prev, "empathetic")
            if not reply.end_call:
                reply.utterances = [self._u("issue_ack", "empathetic"), self._u("issue_route"), *reply.utterances]
            return reply
        return self._end(Outcome.CALLBACK, "Issue - routed", ["issue_ack", "issue_route", "goodbye"])

    def _on_dont_know(self, prev: str) -> Reply | None:
        """"नहीं पता": help once, then a safe default for the visit to verify. None = treat as an ordinary non-answer."""
        r = self.record
        if prev in ("opening", "callback_time", "close"):
            return None
        self._turn_excused = True
        if self._v2 and prev == "timeline":
            return self._advance(prev, "continue")  # asked once and lightly: "पता नहीं" ends it (it was asked again for ever before)
        if prev in GUARDED and prev != "bill":  # "पता नहीं" on a required question: left for the visit at once, never asked again
            if self._sop and prev in SOP_REASK and not self._dont_know.get(prev):
                self._dont_know[prev] = 1  # the SOP flow: ONE simpler question first; a second "I don't know" leaves it for the visit (the call is then booked unverified)
                self._stage_asks[prev] = self._stage_asks.get(prev, 0) + 1
                return Reply(self._question(prev, "empathetic"))
            return self._give_up(prev)
        n = self._dont_know[prev] = self._dont_know.get(prev, 0) + 1
        if prev == "interest":  # "कुछ नहीं" / "पता नहीं": no specific thoughts, not a refusal: a short bridge, then the pitch
            r.fields["interested"] = True
            reply = self._advance(prev, "warm")
            if bridge := self._try_line("open_nothing_bridge"):
                reply.utterances.insert(0, bridge)
            return reply
        if prev == "pitch":
            if n >= 2:
                return self._on_objection(prev, "think_later", "empathetic")
        elif prev in DONT_KNOW_SKIP:
            self._turn_excused = True
            self._flag("pincode_unknown" if prev == "location" and "city" in r.fields else DONT_KNOW_SKIP[prev])
            self._skipped.add(prev)
            return self._advance(prev, "continue")
        elif prev in DONT_KNOW_DEFAULT and n >= 2:
            fields, flag = DONT_KNOW_DEFAULT[prev]
            r.fields.update(fields)
            self._flag(flag)
            if flag == "bill_unknown":
                self._flag("bill_estimated")
            if prev == "roof_area":
                self._skipped.add(prev)
            return self._advance(prev, "continue")
        elif prev not in DONT_KNOW_DEFAULT and n >= 2:
            return None
        if prev == "roof_type" and (help_line := self._try_line("ask_roof_type_help")):
            return Reply([help_line])
        if prev == "bill":
            return Reply([self._u("ask_bill_over_1500", "empathetic")])
        return Reply(self._question(prev, "empathetic"))

    def _acknowledge_negative(self, prev: str) -> Reply:
        """One short acknowledgement, then the pending question in its brisk form (or the close offer): for a customer who is annoyed or has
        raised one worry after another, who is better served by being heard than by another answer."""
        ack = self._try_line("ack_negative", "empathetic") or self._try_line("apology_short", "empathetic")
        reply = self._advance(prev, "brisk")
        if ack and not reply.end_call:
            reply.utterances.insert(0, ack)
        return reply

    def _rebuttal_line(self, kind: str, mood: str = "normal", reassure: bool = False) -> Utterance:
        """The library's approved text when there is one (no pre-generated audio: it is spoken live), else the built-in line."""
        text = self.objections.pick(kind, "reassure" if reassure else "rebuttal", major=self._major) if self.objections else None
        if text:
            line_id = f"{'reassure' if reassure else 'rebuttal'}_{kind}"
            find = getattr(self.lines, "static_variant", None)
            return (find(line_id, text) if find else None) or Utterance(line_id, text, "warm", None)  # unedited text: recorded audio
        return self._u(f"reassure_{kind}" if reassure else f"rebuttal_{kind}", mood)

    def _on_generic_concern(self, prev: str) -> Reply:
        """The customer has a worry we cannot name: acknowledge it kindly, steer back. Never crash, never a failed answer."""
        r = self.record
        self._turn_excused = True
        seen = r.fields.setdefault("objections", [])
        if "other" not in seen:
            seen.append("other")
        n = self._objections["other"] = self._objections.get("other", 0) + 1
        if n >= 3:
            return self._start_callback({}, busy=False)  # keeps worrying: offer a call from the expert
        if prev == "interest":
            r.fields["interested"] = True
        self._returning = True
        reply = self._advance(prev, "normal" if self._v2 else "empathetic")
        if not reply.end_call:
            reply.utterances = self._pooled_ack("empathetic") + reply.utterances
        return reply

    @staticmethod
    def _objection_type(intent: Intent, interp: Interpretation) -> str | None:
        """The kind of concern, from the parsers' own intents or the LLM's objection + objection_type."""
        if intent == Intent.OBJECTION:
            kind = interp.fields.get("objection_type")
            return kind if kind in OBJECTION_TYPES else None
        return {Intent.NOT_INTERESTED: "not_interested", Intent.ASK_FAMILY: "ask_family",
                Intent.COMPETITOR: "competitor"}.get(intent)

    def _on_objection(self, prev: str, kind: str, mood: str) -> Reply:
        """Rebut, then steer back. Repeats escalate (callback / respectful close / one more reassurance), and a call has
        at most MAX_REBUTTALS of them: after that the customer's decision is accepted."""
        r = self.record
        self._turn_excused = True
        seen = r.fields.setdefault("objections", [])
        if kind not in seen:
            seen.append(kind)
        n = self._objections[kind] = self._objections.get(kind, 0) + 1
        capped = self._rebuttals >= MAX_REBUTTALS
        if kind in ("think_later", "ask_family"):
            if n >= 2 or capped:
                return self._start_callback({}, busy=False)
        elif kind in ("competitor", "not_interested"):
            if kind == "not_interested" and (self._rebuttals >= 1 or _STRONG_NO.search(normalize(self._turn_text))):
                return self._clear_no(prev, self._turn_text)  # a no after a rebuttal (or a hard no): not rebutted again
            if n >= 2 or capped:
                if kind == "not_interested" and not self._later_asked and self._script_has("offer_callback_later") and (offer := self._try_line("offer_callback_later", "empathetic")):
                    self._later_asked = self._later_pending = True  # a second no: one gentle offer to call later, instead of ending at once
                    return Reply([offer])
                return self._end(Outcome.NOT_QUALIFIED, "Lost to Competitor" if kind == "competitor" else "Not Interested", ["nq_close"])
        elif n >= 3 or capped:
            return self._refused_close()
        if self._flow.get("negative_ack") and kind not in ("not_interested",) and n == 1 and (mood == "empathetic" or len(seen) > 1):
            return self._acknowledge_negative(prev)  # (flag negative_ack) no rebuttal: the worry is heard, and the call goes on
        line = self._rebuttal_line(kind, mood, reassure=kind in REASSURE_TYPES and n == 2)
        self._rebuttals += 1
        if kind == "not_interested" and self._script_has("slot_noted"):
            return Reply([line])  # (10.2.0 and later) after a "not interested" the pending question is not asked: the rebuttal stands alone
        self._returning = True
        if prev == "interest" and kind not in ("not_interested", "competitor"):
            r.fields["interested"] = True  # a worry about solar at the open question: they are engaged, on to the pitch
        reply = self._advance(prev, "normal" if self._v2 else "empathetic")  # v2: the question after a rebuttal is the "return" wording
        if not reply.end_call:
            reply.utterances = [line, *reply.utterances]
        return reply

    @staticmethod
    def _bridge_text(interp: Interpretation, text: str, merged: int, faq: list) -> str | None:
        """The interpreter's bridge if it may be spoken: a progress turn, no claims, no number the customer did not say."""
        bridge = getattr(interp, "bridge", None)
        if (not bridge or not merged or faq or interp.intent == Intent.QUESTION or interp.sentiment == Sentiment.IRRITATED
                or not ack_allowed(bridge, text)):
            return None
        return bridge

    def _bridge(self, interp: Interpretation, text: str, merged: int, faq: list, reply: Reply) -> list[Utterance]:
        """The short phrase linking what they said to the next topic, spoken instead of a pooled ack."""
        bridge = self._bridge_text(interp, text, merged, faq)
        if not bridge or self._opens_with_opener(reply.utterances):
            return []
        return [Utterance("bridge", bridge, "warm", None)]

    # ------------------------------------------------------------ helpers

    async def _interpret(self, text: str) -> Interpretation:
        r = self.record
        stages = [r.stage] + (["bill_over_1500"] if r.stage == "bill" and r.attempts.get("bill", 0) >= 1 else [])
        if r.stage == "roof_area" and self._area_help:
            stages = ["roof_area_help", *stages]  # asked as "bigger than 250 sq ft?": a yes / no is the answer, a size too
            self._area_help = False
        parsed_objection: Interpretation | None = None
        for st in stages:
            parsed = parse_for_stage(st, text)
            if parsed is not None and parsed.intent == Intent.OBJECTION and has_number(text):
                parsed_objection = parsed  # "three thousand but costly": the parsers cannot read the number, the LLM can
                break
            if parsed is not None:
                if st == "roof_area_help" and parsed.intent == Intent.ANSWER and not has_number(text):
                    self._area_guess = parsed.fields.get("roof_area_sqft")  # a yes / no, not a measure
                return parsed
        if r.stage == "callback_time":
            return Interpretation(Intent.OTHER, {})
        if is_side_remark(text):  # "अरे माँ कसम": not an answer, not a question: no LLM, the question is asked again
            self._side_remark = True
            return Interpretation(Intent.OTHER, {})
        if r.stage == "roof_area" and (n := parse_number(text)) is not None and 50 <= n <= 20000:
            return Interpretation(Intent.ANSWER, {"roof_area_sqft": int(n)})  # a bare "400" at the roof size question is the size
        if not substantive_words(text):  # only greetings/fillers: nothing for the LLM to find (and no thinking filler)
            return Interpretation(Intent.OTHER, {})
        if self.objections and looks_like_question(text) and (asked := self._match_faq(text)):
            if asked == "number_source" and (self._flow.get("price_ladder") or self._flow.get("price_deflect_first")) and _PRICE_TOPIC.search(normalize(text)):
                asked = "price_total"  # "number बता दो कि कितना पैसा लगेगा": a price ask, not "where did you get my number"
            return Interpretation(Intent.QUESTION, {}, faq_id=f"qa:{asked}")  # a question from the Q&A bank: no LLM needed
        self._used_llm = True
        try:
            result = await self.interpret(text, r)
            if not isinstance(result, Interpretation):
                result = Interpretation(Intent.OTHER, {}, source="llm")
        except Exception:  # an LLM failure is just "didn't understand"
            result = Interpretation(Intent.OTHER, {}, source="llm")
        if parsed_objection is not None and result.intent not in (Intent.OBJECTION, Intent.DNC, Intent.WRONG_NUMBER):
            # keep the concern the keywords found, together with whatever the LLM extracted (the number)
            result = replace(result, intent=Intent.OBJECTION, fields={**result.fields, **parsed_objection.fields})
        self._unsure = None
        if self.assist is not None and result.intent == Intent.OTHER and parsed_objection is None:
            try:  # Samvaad reads what the rules and the model did not understand (never over a DNC, wrong number, language or Q&A answer: those are not OTHER)
                heard = self.assist(text, r.stage)
                if isinstance(heard, Unsure):
                    self._unsure = heard  # not sure: at most one short question (see _clarify), the answer is then read as usual
                elif heard is not None:
                    result = heard
            except Exception:
                pass  # a failing assist is just "not understood", as before
        if result.intent == Intent.QUESTION and (result.faq_id or "").removeprefix("qa:") == "number_source" and not _PHONE_WORDS.search(normalize(text)):
            result = Interpretation(Intent.OTHER, {}, source=result.source)  # "ए अंकी आ गया तुम लोगों का": nothing about the phone number or the call: not this topic
        if self._flow.get("concern_net") and result.intent == Intent.OTHER and parsed_objection is None and r.stage not in ("close", "callback_time", "ended"):
            if net := concern_net.read(text):  # nothing else understood it: the net knows the topic
                kind, topic = net
                result = Interpretation(Intent.OBJECTION, {"objection_type": topic}, source="llm") if kind == "objection" \
                    else Interpretation(Intent.QUESTION, {}, faq_id=f"qa:{topic}", source="llm")
        return result

    def _merge(self, fields: dict[str, Any], source: str = "parser") -> int:
        if fields.get("roof_type") == "pakki" and not self._sop:
            fields = {**fields, "roof_type": "rcc"}  # (the scripts before the SOP flow took a bare "पक्की" as a cast roof; the SOP flow asks which kind)
        good = {k: v for k, v in fields.items() if _valid(k, v)}
        for k, v in good.items():
            if source != "llm":
                self._llm_fields.discard(k)
                self._loose.discard(k)
            elif self.record.fields.get(k, _UNSET) != v:  # the LLM merely echoing a known value changes nothing
                self._llm_fields.add(k)
        self.record.fields.update(good)
        return len(good)

    def _look_ahead(self, prev: str, text: str) -> int:
        """One long reply may answer later questions too: capture what is explicit and unambiguous, only for stages still
        ahead, never over a value already collected. Those questions are then skipped."""
        if prev not in STAGES:
            return 0
        have = self.record.fields
        found: dict[str, Any] = {}
        # (the next question is picked by topic, so "ahead" is not the SOP order: only the stage being answered right now is left to its parser)
        if prev != "discom" and "discom" not in have and (name := find_discom(text)):
            found["discom"] = name
        if prev != "location" and "city" not in have and (city := find_city(text)):
            found["city"] = city[1]
        if prev != "property" and "property_type" not in have and (kind := explicit_property(text)):
            found["property_type"] = kind
        if prev != "meter" and "meter_status" not in have and (owner := explicit_meter_owner(text)):
            found["meter_status"] = owner
        if self._sop and prev not in ("meter_present", "meter") and "meter_status" not in have and "meter_present" not in have and (present := explicit_meter_present(text)):
            found.update(present)  # "बिल चार हज़ार और सरकारी meter लगा है": the govt meter question is answered too
        if prev != "timeline" and "timeline" not in have and (when := explicit_timeline(text)):
            found["timeline"] = when
        new = set(found) - set(have)
        merged = self._merge(found)
        self._loose |= new
        return merged

    def _merge_cross_stage(self, prev: str, text: str) -> int:
        """One answer may cover later questions too ("bill 3000 hai, lanter ki chhat")."""
        if prev not in STAGES:
            return 0
        count = 0
        for stage in CROSS_STAGES:
            later = self._scan.index(stage) > self._scan.index(prev) if stage in self._scan and prev in self._scan else STAGES.index(stage) > STAGES.index(prev)  # "later" follows the script's own order
            if stage == prev or (not later and not (self._ordered and prev in ("pitch", "timeline"))):
                continue  # (an ordered script asks the timeline first: what is volunteered there is for any stage; later, a stray number is not taken as a bill)
            parsed = parse_for_stage(stage, text)
            if parsed is not None and parsed.intent == Intent.ANSWER:
                new = set(parsed.fields) - set(self.record.fields)
                count += self._merge(parsed.fields)
                self._loose |= new  # heard before its own question: kept, but asked to confirm before it can disqualify
        return count

    def _question(self, stage: str, mood: str = "normal", entering: bool = False) -> list[Utterance]:
        if self._v2 and self._returning and not self._brisk and self._ctx_mood is None:
            self._ctx_mood, self._returning = "return", False
            try:
                return self._question_line(stage, mood, entering)
            finally:
                self._ctx_mood = None
        return self._question_line(stage, mood, entering)

    def _question_line(self, stage: str, mood: str = "normal", entering: bool = False) -> list[Utterance]:
        if stage == "interest":  # the open question is asked exactly once per call: any later turn there goes on to the pitch
            if self._open_asked:
                self.record.fields.setdefault("interested", True)
                self.record.stage = "pitch"
                return self._question_line("pitch", mood, entering=True)
            self._open_asked = True
        if stage == "slot" and self._slot_pref and not self._pref_tried:
            day, slot = self._slot_pref
            if confirm := self._try_line("close_confirm_pref", mood, day=days.day_label(day, self.today), slot=days.SLOT_SPOKEN[slot]):
                self._pref_pending = True
                return [confirm]
        if stage == "pitch" and self._v2:
            self._pitched = True
            return [self._pitch_utt()]
        if stage == "pitch" and entering and self._skip_pitch:
            return [self._u("ask_permission", mood)]
        if stage == "pitch" and entering:
            return [self._u("pitch_short", mood), self._u("ask_permission", mood)]
        if stage == "bill" and self.record.attempts.get("bill", 0) >= 1:
            return [self._u("ask_bill_over_1500", mood)]
        if stage == "close":
            return [self._u(self._close_prompt(), mood)]
        visit_date = self.record.fields.get("visit_date")
        if stage == "slot" and self._slot_offers >= 2 and self._script_has("ask_any_date_time") and "slot" not in self.record.fields:
            self._free_slot = True  # offered twice without a booking: never the same offer a third time, any date and time will do
            return [self._u("ask_any_date_time", mood)]
        if stage == "slot":
            self._slot_offers += 1
        if stage == "slot" and visit_date and visit_date != (self.today + timedelta(days=1)).isoformat():
            return [self._u("offer_slots_day", mood, day=self.record.fields["visit_day_label"])]
        if stage == "discom" and (example := discom_example(self.record.fields.get("city"))):
            try:
                return [self._u("ask_discom_city", mood, example=example)]
            except KeyError:  # the city line is not in the library (yet): the plain question
                pass
        if stage == "timeline" and self._v2:
            return [self._u(self._timeline_line(), mood)]
        if stage == "noc" and self.record.fields.get("property_rented") and (self.record.fields.get("property_type") not in ("apartment", "society")
                                                                              or "noc_ok" not in self.record.fields):
            line = "ask_owner_permission" if self._flow.get("tenant_flow") else "ask_rent_permission"
            if rent := self._try_line(line, mood):
                return [rent]  # a house on rent (or a flat on rent, first): the owner's permission
        if self._sop and stage == "roof_type" and (self.record.fields.get("roof_type") == "pakki" or self._stage_asks.get("roof_type", 0) >= 2) \
                and (help_line := self._try_line("ask_roof_type_help", mood)):
            return [help_line]  # "पक्की" alone, or the second try: which kind, in plainer words
        if self._sop and stage == "roof_area" and self._stage_asks.get("roof_area", 0) >= 2 and (help_line := self._try_line("ask_roof_area_help", mood)):
            self._area_help = True  # "bigger than 250 sq ft?": a yes or a no is the answer
            return [help_line]
        if stage == "name_match" and self._house_pending:
            return [self._u("ask_name_match", mood)]  # only the meter was named: "और घर किसके नाम पर है?", not the whole question and not "घर भी आपके नाम पर?"
        if stage == "meter" and self._meter_only and self._script_has("ask_meter_only"):
            return [self._u("ask_meter_only", mood)]  # only the house was named: "और meter?"
        if stage == "name_match" and self.record.fields.get("meter_status") in ("self", "family"):
            return [self._u("ask_house_name", mood)]  # the meter owner is known: only the house is left to ask
        return [self._u(QUESTION_LINE.get(stage, "reprompt"), mood)]

    @staticmethod
    def _opens_with_opener(utterances: list[Utterance]) -> bool:
        words = normalize(utterances[0].text).split() if utterances else []
        return bool(words) and words[0] in _OPENERS

    def _contextual_ack(self, prev: str, before: set[str], text: str = "") -> list[Utterance]:
        """What we just heard, said back: the city after the location question, the bill amount after the bill question.
        (Referenced by id: they have placeholders, so they are not in the static ack pool.)"""
        f = self.record.fields
        both = prev == "roof_type" and "roof_type" not in before and "roof_type" in f  # the roof and its size in one answer
        if (prev not in ("roof_area", "roof_type") or both) and "roof_area_sqft" in f and "roof_area_sqft" not in before:  # the size said at another question: "अच्छा, 20 by 20"
            size = (m.group(0) if (m := _SIZE_BY.search(text)) else f"{f['roof_area_sqft']} square feet")
            if line := self._try_line("say_back_roof_size", size=size):
                return [line]
        if self._v2 and prev == "roof_type" and "roof_type" in f and "roof_type" not in before and "roof_area_sqft" not in f:
            if line := self._try_line("ack_roof", roof=ROOF_WORD.get(f["roof_type"], "टीन की")):  # the roof type said back, when no size came with it
                return [line]
        if prev == "location" and "city" in f and "city" not in before:
            if line := self._try_line("ack_city", city=f["city"]):
                return [line]
        if prev == "bill" and "bill_amount" in f and "bill_amount" not in before:
            if line := self._try_line("ack_bill", amount=spoken_amount(f["bill_amount"])):
                return [line]
        return []

    def _pooled_ack(self, mood: str, neutral: bool = False) -> list[Utterance]:
        """A varied "achha": never the words already said in this call (so "अच्छा जी" comes once), never a generic "कोई बात नहीं"."""
        pool = getattr(self.lines, "pool", None)
        ids = [i for i in (pool("ack_") if pool else []) if i != "ack_negative"]  # (ack_negative is for a worry; it is never a plain "achha")
        short = [i for i in ids if i.startswith("ack_short_")]
        normal = [i for i in ids if not i.startswith("ack_short_")]
        choices = (short or normal) if mood == "brisk" else (normal or short)  # brisk callers get the shortest
        if neutral:
            choices = short  # after a partial answer only the plain "जी / अच्छा / ठीक है"
        if len(choices) > 1:
            choices = [i for i in choices if i != self._last_ack]  # never the same one twice in a row
        self._rng.shuffle(choices)
        for line_id in choices:
            line = self._u(line_id, mood)
            said = normalize(line.text)
            if said in self._acks_said or any(term in line.text for term in GENERIC_BANNED) or _UNDERSTOOD_ACK.search(line.text):
                continue
            self._last_ack = line_id
            return [line]
        return []

    def _match_faq(self, text: str) -> str | None:
        """The Q&A topic a question asks. "मैं X के बारे में पूछ रहा था" is a correction: the topics already answered are out and the
        question after it is matched. A follow-up that points back ("ये process", "help करेगा?") with no clear topic of its own stays on
        the last answered one."""
        t = normalize(text)
        given = {f.removeprefix("qa:") for f in self._faqs_given}
        if _CORRECTION.search(t):
            rest = re.split(r"[।.?!]", text.strip())
            tail = " ".join(part for part in rest if part.strip() and not _CORRECTION.search(normalize(part)))
            found = self.objections.match_question(tail or text, exclude=given, major=self._major, min_shared=self._min_shared)
            return found["answer_id"] if found else None
        found = self.objections.match_question(text, major=self._major, min_shared=self._min_shared)
        if self._last_qa and (found is None or found["score"] < FOLLOW_UP_SCORE) and _FOLLOW_UP.search(t):
            return self._last_qa
        return found["answer_id"] if found else None

    def _faq_line(self, faq_id: str, mood: str, text: str = "") -> Utterance | None:
        """The approved answer for `faq_id`: a line of the library, or an answer from the Q&A bank (spoken live; a specific
        question that must wait for the expert is also noted for them), or None when it is neither."""
        bank_id = faq_id.removeprefix("qa:")
        if not faq_id.startswith("qa:"):
            try:
                return self._u(f"faq_{faq_id}", mood)
            except KeyError:
                pass
        bank = self.objections.qa_answer(bank_id, major=self._major) if self.objections else None
        if bank is None:
            return None
        if bank["defer"] and text.strip(_EDGE_PUNCTUATION):  # the answer only defers: the question itself goes to the expert
            noted = self.record.fields.setdefault("questions", [])
            if text.strip(_EDGE_PUNCTUATION) not in noted:
                noted.append(text.strip(_EDGE_PUNCTUATION))
        return Utterance(f"qa_{bank_id}", bank["answer_text"], "calm", None)

    def _answer_question(self, faq_id: str | None, text: str, limited: bool) -> list[Utterance]:
        """An approved FAQ answer, "as I said" plus the shortest variant if it was asked before, or a "noted" line that
        keeps the customer's question for the expert. `limited`: the mid-call cap on FAQ answers applies."""
        self._turn_excused = True  # a question was just answered: asking the open question again is not a loop
        self._returning = True
        if faq_id and (answer := self._faq_line(faq_id, "short" if faq_id in self._faqs_given else "normal", text)) is None:
            faq_id = None  # not a known question: it is noted for the expert like any other
        if faq_id and faq_id in self._faqs_given:
            if not answer.text.strip():
                return []  # "as I said" with nothing after it is worse than silence: neither is played
            self._last_qa, self._qa_now = faq_id.removeprefix("qa:"), True
            return [self._u("faq_again_prefix"), answer]
        if faq_id == ARE_YOU_AI or (faq_id and (not limited or self.record.attempts.get("faq", 0) < MAX_MIDCALL_FAQS)):
            if limited and faq_id != ARE_YOU_AI:
                self._bump("faq")
            self._faqs_given.add(faq_id)
            self._last_qa, self._qa_now = faq_id.removeprefix("qa:"), True
            return [answer, *self._chained_answer(faq_id, text)]
        asked = text.strip(_EDGE_PUNCTUATION)
        if _OFF_TOPIC.search(normalize(text)) and (line := self._try_line("off_topic")) and self._script_has("off_topic"):
            return [line]  # weather, cricket, politics: one polite line (not "noted for the expert"), then the pending question
        questions = self.record.fields.setdefault("questions", [])
        if asked and asked not in questions:
            questions.append(asked)
        return [self._u("question_noted")]

    def _chained_answer(self, faq_id: str, text: str) -> list[Utterance]:
        """"loan या subsidy का क्या process है?" asks two things: the second topic is answered right after the first."""
        other = {"qa:subsidy_steps": ("qa:loan_process", _LOAN_WORDS), "qa:loan_process": ("qa:subsidy_steps", _SUBSIDY_WORDS)}.get(faq_id)
        if other is None or other[0] in self._faqs_given or not other[1].search(normalize(text)):
            return []
        if (line := self._faq_line(other[0], "normal", text)) is None:
            return []
        self._faqs_given.add(other[0])
        return [line]

    # ------------------------------------------------------------ visit day

    def _set_visit_day(self, day: date) -> None:
        self.record.fields["visit_date"] = day.isoformat()
        self.record.fields["visit_day_label"] = days.day_label(day, self.today)

    def _ask_day(self, mood: str = "normal") -> Reply:
        self._asking_day = True  # the stage stays "slot": the console still shows where we are
        return Reply([self._u("ask_preferred_day", mood)])

    def _slot_day(self, text: str) -> Reply | None:
        """At the slot offer: "kal nahi" asks for another day; naming another day ("parso shaam ko") takes it."""
        parsed = parse_for_stage("slot", text)
        said = normalize(text)
        if _SLOT_WHY.search(said) and self._script_has("slot_explain"):
            self._turn_excused = True
            return Reply([self._u("slot_explain")])  # why the time is asked: the free visit, then the same question once
        if _SLOT_ANNOYED.search(said) and self._script_has("ask_any_date_time"):  # "आप सुन ही नहीं रही": sorry once, and not the same offer again
            apology = None if self._apologised else self._try_line("apology_short", "empathetic")
            self._apologised = True
            return self._ask_any_date_time(apology)
        constraint = cant_do_tomorrow(text) or bool(_OTHER_DAY.search(said))  # "कल नहीं हो पाएगा, मैं busy हूँ", "कोई और दिन": about the proposed day, not "call me later"
        if parsed is not None and parsed.intent in (Intent.DNC, Intent.WRONG_NUMBER):
            return None
        if parsed is not None and parsed.intent in (Intent.BUSY, Intent.CALLBACK) and (_CALL_LATER.search(said) or not constraint):
            return None  # "call me on parso", "abhi busy hoon": a callback, not a visit day
        day, slot = parse_day_slot(text, self.today)
        if day is not None and day != self.today + timedelta(days=1):
            return self._take_day(day, slot, text)
        return self._ask_day() if constraint else None

    async def _on_day(self, text: str) -> Reply:
        """The answer to "which day suits you?"."""
        r = self.record
        p = parse_for_stage("preferred_day", text)  # only the global intents (stop, busy, ...) come back
        intent = p.intent if p else None
        if intent == Intent.DNC:
            self._asking_day = False
            return self._end(Outcome.DO_NOT_CALL, "Do Not Call", ["dnc_close"])
        if intent == Intent.WRONG_NUMBER:
            self._asking_day = False
            return self._end(Outcome.WRONG_NUMBER, "Wrong Number", ["wrong_number_close"])
        if intent in CALLBACK_INTENTS and (cant_do_tomorrow(text) or _OTHER_DAY.search(normalize(text))) and not _CALL_LATER.search(normalize(text)):
            return self._take_day(None, None, text)  # "कल नहीं, कोई और दिन": still choosing the day (asked again, a second time a follow-up), never the callback path
        if intent in CALLBACK_INTENTS:
            self._asking_day = False
            return self._start_callback({}, busy=intent == Intent.BUSY)
        if intent == Intent.NOT_INTERESTED:
            self._asking_day = False
            return self._not_interested("slot")
        if intent == Intent.REPEAT or not substantive_words(text):
            return Reply([self._u("ask_preferred_day")])
        if intent == Intent.QUESTION:
            return Reply([*self._answer_question(p.faq_id, text, limited=True), self._u("ask_preferred_day")])
        day, slot = parse_day_slot(text, self.today)
        if day is None:  # the LLM may have understood a day the parser did not
            interp = await self._interpret(text)
            raw = interp.fields.get("preferred_day")
            if isinstance(raw, str) and raw.strip():
                day, slot = parse_day_slot(raw, self.today)
            chosen = interp.fields.get("slot")
            if slot is None and isinstance(chosen, int) and not isinstance(chosen, bool) and chosen in (1, 2, 3):
                slot = chosen
        return self._take_day(day, slot, text)

    def _take_day(self, day: date | None, slot: int | None, text: str) -> Reply:
        r = self.record
        ahead = (day - self.today).days if day else 0
        if day is None or ahead < 1:  # no day found (or today, which cannot be booked)
            if self._script_has("ask_any_date_time"):
                return self._ask_any_date_time()  # an unparsed day: any date and time is asked for (once), never "which day?" again; the next reply is noted as it is
            if self._bump("day") >= 2:
                return self._future_follow_up(text)
            return self._ask_day("empathetic")  # "which day is that, like Sunday?": a vague day is never stored
        far = ahead > days.MAX_DAYS_AHEAD
        if far and not self._script_has("slot_noted"):
            return self._future_follow_up(text)  # (older scripts: a visit more than two weeks ahead is a follow-up call)
        self._asking_day = self._free_slot = False
        self._slot_offers = 0  # a named date starts the slot offer afresh: only the time is asked now, never "any date and time"
        self._set_visit_day(day)
        if far:
            self._flag("visit_date_far")  # a named date beyond the slot calendar is booked as said; the team confirms it on WhatsApp
        if slot:
            r.fields["slot"] = slot  # they named a time with the day: book it
            return self._advance("slot", "normal")
        r.stage = "slot"
        return Reply(self._question("slot"))

    def _future_follow_up(self, text: str) -> Reply:
        """Too far ahead, or still no day after two tries: a callback, with the customer's own words kept."""
        self._asking_day = False
        self.record.fields["preferred_day"] = text.strip(_EDGE_PUNCTUATION)
        return self._ask_questions(Outcome.CALLBACK, rules.FUTURE_FOLLOW_UP, "callback_close")

    # ------------------------------------------------------------ noisy line

    def _noise(self) -> Reply | None:
        """This turn produced no usable answer. The third in a row: offer a callback instead of asking again."""
        self._turn_noise = True
        if self._noise_streak + 1 >= NOISY_STREAK and not self._noisy_offered:
            self._noisy_offered = self._noisy_pending = True
            return Reply([self._u("noisy_line_close")])
        return None

    async def _on_noisy(self, text: str) -> Reply:
        """The answer to "shall I call back a bit later?". Yes or a time = callback; no = one more try."""
        r = self.record
        self._noisy_pending = False
        p = parse_for_stage("consent", text)
        intent = p.intent if p else None
        if intent == Intent.DNC:
            return self._end(Outcome.DO_NOT_CALL, "Do Not Call", ["dnc_close"])
        if intent == Intent.WRONG_NUMBER:
            return self._end(Outcome.WRONG_NUMBER, "Wrong Number", ["wrong_number_close"])
        answered = parse_for_stage(r.stage, strip_yes_no(text))
        if answered and answered.intent == Intent.ANSWER and answered.fields:
            return await self._on_customer(text)  # the line cleared up: they simply answered the question
        if intent == Intent.ANSWER and p.fields.get("consent") is False:
            return Reply(self._question(r.stage))  # no: one more try (the offer is made only once)
        if intent == Intent.ANSWER and p.fields.get("consent") is True or has_number(text) or any(w in normalize(text) for w in _TIME_WORDS):
            if has_number(text) or any(w in normalize(text) for w in _TIME_WORDS):
                r.fields["callback_time"] = text.strip(_EDGE_PUNCTUATION)
            return self._end(Outcome.CALLBACK, "Qualified - slot pending" if self._gates_passed() else "Noisy line", ["callback_close"])
        return await self._on_customer(text)  # not a yes, not a time ("नहीं पता", "hmm"): they are back, carry on

    def _ack(self, interp: Interpretation, text: str) -> list[Utterance]:
        if interp.intent == Intent.QUESTION or interp.sentiment == Sentiment.IRRITATED:
            return []  # don't echo a question back before answering it, or a complaint back to an annoyed customer
        if interp.ack and ack_allowed(interp.ack, text) and normalize(interp.ack) not in self._acks_said:
            return [Utterance("ack", interp.ack, "warm", None)]
        return []

    def _u(self, line_id: str, mood: str = "normal", **values: Any) -> Utterance:
        if self._brisk and mood in ("normal", "continue"):
            mood = "brisk"  # a customer in a hurry gets the short wording
        elif self._ctx_mood and mood in ("normal", "continue"):
            has = getattr(self.lines, "has_mood", lambda *a: False)
            # v2: the wording that follows the last answer (after_bill), comes back from a detour (return), or says it again: the "repeat" wording,
            # else the short brisk one (a customer who asked to hear it again wants it plainer and quicker)
            mood = next((m for m in (("repeat", "brisk") if self._ctx_mood == "repeat" else (self._ctx_mood,)) if has(line_id, m)), mood)
        if (banked := self._bank_line(line_id)) is not None:
            return banked
        return self.lines.line(line_id, mood, name=self.record.lead_name, agent=self.agent_name, **values)

    def _bank_line(self, line_id: str) -> Utterance | None:
        """The library's approved reply for the moment this built-in line answers, when there is one (spoken live, or with its recording when the text is an unedited variant),
        else None and the built-in line is said. Never for a locked line; and a line that asks something is only replaced by a reply that asks too, so the call still moves on."""
        kind = BANK_TYPE_OF_LINE.get(line_id)
        if kind is None or self.objections is None or is_locked(line_id):
            return None
        text = self.objections.pick(kind, "rebuttal", major=self._major)
        if not text:
            return None
        builtin = self.lines.peek(line_id, "normal", name=self.record.lead_name, agent=self.agent_name) if self._script_has(line_id) else None  # (peek: the variant rotation does not move)
        if builtin is not None and builtin.text.rstrip().endswith("?") and "?" not in text:
            return None
        library_id = f"rebuttal_{kind}"
        find = getattr(self.lines, "static_variant", None)
        return (find(library_id, text) if find else None) or Utterance(library_id, text, builtin.tone if builtin else "warm", None)

    def _last_bot_interrupted(self) -> bool:
        return next((t.interrupted for t in reversed(self.record.turns) if t.speaker == "bot"), False)

    @staticmethod
    def _mood(sentiment: Sentiment) -> str:
        if sentiment in (Sentiment.IRRITATED, Sentiment.CONFUSED):
            return "empathetic"
        return "brisk" if sentiment == Sentiment.BUSY else "normal"

    def _bump(self, key: str) -> int:
        a = self.record.attempts
        a[key] = a.get(key, 0) + 1
        return a[key]

    def _flag(self, name: str) -> None:
        if name not in self.record.flags:
            self.record.flags.append(name)

    def _end(self, outcome: Outcome, sub: str | None, line_ids: list[str], handover: bool = False) -> Reply:
        r = self.record
        r.outcome, r.sub_outcome, r.stage, r.ended_at = outcome, sub, "ended", time.time()
        return Reply([self._u(i) for i in line_ids], end_call=True, handover=handover)
