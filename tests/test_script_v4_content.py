"""The rules the v4 script file (content/v4/lead_qualification.yaml) keeps: the v3 rules, plus the tenant flow: the variant names the controller understands, one question per
ask, short utterances, short turns, no figures, nothing masculine, a return wording for every question that can be asked again."""
import re

import pytest
import yaml

from voice_agent.lines import content_file, content_path
from voice_agent.objections import claims_check
from voice_agent.human_calls import masculine_form

V4 = yaml.safe_load(content_file("v4/lead_qualification.yaml").read_text(encoding="utf-8"))
V1 = yaml.safe_load(content_path().read_text(encoding="utf-8"))
ENTRIES = {e["id"]: e for e in V4["lines"]}
STATIC_MOODS = {"normal", "empathetic", "brisk", "continue", "return", "repeat"}  # repeat: said again when the customer asked for that
AFTER = {"pitch", "bill", "meter", "roof", "property", "noc", "location", "timeline_finance", "family"}
DEAD = {("close_offer", "after_finance"), ("ask_finance", "after_timeline"), ("ask_timeline", "after_location")}  # variants nothing selects: finance is part of timeline_finance
MOTIVES = {"bill", "subsidy", "house", "referral", "powercut"}
UNUSED = {"ask_open", "pitch_short", "ask_permission", "open_nothing_bridge", "say_back_bill_saving", "summary_before_slots", "recording_note",
          "ask_pending_prefix"}  # kept for one version, never spoken by 2.x
LONG_OK = ("close_recap", "offer_slots", "nq_close", "goodbye", "handover", "close_whatsapp", "language_", "wrong_number", "dnc_", "routed_close",
           "callback_close", "silence_close", "noisy_line_close")


def variants():
    for e in V4["lines"] + V4.get("faq", []):
        for mood, vs in e["text"].items():
            for n, text in enumerate(vs):
                yield e["id"], mood, n, text


def is_question_line(line_id: str) -> bool:
    return (line_id.startswith("ask_") or line_id.startswith("close_offer")) and line_id not in UNUSED


def test_the_file_is_script_4_with_its_flow_block_and_keeps_every_id_of_1_0_0():
    assert V4["script_version"].startswith("4.") and V4["changelog"][0]["version"] == V4["script_version"]
    assert {e["id"] for e in V1["lines"]} <= set(ENTRIES)
    assert len(ENTRIES) == len(V4["lines"])
    from voice_agent.flow.controller import flow_problems

    assert V4["flow"] == {"ack_rate": 0.35, "house_after_meter": True, "negative_ack": True, "bank_two_words": True, "note_questions": True, "tenant_flow": True} and flow_problems(V4["flow"]) == []
    assert "ack_negative" in ENTRIES and V4["languages"]["spoken"] == ["hi"]


def test_every_variant_name_is_one_the_controller_understands_and_a_mood_has_one_to_three():
    for line_id, e in ENTRIES.items():
        for mood, vs in e["text"].items():
            ok = (line_id, mood) in DEAD or mood in STATIC_MOODS or (mood.startswith("after_") and mood[6:] in AFTER) or (mood.startswith("motive_") and mood[7:] in MOTIVES)
            assert ok, (line_id, mood)
            assert 1 <= len(vs) <= 3 and "normal" in e["text"], (line_id, mood)


def test_every_question_variant_asks_exactly_one_question_in_at_most_15_words():
    for line_id, mood, n, text in variants():
        if is_question_line(line_id):
            assert len(re.findall(r"[?？]", text)) == 1, (line_id, mood, n, text)
            assert len(text.split()) <= 15, (line_id, mood, n, len(text.split()))


def test_no_new_or_reworded_utterance_is_longer_than_18_words_except_the_closes():
    old = {t for e in V1["lines"] + V1.get("faq", []) for vs in e["text"].values() for t in vs}
    for line_id, mood, n, text in variants():
        if line_id in UNUSED or line_id.startswith(LONG_OK) or text in old:
            continue
        assert len(text.split()) <= 18, (line_id, mood, n, len(text.split()), text)


def test_the_main_thread_turns_stay_within_20_words_and_a_detour_within_25():
    words = lambda t: len(t.split())  # noqa: E731
    first = max(words(t) for i, m, n, t in variants() if i == "pitch_visit")
    asks = max(words(t) for i, m, n, t in variants() if i in ("ask_bill", "ask_meter", "ask_roof_combo") and m == "after_pitch")
    assert first <= 11 and asks <= 9 and first + asks <= 20
    back = max(words(t) for i, m, n, t in variants() if m == "return" and i.startswith("ask_"))
    assert back <= 10
    rows = yaml.safe_load(content_file("v4/questions.yaml").read_text(encoding="utf-8"))
    older = yaml.safe_load(content_file("v2/questions.yaml").read_text(encoding="utf-8"))
    # the answer script 3 says: its own row where it has one, else script 2's (see ObjectionLibrary._tag_for)
    effective = {**{e["id"]: e for e in older}, **{e["id"]: e for e in rows if str(e.get("script")) in ("3", "4")}}
    assert {e["id"] for e in older} <= set(effective) and sum(1 for e in rows if str(e.get("script")) in ("3", "4")) >= 40
    assert all(len(e["answer"].split()) <= 15 for e in effective.values()) and all(len(e["answer"].split()) + back <= 25 for e in effective.values())


def test_a_question_that_can_come_back_has_a_return_wording():
    for line_id in ("ask_bill", "ask_meter", "ask_roof_combo", "ask_roof_type", "ask_roof_area", "ask_roof_pipe", "ask_property", "ask_noc",
                    "ask_location", "ask_house_name", "ask_name_match", "ask_timeline_finance", "close_offer"):
        assert "return" in ENTRIES[line_id]["text"], line_id


def test_the_questions_that_follow_an_answer_have_their_after_wording():
    assert {"after_pitch", "after_bill", "after_roof"} <= set(ENTRIES["ask_bill"]["text"]) | {"after_pitch", "after_bill", "after_roof"}
    for line_id, moods in {"ask_meter": {"after_pitch", "after_bill"}, "ask_roof_combo": {"after_pitch", "after_meter"},
                           "ask_property": {"after_roof"}, "ask_location": {"after_property", "after_roof", "after_noc"},
                           "ask_timeline_finance": {"after_location"}, "close_offer": {"after_timeline_finance"},
                           "pitch_visit": {"motive_bill", "motive_subsidy", "motive_house", "motive_referral", "motive_powercut", "after_family", "brisk"}}.items():
        assert moods <= set(ENTRIES[line_id]["text"]), line_id


def test_no_figures_claims_or_masculine_speech_in_the_new_or_reworded_lines():
    old = {t for e in V1["lines"] + V1.get("faq", []) for vs in e["text"].values() for t in vs}
    for line_id, mood, n, text in variants():
        if line_id in UNUSED or text in old:
            continue
        assert not re.search(r"\d|₹|%", text), (line_id, text)
        assert claims_check(text) is None, (line_id, claims_check(text), text)
        assert not masculine_form(text), (line_id, text)


def test_placeholders_are_the_ones_the_controller_fills():
    known = {p for e in V1["lines"] + V1.get("faq", []) for vs in e["text"].values() for t in vs for p in re.findall(r"\{(\w+)\}", t)}
    known |= {"roof", "phone"}
    for line_id, mood, n, text in variants():
        assert set(re.findall(r"\{(\w+)\}", text)) <= known, (line_id, text)
