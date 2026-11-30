"""Reading a human tele-caller's call: roles, turns, analysis and the comparison with the bot's approved lines. The chat is a fake."""
import json

import pytest

from voice_agent.nlu import human_call as hc
from voice_agent.nlu import parsers
from voice_agent.objections import ObjectionLibrary


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


SEGMENTS = [
    {"speaker": "0", "start_s": 0.0, "end_s": 3.0, "text": "Namaste, main Rahul SolarSquare se bol raha hoon"},
    {"speaker": "0", "start_s": 3.0, "end_s": 5.0, "text": "Aap solar ke baare mein soch rahe the?"},
    {"speaker": "1", "start_s": 5.5, "end_s": 7.0, "text": "haan par solar bahut mehenga hota hai"},
    {"speaker": "0", "start_s": 7.5, "end_s": 12.0, "text": "Samajh sakta hoon ji, par pehle free visit hota hai, phir expert batate hain"},
    {"speaker": "1", "start_s": 12.5, "end_s": 14.0, "text": "net metering kya hota hai"},
    {"speaker": "0", "start_s": 14.5, "end_s": 18.0, "text": "Bijli ka meter dono taraf ginta hai ji"},
    {"speaker": "1", "start_s": 18.5, "end_s": 19.0, "text": "theek hai kal aa jao 9876543210"},
]


def fake_chat(**replies):
    """replies: roles=, analysis=, compare= (dicts or raw strings), picked by a keyword of the system prompt."""
    seen = []

    def chat(messages):
        seen.append(messages)
        system = messages[0]["content"]
        key = "roles" if "which speaker" in system else "compare" if "comparisons" in system else "analysis"
        reply = replies[key]
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, str) else json.dumps(reply)

    chat.seen = seen
    chat.model_name = "fake-model"
    return chat


def test_roles_from_the_model():
    chat = fake_chat(roles={"roles": {"0": "agent", "1": "customer"}})
    assert hc.assign_roles(chat, SEGMENTS) == {"0": "agent", "1": "customer"}


def test_roles_swapped_by_the_model():
    chat = fake_chat(roles={"roles": {"0": "customer", "1": "agent"}})
    assert hc.assign_roles(chat, SEGMENTS) == {"0": "customer", "1": "agent"}


@pytest.mark.parametrize("bad", ["not json", {"roles": {"0": "agent", "1": "agent"}}, {"roles": {"0": "agent"}},
                                 {"roles": {"0": "agent", "1": "robot"}}, {}, {"roles": {"0": "agent", "1": "customer", "9": "agent"}}])
def test_bad_roles_fall_back_to_first_speaker_is_the_agent(bad):
    assert hc.assign_roles(fake_chat(roles=bad), SEGMENTS) == {"0": "agent", "1": "customer"}


def test_roles_chat_error_falls_back():
    assert hc.assign_roles(fake_chat(roles=RuntimeError("boom")), SEGMENTS) == {"0": "agent", "1": "customer"}


def test_turns_merge_consecutive_segments_of_one_speaker():
    turns = hc.build_turns(SEGMENTS, {"0": "agent", "1": "customer"})
    assert [t["speaker"] for t in turns] == ["agent", "customer", "agent", "customer", "agent", "customer"]
    assert turns[0] == {"speaker": "agent", "start_s": 0.0,
                        "text": "Namaste, main Rahul SolarSquare se bol raha hoon Aap solar ke baare mein soch rahe the?"}


ANALYSIS = {
    "flow": ["greeting", "interest check", "objection handling", "questions", "slot"],
    "objections": [{"turn_index": 1, "type": "price", "outcome_after": "recovered"},
                   {"turn_index": 1, "type": "price", "outcome_after": "lost"},     # same turn twice: kept once
                   {"turn_index": 0, "type": "price", "outcome_after": "lost"},     # an agent turn: dropped
                   {"turn_index": 1, "type": "weather", "outcome_after": "lost"},   # unknown type: dropped
                   {"turn_index": 3, "type": "price", "outcome_after": "maybe"}],   # bad outcome: dropped
    "questions": [{"turn_index": 3, "topic": "Net Metering"}, {"turn_index": 99, "topic": "x_y"}, {"turn_index": 5, "topic": "!"}],
    "rapport_phrases": ["Samajh sakta hoon ji", "a line nobody said"],
    "outcome": "meeting_booked",
}


def lib(tmp_path):
    library = ObjectionLibrary(tmp_path)
    if library.items():
        return library
    library.add("price", "rebuttal", "पहले free visit होता है, फिर expert बताते हैं")
    library.add("net_metering", "example", "net metering kya hota hai")
    library.add("net_metering", "rebuttal", "बिजली का meter दोनों तरफ़ गिनता है")
    return library


def turns_for():
    return hc.build_turns(SEGMENTS, {"0": "agent", "1": "customer"})


def test_analysis_is_validated_and_filled_from_the_real_turns(tmp_path):
    chat = fake_chat(analysis=ANALYSIS, compare={"comparisons": []})
    out = hc.analyse(chat, turns_for(), lib(tmp_path))
    assert out["flow"] == ANALYSIS["flow"]
    assert out["outcome"] == "meeting_booked"
    assert len(out["objections"]) == 1
    o = out["objections"][0]
    assert o["turn_index"] == 1 and o["type"] == "price" and o["outcome_after"] == "recovered"
    assert o["customer_text"] == "haan par solar bahut mehenga hota hai"     # from the transcript, not the model
    assert o["agent_response_text"].startswith("Samajh sakta hoon ji")        # the agent turn right after
    assert out["questions"] == [{"turn_index": 3, "text": "net metering kya hota hai", "topic": "net_metering",
                                 "agent_answer_text": "Bijli ka meter dono taraf ginta hai ji"}]
    assert out["rapport_phrases"] == ["Samajh sakta hoon ji"]                 # only phrases the agent really said


def test_bad_outcome_becomes_unclear(tmp_path):
    out = hc.analyse(fake_chat(analysis={**ANALYSIS, "outcome": "won the lottery"}, compare={}), turns_for(), lib(tmp_path))
    assert out["outcome"] == "unclear"


def test_personal_data_is_scrubbed(tmp_path):
    turns = hc.build_turns(SEGMENTS, {"0": "agent", "1": "customer"})
    turns[-1]["text"] = "mera naam Suresh hai, 9876543210, a@b.com"
    analysis = {"flow": ["call Suresh at 9876543210"], "objections": [], "outcome": "callback",
                "questions": [{"turn_index": 5, "topic": "visit"}], "rapport_phrases": []}
    out = hc.analyse(fake_chat(analysis=analysis, compare={}), turns, lib(tmp_path), scrub_terms=("Suresh",))
    blob = json.dumps(out, ensure_ascii=False)
    assert "Suresh" not in blob and "9876543210" not in blob and "a@b.com" not in blob
    assert "[number]" in blob


def test_comparison_attaches_our_approved_line_and_the_models_verdict(tmp_path):
    compare = {"comparisons": [{"turn_index": 1, "verdict": "human_better"}, {"turn_index": 3, "verdict": "similar"},
                               {"turn_index": 1, "verdict": "bot_better"}, {"turn_index": 7, "verdict": "similar"}]}
    chat = fake_chat(analysis=ANALYSIS, compare=compare)
    out = hc.analyse(chat, turns_for(), lib(tmp_path))
    assert out["bot_comparison"] == [
        {"turn_index": 1, "kind": "objection", "type": "price", "human_line": out["objections"][0]["agent_response_text"],
         "bot_line": "पहले free visit होता है, फिर expert बताते हैं", "verdict": "human_better"},
        {"turn_index": 3, "kind": "question", "type": "net_metering", "human_line": "Bijli ka meter dono taraf ginta hai ji",
         "bot_line": "बिजली का meter दोनों तरफ़ गिनता है", "verdict": "similar"}]


def test_no_comparison_for_a_moment_without_an_approved_bot_line(tmp_path):
    library = ObjectionLibrary(tmp_path)  # no price rebuttal added (and no seed)
    chat = fake_chat(analysis=ANALYSIS, compare={"comparisons": [{"turn_index": 1, "verdict": "human_better"}]})
    out = hc.analyse(chat, turns_for(), library)
    assert out["bot_comparison"] == []
    # nothing to compare: the comparison call is not even made
    assert not any("comparisons" in m[0]["content"] for m in chat.seen)


def test_junk_from_the_model_raises(tmp_path):
    with pytest.raises(hc.AnalysisError):
        hc.analyse(fake_chat(analysis="sorry I cannot", compare={}), turns_for(), lib(tmp_path))
    with pytest.raises(hc.AnalysisError):
        hc.analyse(fake_chat(analysis=RuntimeError("down"), compare={}), turns_for(), lib(tmp_path))


def test_a_failed_comparison_keeps_the_analysis(tmp_path):
    out = hc.analyse(fake_chat(analysis=ANALYSIS, compare=RuntimeError("down")), turns_for(), lib(tmp_path))
    assert out["objections"] and out["bot_comparison"] == []


class FakeApiError(Exception):
    """Like sarvamai's ApiError: repr() hides everything, the details are attributes."""

    def __init__(self):
        self.status_code, self.body = 429, {"error": {"message": "rate limited"}}

    def __repr__(self):
        return "ApiError()"


def test_an_api_error_says_what_the_api_said(tmp_path):
    with pytest.raises(hc.AnalysisError, match="429.*rate limited"):
        hc.analyse(fake_chat(analysis=FakeApiError(), compare={}), turns_for(), lib(tmp_path))


def test_topics_restrict_question_topics_to_the_given_ids(tmp_path):
    analysis = {**ANALYSIS, "questions": [{"turn_index": 3, "topic": "net_metering"}, {"turn_index": 5, "topic": "invented_topic"}]}
    chat = fake_chat(analysis=analysis, compare={"comparisons": []})
    out = hc.analyse(chat, turns_for(), lib(tmp_path), topics=["net_metering", "price_total"])
    assert [q["topic"] for q in out["questions"]] == ["net_metering"]
    system = next(m[0]["content"] for m in chat.seen if "turn_index" in m[0]["content"])
    assert "net_metering, price_total" in system                              # the model is told the ids too
    out = hc.analyse(fake_chat(analysis=analysis, compare={"comparisons": []}), turns_for(), lib(tmp_path))
    assert [q["topic"] for q in out["questions"]] == ["net_metering", "invented_topic"]   # without topics: unchanged


def test_without_comparison_only_one_chat_call_is_made(tmp_path):
    chat = fake_chat(analysis=ANALYSIS, compare={"comparisons": []})
    out = hc.analyse(chat, turns_for(), lib(tmp_path), with_comparison=False)
    assert len(chat.seen) == 1 and out["bot_comparison"] == []
