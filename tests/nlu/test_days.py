"""parse_day: when does the customer want the visit? Relative to a fixed Thursday, 26 Nov 2026."""
from datetime import date

import pytest

from voice_agent.nlu.parsers import cant_do_tomorrow, parse_day, parse_day_slot

TODAY = date(2026, 11, 26)  # a Thursday


def d(month, day, year=2026):
    return date(year, month, day)


@pytest.mark.parametrize("text,expected", [
    # relative words
    ("kal", d(11, 27)), ("कल", d(11, 27)), ("tomorrow", d(11, 27)), ("kal aa jaiye", d(11, 27)),
    ("parso", d(11, 28)), ("परसों", d(11, 28)), ("parson", d(11, 28)), ("day after tomorrow", d(11, 28)),
    ("narso", d(11, 29)), ("नरसों", d(11, 29)),
    # N din baad (digits, Roman words, Devanagari words, a range keeps the lower bound)
    ("3 din baad", d(11, 29)), ("teen din baad", d(11, 29)), ("तीन दिन बाद", d(11, 29)), ("10 din baad", d(12, 6)),
    ("do teen din baad", d(11, 28)), ("5 din ke baad", d(12, 1)), ("in 4 days", d(11, 30)), ("saat din mein", d(12, 3)),
    # weeks
    ("agle hafte", d(11, 30)), ("अगले हफ्ते", d(11, 30)), ("next week", d(11, 30)), ("agle week", d(11, 30)),
    ("ek hafte baad", d(12, 3)), ("do hafte baad", d(12, 10)), ("2 hafte baad", d(12, 10)),
    # weekday names: the next such day, strictly after today
    ("somvar", d(11, 30)), ("Monday", d(11, 30)), ("सोमवार", d(11, 30)), ("agle somvar ko", d(11, 30)),
    ("mangalvar", d(12, 1)), ("budhvar", d(12, 2)), ("guruvar", d(12, 3)), ("Thursday", d(12, 3)),  # today is Thursday
    ("shukravar", d(11, 27)), ("Friday", d(11, 27)), ("shanivar", d(11, 28)), ("saturday", d(11, 28)), ("शनिवार", d(11, 28)),
    ("ravivar", d(11, 29)), ("itwar", d(11, 29)), ("Sunday", d(11, 29)), ("रविवार", d(11, 29)), ("budhwar", d(12, 2)),
    # weekend = the next Saturday
    ("weekend", d(11, 28)), ("वीकेंड", d(11, 28)), ("weekend par aa jana", d(11, 28)),
    # day of the month: the next occurrence, strictly after today
    ("5 tarikh", d(12, 5)), ("5 तारीख", d(12, 5)), ("5th", d(12, 5)), ("5 tarikh ko", d(12, 5)), ("paanch tarikh", d(12, 5)),
    ("28 tarikh", d(11, 28)), ("26 tarikh", d(12, 26)), ("31 tarikh", d(12, 31)), ("1st", d(12, 1)), ("15 tareekh", d(12, 15)),
    ("पाँच तारीख", d(12, 5)),
    # day + month
    ("28 November", d(11, 28)), ("28 nov", d(11, 28)), ("5 december", d(12, 5)), ("december 5", d(12, 5)),
    ("5 दिसंबर", d(12, 5)), ("20 november", d(11, 20, 2027)), ("15 जनवरी", d(1, 15, 2027)), ("26 november", d(11, 26, 2027)),
    ("28/11", d(11, 28)), ("5-12", d(12, 5)), ("2nd january", d(1, 2, 2027)),
])
def test_parse_day(text, expected):
    assert parse_day(text, TODAY) == expected


@pytest.mark.parametrize("text", ["haan", "shaam ko", "subah", "3000", "pata nahi", "5 baje", "teen", "kuch pata nahi", "", "thik hai",
                                  "400 sqft", "32 tarikh", "0 tarikh", "31 november"])
def test_not_a_day(text):
    assert parse_day(text, TODAY) is None


def test_the_day_of_month_skips_months_that_do_not_have_it():
    assert parse_day("30 tarikh", date(2026, 1, 31)) == date(2026, 3, 30)  # February has no 30th
    assert parse_day("29 tarikh", date(2027, 1, 30)) == date(2027, 3, 29)  # not a leap year
    assert parse_day("5 tarikh", date(2026, 12, 20)) == date(2027, 1, 5)  # across the year end


@pytest.mark.parametrize("text,expected", [
    ("kal nahi", None), ("kal available nahi hoon", None), ("कल नहीं", None), ("parso nahi", None),
    ("kal nahi, parso", d(11, 28)), ("kal available nahi hoon, shanivar ko aa jaiye", d(11, 28)),
    ("kal nahi lekin somvar ko", d(11, 30)), ("not tomorrow, Monday", d(11, 30)),
    ("parso nahi ho payega, kal ho jayega", d(11, 27)), ("kal nahi parso nahi, 5 tarikh", d(12, 5)),
    ("kal subah, parso shaam nahi", d(11, 27)),
])
def test_a_negated_day_is_not_the_answer(text, expected):
    assert parse_day(text, TODAY) == expected


@pytest.mark.parametrize("text,expected", [
    ("parso shaam ko", (d(11, 28), 3)), ("parso subah", (d(11, 28), 1)), ("somvar dopahar", (d(11, 30), 2)),
    ("shaam ko somvar", (d(11, 30), 3)), ("kal nahi, parso shaam ko", (d(11, 28), 3)), ("somvar", (d(11, 30), None)),
    ("5 tarikh ko subah", (d(12, 5), 1)), ("3 din baad shaam ko", (d(11, 29), 3)),  # the "3" is the day count, not slot 3
    ("parso nahi, subah", (None, None)), ("shaam ko", (None, None)), ("hmm", (None, None)),
    ("parso sham ko office hota hoon", (d(11, 28), None)),  # unknown spelling: no guess at a slot
])
def test_a_day_with_a_time_of_day(text, expected):
    assert parse_day_slot(text, TODAY) == expected


@pytest.mark.parametrize("text", ["kal nahi", "kal available nahi hoon", "कल नहीं", "kal free nahi hoon", "tomorrow not possible",
                                  "not tomorrow", "kal nahi ho payega", "kal time nahi hai", "kal nhi"])
def test_cant_do_tomorrow(text):
    assert cant_do_tomorrow(text)


@pytest.mark.parametrize("text", ["kal theek hai", "kal shaam wala", "kal subah ya parso nahi", "pehla", "kal aa jaiye", "haan", "parso nahi"])
def test_can_do_tomorrow_or_says_nothing_about_it(text):
    assert not cant_do_tomorrow(text)
