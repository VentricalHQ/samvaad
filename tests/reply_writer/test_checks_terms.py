import pytest

from voice_agent.reply_writer.checks import check_reply, reply_fact_problems, subsidy_problem, unknown_latin_share

OK_FACT = "facts:figure_or_promise_or_confirmed"


def test_the_business_english_terms_are_not_too_much_english():
    text = "EMI और warranty के options हैं, net metering भी होती है"
    assert unknown_latin_share(text) < 0.2
    assert not [p for p in check_reply(text, "female", "क्या EMI मिलती है?", label="financing") if p.startswith("script:")]
    assert unknown_latin_share("totally english sentence about something else entirely") > 0.5  # a real English reply still fails


@pytest.mark.parametrize("text,fails", [
    ("मैं confirm नहीं कर सकती, team visit पर बताएगी", False),  # can't confirm is not a promise
    ("exact terms की team confirm करेगी", False),  # the team will confirm, later
    ("I cannot confirm अभी", False),
    ("आपका order confirmed है", True),
    ("आपकी booking confirm हो गई", True),
    ("बिल पर 20% की छूट मिलेगी", True),  # a figure / discount
    ("25 साल की गारंटी है", True),
    ("EMI और financing के options उपलब्ध हैं", False),
])
def test_confirm_is_a_promise_only_when_it_is_said_as_done(text, fails):
    assert (OK_FACT in reply_fact_problems(text)) is fails


@pytest.mark.parametrize("text,fails", [
    ("subsidy की amount और timing expert visit पर बताएँगे।", False),  # deferring to the visit is the right answer
    ("subsidy कब तक मिलेगी यह टीम visit पर बताएगी", False),
    ("सब्सिडी के कागज़ी process में SolarSquare मदद करती है", False),
    ("subsidy ₹78000 तक मिलती है", True),
    ("subsidy 1 जनवरी 2027 तक है", True),  # the scheme's end date: never stated
    ("सब्सिडी जनवरी में खत्म हो रही है", True),
    ("सब्सिडी की स्कीम खत्म हो रही है जल्दी कीजिए", True),
    ("सब्सिडी 40 प्रतिशत है", True),
])
def test_pari_never_states_a_subsidy_amount_or_timing(text, fails):
    assert subsidy_problem(text) is fails
    assert ("subsidy:amount_or_timing" in check_reply(text + " है", "female", "सब्सिडी मिलेगी?", label="subsidy")) is fails or fails is False


def test_a_figure_the_approved_facts_state_is_not_a_claim(monkeypatch):
    from voice_agent.reply_writer import checks

    monkeypatch.setattr(checks, "_fact_sheet_text", lambda: "panels की warranty 25 साल की है. net metering से बिल कम होता है")
    checks.approved_numbers.cache_clear()
    checks.approved_terms.cache_clear()
    try:
        assert OK_FACT not in reply_fact_problems("panels की warranty 25 साल की है")
        assert OK_FACT in reply_fact_problems("panels की warranty 30 साल की है")  # another figure is still a claim
    finally:
        checks.approved_numbers.cache_clear()
        checks.approved_terms.cache_clear()
