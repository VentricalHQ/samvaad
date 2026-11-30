"""Masking of spoken numbers and addresses (Whisper writes phone numbers as words) and the check that nothing identifying is left."""
import pytest

from voice_agent.ingest import mask
from voice_agent.ingest.mongo_calls import scrub


@pytest.mark.parametrize("text, expected", [
    ("मेरा नंबर नौ आठ सात छह पांच चार तीन दो एक शून्य है", "मेरा नंबर [number] है"),
    ("mera number nine eight seven six five four three two one zero hai", "mera number [number] hai"),
    ("mera number nau aath saat chhe paanch char teen do ek hai", "mera number [number] hai"),
    ("नंबर 98 सात छह 5 4 3 है", "नंबर [number] है"),
    ("डबल नौ आठ सात छह पांच है", "[number] है"),                       # 'double' belongs to the run
    ("पिन कोड तीन आठ शून्य शून्य दो एक है", "पिन कोड [number] है"),
    ("दो मीटिंग होता है, एक में साइट विजिट", "दो मीटिंग होता है, एक में साइट विजिट"),   # ordinary uses of single number words stay
    ("तीन चार पांच छह किलोवाट", "तीन चार पांच छह किलोवाट"),             # only four: not a phone number
    ("98765 43210", "[number]")])
def test_spoken_numbers(text, expected):
    assert scrub(text, []) == expected


@pytest.mark.parametrize("text, expected", [
    ("मकान नंबर 45 गली नंबर तीन में रहते हैं", "मकान नंबर [address] गली नंबर [address] में रहते हैं"),
    ("मेरा flat no B-204 है", "मेरा flat no [address] है"),
    ("सेक्टर 14 में है", "सेक्टर [address] में है"),
    ("हमारी गली में पानी आता है", "हमारी गली में पानी आता है"),         # 'में' is not a street name
    ("गली शिव मंदिर वाली है", "गली [address] वाली है"),
    ("house number 12/A sharma colony mein", "house number [address] [address] colony mein"),
    ("plot no 7 पर छत है", "plot no [address] पर छत है")])
def test_addresses(text, expected):
    assert scrub(text, []) == expected


def test_assert_masked_passes_clean_text_and_fails_on_anything_that_survives():
    mask.assert_masked("मेरा [number] है और [name] जी [address]")                       # placeholders are fine
    mask.assert_masked("तीन किलोवाट का सिस्टम 2025 में", names=["Rajesh"])
    for bad in ("फोन 9876543210 है", "mail me at a@b.com", "मेरा नंबर 98 76 54 32 10 है", "नौ आठ सात छह पांच चार"):
        with pytest.raises(mask.MaskingError):
            mask.assert_masked(bad)
    with pytest.raises(mask.MaskingError):
        mask.assert_masked("नमस्ते Rajesh जी", names=["Rajesh Kumar"])                    # a known name (Latin)
    with pytest.raises(mask.MaskingError):
        mask.assert_masked("नमस्ते राजेश जी", names=["Rajesh Kumar"])                    # the same name in Devanagari
    mask.assert_masked("नमस्ते [name] जी", names=["Rajesh Kumar"])


def test_counts_of_what_was_masked():
    text = scrub("मेरा नंबर नौ आठ सात छह पांच चार है, mail a@b.com, मकान नंबर 45 में, मेरा नाम अमित शर्मा है", [])
    assert mask.counts(text) == {"number": 1, "email": 1, "name": 1, "address": 1}
