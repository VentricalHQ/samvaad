"""Fixes from Ashwin's real call 20261126-103607: BUSY needs call context, "later" at finance is an answer, ranges."""
import pytest

from voice_agent.nlu.parsers import looks_like_time, parse_for_stage, parse_global, parse_number, _parse_bill
from voice_agent.nlu.types import Intent

TRANSCRIPT_1 = "अ नहीं, अभी तो नहीं। इसके बारे में बाद में discuss करते हैं जब आपका agent घर पे आके visit करेगा"
TRANSCRIPT_2 = "नहीं, मैंने कहा कि अभी loan के बारे में discuss नहीं करना है"


# ---------------------------------------------------------------- (a) BUSY needs call-context wording

def test_the_real_transcript_is_not_a_callback_request():
    assert parse_global(TRANSCRIPT_1) != Intent.BUSY
    assert parse_global(TRANSCRIPT_2) != Intent.BUSY


@pytest.mark.parametrize("text", [
    "busy hoon", "abhi busy hoon", "main busy hoon yaar", "abhi time nahi hai", "अभी टाइम नहीं है", "अभी समय नहीं है",
    "abhi baat nahi kar sakta", "अभी बात नहीं कर सकता", "baad mein call karna", "baad mein phone karo", "बाद में कॉल करना",
    "बाद में फोन करना", "thodi der baad call karna", "kal call karna", "shaam ko call karna", "parso phone kijiye",
    "call back karo", "callback kar dena", "phir se call karna", "फिर से कॉल करना", "later call me", "call me later",
    "baad mein baat karte hain", "बाद में बात करते हैं",
])
def test_call_context_wording_is_still_a_callback_request(text):
    assert parse_global(text) == Intent.BUSY


@pytest.mark.parametrize("text", [
    "baad mein discuss karte hain jab agent visit kare", "baad mein dekhenge visit pe", "later at the visit",
    "बाद में बात करते हैं जब एजेंट घर पे आएगा", "visit ke baad dekhenge", "baad mein loan ke baare mein sochenge",
    "kal visit kar lijiye", "ghar pe baad mein baat karenge jab expert aaye", "bill baad mein bharta hoon",
    "baad mein", "बाद में", "later",
])
def test_a_bare_later_is_not_a_callback_request(text):
    assert parse_global(text) != Intent.BUSY


@pytest.mark.parametrize("text", ["please call mat karo", "kal call mat karna", "baad mein call mat karna"])
def test_stop_requests_still_win_over_the_callback_wording(text):
    assert parse_global(text) == Intent.DNC


# ---------------------------------------------------------------- (b) "not now / at the visit" at the loan question

@pytest.mark.parametrize("text", [
    TRANSCRIPT_1, TRANSCRIPT_2, "abhi nahi", "abhi nahi, baad mein dekhenge", "baad mein discuss karenge",
    "visit pe dekhenge", "visit ke time baat karte hain", "अभी नहीं", "बाद में देखेंगे", "discuss visit pe karenge",
    "agent ke aane par batayenge",
])
def test_not_now_at_the_loan_question_means_no_loan_interest(text):
    r = parse_for_stage("finance", text)
    assert r.intent == Intent.ANSWER and r.fields == {"loan_interest": False}


@pytest.mark.parametrize("text", ["haan loan chahiye", "ji haan", "bilkul"])
def test_a_yes_at_the_loan_question_is_still_a_yes(text):
    assert parse_for_stage("finance", text).fields == {"loan_interest": True}


# ---------------------------------------------------------------- (c) a callback time looks like a time

@pytest.mark.parametrize("text", [
    "kal shaam 5 baje", "kal", "parso", "shaam ko", "subah", "dopahar mein", "raat ko", "2 ghante baad", "ek ghante baad", "5 baje",
    "thodi der baad", "कल शाम", "शाम 5 बजे", "सुबह", "दो घंटे बाद", "tomorrow evening", "in the morning", "somvar ko", "agle hafte",
    "10 minute mein", "aaj shaam", "evening 6", "5 tarikh ko",
])
def test_these_look_like_a_time(text):
    assert looks_like_time(text)


@pytest.mark.parametrize("text", [
    TRANSCRIPT_2, "nahi", "haan", "hmm", "theek hai", "loan nahi chahiye", "mujhe discuss nahi karna", "ok",
    "kya bola", "मैंने कहा कि नहीं करना", "bas aap call kar lena",
])
def test_these_do_not(text):
    assert not looks_like_time(text)


# ---------------------------------------------------------------- 3. ranges: "X se Y" gives the lower bound

@pytest.mark.parametrize("text,expected", [
    ("approximately 3 से 4000", 3000), ("approximately 3 se 4000", 3000), ("3 to 4 thousand", 3000), ("2 se 3 hazaar", 2000),
    ("20 se 30 hazaar", 20000), ("do se teen hazaar", 2000), ("3-4000", 3000), ("3 से 4 हजार", 3000),
    ("2500 se 3000", 2500), ("2500 to 3000", 2500), ("1 se 2 lakh", 100000), ("तीन से चार हजार", 3000),
    ("3000", 3000), ("4000 aata hai", 4000), ("3 log hain, bill 4000 aata hai", 4000), ("do teen hazaar", 2000),
])
def test_a_range_gives_its_lower_bound(text, expected):
    assert _parse_bill(text) == expected


@pytest.mark.parametrize("text,expected", [("300 se 400", 300), ("3 se 4", 3), ("approximately 3 से 4000", 3000)])
def test_parse_number_reads_ranges_the_same_way(text, expected):
    assert parse_number(text) == expected


def test_a_range_at_the_bill_question():
    assert parse_for_stage("bill", "approximately 3 से 4000").fields == {"bill_amount": 3000}
    assert parse_for_stage("bill", "kareeb 3 to 4 thousand").fields == {"bill_amount": 3000}


@pytest.mark.parametrize("text,expected", [("500 se 600 sqft", 500), ("20 by 15", 300)])
def test_ranges_do_not_break_the_roof_area(text, expected):
    assert parse_for_stage("roof_area", text).fields == {"roof_area_sqft": expected}


# ---------------------------------------------------------------- discom names a customer in a big city might say

@pytest.mark.parametrize("text,name", [("BESCOM", "BESCOM"), ("bescom hai", "BESCOM"), ("BSES", "BSES"), ("KESCO", "KESCO"),
                                       ("JVVNL", "JVVNL"), ("TSSPDCL", "TSSPDCL"), ("MPEB", "MPEB"), ("BEST", "BEST"),
                                       ("Torrent Power", "TORRENT"), ("TPDDL", "TPDDL"), ("tata power", "Tata Power"),
                                       ("UPPCL", "UPPCL"), ("CESC", "CESC")])
def test_more_discom_names(text, name):
    assert parse_for_stage("discom", text).fields == {"discom": name}
