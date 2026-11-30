"""Script 7 (flow flag concern_ladder): a concern that comes back climbs a ladder, per topic. 1st time the usual reply; 2nd a different, deeper reply (deep_<topic>);
3rd an expert callback; never the same reply twice, and never straight on to the next question while a concern is open."""
import copy

import pytest
import yaml

from voice_agent.flow.record import Outcome
from voice_agent.lines import LineLibrary, content_file
from voice_agent.nlu import parsers
from voice_agent.nlu.types import Intent, Interpretation
from voice_agent.objections import ObjectionLibrary
from voice_agent.textsim import TextCall, offline_interpret


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def make(tmp_path, script="v7", **flags):
    data = yaml.safe_load(content_file(f"{script}/lead_qualification.yaml").read_text(encoding="utf-8"))
    data["flow"].update({"concern_net": True, **flags})
    call = TextCall("Ashwin", LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path), offline_interpret,
                    objections=ObjectionLibrary(tmp_path / "bank", questions_seed_path=content_file(f"{script}/questions.yaml")))
    call.controller.live_transfer = False
    return call


def ids(r):
    return [u.line_id for u in r.utterances if not u.line_id.startswith("ack_")]


async def go(call, *texts):
    call.start()
    r = None
    for t in texts:
        r = await call.say(t)
    return r


MID = ("haan", "haan", "haan", "kuch mahine mein")  # the bill is asked next (a "later" at the timeline question is a timeline answer)
LATER = "abhi nahi, baad mein sochenge"
TRUST = "mujhe bharosa nahi hai"


async def test_a_concern_that_comes_back_gets_a_deeper_reply_then_an_expert_callback(tmp_path):
    call = make(tmp_path)
    await go(call, *MID)
    first = ids(await call.say(LATER))
    assert first[0] == "rebuttal_think_later" and first[-1] != "deep_think_later"
    second = await call.say(LATER)
    assert ids(second)[0] == "deep_think_later" and len(ids(second)) == 2  # the deeper reply, then the pending question
    third = await call.say(LATER)
    assert ids(third)[0] in ("expert_callback_offer", "ask_callback_time") and call.record.stage == "callback_time" and not third.end_call
    assert "concern_unresolved:think_later" in call.record.flags


async def test_the_ladders_are_per_topic(tmp_path):
    call = make(tmp_path)
    await go(call, *MID)
    await call.say(LATER)
    r = await call.say(TRUST)  # a different concern: its own first step
    assert ids(r)[0] != "deep_trust" and ids(r)[0] != "deep_think_later" and call.controller._ladder == {"think_later": 1, "trust": 1}
    r = await call.say(LATER)
    assert ids(r)[0] == "deep_think_later"


async def test_a_question_topic_family_has_a_ladder_too(tmp_path):
    call = make(tmp_path)
    await go(call, *MID)
    r = await call.say("visit free hai kya?")
    assert ids(r)[0].startswith(("qa_", "faq_"))
    r = await call.say("visit ka charge kitna hai?")  # the same family again
    assert ids(r)[0] == "deep_visit"
    r = await call.say("visit mein paisa lagega kya?")
    assert call.record.stage == "callback_time"


async def test_a_topic_without_a_deep_line_goes_from_the_first_step_to_the_callback(tmp_path):
    data = yaml.safe_load(content_file("v7/lead_qualification.yaml").read_text(encoding="utf-8"))
    data["lines"] = [e for e in data["lines"] if e["id"] != "deep_think_later"]
    call = TextCall("Ashwin", LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path), offline_interpret,
                    objections=ObjectionLibrary(tmp_path / "bank", questions_seed_path=content_file("v7/questions.yaml")))
    await go(call, *MID)
    await call.say(LATER)
    r = await call.say(LATER)
    assert call.record.stage == "callback_time" and "deep_think_later" not in ids(r)


async def test_without_the_flag_nothing_changes(tmp_path):
    call = make(tmp_path, concern_ladder=False)
    await go(call, *MID)
    await call.say(LATER)
    r = await call.say(LATER)
    assert "deep_think_later" not in ids(r) and call.controller._ladder == {}


async def test_the_deep_replies_never_repeat_a_line_for_the_same_concern(tmp_path):
    call = make(tmp_path)
    await go(call, *MID)
    seen = []
    for _ in range(3):
        seen.append(ids(await call.say(LATER))[0])
        if call.record.stage == "callback_time":
            break
    assert len(set(seen)) == len(seen)
