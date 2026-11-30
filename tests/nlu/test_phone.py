"""A phone number said aloud: digits, Hindi or English digit words, double/triple, a country code. Ten digits starting 6-9, or nothing."""
import pytest

from voice_agent.nlu.parsers import parse_phone, spoken_digits


@pytest.mark.parametrize("text,expected", [
    ("9876543210", "9876543210"),
    ("98765 43210", "9876543210"),
    ("मेरा नंबर 98765-43210 है", "9876543210"),
    ("९८७६५४३२१०", "9876543210"),
    ("nau aath saat chhe paanch char teen do ek zero", "9876543210"),
    ("नौ आठ सात छह पाँच चार तीन दो एक शून्य", "9876543210"),
    ("nine eight seven six five four three two one zero", "9876543210"),
    ("double nine eight seven six five four three two one", "9987654321"),
    ("nau aath saat chhe paanch char teen do ek ek", "9876543211"),
    ("triple nine eight seven six five four three two", "9998765432"),
    ("+91 98765 43210", "9876543210"),
    ("091 9876543210", "9876543210"),
    ("plus nine one nine eight seven six five four three two one zero", "9876543210"),
    ("98765 43210, haan yehi hai", "9876543210"),
])
def test_a_spoken_number_becomes_ten_digits(text, expected):
    assert parse_phone(text) == expected


@pytest.mark.parametrize("text", ["", "nahi dunga", "98765 4321", "98765432101", "1234567890", "5876543210", "mere paas number nahi hai", "teen baje"])
def test_anything_that_is_not_a_ten_digit_mobile_number_is_nothing(text):
    assert parse_phone(text) is None


def test_the_number_is_read_back_in_spoken_digits():
    assert spoken_digits("9876543210") == "नौ आठ सात छह पाँच चार तीन दो एक शून्य"
