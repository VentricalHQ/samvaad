"""Three flow fixes from the replay of real human calls: a bank match needs more than one shared word, an unmatched question is noted and the call goes
on, and rent words ask about ownership once, with the ownership disqualification always confirmed."""
import copy

import pytest
import yaml

from voice_agent.flow.record import Outcome
from voice_agent.lines import LineLibrary, content_file, content_path
from voice_agent.nlu import parsers
from voice_agent.objections import ObjectionLibrary
from voice_agent.textsim import TextCall, offline_interpret


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def bank(tmp_path):
    return ObjectionLibrary(tmp_path / "bank", seed_path=content_file("objections.yaml"), questions_seed_path=content_file("questions.yaml"),
                            extra_seed_paths=[content_file("v2/objections.yaml"), content_file("v3/objections.yaml")],
                            extra_questions_paths=[content_file("v2/questions.yaml"), content_file("v3/questions.yaml")])


def v3(tmp_path, **flow):
    data = yaml.safe_load(content_file("v3/lead_qualification.yaml").read_text(encoding="utf-8"))
    data["flow"] = {**data.get("flow", {}), **flow}
    return LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path)


def v1(tmp_path):
    return LineLibrary.load(content_path(), "t", tmp_path)


async def go(call, *said):
    call.start()
    r = None
    for t in said:
        r = await call.say(t)
    return r


def ids(r):
    return [u.line_id for u in r.utterances]


# ---------------------------------------------------------------- (1) a bank match needs more than one shared word

TRUST = "Yeh pata nahi kahan banati hai aap log, iska koi pata hi nahi kaun si company hai"


def test_a_bank_match_on_one_shared_word_is_not_a_match_when_the_flag_asks_for_two(tmp_path):
    lib = bank(tmp_path)
    questions = ["Tata ka aa raha hai, Microtek ka aa raha hai, Luminous ka aa raha hai panels", "Kitna AC chalayega?", "panels kitne saal chalte hain?"]
    for text in questions:
        loose, strict = lib.match_question(text, major=3), lib.match_question(text, major=3, min_shared=2)
        assert strict is None or loose is not None
    assert lib.match_question("panels kitne saal chalte hain?", major=3, min_shared=2)["answer_id"] == "panel_life"
    assert lib.match_question("net metering kya hota hai", major=3, min_shared=2)["answer_id"] == "net_metering"
    stricter = [lib.match_question(t, major=3, min_shared=2) for t in (TRUST, "Tata ka aa raha hai, Microtek ka aa raha hai")]
    assert all(m is None or m["answer_id"] != "ac_on_solar" for m in stricter)


async def test_the_flag_reaches_the_controller_and_is_off_by_default(tmp_path):
    call = TextCall("P", v3(tmp_path), offline_interpret, objections=bank(tmp_path))
    call.start()
    assert call.controller._flow["bank_two_words"] is True
    plain = TextCall("P", v1(tmp_path), offline_interpret, objections=bank(tmp_path))
    plain.start()
    assert "bank_two_words" not in plain.controller._flow


# ---------------------------------------------------------------- (2) an unmatched question is noted and the call goes on

QUESTION = "Aapka office kitni manzil ki building mein hai, lift hai kya wahan?"


async def test_with_the_flag_a_question_nothing_matches_is_noted_and_the_pending_question_comes_back(tmp_path):
    call = TextCall("P", v3(tmp_path), offline_interpret, objections=bank(tmp_path))
    await go(call, "haan", "haan", "3000")
    r = await call.say(QUESTION)
    assert "question_noted" in ids(r) and ids(r)[-1] == "ask_meter" and "reask_prefix" not in ids(r)
    assert QUESTION.rstrip("?") in call.record.fields["questions"]


async def test_without_the_flag_an_unmatched_question_is_asked_again_as_before(tmp_path):
    call = TextCall("P", v3(tmp_path, note_questions=False), offline_interpret, objections=bank(tmp_path))
    await go(call, "haan", "haan", "3000")
    r = await call.say(QUESTION)
    assert "question_noted" not in ids(r)


async def test_an_answer_with_a_question_mark_in_it_is_still_an_answer(tmp_path):
    call = TextCall("P", v3(tmp_path), offline_interpret, objections=bank(tmp_path))
    await go(call, "haan", "haan", "3000")
    r = await call.say("mere naam par hai, aur kya chahiye?")
    assert "question_noted" not in ids(r) and call.record.fields["meter_status"] == "self"


# ---------------------------------------------------------------- (3) rent words ask about ownership once, and ownership is confirmed

RENT = "Kiraaye mein thodi na lagwa diya jaayega."


async def test_with_the_flag_rent_words_ask_the_owner_permission_question_once(tmp_path):
    call = TextCall("P", v3(tmp_path), offline_interpret, objections=bank(tmp_path))
    r = await go(call, "haan", "haan", "3000", "mere naam par", RENT)
    assert call.record.fields["property_rented"] is True and ids(r)[-1] == "ask_rent_permission"
    r = await call.say("haan malik se ho jayega")
    assert call.record.fields["noc_ok"] is True and ids(r)[-1] != "ask_rent_permission" and call.record.outcome is None
    assert [t.line_id for t in call.record.turns if t.speaker == "bot"].count("ask_rent_permission") == 1


async def test_a_no_to_the_owner_permission_is_confirmed_before_the_call_ends(tmp_path):
    call = TextCall("P", v3(tmp_path), offline_interpret, objections=bank(tmp_path))
    await go(call, "haan", "haan", "3000", "mere naam par", RENT)
    r = await call.say("nahi malik nahi manega")
    assert ids(r) == ["confirm_no_noc"] and call.record.outcome is None
    r = await call.say("haan")
    assert r.end_call and call.record.sub_outcome == "Non Qualified - No NOC / Roof Ownership Issue"


async def test_a_correction_at_the_confirmation_clears_it_and_the_call_goes_on(tmp_path):
    call = TextCall("P", v3(tmp_path), offline_interpret, objections=bank(tmp_path))
    await go(call, "haan", "haan", "3000", "mere naam par", RENT, "nahi malik nahi manega")
    r = await call.say("nahi nahi, ho jayega")
    assert call.record.outcome is None and not r.end_call


async def test_without_the_flag_rent_words_change_nothing(tmp_path):
    call = TextCall("P", v3(tmp_path, rent_check=False), offline_interpret, objections=bank(tmp_path))
    r = await go(call, "haan", "haan", "3000", "mere naam par", RENT)
    assert "property_rented" not in call.record.fields and "ask_rent_permission" not in ids(r)


@pytest.mark.parametrize("make", ["v1", "v3"])
async def test_the_ownership_disqualification_is_confirmed_in_every_script(tmp_path, make):
    lines = v1(tmp_path) if make == "v1" else v3(tmp_path)
    call = TextCall("P", lines, offline_interpret, objections=bank(tmp_path))
    start = ["haan", "haan", "haan", "haan"] if make == "v1" else ["haan", "haan"]
    await go(call, *start, "3000", "mere naam par", "lanter 400 sqft", "apartment hai")
    r = await call.say("nahi")
    assert ids(r) == ["confirm_no_noc"] and call.record.outcome is None
    r = await call.say("haan sahi hai")
    assert r.end_call and call.record.sub_outcome == "Non Qualified - No NOC / Roof Ownership Issue"
