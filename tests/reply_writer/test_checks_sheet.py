from voice_agent.reply_writer import checks

FIGURE = "facts:figure_or_promise_or_confirmed"


def test_only_figures_in_the_deployed_facts_pass_the_slot_times_and_rules_of_the_sheet_do_not(monkeypatch):
    sheet = {"facts": [{"id": "a", "text": "panels की warranty 25 साल की है, net metering से बिल कम होता है"}], "slots": [{"digits": ["9:30", "11:30", "4"]}], "never": ["discounts, offers, GST or subsidy amounts"]}
    monkeypatch.setattr("voice_agent.nlu.responder.load_fact_sheet", lambda path=None: sheet)
    checks._fact_sheet_text.cache_clear(), checks.approved_numbers.cache_clear(), checks.approved_terms.cache_clear()
    try:
        assert checks.approved_numbers() == frozenset({"25"})  # the slot times (9, 30, 11, 4) are not facts
        assert FIGURE not in checks.reply_fact_problems("panels की warranty 25 साल की है")
        assert FIGURE in checks.reply_fact_problems("installation 4 दिन में हो जाता है")  # a figure that is in the sheet only as a slot time
        assert FIGURE in checks.reply_fact_problems("warranty 30 साल की है")
        assert "gst" not in checks.approved_terms() and "warranty" in checks.approved_terms()  # the "never" rules' words do not become approved English
    finally:
        checks._fact_sheet_text.cache_clear(), checks.approved_numbers.cache_clear(), checks.approved_terms.cache_clear()


def test_with_the_current_deployed_sheet_only_the_approved_figures_pass():
    checks._fact_sheet_text.cache_clear(), checks.approved_numbers.cache_clear(), checks.approved_terms.cache_clear()
    # content/fact_sheet.yaml states only the figures Ashwin approved (2026-11-28); every other figure in a reply is a claim
    assert checks.approved_numbers() == frozenset({"2015", "1000", "4.8", "25", "170"})
    assert FIGURE in checks.reply_fact_problems("installation 4 दिन में हो जाता है")
    assert FIGURE not in checks.reply_fact_problems("Google पर हमारी rating 4.8 है")


def test_a_decimal_is_one_number_so_its_digits_are_not_approved_on_their_own(monkeypatch):
    sheet = {"facts": [{"id": "r", "text": "customers ने हमें 4.8 की rating दी है, हम 2015 से हैं, 1000 से ज़्यादा installations, 25 साल की warranty, 170 cities"}]}
    monkeypatch.setattr("voice_agent.nlu.responder.load_fact_sheet", lambda path=None: sheet)
    checks._fact_sheet_text.cache_clear(), checks.approved_numbers.cache_clear(), checks.approved_terms.cache_clear()
    try:
        assert checks.approved_numbers() == frozenset({"4.8", "2015", "1000", "25", "170"})
        assert FIGURE not in checks.reply_fact_problems("हमारी rating 4.8 है")
        for ok in ("हम 2015 से हैं", "1000 से ज़्यादा installations हुए हैं", "25 साल की warranty है", "170 cities में हैं"):
            assert FIGURE not in checks.reply_fact_problems(ok), ok
        for bad in ("installation 4 दिन में हो जाता है", "warranty 8 साल की है", "rating 4.5 है", "हम 20 साल से हैं", "1,000 नहीं 10000 installations"):
            assert FIGURE in checks.reply_fact_problems(bad), bad  # a figure that is only PART of an approved number, or another number, is a claim
        assert FIGURE not in checks.reply_fact_problems("हम 1,000 से ज़्यादा installations कर चुके हैं")  # the same number written with a comma
    finally:
        checks._fact_sheet_text.cache_clear(), checks.approved_numbers.cache_clear(), checks.approved_terms.cache_clear()
