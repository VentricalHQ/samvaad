"""Train on the real-call corpus plus everything else, split by call, with and without context (the agent's previous line, the customer's previous turn).

    python -m voice_agent.train.fit_corpus [--gold-out gold.jsonl] [--out models/intent-corpus.joblib] [--groups prev,prev_customer]

Needs DATABASE_URL (Track D's Postgres, read-only). Hold-outs, never trained on: the test calls (10%) and the real bot-call turns in
--real (candidates.labelled.jsonl, with "prev"). The saved model is refit on train + val calls plus the other data.
Nothing read from the corpus is ever committed.
"""
import argparse
import glob
import json
import os
from collections import Counter
from pathlib import Path

from sklearn.metrics import accuracy_score, classification_report

from voice_agent.nlu.parsers import normalize
from voice_agent.train import corpus
from voice_agent.train.classifier import IntentClassifier
from voice_agent.train.data import load_rows

DEFAULT_DATA = ["data/train/2*.jsonl", "data/train/synthetic.jsonl", "data/train/slot_answers.jsonl", "evals/utterances.jsonl",
                "evals/objections.jsonl", "evals/questions.jsonl"]


# context groups to compare. "stage" and "topic" exist only in live bot calls (the corpus has no stage: the agent's previous line stands in
# for it), so they cannot be measured offline and are not in this list.
VARIANTS = {"no context": (), "+ agent's previous line": ("prev",), "+ customer's previous turn too": ("prev", "prev_customer"),
            "+ call summary too": ("prev", "prev_customer", "summary")}


def context_of(row: dict) -> dict:
    return {g: row.get(g) for g in ("prev", "prev_customer", "stage", "topic", "summary")}


def fit_model(rows: list[dict], groups: tuple[str, ...], dropout: float = 0.2) -> IntentClassifier:
    texts, labels = [r["text"] for r in rows], [r["label"] for r in rows]
    if not groups:
        return IntentClassifier().fit(texts, labels)
    return IntentClassifier().fit(texts, labels, [context_of(r) for r in rows], groups=groups, dropout=dropout)


def score(model: IntentClassifier, rows: list[dict], title: str, verbose: bool = True) -> dict:
    if not rows:
        print(f"\n{title}: no rows")
        return {}
    predicted = [str(p) for p, _ in model.predict_many([r["text"] for r in rows], [context_of(r) for r in rows])]
    truth = [r["label"] for r in rows]
    accuracy = accuracy_score(truth, predicted)
    print(f"\n{title} ({len(rows)} rows): accuracy {accuracy:.3f}")
    if verbose:
        print(classification_report(truth, predicted, zero_division=0))
        print("top confusions (truth -> predicted):", Counter((t, p) for t, p in zip(truth, predicted) if t != p).most_common(6))
    return {"accuracy": round(accuracy, 4), "n": len(rows)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="voice_agent.train.fit_corpus")
    ap.add_argument("--data", nargs="*", default=DEFAULT_DATA, help="other training files (globs)")
    ap.add_argument("--real", type=Path, default=Path("data/candidates.labelled.jsonl"), help="real bot-call turns, held out")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--min-confidence", type=float, default=0.0, help="drop LLM-labelled corpus rows below this confidence from training")
    ap.add_argument("--gold-out", type=Path, help="write ~200 test turns for a person to confirm")
    ap.add_argument("--gold-n", type=int, default=200)
    ap.add_argument("--groups", default="", help="context groups for the saved model, e.g. prev,prev_customer (default none)")
    ap.add_argument("--implicit-answers", action="store_true",
                    help="take unlabelled customer turns of analysed calls as 'answer' (the labelling run writes no 'none' row: noisy)")
    ap.add_argument("--dropout", type=float, default=0.2, help="chance of blanking each context field in a training row")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)

    conn = corpus.connect()
    try:
        rows, stats = corpus.load_corpus(conn, args.implicit_answers)
    finally:
        conn.close()
    print(f"corpus: {stats['rows']} labelled customer turns in {stats['calls']} calls; labels not in our classes: {stats['dropped_labels']}")
    parts = corpus.split_by_call(rows, args.seed)
    print({k: f"{len(v)} turns / {len({r['call_id'] for r in v})} calls" for k, v in parts.items()})
    if args.gold_out:
        gold = corpus.gold_sample(parts["test"], args.gold_n, args.seed)
        corpus.write_jsonl(args.gold_out, gold)
        print(f"gold candidates -> {args.gold_out} ({len(gold)} rows, labels empty for a person to confirm)")

    real = [json.loads(line) for line in args.real.read_text(encoding="utf-8").splitlines() if line.strip()] if args.real.exists() else []
    held = {normalize(r["text"]) for r in parts["test"] + real}
    others = [r for r in load_rows(args.data) if normalize(r["text"]) not in held]
    use = lambda part: [r for r in part if normalize(r["text"]) not in held and (r["confidence"] is None or r["confidence"] >= args.min_confidence)]  # noqa: E731
    train_pool = others + use(parts["train"])
    print(f"training rows: {len(others)} other + {len(use(parts['train']))} corpus (validation {len(parts['val'])})")

    summary = {}
    for name, groups in VARIANTS.items():
        model = fit_model(train_pool, groups, args.dropout)
        print(f"\n=== {name} ===")
        summary[name] = {"corpus_test": score(model, parts["test"], "(a) corpus test split (vs LLM labels)"),
                         "corpus_val": score(model, parts["val"], "validation split", verbose=False),
                         "real_bot_calls": score(model, real, "(b) real bot-call turns")}
        humans = [r for r in parts["test"] if r["label_source"] == "human"]
        if humans:
            summary[name]["human_labelled_test"] = score(model, humans, "test turns with a human label", verbose=False)
    print("\nsummary:", json.dumps(summary, ensure_ascii=False))
    if args.out:
        groups = tuple(g for g in args.groups.split(",") if g)
        final = fit_model(others + use(parts["train"]) + use(parts["val"]), groups, args.dropout)
        final.meta["trained_on"] = {"corpus_calls": stats["calls"], "split_seed": args.seed}
        print(f"saved {final.save(args.out)} (context groups: {final.groups or 'none'})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
