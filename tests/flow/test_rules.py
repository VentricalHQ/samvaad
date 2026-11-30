from voice_agent.flow.rules import (
    check_bill, check_meter, check_property, check_roof_area, check_roof_type,
)


def test_bill_boundary():
    assert check_bill({"bill_amount": 1499}).passed is False
    assert check_bill({"bill_amount": 1499}).sub_outcome == "Non Qualified - Bill Amount Insufficient"
    assert check_bill({"bill_amount": 1500}).passed is True


def test_bill_over_1500_without_amount():
    r = check_bill({"bill_over_1500": True})
    assert r.passed is True and r.flag == "bill_estimated"
    assert check_bill({"bill_over_1500": False}).passed is False
    assert check_bill({}).passed is None


def test_meter():
    assert check_meter({"meter_status": "none"}).sub_outcome == "Non Qualified - No Govt Meter"
    assert check_meter({"meter_status": "none"}).passed is False
    for s in ("temporary", "applied", "will_apply"):
        r = check_meter({"meter_status": s})
        assert r.passed is False and r.sub_outcome == "Future Follow Up"
    r = check_meter({"meter_status": "other_name"})
    assert r.passed is True and r.flag == "meter_other_name"
    r = check_meter({"meter_status": "not_sure"})
    assert r.passed is True and r.flag == "meter_not_sure"
    assert check_meter({"meter_status": "self"}).passed is True
    assert check_meter({"meter_status": "family"}).passed is True
    assert check_meter({}).passed is None


def test_roof_type():
    assert check_roof_type({"roof_type": "tin_unknown"}).passed is None
    assert check_roof_type({"roof_type": "tin_unknown"}).next_stage == "roof_pipe"
    r = check_roof_type({"roof_type": "tin_round"})
    assert r.passed is False and r.sub_outcome == "Non Qualified - Tin Shed Round Pipe"
    for t in ("rbc", "gattarpatti"):
        r = check_roof_type({"roof_type": t})
        assert r.passed is False and r.sub_outcome == "Non Qualified - Roof Type Not Suitable"
    assert check_roof_type({"roof_type": "rcc"}).passed is True
    assert check_roof_type({"roof_type": "tin_square"}).passed is True
    assert check_roof_type({}).passed is None


def test_roof_area_boundary():
    r = check_roof_area({"roof_area_sqft": 249})
    assert r.passed is False and r.sub_outcome == "Non Qualified - Roof Area Below 250 sqft"
    assert check_roof_area({"roof_area_sqft": 250}).passed is True
    r = check_roof_area({})
    assert r.passed is True and r.flag == "roof_area_unknown"


def test_property():
    assert check_property({"property_type": "independent"}).passed is True
    assert check_property({}).passed is None
    r = check_property({"property_type": "apartment"})
    assert r.passed is None and r.next_stage == "noc"
    r = check_property({"property_type": "apartment", "noc_ok": False})
    assert r.passed is False and r.sub_outcome == "Non Qualified - No NOC / Roof Ownership Issue"
    assert check_property({"property_type": "apartment", "noc_ok": True}).passed is True
    r = check_property({"property_type": "commercial"})
    assert r.passed is False and r.sub_outcome == "Routed - Society/Commercial"
    r = check_property({"property_type": "society"})  # a flat in a society is asked the NOC (ask_noc), never routed
    assert r.passed is None and r.next_stage == "noc"
    assert check_property({"property_type": "society", "noc_ok": False}).sub_outcome == "Non Qualified - No NOC / Roof Ownership Issue"
