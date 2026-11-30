"""TECH-77: the SOP-aligned flow on script 9.0.0 (family sop): bill -> govt meter -> meter owner -> roof type -> roof size -> ownership/NOC -> timeline -> slot,
each gate ending the call at the first failure with the SOP's reason; "I don't know" gets one simpler question, then the visit is booked unverified."""
import copy
import pathlib

import pytest
import yaml

from voice_agent.flow.record import Outcome
from voice_agent.lines import LineLibrary, content_file
from voice_agent.nlu import parsers
from voice_agent.objections import ObjectionLibrary
from voice_agent.textsim import TextCall, offline_interpret


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def ids(r):
    return [u.line_id for u in r.utterances if not u.line_id.startswith("ack_")]


FROZEN = pathlib.Path(__file__).parents[1] / "fixtures" / "sop_roof_first"  # the SOP script as it was tested (roof before property and NOC): the live script's order is the product's to change


def where(folder, name):
    return FROZEN / name if folder == "sop_roof_first" else content_file(f"{folder}/{name}")


def make(tmp_path, folder="sop_roof_first"):
    data = yaml.safe_load(where(folder, "lead_qualification.yaml").read_text(encoding="utf-8"))
    call = TextCall("Ashwin", LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path), offline_interpret,
                    objections=ObjectionLibrary(tmp_path / "bank", questions_seed_path=where(folder, "questions.yaml")))
    call.controller.live_transfer = False
    return call


async def go(call, *said):
    call.start()
    r = None
    for t in said:
        r = await call.say(t)
    return r


OPEN = ("haan", "haan", "haan", "haan")  # identity, hook, the pitch and its check -> the bill


def test_the_content_is_family_sop_with_the_sop_order():
    data = yaml.safe_load(content_file("v9/lead_qualification.yaml").read_text(encoding="utf-8"))
    assert data["family"] == "sop" and data["flow"]["order"][:4] == ["pitch", "bill", "meter_present", "meter"]


async def test_the_order_is_bill_then_govt_meter_then_owner_then_roof_then_property_then_timeline(tmp_path):
    call = make(tmp_path)
    r = await go(call, *OPEN)
    assert ids(r) == ["ask_bill"]
    assert ids(await call.say("3000")) == ["ask_meter_present"]
    assert ids(await call.say("haan laga hai")) == ["ask_meter"]
    assert ids(await call.say("mere naam par")) == ["ask_roof_combo"]
    assert ids(await call.say("lenter ki chhat")) == ["ask_roof_area"]
    assert ids(await call.say("400 sqft")) == ["ask_property"]
    assert ids(await call.say("independent house")) == ["ask_timeline"]
    assert ids(await call.say("2 mahine mein"))[-1] == "close_offer"


async def test_no_govt_meter_is_a_disqualification_with_its_reason(tmp_path):
    call = make(tmp_path)
    await go(call, *OPEN, "3000")
    r = await call.say("nahi hai")
    assert ids(r) == ["confirm_no_meter"]
    r = await call.say("haan")
    assert ids(r) == ["nq_reason_meter", "nq_close"] and r.end_call
    assert call.record.sub_outcome == "Non Qualified - No Govt Meter"


@pytest.mark.parametrize("said", ["temporary meter hai", "application kiya hai"])
async def test_a_temporary_or_applied_meter_is_a_future_follow_up_closed_with_meter_pending_close(tmp_path, said):
    call = make(tmp_path)
    await go(call, *OPEN, "3000")
    r = await call.say(said)
    if ids(r) == ["confirm_meter_pending"]:
        r = await call.say("haan")
    assert ids(r) == ["any_questions"] or "close" in call.record.stage
    r = await call.say("nahi")
    assert ids(r) == ["meter_pending_close"] and call.record.sub_outcome == "Future Follow Up"


async def test_a_low_bill_ends_with_the_bill_reason(tmp_path):
    call = make(tmp_path)
    await go(call, *OPEN)
    r = await call.say("1000")
    assert ids(r) == ["nq_reason_bill", "nq_close"] and call.record.sub_outcome == "Non Qualified - Bill Amount Insufficient"


async def test_a_brick_roof_answered_to_its_own_question_is_not_suitable(tmp_path):
    call = make(tmp_path)
    await go(call, *OPEN, "3000", "haan laga hai", "mere naam par")
    r = await call.say("eent gaatar ki hai")
    assert ids(r) == ["nq_reason_roof_type", "nq_close"] and call.record.sub_outcome == "Non Qualified - Roof Type Not Suitable"


async def test_a_bare_pakki_is_asked_once_in_plainer_words_and_is_never_taken_as_rcc(tmp_path):
    call = make(tmp_path)
    await go(call, *OPEN, "3000", "haan laga hai", "mere naam par")
    r = await call.say("pakki hai")
    assert ids(r) == ["ask_roof_type_help"] and "roof_type" not in call.record.fields or call.record.fields["roof_type"] == "pakki"
    r = await call.say("cement sariya ki dhalai")
    assert call.record.fields["roof_type"] == "rcc" and ids(r) == ["ask_roof_area"]


async def test_the_roof_pakka_question_is_not_answered_with_rcc(tmp_path):
    call = make(tmp_path)
    await go(call, *OPEN, "3000", "haan laga hai", "mere naam par")
    r = await call.say("apartment mein chhat pakki hi hogi na?")
    assert call.record.fields.get("roof_type") != "rcc" and "ask_roof_type_help" in ids(r)


async def test_a_society_flat_is_asked_the_noc_and_a_no_ends_with_its_reason(tmp_path):
    call = make(tmp_path)
    await go(call, *OPEN, "3000", "haan laga hai", "mere naam par", "lenter", "400 sqft")
    r = await call.say("society mein flat hai")
    assert ids(r) == ["ask_noc"]
    assert ids(await call.say("nahi milega")) == ["confirm_no_noc"]
    r = await call.say("haan")
    assert ids(r) == ["nq_reason_noc", "nq_close"] and call.record.sub_outcome == "Non Qualified - No NOC / Roof Ownership Issue"


async def test_dont_know_the_roof_type_is_asked_once_more_then_booked_unverified(tmp_path):
    call = make(tmp_path)
    await go(call, *OPEN, "3000", "haan laga hai", "mere naam par")
    assert ids(await call.say("pata nahi")) == ["ask_roof_type_help"]
    r = await call.say("pata nahi")
    assert "roof_type" not in call.record.fields or call.record.fields["roof_type"] != "rcc"
    assert ids(r)[-1] == "ask_roof_area"
    await call.say("400 sqft")
    await call.say("independent house")
    r = await call.say("2 mahine mein")
    r = await call.say("kal subah")
    r = await call.say("411038")
    assert call.record.outcome == Outcome.QUALIFIED and call.record.sub_outcome == "Meeting Scheduled - unverified"
    assert "roof_type" in call.record.fields["unverified"]


async def test_the_roof_size_dont_know_gets_the_250_sqft_question(tmp_path):
    call = make(tmp_path)
    await go(call, *OPEN, "3000", "haan laga hai", "mere naam par", "lenter")
    assert ids(await call.say("pata nahi")) == ["ask_roof_area_help"]
    r = await call.say("haan bada hai")
    assert call.record.fields["roof_area_sqft"] >= 250 and "roof_area_estimated" in call.record.flags and ids(r) == ["ask_property"]


async def test_the_roof_size_no_to_the_250_question_is_confirmed_then_disqualified(tmp_path):
    call = make(tmp_path)
    await go(call, *OPEN, "3000", "haan laga hai", "mere naam par", "lenter", "pata nahi")
    r = await call.say("nahi chhoti hai")
    assert ids(r) == ["confirm_area_small"]
    r = await call.say("haan")
    assert ids(r) == ["nq_reason_area", "nq_close"] and call.record.sub_outcome == "Non Qualified - Roof Area Below 250 sqft"


@pytest.mark.parametrize("said,slot", [("साढ़े नौ", 1), ("साढ़े बारह वाला", 2), ("चार बजे", 3)])
async def test_the_slot_times_are_taken_as_the_slots(tmp_path, said, slot):
    call = make(tmp_path)
    await go(call, *OPEN, "3000", "haan laga hai", "mere naam par", "lenter", "400 sqft", "independent house", "2 mahine mein")
    await call.say(said)
    assert call.record.fields["slot"] == slot


async def test_the_own_script_asks_the_timeline_first_then_the_same_gates(tmp_path):
    call = make(tmp_path, "v10_own")
    await go(call, *OPEN)
    r = await call.say("2 mahine mein")
    assert ids(r) == ["ask_bill"]
    assert ids(await call.say("3000")) == ["ask_meter_present"]


NEEDED = ["ask_meter_present", "confirm_no_meter", "confirm_meter_pending", "meter_pending_close", "ask_roof_type_help", "confirm_roof_brick", "ask_roof_area_help",
          "nq_reason_bill", "nq_reason_meter", "nq_reason_noc", "nq_reason_roof_type", "nq_reason_area", "ask_bill_over_1500", "ask_noc", "confirm_no_noc"]


@pytest.mark.parametrize("folder,family", [("v9", "sop"), ("v9_rohit", "sop"), ("v10_own", "own"), ("v10_own_rohit", "own")])
def test_the_new_scripts_have_their_family_valid_flow_and_every_line_the_flow_speaks(folder, family):
    from voice_agent.flow.controller import STAGES, flow_problems

    data = yaml.safe_load(content_file(f"{folder}/lead_qualification.yaml").read_text(encoding="utf-8"))
    assert data["family"] == family and flow_problems(data["flow"]) == [] and set(data["flow"]["order"]) <= set(STAGES)
    assert [i for i in NEEDED if i not in {e["id"] for e in data["lines"]}] == []
