"""Cities: pull a city out of a sentence, and suggest the DISCOMs people there actually have."""
import pytest

from voice_agent.flow.cities import discom_example, extract_city, find_city


@pytest.mark.parametrize("text,canonical", [
    ("मैं Bangalore में रहता हूँ और PIN 560093।", "Bangalore"), ("Bengaluru", "Bangalore"), ("बेंगलुरु", "Bangalore"),
    ("बैंगलोर में", "Bangalore"), ("Pune", "Pune"), ("पुणे", "Pune"), ("मेरा शहर पुणे है", "Pune"), ("mumbai mein", "Mumbai"),
    ("मुंबई", "Mumbai"), ("Delhi NCR", "Delhi"), ("दिल्ली", "Delhi"), ("Hyderabad", "Hyderabad"), ("हैदराबाद", "Hyderabad"),
    ("lucknow", "Lucknow"), ("Kanpur", "Kanpur"), ("jaipur", "Jaipur"), ("bhopal", "Bhopal"), ("Indore", "Indore"),
    ("Nagpur", "Nagpur"), ("Thane", "Thane"), ("navi mumbai", "Navi Mumbai"), ("Chennai", "Chennai"), ("Kolkata", "Kolkata"),
    ("Ahmedabad", "Ahmedabad"),
])
def test_find_city(text, canonical):
    assert find_city(text)[0] == canonical


@pytest.mark.parametrize("text", ["", "haan", "Kothrud", "meri chhat bahut badi hai", "bill 3000"])
def test_find_city_returns_none_for_an_unknown_place(text):
    assert find_city(text) is None


@pytest.mark.parametrize("text,city", [
    ("मैं Bangalore में रहता हूँ और PIN 560093।", "Bangalore"),
    ("मैं Bangalore में रहता हूँ और PIN 560093", "Bangalore"),
    ("Pune 411001", "Pune"), ("मेरा शहर पुणे है 411038", "पुणे"), ("pincode 411038 hai", ""), ("411038", ""),
    ("main Nagpur se hoon, pin code 440001", "Nagpur"), ("I live in Mumbai, pin 400001", "Mumbai"),
    ("मैं बेंगलुरु में रहती हूँ", "बेंगलुरु"), ("hum Kothrud mein rehte hain, 411038", "Kothrud"),
    ("मैं Whitefield में रहता हूँ और PIN 560066", "Whitefield"),  # unknown place: the Latin proper noun
    ("mera ghar Sector 62 Noida mein hai", "Noida"),
    ("मेरा pin code है 560093", ""), ("main Bangalore se hoon", "Bangalore"),
])
def test_extract_city_keeps_the_place_and_drops_pronouns_verbs_and_fillers(text, city):
    assert extract_city(text) == city


def test_extract_city_with_only_filler_is_empty():
    assert extract_city("मैं यहीं रहता हूँ और है") == ""


@pytest.mark.parametrize("city,must_contain", [
    ("Bangalore", "BESCOM"), ("बेंगलुरु", "BESCOM"), ("Pune", "MSEDCL"), ("Nagpur", "MSEDCL"), ("Mumbai", "Adani"),
    ("Mumbai", "BEST"), ("Delhi", "BSES"), ("Lucknow", "UPPCL"), ("Kanpur", "KESCO"), ("Jaipur", "JVVNL"),
    ("Bhopal", "MPEB"), ("Indore", "MPEB"), ("Hyderabad", "TSSPDCL"), ("पुणे", "MSEDCL"),
])
def test_discom_example_by_city(city, must_contain):
    assert must_contain in discom_example(city)


@pytest.mark.parametrize("city", ["", None, "Kothrud", "Whitefield", "xyz"])
def test_no_example_for_an_unknown_city(city):
    assert discom_example(city) is None


@pytest.mark.parametrize("text,city", [("MSEDCL", ""), ("BESCOM hai", ""), ("Whitefield, BESCOM wale hain", "Whitefield"),
                                       ("Tata Power", ""), ("Pune MSEDCL 411038", "Pune"), ("मैं Whitefield में रहता हूँ, BESCOM है", "Whitefield")])
def test_a_discom_is_never_taken_for_a_city(text, city):
    assert extract_city(text) == city
