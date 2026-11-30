"""The objections and Q&A banks are versioned with the script: a row tagged `script: N` is used by calls on script N only, so making a version
live (or rolling back) switches the rebuttals and answers along with the lines."""
import pytest
import yaml

from voice_agent.flow.record import CallRecord
from voice_agent.lines import LineLibrary, content_file
from voice_agent.nlu import parsers
from voice_agent.objections import ObjectionLibrary
from voice_agent.textsim import TextCall, offline_interpret


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def bank(tmp_path, v2=True):
    return ObjectionLibrary(tmp_path, seed_path=content_file("objections.yaml"), questions_seed_path=content_file("questions.yaml"),
                            extra_seed_paths=[content_file("v2/objections.yaml")] if v2 else [],
                            extra_questions_paths=[content_file("v2/questions.yaml")] if v2 else [])


def texts(path, type_, kind):
    rows = yaml.safe_load(open(content_file(path), encoding="utf-8"))
    return {r["text"] for r in rows if r["type"] == type_ and r["kind"] == kind}


def test_a_rebuttal_is_picked_from_the_rows_of_the_scripts_major_version(tmp_path):
    lib = bank(tmp_path)
    v1, v2 = texts("objections.yaml", "price", "rebuttal"), texts("v2/objections.yaml", "price", "rebuttal")
    assert v1 and v2 and not v1 & v2
    assert {lib.pick("price", "rebuttal", major=1) for _ in range(20)} <= v1
    assert {lib.pick("price", "rebuttal", major=2) for _ in range(20)} <= v2
    assert lib.pick("price", "reassure", major=2) in texts("v2/objections.yaml", "price", "reassure")


def test_a_qa_answer_follows_the_script_version_and_the_examples_are_shared(tmp_path):
    lib = bank(tmp_path)
    a1, a2 = lib.qa_answer("panel_life", major=1), lib.qa_answer("panel_life", major=2)
    assert a1["answer_text"] != a2["answer_text"] and len(a2["answer_text"].split()) <= 18
    for major in (1, 2):
        assert lib.match_question("panels कितने साल चलते हैं", major=major)["answer_id"] == "panel_life"
    assert lib.match_question("panels कितने साल चलते हैं", major=2)["answer_text"] == a2["answer_text"]


def test_an_older_library_whose_seed_rows_have_no_tag_still_yields_to_the_new_rows(tmp_path):
    lib = bank(tmp_path, v2=False)
    for item in lib._items:  # a deployment from before the tags: the seed rows carry none
        item.pop("script", None)
    lib._save()
    lib = ObjectionLibrary(tmp_path, seed_path=content_file("objections.yaml"), questions_seed_path=content_file("questions.yaml"),
                           extra_seed_paths=[content_file("v2/objections.yaml")], extra_questions_paths=[content_file("v2/questions.yaml")])
    assert {lib.pick("price", "rebuttal", major=1) for _ in range(20)} <= texts("objections.yaml", "price", "rebuttal")
    assert {lib.pick("price", "rebuttal", major=2) for _ in range(20)} <= texts("v2/objections.yaml", "price", "rebuttal")


def test_a_rebuttal_written_in_the_console_applies_to_every_version(tmp_path):
    lib = bank(tmp_path)
    lib.add("price", "rebuttal", "समझ सकती हूँ जी, visit free है।", created_by="console")
    assert "समझ सकती हूँ जी, visit free है।" in {lib.pick("price", "rebuttal", major=m) for m in (1, 2) for _ in range(40)}
    assert "समझ सकती हूँ जी, visit free है।" in {lib.pick("price", "rebuttal", major=2) for _ in range(40)}


def test_a_later_script_uses_the_rows_of_the_highest_earlier_one_until_it_has_its_own(tmp_path):
    lib = bank(tmp_path)
    v2 = texts("v2/objections.yaml", "price", "rebuttal")
    assert {lib.pick("price", "rebuttal", major=3) for _ in range(30)} <= v2  # script 3 has none yet: it uses script 2's
    row = lib._entry("price", "rebuttal", "समझ सकती हूँ जी, visit में सब साफ़ हो जाएगा।", ["all"], "approved", "seed")
    row["script"] = "3"
    lib._items.append(row)
    assert {lib.pick("price", "rebuttal", major=3) for _ in range(30)} == {row["text"]}  # now its own, and script 2 keeps its rows
    assert {lib.pick("price", "rebuttal", major=2) for _ in range(30)} <= v2
    assert {lib.pick("price", "rebuttal", major=1) for _ in range(30)} <= texts("objections.yaml", "price", "rebuttal")


def test_a_type_with_no_tagged_row_for_an_earlier_version_still_falls_back_to_the_highest_before(tmp_path):
    lib = bank(tmp_path)
    lib._items[:] = [i for i in lib._items if not (i["type"] == "price" and i.get("script") == "2" and i["kind"] == "rebuttal")]
    assert lib.pick("price", "rebuttal", major=2) in texts("objections.yaml", "price", "rebuttal")  # script 1's rows, the highest earlier


async def call_with(tmp_path, script, lib):
    lines = LineLibrary.load(content_file(script), "t", tmp_path)
    call = TextCall("Pankaj", lines, offline_interpret, objections=lib)
    call.start()
    return call, lines


async def test_a_call_says_the_rebuttal_of_its_own_script_version_while_another_call_uses_the_other(tmp_path):
    lib = bank(tmp_path / "bank")
    v1_call, _ = await call_with(tmp_path, "lead_qualification.yaml", lib)
    v2_call, _ = await call_with(tmp_path, "v2/lead_qualification.yaml", lib)
    for call in (v1_call, v2_call):
        await call.say("haan")
    await v1_call.say("haan"), await v1_call.say("haan")  # (the v1 intro, consent, open question, permission)
    await v2_call.say("haan")
    r1 = await v1_call.say("solar bahut mehenga hota hai")
    r2 = await v2_call.say("solar bahut mehenga hota hai")
    t1 = next(u.text for u in r1.utterances if u.line_id == "rebuttal_price")
    t2 = next(u.text for u in r2.utterances if u.line_id == "rebuttal_price")
    assert t1 in texts("objections.yaml", "price", "rebuttal") and t2 in texts("v2/objections.yaml", "price", "rebuttal")


def test_script_3_has_shorter_answers_of_its_own_and_script_2_keeps_its_rows(tmp_path):
    from voice_agent.objections import ObjectionLibrary as L

    lib = L(tmp_path, seed_path=content_file("objections.yaml"), questions_seed_path=content_file("questions.yaml"),
            extra_seed_paths=[content_file("v2/objections.yaml"), content_file("v3/objections.yaml")],
            extra_questions_paths=[content_file("v2/questions.yaml"), content_file("v3/questions.yaml")])
    v3 = {e["id"]: e["answer"] for e in yaml.safe_load(open(content_file("v3/questions.yaml"), encoding="utf-8")) if str(e.get("script")) == "3"}
    v2 = {e["id"]: e["answer"] for e in yaml.safe_load(open(content_file("v2/questions.yaml"), encoding="utf-8"))}
    topic = next(t for t in v3 if v3[t] != v2[t])
    assert lib.qa_answer(topic, major=3)["answer_text"] == v3[topic] and lib.qa_answer(topic, major=2)["answer_text"] == v2[topic]
    kept = next(t for t in v2 if t not in v3)  # a topic script 3 did not reword: it still says script 2's
    assert lib.qa_answer(kept, major=3)["answer_text"] == v2[kept]
    assert len(v3[topic].split()) <= 15
