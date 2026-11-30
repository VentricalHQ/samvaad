"""Candidate eval cases from real calls: customer turns nobody used as a training seed, for a person to label.

    python -m voice_agent.train.candidates --calls /data/calls --out candidates.jsonl [--model path]

Reads DATA_DIR/calls/<id>/record.json. Writes one row per distinct customer turn with the live decision and the shadow
prediction, and an empty "label" for the reviewer to fill in (the live decision is not ground truth). Turns whose
normalised text matches a training/eval row are dropped. Customer text can be personal: keep the output out of git until reviewed.
"""
import argparse
import glob
import json
from pathlib import Path

from voice_agent.nlu.parsers import normalize
from voice_agent.train.data import load_rows
from voice_agent.train.shadow import live_label


def candidates(calls_glob: str, known_texts: set[str], model=None) -> list[dict]:
    known = {normalize(t) for t in known_texts}
    rows = []
    for path in sorted(glob.glob(calls_glob)):
        try:
            record = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        prev = prev_customer = None
        for turn in record.get("turns", []):
            if turn.get("speaker") == "bot":
                prev = turn.get("text")
            text = (turn.get("text") or "").strip()
            before_customer = prev_customer
            if turn.get("speaker") == "customer":
                prev_customer = text
            key = normalize(text)
            if turn.get("speaker") != "customer" or len(key) < 2 or key in known:
                continue
            known.add(key)  # each distinct phrasing once
            shadow = turn.get("shadow") or (dict(zip(("label", "confidence"), model.predict(text))) if model else None)
            rows.append({"text": text, "label": "", "live": live_label(turn.get("intent"), turn.get("detected")),
                         "shadow": shadow and shadow.get("label"),
                         "prev": prev, "prev_customer": before_customer, "call": Path(path).parent.name, "status": "candidate"})
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="voice_agent.train.candidates", description="Unlabelled real-call turns for a held-out eval set")
    ap.add_argument("--calls", default="data/calls")
    ap.add_argument("--out", type=Path, default=Path("candidates.jsonl"))
    ap.add_argument("--known", nargs="*", default=["data/train/*.jsonl", "evals/utterances.jsonl", "evals/objections.jsonl"])
    ap.add_argument("--model", help="a model to fill in the shadow column for calls recorded without one")
    args = ap.parse_args(argv)
    model = None
    if args.model:
        from voice_agent.train.classifier import IntentClassifier

        model = IntentClassifier.load(args.model)
    rows = candidates(str(Path(args.calls) / "*" / "record.json"), {r["text"] for r in load_rows(args.known)}, model)
    args.out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    print(f"{len(rows)} candidate turns -> {args.out} (fill in 'label', then keep status 'real' for those you reviewed)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
