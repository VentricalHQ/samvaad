"""The greeting follows the clock (morning, afternoon, evening: IST) when the script has those variants; the pitch may be two turns (flag pitch_two_turns)."""
import copy
from datetime import datetime

import pytest
import yaml

from voice_agent.flow import days
from voice_agent.flow.controller import flow_problems
from voice_agent.lines import LineLibrary, content_file
from voice_agent.nlu import parsers
from voice_agent.objections import ObjectionLibrary
from voice_agent.textsim import TextCall, offline_interpret


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


GREET = {"normal": ["नमस्ते! {name} जी से बात हो रही है?"], "morning": ["सुप्रभात! {name} जी से बात हो रही है?"], "afternoon": ["नमस्कार! {name} जी से बात हो रही है?"],
         "evening": ["शुभ संध्या! {name} जी से बात हो रही है?"]}
PART2 = {"id": "pitch_visit_2", "tone": "warm", "text": {"normal": ["फिर expert खर्च और subsidy समझाएँगे। ठीक रहेगा?"], "return": ["तो एक free visit रख लें, ठीक रहेगा?"]}}


def make(tmp_path, hour=10, greeting=True, two_turns=True):
    data = yaml.safe_load(content_file("v7/lead_qualification.yaml").read_text(encoding="utf-8"))
    for e in data["lines"]:
        if e["id"] == "greet_identity" and greeting:
            e["text"] = copy.deepcopy(GREET)
        if e["id"] == "pitch_visit" and two_turns:
            e["text"] = {"normal": ["बढ़िया। पहली free visit में team छत देखकर design बनाएगी।"], "return": ["तो पहले free visit से शुरू करें?"]}
    if two_turns:
        data["lines"].append(copy.deepcopy(PART2))
        data["flow"]["pitch_two_turns"] = True
    call = TextCall("Ankita", LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path), offline_interpret,
                    objections=ObjectionLibrary(tmp_path / "bank", questions_seed_path=content_file("v7/questions.yaml")),
                    now=lambda: datetime(2026, 11, 27, hour, 30, tzinfo=days.IST))
    call.controller.live_transfer = False
    return call


def ids(r):
    return [u.line_id for u in r.utterances if not u.line_id.startswith("ack_")]


@pytest.mark.parametrize("hour,word", [(7, "सुप्रभात"), (11, "सुप्रभात"), (12, "नमस्कार"), (16, "नमस्कार"), (17, "शुभ संध्या"), (21, "शुभ संध्या")])
def test_the_greeting_follows_the_clock(tmp_path, hour, word):
    call = make(tmp_path, hour=hour)
    r = call.start()
    assert word in r.utterances[0].text and "Ankita" in r.utterances[0].text and r.locked


def test_a_script_without_the_moods_says_its_normal_greeting(tmp_path):
    call = make(tmp_path, hour=7, greeting=False)
    r = call.start()
    assert r.utterances[0].line_id == "greet_identity" and "सुप्रभात" not in r.utterances[0].text


async def test_the_two_turn_pitch_says_part_one_alone_then_part_two_with_the_check(tmp_path):
    call = make(tmp_path)
    call.start()
    await call.say("haan")
    r = await call.say("haan")  # the hook is answered: part 1 alone, no question
    assert ids(r) == ["pitch_visit"] and "?" not in r.utterances[0].text and call.record.stage == "pitch"
    r = await call.say("haan achha")
    assert ids(r)[-1] == "pitch_visit_2" and "?" in r.utterances[-1].text and len(ids(r)) <= 2 and call.record.stage == "pitch"
    r = await call.say("haan theek hai")
    assert ids(r) == ["ask_timeline"]


async def test_a_detour_at_part_two_returns_to_part_two_not_to_part_one(tmp_path):
    call = make(tmp_path)
    call.start()
    for t in ("haan", "haan", "haan achha"):
        await call.say(t)
    r = await call.say("visit free hai kya?")
    assert ids(r)[0].startswith(("qa_", "faq_")) and ids(r)[-1] == "pitch_visit_2" and "तो एक free visit रख लें" in r.utterances[-1].text
    r = await call.say("haan theek hai")
    assert ids(r) == ["ask_timeline"]


async def test_a_detour_at_part_one_returns_to_part_one(tmp_path):
    call = make(tmp_path)
    call.start()
    await call.say("haan")
    await call.say("haan")
    r = await call.say("visit free hai kya?")
    assert ids(r)[-1] == "pitch_visit" and call.controller._pitch_part == 1


async def test_without_the_flag_the_pitch_is_one_turn(tmp_path):
    call = make(tmp_path, two_turns=False)
    call.start()
    await call.say("haan")
    await call.say("haan")
    r = await call.say("haan")
    assert ids(r) == ["ask_timeline"] and "pitch_visit_2" not in [t.line_id for t in call.record.turns]


def test_the_flag_needs_part_two():
    assert flow_problems({"pitch_two_turns": True}) == []
    from voice_agent.flow.controller import REQUIRED_LINES

    assert REQUIRED_LINES["pitch_two_turns"] == ("pitch_visit_2",)
