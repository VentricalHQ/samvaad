"""Ashwin's call 20261127-123301-57d1: fillers that echo doubt or double an "अच्छा", a tentative yes not accepted, "उनसे पूछना पड़ेगा" read as a family objection, and the owner's phone
question asked again after "हाँ ज़रूर"."""
import copy

import pytest
import yaml

from frozen_content import content_file
from voice_agent.lines import LineLibrary
from voice_agent.nlu import parsers
from voice_agent.nlu.parsers import parse_for_stage
from voice_agent.objections import ObjectionLibrary
from voice_agent.textsim import TextCall, offline_interpret


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def ids(r):
    return [u.line_id for u in r.utterances if not u.line_id.startswith("ack_")]


def raw(r):
    return [u.line_id for u in r.utterances]


def make(tmp_path, folder="v10_own"):
    data = yaml.safe_load(content_file(f"{folder}/lead_qualification.yaml").read_text(encoding="utf-8"))
    call = TextCall("Ashwin", LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path), offline_interpret,
                    objections=ObjectionLibrary(tmp_path / "bank", questions_seed_path=content_file(f"{folder}/questions.yaml")))
    call.controller.live_transfer = False
    return call


@pytest.mark.parametrize("said", ["शायद", "हाँ शायद", "हो सकता है", "shayad haan"])
def test_a_maybe_is_a_tentative_yes(said):
    assert parse_for_stage("meter_present", said).fields == {"meter_present": True}


@pytest.mark.parametrize("folder", ["v9", "live_sop", "v10_own"])
async def test_a_tentative_yes_is_accepted_and_marked_for_the_visit_to_verify(tmp_path, folder):
    call = make(tmp_path, folder)
    call.start()
    for said in ("haan", "haan", "haan", "haan"):
        await call.say(said)
    if folder == "v10_own":
        await call.say("2 mahine mein")
    await call.say("3000")
    r = await call.say("हाँ शायद")
    assert ids(r)[-1] == "ask_meter" and "reask_prefix" not in raw(r)
    assert "meter_present_tentative" in call.record.flags and "meter_present" in call.controller._unverified()


async def test_no_ack_between_the_two_parts_of_the_pitch_or_after_a_bare_yes(tmp_path):
    call = make(tmp_path, "live_sop")
    call.start()
    await call.say("haan")
    await call.say("haan")
    r = await call.say("haan")  # the reply to part 1
    assert raw(r) == ["pitch_visit_2"]
    r = await call.say("haan")
    assert not any(i.startswith("ack_") for i in raw(r))


async def test_no_cheerful_ack_after_a_no_or_a_maybe(tmp_path):
    call = make(tmp_path, "live_sop")
    call.start()
    for said in ("haan", "haan", "haan", "haan"):
        await call.say(said)
    r = await call.say("अभी तो नहीं है, शायद 3000")
    assert not any(i.startswith("ack_short") or i in ("ack_1", "ack_2", "ack_3") for i in raw(r))


def test_an_ack_never_echoes_uncertainty():
    from voice_agent.flow.controller import _UNCERTAIN_ACK

    assert _UNCERTAIN_ACK.search("अच्छा, शायद") and not _UNCERTAIN_ACK.search("अच्छा, 3000")


async def _to_the_owner_permission(call):
    call.start()
    for said in ("haan", "haan", "haan", "haan", "2 mahine mein", "3000", "haan laga hai", "meter मेरे landlord के नाम पर है"):
        r = await call.say(said)
    for _ in range(3):
        if ids(r)[-1] == "ask_owner_permission":
            return r
        r = await call.say("independent house")
    return r


async def test_asking_the_owner_is_not_a_family_objection_but_not_yet(tmp_path):
    call = make(tmp_path)
    r = await _to_the_owner_permission(call)
    assert ids(r)[-1] == "ask_owner_permission" and "ask_name_match" not in [t.line_id for t in call.record.turns if t.speaker == "bot"]
    r = await call.say("वो तो उनसे पूछना पड़ेगा")
    assert "rebuttal_ask_family" not in raw(r) and ids(r) == ["ask_can_get_permission"]


async def test_after_a_yes_to_the_owner_phone_question_the_bot_says_go_ahead(tmp_path):
    call = make(tmp_path)
    await _to_the_owner_permission(call)
    await call.say("नहीं मिलेगी")
    r = await call.say("नहीं")
    for said in ("haan", "Suresh Patil"):
        if ids(r)[-1] == "ask_owner_phone":
            break
        r = await call.say(said)
    assert ids(r)[-1] == "ask_owner_phone"
    r = await call.say("हाँ ज़रूर")
    assert ids(r) == ["owner_phone_go_ahead"]
