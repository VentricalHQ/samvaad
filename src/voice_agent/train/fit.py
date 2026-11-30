"""Train the shadow intent classifier.

    python -m voice_agent.train.fit --data 'data/train/*.jsonl' --out data/models/intent-<ts>.joblib

Prints per-class precision/recall on a stratified 20% hold-out of the training data, then on the eval sets
(evals/utterances.jsonl and evals/objections.jsonl; those texts are left out of training). The saved model is refit on everything.
"""
import argparse
import json
import os
from datetime import datetime
from pathlib import Path

from sklearn.metrics import classification_report
from sklearn.model_selection import train_test_split

from voice_agent.nlu.parsers import normalize
from voice_agent.train.classifier import IntentClassifier
from voice_agent.train.data import load_rows

EVALS = Path(__file__).resolve().parents[3] / "evals"


def split(rows: list[dict], test_size: float = 0.2, seed: int = 0):
    """Stratified split; a class with fewer than two examples stays in training."""
    from collections import Counter

    counts = Counter(r["label"] for r in rows)
    splittable = [r for r in rows if counts[r["label"]] >= 2]
    fixed = [r for r in rows if counts[r["label"]] < 2]
    if len(splittable) < 5 or len({r["label"] for r in splittable}) < 2:
        return rows, []
    train, test = train_test_split(splittable, test_size=test_size, random_state=seed, stratify=[r["label"] for r in splittable])
    return train + fixed, test


def report(model: IntentClassifier, rows: list[dict], title: str) -> dict:
    if not rows:
        print(f"\n{title}: no rows")
        return {}
    predicted = [p for p, _ in model.predict_many([r["text"] for r in rows])]
    truth = [r["label"] for r in rows]
    print(f"\n{title} ({len(rows)} rows)")
    print(classification_report(truth, predicted, zero_division=0))
    return classification_report(truth, predicted, zero_division=0, output_dict=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="voice_agent.train.fit", description="Train the shadow intent classifier")
    ap.add_argument("--data", nargs="+", default=[str(Path(os.environ.get("DATA_DIR") or "data") / "train" / "*.jsonl")])
    ap.add_argument("--out", type=Path)
    ap.add_argument("--evals", nargs="*", default=[str(EVALS / "utterances.jsonl"), str(EVALS / "objections.jsonl")])
    args = ap.parse_args(argv)

    rows = load_rows(args.data)
    eval_rows = load_rows(args.evals)
    eval_texts = {normalize(r["text"]) for r in eval_rows}
    rows = [r for r in rows if normalize(r["text"]) not in eval_texts]  # never train on what we score on
    if len({r["label"] for r in rows}) < 2:
        print("not enough labelled data: need at least two classes")
        return 1
    train, test = split(rows)
    metrics = {"train": len(train), "holdout": len(test), "evals": len(eval_rows)}
    held = IntentClassifier().fit([r["text"] for r in train], [r["label"] for r in train])
    metrics["holdout_report"] = report(held, test, "Hold-out")
    metrics["evals_report"] = report(held, eval_rows, "Eval sets")
    final = IntentClassifier().fit([r["text"] for r in rows], [r["label"] for r in rows])
    final.meta["metrics_summary"] = {k: metrics[k] for k in ("train", "holdout", "evals")}
    out = args.out or Path(os.environ.get("DATA_DIR") or "data") / "models" / f"intent-{datetime.now():%Y%m%d-%H%M%S}.joblib"
    final.save(out)
    out.with_suffix(".metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nsaved {out} ({len(rows)} rows, {len(final.classes)} classes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
