"""SOP gate rules. Pure functions over the collected fields; the LLM never decides qualification."""
from dataclasses import dataclass
from typing import Any

NQ = "Non Qualified - "
FUTURE_FOLLOW_UP = "Future Follow Up"
ROUTED = "Routed - Society/Commercial"


@dataclass
class GateResult:
    passed: bool | None  # None = need more info
    sub_outcome: str | None = None
    flag: str | None = None
    next_stage: str | None = None


def _fail(reason: str) -> GateResult:
    return GateResult(False, NQ + reason)


def check_bill(f: dict[str, Any]) -> GateResult:
    if "bill_amount" in f:
        return GateResult(True) if f["bill_amount"] >= 1500 else _fail("Bill Amount Insufficient")
    if "bill_over_1500" in f:
        return GateResult(True, flag="bill_estimated") if f["bill_over_1500"] else _fail("Bill Amount Insufficient")
    return GateResult(None)


def check_meter(f: dict[str, Any]) -> GateResult:
    status = f.get("meter_status")
    if status is None:
        return GateResult(None)
    if status == "none":
        return _fail("No Govt Meter")
    if status in ("temporary", "applied", "will_apply"):
        return GateResult(False, FUTURE_FOLLOW_UP)
    if status == "other_name":
        return GateResult(True, flag="meter_other_name")
    if status == "not_sure":
        return GateResult(True, flag="meter_not_sure")
    return GateResult(True)


def check_meter_present(f: dict[str, Any]) -> GateResult:
    """Is there a government (permanent) meter at the house? None / temporary / applied end the gate like the meter's own answers do; a yes, or a meter owner named, passes."""
    if "meter_status" in f:
        return check_meter(f)
    if f.get("meter_present") is True:
        return GateResult(True)
    return GateResult(None)


def check_roof_type(f: dict[str, Any]) -> GateResult:
    roof = f.get("roof_type")
    if roof is None:
        return GateResult(None)
    if roof == "pakki":  # only "पक्की" was said: which kind is asked once more; if it stays unclear it is left for the visit
        return GateResult(None)
    if roof == "tin_unknown":
        return GateResult(None, next_stage="roof_pipe")
    if roof == "tin_round":
        return _fail("Tin Shed Round Pipe")
    if roof in ("rbc", "gattarpatti"):
        return _fail("Roof Type Not Suitable")
    if roof == "other":  # SOP is silent: do not reject a lead on a guess, let the visit verify
        return GateResult(True, flag="roof_type_other")
    return GateResult(True)


def check_roof_area(f: dict[str, Any]) -> GateResult:
    area = f.get("roof_area_sqft")
    if area is None:
        return GateResult(True, flag="roof_area_unknown")
    return GateResult(True) if area >= 250 else _fail("Roof Area Below 250 sqft")


def check_property(f: dict[str, Any]) -> GateResult:
    kind = f.get("property_type")
    if f.get("property_rented") and kind != "commercial" and "noc_ok" in f and not f["noc_ok"]:
        return _fail("No NOC / Roof Ownership Issue")  # on rent and the owner will not allow it: said before the property question was asked
    if kind is None:
        return GateResult(None)
    if kind == "commercial":
        return GateResult(False, ROUTED)
    if kind in ("apartment", "society"):  # a flat, in a society or not: the permission to put panels on the roof is asked (ask_noc), never routed away
        if "noc_ok" not in f:
            return GateResult(None, next_stage="noc")
        if not f["noc_ok"] or f.get("society_noc_ok") is False:
            return _fail("No NOC / Roof Ownership Issue")
        if f.get("property_rented") and "society_noc_ok" not in f:
            return GateResult(None, next_stage="noc")  # a tenant in a flat: the landlord's permission (yes) and then the society's
        return GateResult(True)
    if f.get("property_rented"):  # a house on rent: the owner's permission is what counts, as an apartment's NOC does
        if "noc_ok" not in f:
            return GateResult(None, next_stage="noc")
        return GateResult(True) if f["noc_ok"] else _fail("No NOC / Roof Ownership Issue")
    return GateResult(True)
