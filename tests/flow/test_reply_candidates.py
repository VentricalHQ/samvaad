"""For the reply chooser (shadow only): every reply says which move it was (branch) and which approved lines the controller could have said next
(candidates), and building that never changes the call."""
import copy
import random

import pytest

from voice_agent.flow.controller import Controller, Reply, Utterance, branch_of
from voice_agent.flow.record import CallRecord, Turn
from voice_agent.lines import LineLibrary, content_file
from voice_agent.nlu import parsers
from voice_agent.objections import ObjectionLibrary
from voice_agent.textsim import TextCall, load_lines, offline_interpret


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def make(tmp_path, v2=False):
    lines = LineLibrary.load(content_file("v2/lead_qualification.yaml"), "t", tmp_path) if v2 else load_lines()
    bank = ObjectionLibrary(tmp_path / "bank", seed_path=content_file("objections.yaml"), questions_seed_path=content_file("questions.yaml"),
                            extra_seed_paths=[content_file("v2/objections.yaml")], extra_questions_paths=[content_file("v2/questions.yaml")])
    call = TextCall("Pankaj", lines, offline_interpret, objections=bank)
    call.start()
    return call


async def to(call, *said):
    r = None
    for t in said:
        r = await call.say(t)
    return r


def ids(r):
    return [u.line_id for u in r.utterances]


async def test_the_candidates_are_the_pending_questions_and_include_the_one_chosen(tmp_path):
    call = make(tmp_path)
    r = await to(call, "haan", "haan", "haan", "haan", "3000")
    assert ids(r)[-1] == "ask_meter" and r.branch == "ask"
    assert r.candidates[0] == "ask_meter" and {"ask_roof_combo", "ask_property", "ask_location", "close_offer"} <= set(r.candidates)
    assert len(set(r.candidates)) == len(r.candidates)


async def test_a_faq_answer_a_rebuttal_and_the_end_are_named_as_such(tmp_path):
    call = make(tmp_path)
    await to(call, "haan", "haan", "haan", "haan", "3000")
    r = await call.say("panels कितने साल चलते हैं?")
    assert r.branch == "faq" and ids(r)[0] in r.candidates and "ask_meter" in r.candidates
    r = await call.say("solar bahut mehenga hota hai")
    assert r.branch == "rebuttal" and "rebuttal_price" in r.candidates
    r = await call.say("call mat karo")
    assert r.end_call and r.branch == "end:Do Not Call"


async def test_the_v2_hook_and_its_first_question_are_named_and_listed(tmp_path):
    call = make(tmp_path, v2=True)
    r = await to(call, "haan", "haan")
    assert ids(r) == ["pitch_visit", "ask_bill"] and r.branch == "hook" and r.candidates[:2] == ["pitch_visit", "ask_bill"]
    assert "ask_meter" in r.candidates and "ask_property" in r.candidates


async def test_the_candidates_are_there_before_the_reply_is_spoken_and_building_them_changes_nothing(tmp_path):
    call = make(tmp_path)
    r = await to(call, "haan", "haan", "haan", "haan", "3000")
    before = copy.deepcopy(call.record.to_dict())
    again = call.controller.candidate_lines()
    assert call.record.to_dict() == before and again[0] == "ask_meter"


async def test_every_reply_of_a_junk_call_has_a_branch_and_the_chosen_lines_among_the_candidates(tmp_path):
    junk = ["blah", "hmm", "पता नहीं", "kya?", "haan", "solar mehenga hai", "3000", "ruko", "nahi", "subsidy kaise milegi?", "bete se puchna padega"]
    for seed in range(8):
        rnd = random.Random(seed)
        call = make(tmp_path, v2=seed % 2 == 1)
        for _ in range(20):
            r = await call.say(rnd.choice(junk)) if not call.ended else None
            if r is None:
                break
            assert r.branch and (r.end_call or all(i in r.candidates for i in ids(r)[-1:])), (seed, ids(r), r.branch, r.candidates)


def test_the_branch_names_the_kind_of_move():
    u = lambda i: Utterance(i, "x", "warm", None)  # noqa: E731
    assert branch_of(Reply([u("qa_panel_life"), u("ask_meter")])) == "faq"
    assert branch_of(Reply([u("rebuttal_price"), u("ask_meter")])) == "rebuttal"
    assert branch_of(Reply([u("ack_bill"), u("ask_meter")])) == "ask"
    assert branch_of(Reply([u("reask_prefix"), u("ask_meter")])) == "re-ask"
    assert branch_of(Reply([u("close_recap_3"), u("close_whatsapp")])) == "close"
    assert branch_of(Reply([u("callback_confirm")])) == "callback"
    assert branch_of(Reply([u("hold_ok")])) == "hold"
    assert branch_of(Reply([u("question_noted"), u("ask_meter")])) == "faq-miss"


def test_a_bot_turn_can_carry_them():
    t = Turn("bot", "x", 0.0, line_id="ask_meter", candidates=["ask_meter", "ask_roof_combo"], branch="ask")
    assert Turn(**{**t.__dict__}).candidates == ["ask_meter", "ask_roof_combo"] and CallRecord.from_dict(
        {"call_id": "c", "lead_name": "x", "started_at": 0.0, "turns": [t.__dict__]}).turns[0].branch == "ask"
