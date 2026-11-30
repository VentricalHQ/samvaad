"""Script 5: the order and lead-ins come from the script's flow block (order, pitch_own_turn, timeline_alone, questions_loop), not from the code."""
import copy

import pytest
import yaml

from voice_agent.flow.controller import flow_problems
from voice_agent.lines import LineLibrary, content_file
from voice_agent.nlu import parsers
from voice_agent.objections import ObjectionLibrary
from voice_agent.textsim import TextCall, offline_interpret

ORDER = ["pitch", "timeline", "bill", "meter", "name_match", "property", "noc", "roof_type", "roof_pipe", "roof_area", "slot", "location"]
FLOW = {"order": ORDER, "pitch_own_turn": True, "timeline_alone": True, "questions_loop": True, "house_after_meter": False}


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def make(tmp_path, **flow):
    data = yaml.safe_load(content_file("v5/lead_qualification.yaml").read_text(encoding="utf-8"))
    data["flow"] = {**data.get("flow", {}), **FLOW, **flow}
    lib = LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path)
    return TextCall("Ramesh", lib, offline_interpret, objections=ObjectionLibrary(tmp_path / "bank", questions_seed_path=content_file("v5/questions.yaml")))


def ids(r):
    return [u.line_id for u in r.utterances if not u.line_id.startswith("ack_")]


async def go(call, *texts):
    call.start()
    r = None
    for t in texts:
        r = await call.say(t)
    return r


def test_the_order_flag_is_checked():
    assert flow_problems({"order": ORDER, "pitch_own_turn": True}) == []
    assert any("slot" in p for p in flow_problems({"order": ["bill", "meter"]}))
    assert any("unknown stages" in p for p in flow_problems({"order": ["slot", "colour"]}))
    assert any("distinct" in p for p in flow_problems({"order": ["slot", "slot"]}))
    assert any("list" in p for p in flow_problems({"order": "slot"}))


async def test_the_pitch_is_its_own_turn_with_a_check_then_timeline_then_bill_then_ownership(tmp_path):
    call = make(tmp_path)
    r = await go(call, "haan", "haan")
    assert ids(r) == ["pitch_visit"] and call.record.stage == "pitch"  # nothing else in that turn
    r = await call.say("haan theek hai")
    assert ids(r) == ["ask_timeline"]
    r = await call.say("kuch mahine mein")
    assert ids(r) == ["ask_bill"]
    r = await call.say("3000")
    assert ids(r) == ["ask_meter"]


async def test_without_the_flags_the_old_flow_is_unchanged(tmp_path):
    call = make(tmp_path, order=None, pitch_own_turn=False, timeline_alone=False, questions_loop=False)
    call.controller._flow.pop("order", None)
    r = await go(call, "haan", "haan")
    assert ids(r)[0] == "pitch_visit" and len(ids(r)) == 2  # the pitch and the first question together


async def test_the_address_is_asked_after_the_slot_then_the_recap(tmp_path):
    call = make(tmp_path)
    r = await go(call, "haan", "haan", "haan", "kuch mahine mein", "3000", "mere naam par", "independent house", "lanter", "400 sqft")
    assert ids(r) == ["close_offer"]
    r = await call.say("kal subah")
    assert ids(r) == ["ask_location"] and call.record.stage == "location"
    r = await call.say("pune 411038")
    assert ids(r)[0].startswith("close_recap") and ids(r)[-1] == "close_whatsapp"
    assert call.record.fields["pincode"] == "411038"


async def test_a_detour_at_the_pitch_comes_back_to_the_pitch_check_not_the_next_question(tmp_path):
    call = make(tmp_path)
    await go(call, "haan", "haan")
    r = await call.say("visit free hai kya?")
    assert ids(r)[-1] == "pitch_visit" and "ask_timeline" not in ids(r)
    returns = {call.controller.lines.line("pitch_visit", "return").text for _ in range(40)}
    assert [u.text for u in r.utterances][-1] in returns
    r = await call.say("haan theek hai")
    assert ids(r) == ["ask_timeline"]


async def test_a_question_at_the_timeline_comes_back_to_the_timeline_return_wording(tmp_path):
    call = make(tmp_path)
    await go(call, "haan", "haan", "haan")
    r = await call.say("visit free hai kya?")
    assert ids(r)[-1] == "ask_timeline"
    returns = {call.controller.lines.line("ask_timeline", "return").text for _ in range(40)}
    assert [u.text for u in r.utterances][-1] in returns


async def test_think_later_at_the_slot_offer_one_rebuttal_then_the_offer_again_then_a_callback(tmp_path):
    call = make(tmp_path)
    r = await go(call, "haan", "haan", "haan", "kuch mahine mein", "3000", "mere naam par", "independent house", "lanter", "400 sqft")
    assert ids(r) == ["close_offer"]
    r = await call.say("soch ke bataunga")
    assert ids(r)[-1] == "close_offer" and ids(r)[0].startswith("rebuttal")
    returns = {call.controller.lines.line("close_offer", "return").text for _ in range(40)}
    assert [u.text for u in r.utterances][-1] in returns
    r = await call.say("abhi soch ke bataunga, baad mein")
    assert "callback" in ids(r)[-1] or call.record.outcome is not None or call.record.stage in ("callback_time", "ended")


# ------------------------------------------------------------ the questions loop

async def to_close(call):
    await go(call, "haan", "haan", "haan", "kuch mahine mein", "3000", "mere naam par", "independent house", "lanter", "400 sqft", "kal subah", "pune 411038")
    assert call.record.stage == "close"


async def test_many_questions_in_a_row_are_each_answered_and_asked_again_with_no_cap(tmp_path):
    call = make(tmp_path)
    await to_close(call)
    for q in ["panels कितने साल चलते हैं", "subsidy कैसे मिलती है", "installation में कितना समय लगता है", "क्या battery ज़रूरी है", "कौन से documents चाहिए"]:
        r = await call.say(q)
        assert ids(r)[-1] == "any_more_questions" and not r.end_call, q
    r = await call.say("nahi, bas")
    assert r.end_call and ids(r)[-1] == "goodbye" and call.record.outcome is not None


async def test_a_yes_without_a_question_invites_it_every_time_until_a_few(tmp_path):
    call = make(tmp_path)
    await to_close(call)
    r = await call.say("जी हां।")
    assert ids(r) == ["invite_question"] and not r.end_call
    r = await call.say("haan ek sawal hai")
    assert ids(r) == ["invite_question"] and not r.end_call
    r = await call.say("panels कितने साल चलते हैं?")
    assert ids(r)[-1] == "any_more_questions"
    r = await call.say("हाँ")
    assert ids(r) == ["invite_question"]


@pytest.mark.parametrize("no", ["नहीं", "बस", "nahi bas", "कुछ नहीं", "no", "ठीक है बस", "नहीं धन्यवाद"])
async def test_a_clear_no_ends_the_call_with_the_goodbye(tmp_path, no):
    call = make(tmp_path)
    await to_close(call)
    r = await call.say(no)
    assert r.end_call and ids(r)[-1] == "goodbye"


async def test_silence_at_the_close_reprompts_once_then_closes(tmp_path):
    call = make(tmp_path)
    await to_close(call)
    r = call.controller.on_silence()
    assert not r.end_call and ids(r)[0] == "reprompt"
    r = call.controller.on_silence()
    assert r.end_call and ids(r)[-1] == "goodbye"


async def test_what_is_volunteered_at_the_first_question_counts_for_every_later_stage(tmp_path):
    call = make(tmp_path)
    r = await go(call, "haan", "haan", "haan",
                 "kuch mahine mein, bill 3000 aata hai, meter mere naam pe hai, lanter ki chhat 400 sqft, independent house hai")
    f = call.record.fields
    assert f["bill_amount"] == 3000 and f["meter_status"] == "self" and f["roof_area_sqft"] == 400 and f["property_type"] == "independent"
    assert ids(r) == ["close_offer"]


def test_the_v5_personas_load_and_carry_their_own_order():
    from voice_agent.sim.personas import load_personas

    personas = load_personas("evals/sim_personas_v5.yaml")
    assert len(personas) == 16 and sum(1 for p in personas if "script_v2" in p) >= 10


async def test_chatter_at_the_pitch_check_is_let_through_not_handed_over(tmp_path):
    call = make(tmp_path)
    await go(call, "haan", "haan")
    for text in ("ये कौन है", "अरे ये कौन बोल रहा है", "hmm kaun hai ye"):
        r = await call.say(text)
        assert not r.end_call and not r.handover, text
    assert call.record.outcome is None


async def test_a_stray_number_after_the_first_questions_is_not_taken_as_the_bill(tmp_path):
    call = make(tmp_path)
    await go(call, "haan", "haan", "haan", "kuch mahine mein", "3000", "mere naam par", "independent house")  # asks the roof next
    before = call.record.fields["bill_amount"]
    await call.say("1000")
    assert call.record.fields["bill_amount"] == before and call.record.outcome is None


def test_a_rent_word_beats_a_stray_na_at_the_meter_question():
    from voice_agent.nlu.parsers import parse_for_stage

    for text in ("Kiraaye mein thodi na lagwa diya jaayega.", "हम किराये पर हैं, नहीं लगवा सकते"):
        r = parse_for_stage("meter", text)
        assert r is None or r.fields.get("meter_status") != "none", text
    assert parse_for_stage("meter", "nahi hai").fields["meter_status"] == "none"  # a real "no meter" still counts


async def test_a_tenant_reply_at_the_ownership_question_goes_to_the_tenant_flow_not_a_no_meter(tmp_path):
    call = make(tmp_path)
    await go(call, "haan", "haan", "haan", "kuch mahine mein", "3000")
    r = await call.say("Kiraaye mein thodi na lagwa diya jaayega.")
    assert "confirm_no_meter" not in ids(r) and call.record.fields.get("property_rented") is True
    assert call.record.fields.get("meter_status") != "none" and not r.end_call
