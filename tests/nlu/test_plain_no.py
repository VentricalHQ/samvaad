"""A "nahi," at the start of a long answer is how people talk (found replaying real human calls): it is not the answer "no", least of all to the meter
question, where it ended a call as "No Govt Meter"."""
import pytest

from voice_agent.nlu.parsers import parse_for_stage, yes_no

LONG = "Nahi, average toh ye hota hai na ki ab toh zyada aayega, aap 15-16,000 se, maan lo ab is time pe."


def test_a_no_at_the_start_of_a_long_answer_is_not_a_no():
    assert yes_no(LONG) is None
    for stage in ("meter", "noc", "consent", "pitch", "interest"):
        found = parse_for_stage(stage, LONG)
        assert found is None or "meter_status" not in found.fields and "noc_ok" not in found.fields, (stage, found)


@pytest.mark.parametrize("text", ["nahi", "नहीं", "nahi, abhi nahi", "nahi nahi mere naam par nahi hai", "jee nahi lagwana nahi hai"])
def test_a_short_no_is_still_a_no(text):
    assert yes_no(text) is False


def test_the_meter_question_still_takes_a_plain_no_and_a_long_yes():
    assert parse_for_stage("meter", "nahi").fields == {"meter_status": "none"}
    assert yes_no("haan haan ji bilkul hai mere naam par ek government ka hi meter laga hua hai") is True


def test_put_me_through_is_a_request_for_a_person():
    from voice_agent.nlu.parsers import asks_for_human

    for text in ("Madam abhi baat kara dijiye abhi kar lunga mai to.", "ek baar baat kara do na", "मुझसे बात करा दीजिए"):
        assert asks_for_human(text), text
    assert not asks_for_human("mera bill 3000 aata hai") and not asks_for_human("kal baat karte hain")
