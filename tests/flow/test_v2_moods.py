"""Script v2: a question is worded to follow the last answer (after_<topic>), and comes back from a detour in its "return" wording; a re-ask
never uses either."""
import pytest

from voice_agent.lines import LineLibrary, content_file
from voice_agent.nlu import parsers
from voice_agent.objections import ObjectionLibrary
from voice_agent.textsim import TextCall, offline_interpret


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def make(tmp_path):
    lines = LineLibrary.load(content_file("v2/lead_qualification.yaml"), "t", tmp_path)
    bank = ObjectionLibrary(tmp_path / "bank", questions_seed_path=content_file("v2/questions.yaml"))
    return TextCall("Pankaj", lines, offline_interpret, objections=bank), lines


async def go(call, *said):
    call.start()
    r = None
    for t in said:
        r = await call.say(t)
    return r


def variants(lines, line_id, mood):
    return set(lines._entries[line_id]["text"][mood])


def question(r):
    return r.utterances[-1]


async def test_each_question_follows_the_answer_before_it(tmp_path):
    call, lines = make(tmp_path)
    r = await go(call, "haan", "haan")
    assert [u.line_id for u in r.utterances] == ["pitch_visit", "ask_bill"] and question(r).text in variants(lines, "ask_bill", "after_pitch")
    r = await call.say("3000")
    assert question(r).line_id == "ask_meter" and question(r).text in variants(lines, "ask_meter", "after_bill")
    r = await call.say("mere naam par")
    assert question(r).line_id == "ask_roof_combo" and question(r).text in variants(lines, "ask_roof_combo", "after_meter")
    r = await call.say("lanter 400 sqft")
    assert question(r).line_id == "ask_property" and question(r).text in variants(lines, "ask_property", "after_roof")
    r = await call.say("independent house")
    assert question(r).line_id == "ask_location" and question(r).text in variants(lines, "ask_location", "after_property")


async def test_the_pending_question_comes_back_in_its_return_wording_after_an_answer_a_rebuttal_or_feedback(tmp_path):
    call, lines = make(tmp_path)
    await go(call, "haan", "haan", "3000")
    r = await call.say("subsidy कैसे मिलती है?")
    assert r.utterances[0].line_id.startswith("qa_") and question(r).line_id == "ask_meter" and question(r).text in variants(lines, "ask_meter", "return")
    r = await call.say("bahut mehenga hota hai solar")
    assert r.utterances[0].line_id == "rebuttal_price" and question(r).text in variants(lines, "ask_meter", "return")
    r = await call.say("pronunciation galat hai aapka")
    assert question(r).line_id == "ask_meter" and question(r).text in variants(lines, "ask_meter", "return")


async def test_a_re_ask_uses_the_plain_wording_with_a_reason_never_after_or_return(tmp_path):
    call, lines = make(tmp_path)
    await go(call, "haan", "haan", "3000")
    r = await call.say("hmm kuch")  # unclear: the meter question once more
    ids = [u.line_id for u in r.utterances]
    assert "ask_meter" in ids
    assert question(r).text not in variants(lines, "ask_meter", "after_bill") | variants(lines, "ask_meter", "return")


async def test_a_hurried_call_never_gets_the_long_variants(tmp_path):
    call, lines = make(tmp_path)
    r = await go(call, "haan", "haan jaldi boliye", "3000")
    assert question(r).line_id == "ask_meter" and question(r).text in variants(lines, "ask_meter", "brisk")
    r = await call.say("subsidy कैसे मिलती है?")
    assert question(r).text in variants(lines, "ask_meter", "brisk")


async def test_a_question_asked_to_be_repeated_uses_its_repeat_wording_when_it_has_one(tmp_path):
    import copy

    import yaml

    data = yaml.safe_load(content_file("v2/lead_qualification.yaml").read_text(encoding="utf-8"))
    for e in data["lines"]:
        if e["id"] == "ask_meter":
            e["text"]["repeat"] = ["सरकारी बिजली का meter, किसके नाम पर है?"]
    lines = LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path)
    call = TextCall("Pankaj", lines, offline_interpret)
    r = await go(call, "haan", "haan", "3000")
    assert question(r).line_id == "ask_meter"
    r = await call.say("kya? dobara bolo")
    assert question(r).text == "सरकारी बिजली का meter, किसके नाम पर है?"
    plain, _ = make(tmp_path)  # no repeat wording in the file: the plain question as before
    r = await go(plain, "haan", "haan", "3000")
    r = await plain.say("kya? dobara bolo")
    assert question(r).line_id == "ask_meter"


async def test_a_repeat_without_a_repeat_wording_gets_the_short_brisk_wording(tmp_path):
    import copy

    import yaml

    data = yaml.safe_load(content_file("v2/lead_qualification.yaml").read_text(encoding="utf-8"))
    for e in data["lines"]:
        if e["id"] == "ask_meter":
            e["text"].pop("repeat", None)  # (whatever the file says: this line has no repeat wording here)
    lines = LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path)
    call = TextCall("Pankaj", lines, offline_interpret)
    await go(call, "haan", "haan", "3000")
    r = await call.say("kya? dobara bolo")
    assert question(r).line_id == "ask_meter" and question(r).text in variants(lines, "ask_meter", "brisk")
