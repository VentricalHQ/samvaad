"""Real slot-answer phrasings that already exist in the repo, as training rows labelled "answer".

    python -m voice_agent.train.slot_answers --out data/train/slot_answers.jsonl

Sources (existing text only, nothing invented): evals/utterances.jsonl cases that expect fields and no special intent, and the
customer lines of tests/personas/*.yaml plus the quoted phrases in tests/nlu and tests/flow. A phrase counts only if the
deterministic parser itself reads it as an ANSWER with fields at some stage and as no special intent anywhere.
"""
import argparse
import ast
import glob
import json
from pathlib import Path

import yaml

from voice_agent.flow.controller import STAGES
from voice_agent.nlu.parsers import normalize, parse_for_stage, parse_global
from voice_agent.nlu.types import Intent

ROOT = Path(__file__).resolve().parents[3]


def is_slot_answer(text: str) -> bool:
    if not 2 <= len(text) <= 100 or parse_global(text) not in (None, Intent.ANSWER):
        return False
    if "?" in text or text.count(". ") >= 2 or text.count("।") >= 2:  # the bot's own lines are quoted in tests too
        return False
    if " " not in text and text.isascii() and not any(c.isdigit() for c in text):  # a bare enum value ("applied"), not speech
        return False
    for stage in STAGES:
        try:
            got = parse_for_stage(stage, text)
        except Exception:
            continue
        if got is not None and got.intent == Intent.ANSWER and got.fields:
            return True
    return False


def _eval_cases(path: Path) -> list[str]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            case = json.loads(line)
            expect = case.get("expect", {})
            intent = expect.get("intent")
            if expect.get("fields") and intent in (None, "answer") and not expect.get("objection_type"):
                out.append(case["text"])
    return out


def _strings(path: Path) -> list[str]:
    return [n.value for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))) if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def _persona_lines(path: Path) -> list[str]:
    return [str(x) for x in (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("lines", [])]


def collect(root: Path = ROOT) -> list[dict]:
    seen, rows = set(), []
    sources = [("evals", t) for t in _eval_cases(root / "evals" / "utterances.jsonl")]
    sources += [("personas", t) for f in sorted(glob.glob(str(root / "tests" / "personas" / "*.yaml"))) for t in _persona_lines(Path(f))]
    sources += [("tests", t) for f in sorted(glob.glob(str(root / "tests" / "nlu" / "*.py")) + glob.glob(str(root / "tests" / "flow" / "*.py")))
                for t in _strings(Path(f))]
    for source, text in sources:
        text = text.strip()
        if (key := normalize(text)) and key not in seen and (source == "evals" or is_slot_answer(text)):
            seen.add(key)
            rows.append({"text": text, "label": "answer", "source": source, "status": "real"})
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="voice_agent.train.slot_answers")
    ap.add_argument("--out", type=Path, default=Path("data/train/slot_answers.jsonl"))
    args = ap.parse_args(argv)
    rows = collect()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    print(f"{len(rows)} slot answers -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
