import pytest

from voice_agent.flow.spoken import hindi_number, spoken_amount, summary_text


@pytest.mark.parametrize("n,words", [
    (0, "शून्य"), (1, "एक"), (5, "पाँच"), (11, "ग्यारह"), (19, "उन्नीस"), (21, "इक्कीस"), (29, "उनतीस"), (35, "पैंतीस"),
    (48, "अड़तालीस"), (67, "सड़सठ"), (79, "उनासी"), (99, "निन्यानवे"), (100, "एक सौ"), (400, "चार सौ"), (450, "चार सौ पचास"),
    (999, "नौ सौ निन्यानवे"), (1000, "एक हज़ार"), (3000, "तीन हज़ार"), (4200, "चार हज़ार दो सौ"), (12000, "बारह हज़ार"),
    (25000, "पच्चीस हज़ार"), (99999, "निन्यानवे हज़ार नौ सौ निन्यानवे"), (100000, "एक लाख"), (250000, "दो लाख पचास हज़ार"),
])
def test_hindi_number(n, words):
    assert hindi_number(n) == words


@pytest.mark.parametrize("n,words", [
    (3000, "तीन हज़ार"), (1500, "डेढ़ हज़ार"), (2500, "ढाई हज़ार"), (3500, "साढ़े तीन हज़ार"), (7500, "साढ़े सात हज़ार"),
    (4200, "चार हज़ार दो सौ"), (1550, "एक हज़ार पाँच सौ पचास"), (12500, "बारह हज़ार पाँच सौ"), (400, "चार सौ"),
    (100000, "एक लाख"),
])
def test_spoken_amount_uses_the_natural_forms(n, words):
    assert spoken_amount(n) == words


def test_summary_from_the_collected_fields():
    fields = {"bill_amount": 3000, "roof_type": "rcc", "roof_area_sqft": 400, "city": "Pune"}
    assert summary_text(fields) == "आपका bill लगभग तीन हज़ार आता है, छत लेंटर वाली और लगभग चार सौ square feet की है और आप Pune में हैं"


def test_the_summary_leaves_out_what_is_missing_and_needs_two_facts():
    assert summary_text({"bill_amount": 3500, "roof_type": "tin_square"}) == "आपका bill लगभग साढ़े तीन हज़ार आता है और छत टीन की है"
    assert summary_text({"roof_area_sqft": 400, "city": "Pune"}) == "छत लगभग चार सौ square feet की है और आप Pune में हैं"
    assert summary_text({"bill_amount": 3000}) is None
    assert summary_text({}) is None
    assert summary_text({"roof_type": "other", "bill_over_1500": True}) is None  # nothing exact to say back


def test_the_summary_never_says_the_roof_is_good_or_suitable():
    text = summary_text({"bill_amount": 3000, "roof_type": "rcc", "roof_area_sqft": 400, "city": "Pune"})
    for word in ("अच्छी", "सही", "उपयुक्त", "suitable", "perfect", "बढ़िया", "ठीक", "good"):
        assert word not in text
