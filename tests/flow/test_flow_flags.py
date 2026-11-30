"""A script's `flow:` header turns on behaviours the code has but older scripts must not get. No flag means exactly the behaviour of 2.0."""
import copy

import pytest
import yaml

from voice_agent import script_store as ss
from voice_agent.flow.controller import FLOW_FLAGS, Controller
from voice_agent.flow.record import CallRecord
from voice_agent.lines import LineLibrary, content_file, content_path
from voice_agent.nlu import parsers
from voice_agent.script_version import script_info
from voice_agent.textsim import TextCall, offline_interpret


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def v2(tmp_path, **flow):
    data = yaml.safe_load(content_file("v2/lead_qualification.yaml").read_text(encoding="utf-8"))
    if flow:
        data["flow"] = flow
    return LineLibrary.from_data(copy.deepcopy(data), "t", tmp_path), data


def ids(r):
    return [u.line_id for u in r.utterances]


async def run_to_meter_answer(call, owner):
    call.start()
    r = None
    for t in ("haan", "haan", "3000", owner):
        r = await call.say(t)
    return r


def test_the_flow_header_is_part_of_the_library_and_of_the_hash(tmp_path):
    lines, data = v2(tmp_path, ack_rate=0.35)
    assert lines.flow == {"ack_rate": 0.35}
    plain, plain_data = v2(tmp_path)
    assert plain.flow == {} and script_info(data)["hash"] != script_info(plain_data)["hash"]


def test_a_flag_sets_the_ack_rate_and_no_flag_leaves_the_default(tmp_path):
    for flow, expected in (({"ack_rate": 0.35}, 0.35), ({}, 0.25)):
        lines, _ = v2(tmp_path, **flow)
        call = TextCall("P", lines, offline_interpret)
        call.start()
        assert call.controller.ack_rate == expected


async def test_the_house_name_comes_straight_after_the_meter_when_the_flag_is_on(tmp_path):
    plain, _ = v2(tmp_path)
    r = await run_to_meter_answer(TextCall("P", plain, offline_interpret), "papa ke naam par hai")
    assert ids(r)[-1] == "ask_roof_combo"  # (as in 2.0: the house comes after the location)
    lines, _ = v2(tmp_path, house_after_meter=True)
    call = TextCall("P", lines, offline_interpret)
    r = await run_to_meter_answer(call, "papa ke naam par hai")
    assert ids(r)[-1] == "ask_house_name"
    r = await call.say("haan ghar bhi unhi ke naam par hai")
    assert ids(r)[-1] == "ask_roof_combo" and "name_match" in call.record.fields


async def test_a_meter_in_the_customers_own_name_never_asks_the_house_name(tmp_path):
    lines, _ = v2(tmp_path, house_after_meter=True)
    r = await run_to_meter_answer(TextCall("P", lines, offline_interpret), "mere naam par hai")
    assert ids(r)[-1] == "ask_roof_combo"


def test_an_unknown_flag_or_a_wrong_type_is_refused_on_import():
    store = ss.ScriptStore(ss.MemoryRepo())
    store.seed(content_path())
    data = yaml.safe_load(content_file("v2/lead_qualification.yaml").read_text(encoding="utf-8"))
    with pytest.raises(ss.Invalid, match="unknown flow flag"):
        store.import_content({"lines": data["lines"], "faq": data["faq"], "flow": {"turbo": True}}, "2.0.0")
    with pytest.raises(ss.Invalid, match="ack_rate"):
        store.import_content({"lines": data["lines"], "faq": data["faq"], "flow": {"ack_rate": "high"}}, "2.0.0")
    assert set(FLOW_FLAGS) >= {"ack_rate", "house_after_meter"}


def test_the_flow_block_is_stored_with_the_script_and_changing_it_needs_a_major_version():
    store = ss.ScriptStore(ss.MemoryRepo())
    store.seed(content_path())
    data = yaml.safe_load(content_file("v2/lead_qualification.yaml").read_text(encoding="utf-8"))
    base = {"lines": data["lines"], "faq": data["faq"]}
    store.import_content(base, "2.0.0")
    with pytest.raises(ss.Invalid, match="major"):
        store.import_content({**base, "flow": {"ack_rate": 0.35}}, "2.0.1")
    meta = store.import_content({**base, "flow": {"ack_rate": 0.35}}, "3.0.0")
    assert meta["bump_reason"].startswith("major") and "flow" in meta["bump_reason"]
    assert store.get("3.0.0")["content"]["flow"] == {"ack_rate": 0.35}
    tmp = store.view("3.0.0")
    assert tmp["flow"] == {"ack_rate": 0.35}
    edited = store.edit("3.0.0", [{"line_id": "ask_bill", "index": 0, "text": "और आपका महीने का बिजली बिल लगभग कितना आता है, बताइए?"}], "n", "t")
    assert store.get(edited["version"])["content"]["flow"] == {"ack_rate": 0.35}  # an edit keeps the flags


# ---------------------------------------------------------------- negative_ack: acknowledge a negative turn and move on (F17)

from voice_agent.nlu.types import Intent, Interpretation, Sentiment  # noqa: E402


async def negative_call(tmp_path, **flow):
    lines, data = v2(tmp_path, **flow)

    async def interpret(text, record):
        if text == "bakwaas planning hai tumhari":
            return Interpretation(Intent.OBJECTION, {"objection_type": "price"}, sentiment=Sentiment.IRRITATED, source="llm")
        return Interpretation(Intent.OTHER, {}, source="llm")

    call = TextCall("Pankaj", lines, interpret)
    call.start()
    for t in ("haan", "haan", "3000"):
        await call.say(t)
    return call


async def test_without_the_flag_a_second_objection_gets_its_rebuttal_as_before(tmp_path):
    call = await negative_call(tmp_path)
    r = await call.say("solar bahut mehenga hota hai")
    assert ids(r)[0] == "rebuttal_price"
    r = await call.say("barish mein toh kaam nahi karega")
    assert ids(r)[0] == "rebuttal_monsoon"


async def test_with_the_flag_the_second_objection_of_another_type_is_acknowledged_and_the_call_moves_on(tmp_path):
    call = await negative_call(tmp_path, negative_ack=True)
    r = await call.say("solar bahut mehenga hota hai")
    assert ids(r)[0] == "rebuttal_price"  # the first, calm objection keeps today's rebuttal
    r = await call.say("barish mein toh kaam nahi karega")
    assert ids(r)[0] == "apology_short" and not any(i.startswith("rebuttal_") for i in ids(r))
    assert ids(r)[-1] == "ask_meter" and r.utterances[-1].text in {t for t in call.controller.lines._entries["ask_meter"]["text"]["brisk"]}
    assert call.record.fields["objections"] == ["price", "monsoon"]


async def test_with_the_flag_an_irritated_first_objection_is_acknowledged_too(tmp_path):
    call = await negative_call(tmp_path, negative_ack=True)
    r = await call.say("bakwaas planning hai tumhari")
    assert ids(r)[0] == "apology_short" and "rebuttal_price" not in ids(r) and ids(r)[-1] == "ask_meter"


async def test_not_interested_and_a_repeat_of_the_same_objection_keep_their_paths(tmp_path):
    call = await negative_call(tmp_path, negative_ack=True)
    r = await call.say("interested nahi hoon")
    assert ids(r)[0] == "rebuttal_not_interested"
    call = await negative_call(tmp_path, negative_ack=True)
    await call.say("solar bahut mehenga hota hai")
    r = await call.say("bahut mehenga hai yaar")
    assert ids(r)[0].startswith(("reassure_", "rebuttal_")) or r.end_call  # (the same type again: the existing reassurance or callback)
