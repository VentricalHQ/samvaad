import json

import pytest

from voice_agent.nlu.rewrite import mostly_devanagari, rewrite_for_bot


def chat_returning(text, seen=None):
    def chat(messages):
        if seen is not None:
            seen.append(messages)
        return json.dumps({"text": text})
    return chat


@pytest.mark.parametrize("text,expected", [("हम visit पर सब समझा देंगे", True), ("We will explain everything on the visit", False), ("hum visit pe sab samjha denge", False),
                                           ("EMI और financing के options हैं", True), ("", False), ("123", False)])
def test_what_counts_as_already_in_the_bots_script(text, expected):
    assert mostly_devanagari(text) is expected


async def test_english_is_rewritten_into_the_bots_hindi_with_the_instructions_sent_to_the_model():
    seen = []
    new, changed = await rewrite_for_bot("We can explain the free visit and EMI options.", chat_returning("हम free visit और EMI के options समझा सकती हैं.", seen))
    assert changed and new == "हम free visit और EMI के options समझा सकती हैं."
    system, user = seen[0][0]["content"], seen[0][1]["content"]
    assert "Pari" in system and "Devanagari" in system and "FAITHFULLY" in system and "SUBJECT" in system and "देंगे" in system and user == "We can explain the free visit and EMI options."


async def test_text_already_in_devanagari_is_left_alone_and_no_call_is_made():
    def boom(messages):
        raise AssertionError("no call needed")

    assert await rewrite_for_bot("  हम visit पर सब समझा देंगे  ", boom) == ("हम visit पर सब समझा देंगे", False)
    assert await rewrite_for_bot("", boom) == ("", False)


@pytest.mark.parametrize("reply", ["", "{}", "not json", json.dumps({"text": "Still English words only"}), json.dumps({"text": "हम " * 200})])
async def test_an_unusable_reply_raises_so_the_caller_keeps_the_original(reply):
    with pytest.raises(ValueError):
        await rewrite_for_bot("We explain everything", lambda m: reply)


async def test_a_failing_model_raises():
    def down(messages):
        raise RuntimeError("model down")

    with pytest.raises(RuntimeError):
        await rewrite_for_bot("We explain everything", down)


@pytest.mark.parametrize("text", ["तुमची काळजी आम्हाला समजते. आमचे तज्ञ मोफत भेटीत तुम्हाला सगळी माहिती देतील.", "आम्ही तुम्हाला मदत करू"])
def test_marathi_is_devanagari_but_not_the_bots_hindi(text):
    assert not mostly_devanagari(text)


@pytest.mark.parametrize("text", ["समझ सकती हूँ जी. EMI और financing के options भी हैं, और visit पर expert आपको सब साफ़ बता देंगे.",
                                  "Visit free है जी, कोई commitment नहीं.", "हमारे बहुत से customers संतुष्ट हैं."])
def test_the_bots_own_lines_are_left_alone(text):
    assert mostly_devanagari(text)


async def test_marathi_is_sent_to_the_model_and_rewritten():
    new, changed = await rewrite_for_bot("तुमची काळजी आम्हाला समजते.", chat_returning("हम आपकी चिंता समझती हैं."))
    assert changed and new == "हम आपकी चिंता समझती हैं."


from voice_agent.nlu.rewrite import stray_english


def test_only_the_product_terms_may_stay_in_latin():
    assert stray_english("हमारे expert free visit में आपको EMI और solar panel के options बताएँगे") == ["options"]
    assert stray_english("buy करने की कोई obligation नहीं है") == ["buy", "obligation"]
    assert stray_english("RCC छत और DISCOM की जाँच") == []


async def test_a_reply_that_keeps_everyday_english_gets_one_more_try_naming_the_words():
    calls = []

    def chat(messages):
        calls.append(messages)
        return json.dumps({"text": "आपके लिए buy करने की कोई बाध्यता नहीं है" if len(calls) == 1 else "आपके लिए खरीदने की कोई बाध्यता नहीं है"})

    new, changed = await rewrite_for_bot("There is no obligation to buy", chat)
    assert new == "आपके लिए खरीदने की कोई बाध्यता नहीं है" and len(calls) == 2 and "buy" in calls[1][-1]["content"]


async def test_the_second_try_is_used_only_if_it_is_better_and_a_clean_first_reply_costs_one_call():
    calls = []

    def stubborn(messages):
        calls.append(1)
        return json.dumps({"text": "आपके लिए buy करने की कोई obligation नहीं है" if len(calls) == 1 else "आपके लिए buy करने की कोई obligation और नहीं है"})

    new, _ = await rewrite_for_bot("There is no obligation to buy", stubborn)
    assert new == "आपके लिए buy करने की कोई बाध्यता नहीं है"  # the retry was no better
    ones = []
    await rewrite_for_bot("We explain the free visit", lambda m: ones.append(1) or json.dumps({"text": "हम free visit समझाएँगे"}))
    assert len(ones) == 1


async def test_commitment_and_obligation_left_in_english_become_the_hindi_noun():
    new, _ = await rewrite_for_bot("There is no commitment", lambda m: json.dumps({"text": "इसमें कोई commitment नहीं है, कोई obligation नहीं"}))
    assert new == "इसमें कोई बाध्यता नहीं है, कोई बाध्यता नहीं"


from voice_agent.nlu.rewrite import dropped_terms


@pytest.mark.parametrize("source,output,missing", [
    ("Solar has financing options and our expert will explain everything during the free visit", "हमारे expert free visit के दौरान सारी जानकारी समझाएँगे", ["solar", "financing"]),
    ("EMI and subsidy are available", "EMI और सब्सिडी उपलब्ध हैं", []),
    ("We offer a loan", "हम फाइनेंस देते हैं", []),  # "finance" stands for a loan
    ("The warranty is explained on the visit", "visit पर बता देंगे", ["warranty"]),
    ("our expert explains the inverter and the panels", "हमारे expert inverter समझाएँगे", ["panel"]),
    ("तुमची काळजी आम्हाला समजते", "हम आपकी चिंता समझते हैं", []),  # no Latin terms in the source: nothing to check
    ("We will explain everything", "हम सब कुछ समझाएँगे", []),
])
def test_product_and_finance_terms_missing_from_the_output_are_named(source, output, missing):
    assert dropped_terms(source, output) == missing
