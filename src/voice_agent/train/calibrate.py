"""Offline calibration of Samvaad's decision rule (threshold on the normalised score, margin over the next different score).

For each held-out human turn (customer label -> the agent's move) the candidates are the line of the move the human made plus 1-3 other moves that a human also
made after the same customer label in the training calls (the realistic alternatives), in random order: the controller's own pick is the first of them, so on
average it agrees with the human 1/k of the time. For each (threshold, margin): coverage = the share of turns Samvaad decides, precision = how often what it
picks is the human's move; `controller` is the controller's own agreement on the same turns. Run: python -m voice_agent.train.calibrate [--script 5]."""
import argparse
import os
import random
from collections import Counter, defaultdict
from pathlib import Path

from voice_agent.train import acts as act_table
from voice_agent.train import corpus
from voice_agent.train.chooser import pairs_from_corpus
from voice_agent.train.samvad import decide
from voice_agent.train.shadow import load_chooser

GRID_THRESHOLD = (0.3, 0.4, 0.5, 0.6, 0.7, 0.8)
GRID_MARGIN = (0.0, 0.05, 0.1, 0.2, 0.3, 0.4)


def scenarios(train: list[dict], test: list[dict], table: int, seed: int = 0) -> list[dict]:
    rng = random.Random(seed)
    after = defaultdict(Counter)
    for r in train:
        after[r["label"]][r["act"]] += 1
    out = []
    for r in test:
        lines = act_table.act_lines(r["act"], table)
        others = [a for a in after[r["label"]] if a != r["act"] and act_table.act_lines(a, table)]
        if not lines or not others:
            continue
        k = rng.randint(1, 3)
        distract = rng.sample(others, min(k, len(others)))
        cands = [(act_table.act_lines(r["act"], table)[0], True)] + [(act_table.act_lines(a, table)[0], False) for a in distract]
        rng.shuffle(cands)
        out.append({"row": r, "candidates": [c for c, _ in cands], "human": next(c for c, ok in cands if ok)})
    return out


def curve(chooser, items: list[dict], table: int, thresholds=GRID_THRESHOLD, margins=GRID_MARGIN) -> list[dict]:
    rows = []
    for item in items:
        r = item["row"]
        ctx = {"label": r["label"], "summary": r.get("summary", ""), "prev_line": None}
        d0 = decide(chooser, item["candidates"], ctx, 0.0, table, 0.0)  # the full ranking once
        item["ranked"], item["support_ok"], item["prev_act"] = d0["ranked"], d0["reason"] != "label_unseen", r.get("prev_act")
    out = []
    for t in thresholds:
        for m in margins:
            decided = right = ctrl = 0
            for it in items:
                if not it["support_ok"] or not it["ranked"]:
                    continue
                best = it["ranked"][0]
                lower = next((x["score"] for x in it["ranked"] if x["score"] < best["score"]), 0.0)
                if best["score"] >= t and (best["score"] - lower >= m or len(it["ranked"]) < 2):
                    decided += 1
                    right += best["id"] == it["human"]
                    ctrl += it["candidates"][0] == it["human"]
            out.append({"threshold": t, "margin": m, "coverage": round(decided / len(items), 3), "precision": round(right / decided, 3) if decided else None,
                        "controller": round(ctrl / decided, 3) if decided else None, "decided": decided})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--script", type=int, default=5)
    ap.add_argument("--chooser", default="1.1.0")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args(argv)
    conn = corpus.connect()
    try:
        rows, _ = pairs_from_corpus(conn)
    finally:
        conn.close()
    parts = corpus.split_by_call(rows, args.seed)
    train, test = parts["train"] + parts["val"], parts["test"]
    chooser = load_chooser(Path(os.environ.get("DATA_DIR") or "data") / "models" / f"reply-chooser-{args.chooser}.joblib")
    items = scenarios(train, test, args.script, args.seed)
    print(f"{len(items)} simulated decisions from {len(test)} held-out turns (script table {args.script}, chooser {args.chooser})")
    for c in curve(chooser, items, args.script):
        print(c)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
