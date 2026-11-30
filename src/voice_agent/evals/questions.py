"""Question-matching eval: does the Q&A bank recognise what customers ask?

    python -m voice_agent.evals.questions [--cases evals/questions.jsonl]

Offline, no API calls: each remark in the cases file is matched against the approved bank (content/questions.yaml) the way the controller does
(a question-like remark, then ObjectionLibrary.match_question). A case expects the bank id it asks, or null for a remark that asks nothing in the bank."""
import argparse
import json
import tempfile
from pathlib import Path

from voice_agent.lines import content_file
from voice_agent.nlu.parsers import looks_like_question
from voice_agent.objections import ObjectionLibrary

DEFAULT_CASES = Path(__file__).resolve().parents[3] / "evals" / "questions.jsonl"


def load_cases(path: Path = DEFAULT_CASES) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")]


def match(library: ObjectionLibrary, text: str) -> str | None:
    """What the controller would answer for this remark: a bank id, or None."""
    found = library.match_question(text) if looks_like_question(text) else None
    return found["answer_id"] if found else None


def run(library: ObjectionLibrary, cases: list[dict]) -> dict:
    wrong, confused = [], {}
    positives = [c for c in cases if c["expect"]["answer_id"]]
    negatives = [c for c in cases if not c["expect"]["answer_id"]]
    right = missed = 0
    for c in positives:
        got = match(library, c["text"])
        if got == c["expect"]["answer_id"]:
            right += 1
        else:
            missed += got is None
            wrong.append({"id": c["id"], "text": c["text"], "expected": c["expect"]["answer_id"], "got": got})
            confused[(c["expect"]["answer_id"], got)] = confused.get((c["expect"]["answer_id"], got), 0) + 1
    false_alarms = [{"id": c["id"], "text": c["text"], "got": match(library, c["text"])} for c in negatives if match(library, c["text"])]
    return {"positives": len(positives), "correct": right, "missed": missed, "accuracy": right / len(positives) if positives else None,
            "negatives": len(negatives), "false_alarms": false_alarms, "wrong": wrong}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="voice_agent.evals.questions")
    ap.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    args = ap.parse_args(argv)
    library = ObjectionLibrary(tempfile.mkdtemp(), questions_seed_path=content_file("questions.yaml"))
    report = run(library, load_cases(args.cases))
    print(f"questions: {report['correct']}/{report['positives']} right ({report['accuracy']:.0%}), {report['missed']} missed, "
          f"{len(report['false_alarms'])}/{report['negatives']} false alarms")
    for w in report["wrong"]:
        print(f"  WRONG {w['id']}: {w['text']!r} expected {w['expected']} got {w['got']}")
    for f in report["false_alarms"]:
        print(f"  FALSE ALARM {f['id']}: {f['text']!r} -> {f['got']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
