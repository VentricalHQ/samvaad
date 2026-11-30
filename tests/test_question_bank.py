"""The Q&A bank in the objections library: seeding from content/questions.yaml, matching, and the controller answering from it."""
import random

import pytest

from voice_agent.evals import questions as q_eval
from voice_agent.flow.controller import Controller, Utterance
from voice_agent.flow.record import CallRecord
from voice_agent.lines import content_file
from voice_agent.nlu import parsers
from voice_agent.nlu.parsers import looks_like_question
from voice_agent.nlu.types import Intent, Interpretation
from voice_agent.objections import ObjectionLibrary, open_library


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def bank(tmp_path):
    return ObjectionLibrary(tmp_path, questions_seed_path=content_file("questions.yaml"))


def test_the_bank_is_seeded_as_topics_with_phrasings_and_one_answer_each(tmp_path):
    L = bank(tmp_path)
    topics = L.topics()
    assert len(topics) >= 50 and "net_metering" in topics and "basics" not in topics
    assert len(L.items(kind="example", type="net_metering")) >= 3
    answer = L.items(kind="rebuttal", type="net_metering")
    assert len(answer) == 1 and "grid" in answer[0]["text"] and answer[0]["status"] == "approved"
    assert L.items(kind="rebuttal", type="price_total")[0]["defer"] is True and "defer" not in answer[0]
    assert len(ObjectionLibrary(tmp_path, questions_seed_path=content_file("questions.yaml")).items()) == len(L.items())  # idempotent
    assert L.question_index()["net_metering"].startswith("net_metering: ")
    assert L.qa_answer("net_metering")["defer"] is False and L.qa_answer("nope") is None


def test_the_topics_never_leak_into_the_objection_parser_or_the_few_shot_hints(tmp_path):
    L = bank(tmp_path)
    assert parsers.parse_objection("net metering क्या होता है") is None and L.similar("net metering क्या होता है") == []
    assert L.similar("net metering क्या होता है", k=3, questions=True)[0]["type"] == "net_metering"


def test_an_answer_is_a_rebuttal_so_it_is_claims_checked_and_a_topic_without_one_is_not_matched(tmp_path):
    L = ObjectionLibrary(tmp_path)
    L.add("inverter_cost", "example", "inverter kitne ka aata hai")
    assert L.match_question("inverter kitne ka aata hai") is None  # no answer yet
    with pytest.raises(ValueError, match="number|price"):
        L.add("inverter_cost", "rebuttal", "सिर्फ ₹500")
    with pytest.raises(ValueError, match="unknown type"):
        L.add("Not A Topic!", "example", "x")
    answer = L.add("inverter_cost", "rebuttal", "expert visit पर बता देंगे", defer=True)
    found = L.match_question("inverter kitne ka aata hai")
    assert found["answer_id"] == "inverter_cost" and found["defer"] is True
    L.update(answer["id"], status="suggested")
    assert L.match_question("inverter kitne ka aata hai") is None  # only approved answers are spoken


def test_a_rejected_entry_is_hidden_but_remembered(tmp_path):
    L = ObjectionLibrary(tmp_path)
    e = L.add("price", "example", "kharcha zyada", status="suggested", created_by="real_call", reason="missed", call_id="c1", turn_index=3)
    assert L.get(e["id"])["source"] == "real_call" and L.get(e["id"])["reason"] == "missed" and L.get(e["id"])["turn_index"] == 3
    L.update(e["id"], status="rejected")
    assert L.items() == [] and len(L.items(status="rejected")) == 1
    with pytest.raises(ValueError, match="duplicate"):
        L.add("price", "example", "kharcha zyada", status="suggested")
    assert parsers.parse_objection("kharcha zyada") is None


def test_the_question_eval_meets_its_bar_and_makes_no_false_alarms(tmp_path):
    report = q_eval.run(bank(tmp_path), q_eval.load_cases())
    assert report["positives"] >= 100 and len({c["expect"]["answer_id"] for c in q_eval.load_cases() if c["expect"]["answer_id"]}) >= 50
    assert report["negatives"] >= 20 and report["false_alarms"] == []
    assert report["accuracy"] >= 0.8, report["wrong"]


@pytest.mark.parametrize("text,asks", [("net metering क्या होता है", True), ("battery लगानी पड़ेगी?", True), ("do you give warranty", True),
                                       ("3000 आता है", False), ("लेंटर वाली छत है", False), ("haan boliye", False)])
def test_what_looks_like_a_question(text, asks):
    assert looks_like_question(text) is asks


# ---- the controller answers from the bank

class Lines:
    def line(self, line_id, mood="normal", **values):
        if line_id in ("ack_bill", "ack_city", "summary_before_slots") or (line_id.startswith("faq_") and line_id != "faq_again_prefix"):
            raise KeyError(line_id)
        return Utterance(line_id, line_id, "warm", None)


def make(tmp_path, llm=None):
    calls = []

    async def interpret(text, record):
        calls.append(text)
        return llm or Interpretation(Intent.OTHER, {}, source="llm")

    rec = CallRecord(call_id="c1", lead_name="Pankaj", started_at=0.0)
    c = Controller(rec, Lines(), interpret, rng=random.Random(1), ack_rate=0.0, objections=bank(tmp_path))
    return c, rec, calls


def ids(r):
    return [u.line_id for u in r.utterances]


async def at_location(c):
    c.start()
    for t in ["haan"] * 4 + ["3000", "haan hai", "lanter", "400 sqft", "independent house"]:
        await c.on_customer(t)


async def test_a_bank_question_is_answered_without_the_llm_and_the_question_asked_again(tmp_path):
    c, rec, calls = make(tmp_path)
    await at_location(c)
    r = await c.on_customer("net metering क्या होता है")
    assert ids(r) == ["qa_net_metering", "ask_location"] and "grid" in r.utterances[0].text and r.utterances[0].audio_path is None
    assert calls == [] and rec.attempts.get("faq") == 1
    r = await c.on_customer("net metering क्या होता है")  # asked again: "as I said"
    assert ids(r)[:2] == ["faq_again_prefix", "qa_net_metering"]


async def test_a_question_that_only_defers_is_also_noted_for_the_expert(tmp_path):
    c, rec, calls = make(tmp_path)
    await at_location(c)
    r = await c.on_customer("solar की price क्या है?")
    assert ids(r)[0] == "qa_price_total" and "expert" in r.utterances[0].text
    assert rec.fields["questions"] == ["solar की price क्या है"]


async def test_a_statement_is_never_taken_for_a_question_and_the_answer_still_wins(tmp_path):
    c, rec, calls = make(tmp_path)
    await at_location(c)
    r = await c.on_customer("मेरा pincode 411038 है")
    assert rec.fields["pincode"] == "411038" and not any(i.startswith("qa_") for i in ids(r))


async def test_the_llm_can_pick_a_bank_id_too(tmp_path):
    c, rec, calls = make(tmp_path, llm=Interpretation(Intent.QUESTION, {}, faq_id="battery_needed", source="llm"))
    await at_location(c)
    r = await c.on_customer("अच्छा ठीक है पर एक चीज़ समझ नहीं आई ज़रा खुलकर बताइए")
    assert ids(r)[0] == "qa_battery_needed" and len(calls) == 1


async def test_an_unknown_question_id_is_noted_not_a_crash(tmp_path):
    c, rec, calls = make(tmp_path, llm=Interpretation(Intent.QUESTION, {}, faq_id="no_such_thing", source="llm"))
    await at_location(c)
    r = await c.on_customer("कुछ अजीब सा सवाल है जो bank में नहीं है")
    assert ids(r)[0] == "question_noted"


async def test_the_open_library_ships_the_bank(tmp_path):
    from voice_agent.config import Settings

    L = open_library(Settings(sarvam_api_key="x", data_dir=tmp_path))
    assert L.match_question("battery चाहिए क्या")["answer_id"] == "battery_needed" and L.items(kind="example")
