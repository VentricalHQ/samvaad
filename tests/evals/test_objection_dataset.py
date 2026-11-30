"""The objection evaluation set (evals/objections.jsonl): well-formed, balanced, and right wherever the parsers answer."""
import json
from collections import Counter
from pathlib import Path

import pytest

from voice_agent.evals.run import check_expectations, load_cases, solve_offline
from voice_agent.flow.controller import OBJECTION_TYPES

FILE = Path(__file__).resolve().parents[2] / "evals" / "objections.jsonl"
STAGES = {"interest", "pitch", "bill", "roof_type", "close", "timeline"}


def rows():
    return [json.loads(line) for line in FILE.read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")]


def test_each_objection_type_has_at_least_fifteen_varied_cases():
    positives = [r for r in rows() if "objection_type" in r["expect"]]
    by_type = Counter(r["expect"]["objection_type"] for r in positives)
    assert set(by_type) == set(OBJECTION_TYPES), by_type
    assert all(n >= 15 for n in by_type.values()), by_type
    assert len(positives) >= 135
    for kind in OBJECTION_TYPES:  # varied: several stages, not all "interest"
        stages = {r["stage"] for r in positives if r["expect"]["objection_type"] == kind}
        assert len(stages) >= 4, (kind, stages)
        texts = [r["text"] for r in positives if r["expect"]["objection_type"] == kind]
        assert len(set(texts)) == len(texts), kind


def test_the_hard_negatives_cover_the_confusable_cases():
    negatives = [r for r in rows() if r["expect"].get("no_objection")]
    assert len(negatives) >= 40
    by_category = Counter(r["category"] for r in negatives)
    for needed in ("high_bill", "timeline", "dnc", "callback", "question", "answer", "filler"):
        assert by_category[needed] >= 4, by_category
    assert by_category["high_bill"] >= 8 and by_category["question"] >= 8


def test_every_case_is_well_formed():
    seen = set()
    for r in rows():
        assert r["id"] not in seen
        seen.add(r["id"])
        assert r["stage"] in STAGES and r["text"].strip() and r["source"] in ("synthetic", "real"), r["id"]
        expect = r["expect"]
        assert ("objection_type" in expect) != bool(expect.get("no_objection")), r["id"]  # exactly one of the two
        if "objection_type" in expect:
            assert expect["objection_type"] in OBJECTION_TYPES, r["id"]
            assert "objection" in (expect["intent"] if isinstance(expect["intent"], list) else [expect["intent"]]), r["id"]
        assert expect.get("intent"), r["id"]


def test_the_loader_reads_the_file_and_keeps_the_source():
    cases = load_cases(FILE)
    assert len(cases) == len(rows()) and {c.source for c in cases} == {"synthetic"}


def test_wherever_the_parsers_answer_they_are_right():
    """The parsers may leave a case for the LLM, but a parser answer must never be a wrong objection call."""
    wrong = []
    for case in load_cases(FILE):
        got = solve_offline(case)
        if got is not None:
            failures, _, _ = check_expectations(case.expect, got)
            if failures:
                wrong.append((case.id, case.text, failures))
    assert not wrong, wrong


def test_the_parsers_alone_never_raise_a_false_alarm_on_a_hard_negative():
    from voice_agent.evals.run import predicted_objection

    alarms = [(c.id, c.text) for c in load_cases(FILE) if c.expect.get("no_objection")
              and (got := solve_offline(c)) is not None and predicted_objection(got)]
    assert not alarms, alarms
