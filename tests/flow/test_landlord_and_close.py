"""Ashwin's call 20261127-120914-bda2 (10.4.0): "meter मेरे landlord के नाम पर है" ended as a booked visit with no tenant flow; and "जी, पूछिए" followed a plain "ठीक है" at the close."""
import copy

import pytest
import yaml

from voice_agent.flow.record import Outcome
from frozen_content import content_file
from voice_agent.lines import LineLibrary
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


def make(tmp_path, folder="v10_own"):
    data = yaml.safe_load(content_file(f"{folder}/lead_qualification.yaml").read_text(encoding="utf-8"))
    call = TextCall("Ashwin", LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path), offline_interpret,
                    objections=ObjectionLibrary(tmp_path / "bank", questions_seed_path=content_file(f"{folder}/questions.yaml")))
    call.controller.live_transfer = False
    return call


async def to_the_meter_owner(call):
    call.start()
    r = None
    for said in ("haan", "haan", "haan", "haan", "2 mahine mein", "3000", "haan laga hai"):
        r = await call.say(said)
    assert ids(r)[-1] == "ask_meter"


@pytest.mark.parametrize("said", ["meter मेरे landlord के नाम पर है", "meter मकान मालिक के नाम पर है", "meter house owner ke naam par hai"])
async def test_a_landlord_named_as_the_meter_holder_starts_the_tenant_flow(tmp_path, said):
    call = make(tmp_path)
    await to_the_meter_owner(call)
    await call.say(said)
    assert call.record.fields.get("property_rented") is True
    r = await call.say("independent house")
    if ids(r) == ["ask_name_match"]:  # (the house's name may be asked first)
        r = await call.say("किसी और के नाम पर")
        if ids(r) == ["ask_property"]:
            r = await call.say("independent house")
    assert ids(r) == ["ask_owner_permission"]  # the owner's permission, not a booked visit
    r = await call.say("नहीं मिलेगी")
    assert ids(r) == ["ask_can_get_permission"]
    r = await call.say("नहीं")
    assert ids(r)[-1] in ("confirm_no_permission", "ask_owner_name")
    assert call.record.sub_outcome != "Meeting Scheduled - unverified"


async def test_i_am_the_owner_is_not_a_tenant(tmp_path):
    call = make(tmp_path)
    await to_the_meter_owner(call)
    await call.say("मकान मालिक मैं ही हूँ, meter मेरे नाम पर है")
    assert not call.record.fields.get("property_rented")


ANSWERS = {"ask_bill": "3000", "ask_meter_present": "haan laga hai", "ask_meter": "mere naam par", "ask_name_match": "mere naam par", "ask_property": "independent house",
           "ask_noc": "haan mil jayega", "ask_roof_combo": "lenter", "ask_roof_type": "lenter", "ask_roof_pipe": "haan", "ask_roof_area": "400 sqft",
           "ask_timeline": "2 mahine mein", "ask_slot": "साढ़े नौ", "close_offer": "साढ़े नौ", "ask_location": "Pune 411038"}


async def _at_the_close(tmp_path, folder="v9"):
    """Drives a call to the close by answering whatever the bot asks, so it works in any gate order (the frozen roof-first script and the live one)."""
    call = make(tmp_path, folder)
    call.start()
    for said in ("haan", "haan", "haan", "haan"):
        r = await call.say(said)
    for _ in range(14):
        if ids(r)[-1] == "close_whatsapp" or call.record.stage == "close":
            break
        assert ids(r)[-1] in ANSWERS, f"no answer prepared for {ids(r)}"
        r = await call.say(ANSWERS[ids(r)[-1]])
    assert ids(r)[-1] == "close_whatsapp" or call.record.stage == "close"
    return call


FOLDERS = ["v9", "live_sop"]  # the frozen roof-first SOP script, and the live one (property and NOC before the roof)


@pytest.mark.parametrize("folder", FOLDERS)
@pytest.mark.parametrize("said", ["ठीक है", "ओके", "जी ठीक है", "okay"])
async def test_a_plain_ok_at_the_close_ends_the_call_without_inviting_a_question(tmp_path, said, folder):
    call = await _at_the_close(tmp_path, folder)
    r = await call.say(said)
    assert r.end_call and "invite_question" not in ids(r)


@pytest.mark.parametrize("folder", FOLDERS)
async def test_a_real_yes_at_the_close_still_invites_the_question(tmp_path, folder):
    call = await _at_the_close(tmp_path, folder)
    r = await call.say("हाँ, एक सवाल है")
    assert not r.end_call


async def to_the_property_stage_sop_order(call):
    """The 12.0.0 order: property and the NOC before the roof."""
    call.start()
    order = ["pitch", "bill", "meter_present", "meter", "name_match", "property", "noc", "roof_type", "roof_pipe", "roof_area", "timeline", "slot", "location"]
    call.controller._flow["order"] = order
    call.controller._scan = [*call.controller._scan[:3], *order]
    r = None
    for said in ("haan", "haan", "haan", "haan", "3000", "haan laga hai", "meter मकान मालिक के नाम पर है"):
        r = await call.say(said)
    return r


async def test_a_tenant_in_a_flat_is_asked_the_landlords_permission_and_then_the_societys_never_qualified_without_them(tmp_path):
    call = make(tmp_path, "live_sop")
    r = await to_the_property_stage_sop_order(call)
    assert ids(r) != ["ask_meter_only"] and "ask_meter_only" not in [t.line_id for t in call.record.turns if t.speaker == "bot"]  # (the meter was answered: not asked again)
    assert call.record.fields.get("property_rented") is True
    assert ids(r)[-1] == "ask_property"
    r = await call.say("flat है, apartment")
    assert ids(r) == ["ask_owner_permission"]  # the landlord first, not the society's NOC
    r = await call.say("हाँ मिल जाएगी")
    assert ids(r) == ["ask_noc"]  # then the society's permission
    r = await call.say("हाँ मिल जाएगा")
    assert call.record.fields["noc_ok"] is True and call.record.fields["society_noc_ok"] is True and ids(r)[-1] != "ask_noc"
    assert call.record.outcome is None  # (the roof questions go on)


async def test_a_tenant_in_a_flat_whose_society_says_no_is_not_qualified(tmp_path):
    call = make(tmp_path, "live_sop")
    await to_the_property_stage_sop_order(call)
    r = await call.say("flat है, apartment")
    r = await call.say("हाँ मिल जाएगी")
    r = await call.say("नहीं, society नहीं देगी")
    if ids(r) == ["confirm_no_noc"]:
        r = await call.say("हाँ")
    assert r.end_call and call.record.sub_outcome == "Non Qualified - No NOC / Roof Ownership Issue"


async def test_a_tenant_in_a_flat_whose_landlord_says_no_is_asked_if_they_can_get_it_never_qualified(tmp_path):
    call = make(tmp_path, "live_sop")
    await to_the_property_stage_sop_order(call)
    await call.say("flat है, apartment")
    r = await call.say("नहीं, वो नहीं देंगे")
    assert ids(r)[-1] in ("ask_can_get_permission", "confirm_no_permission", "confirm_no_noc") and call.record.outcome is None
