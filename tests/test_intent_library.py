"""Intent types in the objections library: what a customer may mean besides an objection."""
import pytest

from voice_agent.nlu import parsers
from voice_agent.nlu.parsers import parse_for_stage, parse_global
from voice_agent.nlu.types import Intent
from voice_agent.objections import INTENT_NAMES, INTENT_TYPES, TYPES, ObjectionLibrary, effect_for


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def test_the_intent_types_are_the_agreed_ids_with_friendly_labels():
    assert INTENT_TYPES == ["annoyance", "feedback", "hurry", "hold", "callback", "dont_know", "dnc", "wrong_person", "repeat"]
    assert all(INTENT_NAMES[t] for t in INTENT_TYPES) and INTENT_NAMES["annoyance"] == "Complaint or annoyance"
    assert not set(TYPES) & set(INTENT_TYPES)


def test_an_intent_type_is_a_valid_type_but_not_a_question_topic(tmp_path):
    L = ObjectionLibrary(tmp_path)
    e = L.add("annoyance", "example", "aap kitne sawal poochhoge yaar")
    assert e["type"] == "annoyance" and L.topics() == []
    assert L.groups() == {"objections": ["price", "monsoon", "maintenance", "roof_safety", "think_later", "ask_family", "competitor", "trust", "not_interested"],
                          "intents": INTENT_TYPES, "questions": []}
    L.add("net_metering", "example", "net metering kya hai")
    assert L.groups()["questions"] == ["net_metering"]
    assert L.similar("aap kitne sawal poochhoge yaar") == []  # objection few-shots are objections only
    assert L.similar("aap kitne sawal poochhoge yaar", intents=True)[0]["type"] == "annoyance"
    assert L.match_question("aap kitne sawal poochhoge yaar") is None


def test_approved_intent_examples_teach_the_parsers_and_negatives_veto(tmp_path):
    L = ObjectionLibrary(tmp_path)
    text = "yaar ab tum bas karo aur kuch nahi puchna"
    assert parse_global(text) is None
    e = L.add("annoyance", "example", text, status="suggested")
    assert parse_global(text) is None  # not approved yet
    L.update(e["id"], status="approved")
    assert parse_global(text) == Intent.COMPLAINT and parse_for_stage("bill", text).intent == Intent.COMPLAINT
    L.add("hurry", "example", "zara jaldi kariye please")
    assert parse_global("zara jaldi kariye please") == Intent.HURRY
    L.add("annoyance", "negative", "aap bahut sawal poochh rahe hain bill ke baare mein")
    assert parse_global("aap bahut sawal puchh rahe hain bill 3000") == Intent.COMPLAINT  # a different sentence: still read
    assert parse_global("aap bahut sawal poochh rahe hain bill ke baare mein") is None  # the look-alike vetoes the built-in match
    L.delete(e["id"])
    assert parse_global(text) is None


@pytest.mark.parametrize("type_,intent", [("annoyance", Intent.COMPLAINT), ("feedback", Intent.FEEDBACK), ("hurry", Intent.HURRY), ("hold", Intent.HOLD),
                                          ("callback", Intent.CALLBACK), ("dont_know", Intent.DONT_KNOW), ("dnc", Intent.DNC),
                                          ("wrong_person", Intent.WRONG_NUMBER), ("repeat", Intent.REPEAT)])
def test_each_intent_type_is_read_as_its_intent(tmp_path, type_, intent):
    ObjectionLibrary(tmp_path).add(type_, "example", "zzz qqq unique phrase")
    assert parse_global("haan zzz qqq unique phrase bola") == intent


def test_the_effect_of_approving_an_intent_suggestion_says_what_it_does():
    assert effect_for("hurry", "example") == "Approve adds this as an example of 'In a hurry', so similar remarks are recognised as that."
    assert "look-alike" in effect_for("annoyance", "negative")


def test_the_shipped_seed_has_examples_of_every_intent_and_the_parsers_still_agree(tmp_path):
    from voice_agent.config import Settings
    from voice_agent.objections import open_library

    L = open_library(Settings(sarvam_api_key="x", data_dir=tmp_path))
    for t in INTENT_TYPES:
        assert len(L.items(type=t, kind="example")) >= 5, t
    assert parse_global("आप बहुत सवाल पूछ रहे हैं") == Intent.COMPLAINT
    assert parse_global("ek minute ruko") == Intent.HOLD
    assert "annoyance" not in L.topics() and "dnc" not in L.topics()


def test_a_review_finding_with_an_intent_type_becomes_an_example_of_that_intent(tmp_path):
    from test_learning import call, fake_review

    L = ObjectionLibrary(tmp_path / "lib")
    review = {"missed": [{"turn_index": 7, "text": "bas bas ab aur nahi", "suggested_type": "annoyance", "reason": "annoyed"}], "mislabeled": [],
              "false_alarms": [], "unanswered_questions": []}
    from voice_agent import learning

    r = learning.analyze_call_sync(call(), L, chat=object(), review=fake_review(review), data_dir=tmp_path)
    assert [(s["type"], s["kind"], s["status"]) for s in r.suggestions if s["source"] == "real_call"] == [("annoyance", "example", "suggested")]  # (a noted question is a new question, listed too)
    assert "Complaint or annoyance" in next(s for s in r.suggestions if s["source"] == "real_call")["effect"]
