"""Ashwin's call 20261127-120914-bda2: a pending question ended four bot turns in a row while the customer asked about "bill मतलब?" and "आपने क्या पूछा?". The same pending question ends at
most two consecutive bot turns; on the third a confused customer gets it in plainer words once, anyone else has it put aside and the next question asked."""
import copy

import pytest
import yaml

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


async def at_the_timeline(call):
    call.start()
    r = None
    for said in ("haan", "haan", "haan", "haan", "2 mahine mein"):
        r = await call.say(said)
    assert ids(r)[-1] == "ask_bill"
    return r


QUESTIONS = ["subsidy कितनी मिलती है?", "warranty कितने साल की होती है?", "installation में कितने दिन लगते हैं?", "panels की maintenance कौन करेगा?"]


async def test_the_same_question_never_ends_more_than_two_turns_in_a_row(tmp_path):
    call = make(tmp_path)
    await at_the_timeline(call)
    last, run, worst = None, 0, 0
    for q in QUESTIONS:
        r = await call.say(q)
        if r.end_call:
            break
        end = ids(r)[-1]
        run = run + 1 if end == last else 1
        last, worst = end, max(worst, run)
    assert worst <= 2


async def test_a_confused_customer_gets_the_question_once_in_plainer_words(tmp_path):
    from voice_agent.flow.controller import Reply

    call = make(tmp_path)
    await at_the_timeline(call)
    c = call.controller
    c._q_run = ("ask_bill", 2)  # the question has ended two turns already
    reply = Reply([c._u("answer_visit_free") if c._script_has("answer_visit_free") else c._u("ack_1"), c._u("ask_bill")])
    out = c._break_repeat(reply, "bill मतलब?")
    plain = out.utterances[-1]
    assert plain.line_id in ("ask_bill", "ask_bill_over_1500") and plain.text != c._u("ask_bill").text or plain.line_id == "ask_bill_over_1500"
    assert "bill" in c._explained
    again = c._break_repeat(Reply([c._u("ack_1"), c._u("ask_bill")]), "bill मतलब?")  # (only once: then it is put aside)
    c._q_run = ("ask_bill", 2)
    again = c._break_repeat(Reply([c._u("ack_1"), c._u("ask_bill")]), "bill मतलब?")
    assert "bill" in c._pending and again.utterances[-1].line_id != "ask_bill"


async def test_otherwise_the_question_is_put_aside_and_the_next_one_asked_then_it_comes_back_once(tmp_path):
    call = make(tmp_path)
    await at_the_timeline(call)
    await call.say(QUESTIONS[0])
    await call.say(QUESTIONS[1])
    r = await call.say(QUESTIONS[2])
    assert ids(r)[-1] not in ("ask_bill", "ask_bill_over_1500")  # the next stage's question (the meter)
    assert "bill" in call.controller._pending
