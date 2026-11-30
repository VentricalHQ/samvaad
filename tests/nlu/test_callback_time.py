"""parse_callback: "when should I call you?" in Hindi / Roman / English, relative to a fixed now (Thu 26 Nov 2026, 10:00 IST)."""
from datetime import datetime

import pytest

from voice_agent.flow.days import IST
from voice_agent.nlu.parsers import parse_callback

NOW = datetime(2026, 11, 26, 10, 0, tzinfo=IST)


def at(month, day, hour, minute=0, year=2026):
    return datetime(year, month, day, hour, minute, tzinfo=IST)


# text -> (when, spoken label)
TIMES = [
    # day + period + hour
    ("kal shaam 5 baje", at(11, 27, 17), "कल शाम पाँच बजे"),
    ("कल शाम 5 बजे", at(11, 27, 17), "कल शाम पाँच बजे"),
    ("kal subah 9 baje", at(11, 27, 9), "कल सुबह नौ बजे"),
    ("kal dopahar 2 baje", at(11, 27, 14), "कल दोपहर दो बजे"),
    ("kal raat 9 baje", at(11, 27, 21), "कल रात नौ बजे"),
    ("parso shaam 6 baje", at(11, 28, 18), "परसों शाम छह बजे"),
    ("somvar subah 10 baje", at(11, 30, 10), "सोमवार, 30 नवंबर सुबह दस बजे"),
    # hour disambiguation: 1-7 is the afternoon/evening, 8-11 the morning, 12 noon
    ("kal 5 baje", at(11, 27, 17), "कल शाम पाँच बजे"),
    ("kal 3 baje", at(11, 27, 15), "कल दोपहर तीन बजे"),
    ("kal 7 baje", at(11, 27, 19), "कल शाम सात बजे"),
    ("kal 10 baje", at(11, 27, 10), "कल सुबह दस बजे"),
    ("kal 11 baje", at(11, 27, 11), "कल सुबह ग्यारह बजे"),
    ("kal 12 baje", at(11, 27, 12), "कल दोपहर बारह बजे"),
    ("kal 8 baje", at(11, 27, 8), "कल सुबह आठ बजे"),
    ("kal paanch baje", at(11, 27, 17), "कल शाम पाँच बजे"),
    ("कल पाँच बजे", at(11, 27, 17), "कल शाम पाँच बजे"),
    ("kal 5 pm", at(11, 27, 17), "कल शाम पाँच बजे"),
    ("kal 10 am", at(11, 27, 10), "कल सुबह दस बजे"),
    ("kal 5:30 baje", at(11, 27, 17, 30), "कल शाम साढ़े पाँच बजे"),
    ("kal saadhe paanch baje", at(11, 27, 17, 30), "कल शाम साढ़े पाँच बजे"),
    ("kal sawa paanch baje", at(11, 27, 17, 15), "कल शाम सवा पाँच बजे"),
    ("kal paune paanch baje", at(11, 27, 16, 45), "कल शाम पौने पाँच बजे"),
    # a period word with an hour: "shaam 7" is 19:00
    ("shaam 7", at(11, 26, 19), "आज शाम सात बजे"),
    ("shaam 7 baje", at(11, 26, 19), "आज शाम सात बजे"),
    ("raat 9", at(11, 26, 21), "आज रात नौ बजे"),
    ("subah 11", at(11, 26, 11), "आज सुबह ग्यारह बजे"),
    # a period word alone: about 10:00 / 13:00 / 17:00 / 19:30
    ("dopahar", at(11, 26, 13), "आज दोपहर एक बजे"),
    ("shaam", at(11, 26, 17), "आज शाम पाँच बजे"),
    ("raat", at(11, 26, 19, 30), "आज शाम साढ़े सात बजे"),
    ("kal subah", at(11, 27, 10), "कल सुबह दस बजे"),
    ("parso dopahar", at(11, 28, 13), "परसों दोपहर एक बजे"),
    ("parso shaam", at(11, 28, 17), "परसों शाम पाँच बजे"),
    ("kal raat", at(11, 27, 19, 30), "कल शाम साढ़े सात बजे"),
    # a day and no time: 11:00
    ("kal", at(11, 27, 11), "कल सुबह ग्यारह बजे"),
    ("कल", at(11, 27, 11), "कल सुबह ग्यारह बजे"),
    ("parso", at(11, 28, 11), "परसों सुबह ग्यारह बजे"),
    ("somvar", at(11, 30, 11), "सोमवार, 30 नवंबर सुबह ग्यारह बजे"),
    ("5 tarikh", at(12, 5, 11), "शनिवार, 5 दिसंबर सुबह ग्यारह बजे"),
    ("teen din baad", at(11, 29, 11), "रविवार, 29 नवंबर सुबह ग्यारह बजे"),
    # a time and no day: today if it is still 30+ minutes away, else tomorrow
    ("5 baje", at(11, 26, 17), "आज शाम पाँच बजे"),
    ("5 pm", at(11, 26, 17), "आज शाम पाँच बजे"),
    ("पाँच बजे", at(11, 26, 17), "आज शाम पाँच बजे"),
    ("subah", at(11, 27, 10), "कल सुबह दस बजे"),  # 10:00 is not 30 minutes away from 10:00: tomorrow
    ("8 baje", at(11, 27, 8), "कल सुबह आठ बजे"),  # 08:00 today has passed
    ("10 baje", at(11, 27, 10), "कल सुबह दस बजे"),
    ("aaj 10 baje", at(11, 27, 10), "कल सुबह दस बजे"),
    ("aaj shaam", at(11, 26, 17), "आज शाम पाँच बजे"),
    ("aaj 5 baje", at(11, 26, 17), "आज शाम पाँच बजे"),
    # relative
    ("2 ghante baad", at(11, 26, 12), "दो घंटे बाद"),
    ("do ghante baad", at(11, 26, 12), "दो घंटे बाद"),
    ("दो घंटे बाद", at(11, 26, 12), "दो घंटे बाद"),
    ("ek ghante baad", at(11, 26, 11), "एक घंटे बाद"),
    ("aadhe ghante baad", at(11, 26, 10, 30), "आधे घंटे बाद"),
    ("आधे घंटे बाद", at(11, 26, 10, 30), "आधे घंटे बाद"),
    ("30 minute baad", at(11, 26, 10, 30), "30 मिनट बाद"),
    ("thodi der baad", at(11, 26, 10, 30), "आधे घंटे बाद"),
    # events
    ("lunch ke baad", at(11, 26, 14), "आज दोपहर दो बजे"),
    ("office ke baad", at(11, 26, 19), "आज शाम सात बजे"),
    ("kal lunch ke baad", at(11, 27, 14), "कल दोपहर दो बजे"),
    ("parso office ke baad", at(11, 28, 19), "परसों शाम सात बजे"),
    # a negated day is skipped
    ("kal nahi, parso shaam", at(11, 28, 17), "परसों शाम पाँच बजे"),
    ("kal nahi parso 5 baje", at(11, 28, 17), "परसों शाम पाँच बजे"),
]


@pytest.mark.parametrize("text,when,label", TIMES, ids=[t[0] for t in TIMES])
def test_a_callback_time(text, when, label):
    cb = parse_callback(text, NOW)
    assert cb is not None and not cb.vague
    assert cb.at == when
    assert cb.label == label


@pytest.mark.parametrize("text", ["baad mein", "kabhi bhi", "free hoke call kar lena", "jab time mile", "whenever", "any time",
                                  "बाद में", "कभी भी", "फुर्सत में", "koi bhi time", "kabhi bhi call kar lo", "jab free hoon",
                                  "later", "baad mein baat karte hain"])
def test_a_vague_answer_is_flagged_vague(text):
    cb = parse_callback(text, NOW)
    assert cb is not None and cb.vague and cb.at is None


@pytest.mark.parametrize("text", [
    "nahi", "haan", "ok", "theek hai", "hmm", "3000", "5", "kya bola", "loan nahi chahiye", "mujhe discuss nahi karna",
    "नहीं, मैंने कहा कि अभी loan के बारे में discuss नहीं करना है", "interested nahi hoon", "bas aap call kar lena",
    "mujhe bill batana hai teen hazaar aata hai", "", "कल नहीं", "kal nahi", "parso nahi",
])
def test_anything_that_is_not_a_time_is_none(text):
    assert parse_callback(text, NOW) is None


def test_the_time_of_day_rolls_to_tomorrow_when_it_has_already_passed_today():
    late = datetime(2026, 11, 26, 18, 0, tzinfo=IST)
    cb = parse_callback("5 baje", late)  # 17:00 has passed
    assert cb.at == datetime(2026, 11, 27, 17, 0, tzinfo=IST) and cb.label == "कल शाम पाँच बजे"
    cb = parse_callback("shaam 7", late)  # 19:00 is only 60 minutes away: still today
    assert cb.at == datetime(2026, 11, 26, 19, 0, tzinfo=IST)
    cb = parse_callback("shaam 7", datetime(2026, 11, 26, 18, 45, tzinfo=IST))  # 15 minutes away: too soon
    assert cb.at == datetime(2026, 11, 27, 19, 0, tzinfo=IST)


def test_a_relative_time_is_from_now():
    cb = parse_callback("2 ghante baad", datetime(2026, 11, 26, 15, 20, tzinfo=IST))
    assert cb.at == datetime(2026, 11, 26, 17, 20, tzinfo=IST)


def test_the_result_is_timezone_aware_india_time():
    cb = parse_callback("kal shaam 5 baje", NOW)
    assert cb.at.utcoffset().total_seconds() == 5.5 * 3600
