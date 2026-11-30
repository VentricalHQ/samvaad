"""Precision-first Samvaad: when it is not sure it returns its top two readings and the controller asks ONE short clarifying question (once per topic), never when the rules
decide (a clear no, abuse, a wrong number, a stop request), then reads the answer as usual."""
import copy
from types import SimpleNamespace

import pytest
import yaml

from voice_agent.flow.controller import Unsure
from voice_agent.lines import LineLibrary, content_file
from voice_agent.nlu import parsers
from voice_agent.objections import ObjectionLibrary
from voice_agent.textsim import TextCall, offline_interpret


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def cand(label, confidence=0.4):
    return {"label": label, "intent": "objection", "detected": label, "confidence": confidence}


def make(tmp_path, unsure=None):
    data = yaml.safe_load(content_file("v7/lead_qualification.yaml").read_text(encoding="utf-8"))
    call = TextCall("Ramesh", LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path), offline_interpret,
                    objections=ObjectionLibrary(tmp_path / "bank", questions_seed_path=content_file("v7/questions.yaml")))
    call.controller.assist = lambda text, stage: unsure
    return call


def ids(r):
    return [u.line_id for u in r.utterances if not u.line_id.startswith("ack_")]


async def go(call, *texts):
    call.start()
    r = None
    for t in texts:
        r = await call.say(t)
    return r


BILL = ("haan", "haan", "haan", "kuch mahine mein")  # the bill is asked next
VAGUE = "hmm pata nahi yaar kuch samajh nahi aa raha"


async def test_when_samvad_is_not_sure_one_short_question_is_asked_from_its_top_two(tmp_path):
    call = make(tmp_path, Unsure([cand("price"), cand("think_later")]))
    await go(call, *BILL)
    r = await call.say(VAGUE)
    assert ids(r) == ["clarify_two"] and not r.end_call
    text = r.utterances[0].text
    assert text.startswith("माफ़ कीजिए, आप price के बारे में") and "थोड़ा समय लेकर सोचने के?" in text and text.count("?") == 1
    assert "clarified:price" in call.record.flags


async def test_it_is_asked_once_per_topic_then_the_script_carries_on(tmp_path):
    call = make(tmp_path, Unsure([cand("price"), cand("think_later")]))
    await go(call, *BILL)
    assert ids(await call.say(VAGUE)) == ["clarify_two"]
    r = await call.say(VAGUE)  # the same topic again: not asked again
    assert "clarify_two" not in ids(r)
    call.controller.assist = lambda text, stage: Unsure([cand("trust"), cand("monsoon")])  # a different topic may be asked once
    r = await call.say(VAGUE)
    assert ids(r) == ["clarify_two"] and "company के भरोसे" in r.utterances[0].text


async def test_the_answer_to_the_question_is_read_as_usual(tmp_path):
    call = make(tmp_path, Unsure([cand("price"), cand("think_later")]))
    await go(call, *BILL)
    await call.say(VAGUE)
    call.controller.assist = lambda text, stage: None
    r = await call.say("3000 aata hai bill")  # an ordinary answer: taken as the bill
    assert call.record.fields["bill_amount"] == 3000 and ids(r)[-1] == "ask_meter"


@pytest.mark.parametrize("labels", [("dnc", "price"), ("price", "wrong_person"), ("language", "price"), ("price", "other"), ("price", "answer"), ("ask_family", "price"), ("dont_know", "price")])
async def test_no_question_for_labels_the_rules_decide_or_that_have_no_phrase(tmp_path, labels):
    call = make(tmp_path, Unsure([cand(labels[0]), cand(labels[1])]))
    await go(call, *BILL)
    r = await call.say(VAGUE)
    assert "clarify_two" not in ids(r)


async def test_the_rules_win_a_clear_no_abuse_and_a_stop_request_are_never_asked_about(tmp_path):
    for text in ("रखो फोन", "बंद करो ये बकवास", "call mat karo mujhe"):
        call = make(tmp_path, Unsure([cand("price"), cand("think_later")]))
        await go(call, *BILL)
        r = await call.say(text)
        assert "clarify_two" not in ids(r), text


async def test_no_question_at_the_close_the_opening_or_with_only_one_reading(tmp_path):
    call = make(tmp_path, Unsure([cand("price")]))  # one reading only
    await go(call, *BILL)
    assert "clarify_two" not in ids(await call.say(VAGUE))
    call = make(tmp_path, Unsure([cand("price"), cand("think_later")]))
    call.start()
    r = await call.say(VAGUE)  # the identity question
    assert "clarify_two" not in ids(r)


def test_the_session_turns_an_unsure_reading_into_the_controllers_unsure_and_asks_the_model_with_its_thresholds(tmp_path, monkeypatch):
    from voice_agent.session import CallSession
    from voice_agent.train import samvad

    seen = {}

    def fake_assist(model, text, context, stage, min_conf=0.6, thresholds=None):
        seen["thresholds"] = thresholds
        return {"unsure": True, "intent": None, "label": "unsure", "candidates": [cand("price"), cand("think_later")], "confidence": 0.4}

    monkeypatch.setenv("SAMVAD_CLARIFY", "on")  # (off by default: with the calibrated thresholds 88% of readings are unsure)
    monkeypatch.setattr(samvad, "assist", fake_assist)
    monkeypatch.setattr(samvad, "load_thresholds", lambda directory, version: {"price": {"threshold": 0.9}})
    shim = SimpleNamespace(shadow=object(), _shadow_context=lambda: {}, models_info={"intent": "2.1.0"})
    out = CallSession._samvad_assist(shim, "hmm", "bill")
    assert isinstance(out, Unsure) and [c["label"] for c in out.candidates] == ["price", "think_later"] and seen["thresholds"] == {"price": {"threshold": 0.9}}


def test_the_clarifying_path_is_off_by_default_no_thresholds_are_passed(monkeypatch):
    from voice_agent.session import CallSession
    from voice_agent.train import samvad

    seen = {}
    monkeypatch.delenv("SAMVAD_CLARIFY", raising=False)
    monkeypatch.setattr(samvad, "assist", lambda model, text, context, stage, min_conf=0.6, thresholds=None: (seen.setdefault("thresholds", thresholds), None)[1])
    monkeypatch.setattr(samvad, "load_thresholds", lambda directory, version: {"price": {"threshold": 0.9}})
    shim = SimpleNamespace(shadow=object(), _shadow_context=lambda: {}, models_info={"intent": "2.1.0"})
    assert CallSession._samvad_assist(shim, "hmm", "bill") is None and seen["thresholds"] is None
