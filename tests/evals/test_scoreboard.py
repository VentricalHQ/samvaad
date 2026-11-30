from pathlib import Path

import pytest

from voice_agent.evals import scoreboard as sb

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "scoreboard"
BUDGET = {"final_ms": 700, "first_partial_ms": 800, "percentile": 95}
ENGINES = {"suno": {"needs_outside_service": False}, "sarvam": {"needs_outside_service": True}}


def test_edits_counts_substitutions_insertions_and_deletions():
    assert sb.edits(list("kitten"), list("sitting")) == 3
    assert sb.edits([], ["a", "b"]) == 2 and sb.edits(["a"], []) == 1


def test_words_ignore_case_punctuation_and_the_nukta():
    assert sb.words("ज़रूर, Haan!") == sb.words("जरूर haan")


def test_digit_entities_match_on_the_digits_whatever_the_spacing():
    assert sb.entity_found("phone", "9876543210", "मेरा नंबर 98765 43210 है")
    assert not sb.entity_found("phone", "9876543210", "मेरा नंबर 9876543201 है")
    assert not sb.entity_found("amount", "3000", "तीन हज़ार")  # words are not digits: the listener has to write the number


def test_text_entities_take_any_listed_spelling():
    assert sb.entity_found("city", ["पुणे", "Pune"], "मैं pune में रहता हूँ")
    assert not sb.entity_found("city", ["पुणे", "Pune"], "मैं पूणे में रहता हूँ")


def test_percentile_is_nearest_rank():
    assert sb.percentile([100, 200, 300, 400], 95) == 400 and sb.percentile([100, 200, 300, 400], 50) == 200 and sb.percentile([], 95) is None


def test_the_fixture_scores_as_worked_out_by_hand():
    refs = sb.read_jsonl(FIX / "reference.jsonl")
    board = {r["engine"]: r for r in sb.scoreboard(refs, {"suno": sb.read_jsonl(FIX / "suno.jsonl"), "sarvam": sb.read_jsonl(FIX / "sarvam.jsonl")}, BUDGET, ENGINES)}
    suno, sarvam = board["suno"], board["sarvam"]
    assert suno["wer"] == round(1 / 23, 4)  # one word wrong (पूणे) of 23 (9 + 4 + 5 + 5)
    assert suno["entity_by_kind"] == {"amount": {"accuracy": 0.0, "count": 1}, "city": {"accuracy": 0.0, "count": 1}, "company": {"accuracy": 1.0, "count": 1}, "phone": {"accuracy": 1.0, "count": 1}}
    assert suno["entity_accuracy"] == 0.5  # "तीन हज़ार" is not "3000", and पूणे is not पुणे
    assert suno["final_ms"]["p95"] == 900 and suno["final_ms"]["within_budget"] == 0.75
    assert suno["first_partial_ms"]["within_budget"] == 0.75
    assert suno["needs_outside_service"] is False
    assert sarvam["entity_accuracy"] == 1.0 and sarvam["final_ms"]["within_budget"] == 1.0
    assert sarvam["needs_outside_service"] is True


def test_an_engine_that_skips_a_turn_is_an_error_not_a_better_score():
    refs = sb.read_jsonl(FIX / "reference.jsonl")
    with pytest.raises(ValueError, match="no result for 1"):
        sb.scoreboard(refs, {"suno": sb.read_jsonl(FIX / "suno.jsonl")[:3]}, BUDGET, ENGINES)


def test_an_engine_missing_from_the_engines_file_is_an_error():
    refs = sb.read_jsonl(FIX / "reference.jsonl")
    with pytest.raises(ValueError, match="independence is unknown"):
        sb.scoreboard(refs, {"mystery": sb.read_jsonl(FIX / "suno.jsonl")}, BUDGET, ENGINES)


def test_the_command_prints_and_writes_the_table(tmp_path, capsys):
    engines = tmp_path / "engines.json"
    engines.write_text('{"suno": {"needs_outside_service": false}, "sarvam": {"needs_outside_service": true}}')
    budget = tmp_path / "budget.json"
    budget.write_text('{"final_ms": 700, "first_partial_ms": 800, "percentile": 95}')
    out = tmp_path / "t.md"
    assert sb.main(["--reference", str(FIX / "reference.jsonl"), "--results", str(FIX / "suno.jsonl"), str(FIX / "sarvam.jsonl"), "--budget", str(budget), "--engines", str(engines), "--out-md", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert "| suno |" in text and "| sarvam |" in text and "Scored on 4 turns" in text and capsys.readouterr().out.startswith("Scored on 4 turns")
