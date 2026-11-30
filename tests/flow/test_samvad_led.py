"""Samvaad-led mode: the reply chooser's top pick may replace the controller's next question, and nothing else. Every guardrail stays in the controller."""
import copy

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


def make(tmp_path, decider=None, threshold=0.6):
    data = yaml.safe_load(content_file("v5/lead_qualification.yaml").read_text(encoding="utf-8"))
    lib = LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path)
    call = TextCall("Ramesh", lib, offline_interpret, objections=ObjectionLibrary(tmp_path / "bank", questions_seed_path=content_file("v5/questions.yaml")))
    call.controller.decider, call.controller.decide_threshold = decider, threshold
    return call


def picks(line_id, score=0.9, guess=False, extra=None):
    """A decider that always ranks `line_id` first."""
    def decide(reply):
        decide.seen.append(list(reply.candidates))
        return {"ranked": [{"id": line_id, "score": score}, *(extra or [])], "guess": guess, "candidates": list(reply.candidates)}
    decide.seen = []
    return decide


def ids(r):
    return [u.line_id for u in r.utterances if not u.line_id.startswith("ack_")]


async def go(call, *texts):
    """Says the texts; a decider is only active for the last turn (Samvaad decides the question after it)."""
    decider, call.controller.decider = call.controller.decider, None
    call.start()
    r = None
    for n, t in enumerate(texts):
        if n == len(texts) - 1:
            call.controller.decider = decider
        r = await call.say(t)
    return r


TO_BILL = ("haan", "haan", "haan", "kuch mahine mein")  # the controller asks the bill next


async def test_without_a_decider_nothing_changes(tmp_path):
    r = await go(make(tmp_path), *TO_BILL)
    assert ids(r) == ["ask_bill"] and r.decided_by == "script"


async def test_samvad_picks_another_pending_question_and_the_call_goes_on_from_there(tmp_path):
    call = make(tmp_path, picks("ask_meter"))
    r = await go(call, *TO_BILL)
    assert ids(r) == ["ask_meter"] and r.decided_by == "samvad" and call.record.stage == "meter"
    assert "ask_bill" in call.controller._pending_asks()  # the bill is still to be asked
    call.controller.decider = None
    r = await call.say("mere naam par")  # answers the meter: the controller then asks the bill it still needs
    assert ids(r) == ["ask_bill"] and r.decided_by == "script"
    r = await call.say("3000")
    assert ids(r) == ["ask_property"] and call.record.fields["meter_status"] == "self" and call.record.fields["bill_amount"] == 3000


async def test_a_guessing_chooser_never_decides(tmp_path):
    r = await go(make(tmp_path, picks("ask_meter", guess=True)), *TO_BILL)
    assert ids(r) == ["ask_bill"] and r.decided_by == "script"


async def test_a_score_below_the_threshold_never_decides(tmp_path):
    r = await go(make(tmp_path, picks("ask_meter", score=0.59), 0.6), *TO_BILL)
    assert ids(r) == ["ask_bill"]
    r = await go(make(tmp_path, picks("ask_meter", score=0.6), 0.6), *TO_BILL)
    assert ids(r) == ["ask_meter"]


async def test_a_tie_with_the_controllers_own_pick_keeps_the_controllers_pick(tmp_path):
    r = await go(make(tmp_path, picks("ask_meter", extra=[{"id": "ask_bill", "score": 0.9}])), *TO_BILL)
    assert ids(r) == ["ask_bill"]


@pytest.mark.parametrize("line", ["goodbye", "nq_close", "ask_made_up", "handover", "pitch_visit", "close_offer"])
async def test_an_id_that_is_not_a_pending_candidate_is_impossible(tmp_path, line):
    call = make(tmp_path, picks(line))
    r = await go(call, *TO_BILL)
    assert ids(r) == ["ask_bill"] and r.decided_by == "script" and not r.end_call and call.record.outcome is None


async def test_the_visit_is_never_offered_before_the_gates_are_through(tmp_path):
    call = make(tmp_path, picks("close_offer"))
    r = await go(call, *TO_BILL)
    assert ids(r) == ["ask_bill"]  # (close_offer is not even pending until the order reaches it)
    assert "close_offer" not in call.controller._pending_asks() or not call.controller._gates_passed()


async def test_the_pitch_check_is_never_replaced(tmp_path):
    call = make(tmp_path, picks("ask_bill"))
    r = await go(call, "haan", "haan")
    assert ids(r) == ["pitch_visit"] and r.decided_by == "script"
    call = make(tmp_path)
    call.start()
    call.controller.decider = picks("ask_bill")
    r = await call.say("haan")
    assert ids(r) == ["intro"] and r.decided_by == "script"  # the greeting is never Samvaad's either


async def test_a_disqualification_is_the_controllers_whatever_samvad_would_say(tmp_path):
    outcomes = []
    for decider in (None, picks("ask_meter"), picks("ask_roof_combo")):
        call = make(tmp_path, decider)
        r = await go(call, *TO_BILL, "bill 500 aata hai")
        r = await call.say("haan sahi hai") if not r.end_call else r
        outcomes.append((call.record.outcome, call.record.sub_outcome))
    assert outcomes[0][0] is not None and outcomes[0] == outcomes[1] == outcomes[2]


async def test_a_confirmation_is_never_replaced(tmp_path):
    call = make(tmp_path)
    await go(call, *TO_BILL, "3000")  # the controller asks the ownership question next
    call.controller.decider = picks("ask_property")
    r = await call.say("meter nahi hai")  # no government meter: the controller confirms before disqualifying
    assert ids(r)[-1].startswith("confirm_") and r.decided_by == "script" and call.record.outcome is None


async def test_a_detour_comes_back_to_the_controllers_question_not_samvads(tmp_path):
    call = make(tmp_path)
    await go(call, "haan", "haan", "haan")
    call.controller.decider = picks("ask_meter")
    r = await call.say("visit free hai kya?")
    assert r.decided_by == "script" and ids(r)[-1] == "ask_timeline"


# ------------------------------------------------------------ assist: Samvaad reads what the rules and the model left as OTHER

async def test_assist_reads_an_unknown_remark_but_never_overrides_what_was_understood(tmp_path):
    from voice_agent.nlu.types import Intent, Interpretation

    calls = []

    def assist(text, stage):
        calls.append((text, stage))
        return Interpretation(Intent.OBJECTION, {"objection_type": "think_later"}, source="llm")

    call = make(tmp_path)
    await go(call, "haan", "haan", "haan")  # the timeline is asked next
    call.controller.assist = assist
    await call.say("bas aise hi")  # nothing the rules or the model understand: Samvaad is asked
    assert calls and calls[0][1] == "timeline"
    said = next(t for t in reversed(call.record.turns) if t.speaker == "customer")
    assert said.intent == "objection" and said.detected == "think_later"
    calls.clear()
    r = await call.say("panels कितने साल चलते हैं")  # a Q&A bank question: understood, never given to Samvaad
    assert calls == [] and any(u.line_id.startswith("qa_") for u in r.utterances)


async def test_a_failing_assist_is_just_not_understood(tmp_path):
    def boom(text, stage):
        raise RuntimeError("model gone")

    call = make(tmp_path)
    await go(call, "haan", "haan", "haan")
    call.controller.assist = boom
    r = await call.say("bas aise hi")
    assert not r.end_call and call.record.outcome is None


async def test_an_assist_that_finds_nothing_changes_nothing(tmp_path):
    call = make(tmp_path)
    await go(call, "haan", "haan", "haan")
    before = (await _quiet(call))
    call2 = make(tmp_path)
    await go(call2, "haan", "haan", "haan")
    call2.controller.assist = lambda text, stage: None
    assert ids(await call2.say("bas aise hi")) == before


async def _quiet(call):
    return ids(await call.say("bas aise hi"))


# ------------------------------------------------------------ Samvaad is asked everywhere, but only picks among the next questions

async def test_samvad_is_asked_at_the_close_and_for_detours_but_only_to_be_logged(tmp_path):
    asked = []

    def decide(reply):
        asked.append((reply.branch, list(reply.candidates)))
        return {"ranked": [{"id": "goodbye", "score": 0.99}, {"id": "any_more_questions", "score": 0.1}], "guess": False}

    call = make(tmp_path)
    await go(call, "haan", "haan", "haan", "kuch mahine mein", "3000", "mere naam par", "independent house", "lanter 400 sqft", "kal subah", "pune 411038")
    assert call.record.stage == "close"
    call.controller.decider = decide
    r = await call.say("panels कितने साल चलते हैं")  # a question at the close: answered, then the loop prompt
    assert asked and not r.end_call and ids(r)[-1] == "any_more_questions" and r.decided_by == "script"
    asked.clear()
    call2 = make(tmp_path)
    await go(call2, "haan", "haan", "haan", "kuch mahine mein")
    call2.controller.decider = decide
    r = await call2.say("visit free hai kya?")  # a detour answer mid-call
    assert asked and r.decided_by == "script" and not r.end_call and ids(r)[0].startswith(("qa_", "faq_", "deep_"))


# ------------------------------------------------------------ Samvaad-led: applied wherever there is a choice

def picks_with(first_id, score=0.9):
    """A decider that ranks `first_id` first with a normalised score; it also records what it was offered and writes the reading on the turn like the session does."""
    def decide(reply):
        decide.offered = list(reply.candidates)
        decide.turn = decide.call.record.turns[-1] if decide.call.record.turns[-1].speaker == "customer" else next(t for t in reversed(decide.call.record.turns) if t.speaker == "customer")
        decide.turn.chooser = {"ranked": [{"id": first_id, "score": score}], "guess": False}
        guess = score < 0.7
        return {"ranked": [{"id": first_id, "score": score}, {"id": reply.candidates[0], "score": 1 - score}], "guess": guess, "reason": "below_threshold" if guess else None}
    decide.offered = []
    return decide


async def test_samvad_picks_the_next_question_after_a_detour_answer_too(tmp_path):
    call = make(tmp_path)
    await go(call, "haan", "haan", "haan", "kuch mahine mein")  # the bill is asked next
    d = picks_with("ask_meter")
    d.call = call
    call.controller.decider = d
    r = await call.say("panels कितने साल चलते हैं")  # a detour answer, then the pending question: Samvaad may pick another pending one
    assert ids(r)[0].startswith(("qa_", "faq_")) and ids(r)[-1] == "ask_meter" and r.decided_by == "samvad"
    stats = call.record.samvad
    assert stats["choices"] >= 1 and stats["applied"] >= 1 and 0 < stats["share"] <= 1


def make_v7(tmp_path):
    data = yaml.safe_load(content_file("v7/lead_qualification.yaml").read_text(encoding="utf-8"))
    lib = LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path)
    call = TextCall("Ramesh", lib, offline_interpret, objections=ObjectionLibrary(tmp_path / "bank", questions_seed_path=content_file("v7/questions.yaml")))
    call.controller.decider, call.controller.decide_threshold = None, 0.7
    return call


async def test_samvad_can_choose_the_deeper_reply_first_and_the_usual_one_comes_second_never_the_same_twice(tmp_path):
    call = make_v7(tmp_path)
    await go(call, "haan", "haan", "haan", "kuch mahine mein")
    d = picks_with("deep_think_later")
    d.call = call
    call.controller.decider = d
    r = await call.say("abhi nahi, baad mein sochenge")
    assert ids(r)[0] == "deep_think_later" and r.decided_by == "samvad" and "think_later" in call.controller._deep_said
    call.controller.decider = None
    r2 = await call.say("abhi nahi, baad mein sochenge")  # the same concern again: the usual reply now, not the deep one again
    assert ids(r2)[0] == "rebuttal_think_later"
    r3 = await call.say("abhi nahi, baad mein sochenge")
    assert call.record.stage == "callback_time"  # (the third: the expert callback, as before)


async def test_below_the_threshold_the_script_decides_and_the_reading_says_so(tmp_path):
    call = make(tmp_path)
    await go(call, "haan", "haan", "haan", "kuch mahine mein")
    d = picks_with("ask_meter", score=0.6)
    d.call = call
    call.controller.decider = d
    r = await call.say("panels कितने साल चलते हैं")
    turn = next(t for t in reversed(call.record.turns) if t.speaker == "customer")
    assert r.decided_by == "script" and ids(r)[-1] == "ask_bill" and turn.chooser["applied"] is False and turn.chooser["blocked_by"] == "samvad_below_threshold"


async def test_a_slot_in_progress_stays_a_slot_and_nothing_ends_or_starts_a_callback(tmp_path):
    call = make(tmp_path)
    await go(call, "haan", "haan", "haan", "kuch mahine mein", "3000", "mere naam par", "independent house", "lanter 400 sqft")
    assert call.record.stage == "slot"
    for wanted in ("ask_location", "goodbye", "expert_callback_offer", "nq_close"):
        d = picks_with(wanted)
        d.call = call
        call.controller.decider = d
        r = await call.say("panels कितने साल चलते हैं")
        assert call.record.stage in ("slot",) and r.decided_by == "script" and not r.end_call and call.record.outcome is None, wanted


async def test_every_bot_turn_records_who_decided_it(tmp_path):
    call = make(tmp_path)
    await go(call, "haan", "haan", "haan", "kuch mahine mein")
    r = await call.say("3000")
    assert r.decided_by in ("script", "samvad")
