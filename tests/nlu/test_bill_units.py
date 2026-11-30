"""Found replaying a real human call: "100 unit free" was taken as a bill of 100 rupees and ended the call as "Bill Amount Insufficient"."""
import pytest

from voice_agent.nlu.parsers import parse_for_stage


@pytest.mark.parametrize("text", ["Achha agar meri 100 unit free aa rahi hai present mein.", "mera bill 300 unit aata hai", "बिजली 250 यूनिट", "200 units ki khapat hai",
                                  "5 kw ka system chahiye"])
def test_units_of_electricity_are_not_a_bill_in_rupees(text):
    found = parse_for_stage("bill", text)
    assert found is None or "bill_amount" not in found.fields


@pytest.mark.parametrize("text,amount", [("3000 aata hai", 3000), ("300 units ka bill aata hai kareeb 2500", 2500), ("bill 4000 rupaye ka", 4000)])
def test_a_rupee_amount_next_to_units_is_still_the_bill(text, amount):
    assert parse_for_stage("bill", text).fields == {"bill_amount": amount}
