"""Precision-first Samvaad (TECH-91): per-label confidence thresholds, so that a reading is only acted on when it is very likely right, and "unsure" otherwise.

    python -m voice_agent.train.precision --target 0.9 --out data/models/intent-thresholds-<tag>.json

Honest calibration: a model is trained on the corpus TRAIN calls only; for each label the threshold is the lowest confidence at which that label's predictions on the VAL calls
are at least `target` precise (with at least MIN_SUPPORT predictions behind it); a label that never reaches the target on val gets no threshold (always "unsure"). The thresholds are
then reported on the held-out TEST calls and on the 57 real bot-call turns: precision and recall per label against plain argmax, the share of turns that become "unsure", and the confusion
pairs behind most errors. The production model is trained on train+val; its thresholds are these (its own confidences are slightly higher, so they err on the safe side).
"""
import argparse
import json
import os
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

MIN_SUPPORT = 8  # predictions of a label above a threshold that the precision must rest on
TARGET = 0.9


def pick_thresholds(labels_true: list[str], labels_pred: list[str], conf: list[float], target: float = TARGET, min_support: int = MIN_SUPPORT) -> dict[str, dict]:
    """{label: {threshold, val_precision, val_n} | {threshold: None, ...}} from predictions on calibration data. The threshold is the LOWEST confidence at which the label's
    accepted predictions are >= target precise with >= min_support of them; None when no such point exists (the label is never acted on)."""
    out: dict[str, dict] = {}
    for label in sorted(set(labels_pred)):
        pairs = sorted(((c, t == label) for t, p, c in zip(labels_true, labels_pred, conf) if p == label), key=lambda x: -x[0])
        best = None
        hits = 0
        for i, (c, ok) in enumerate(pairs, start=1):
            hits += ok
            if i >= min_support and hits / i >= target:
                best = (c, hits / i, i)  # keep walking down: a lower threshold that still meets the target accepts more
        out[label] = ({"threshold": round(best[0], 4), "val_precision": round(best[1], 3), "val_n": best[2]} if best else
                      {"threshold": None, "val_precision": round(hits / len(pairs), 3) if pairs else None, "val_n": len(pairs)})
    return out


def apply(thresholds: dict, label: str, confidence: float) -> bool:
    t = (thresholds.get(label) or {}).get("threshold")
    return t is not None and confidence >= t


def evaluate(labels_true: list[str], labels_pred: list[str], conf: list[float], thresholds: dict) -> dict:
    """Per label: support, argmax precision/recall, and precision/recall when only accepted (above-threshold) readings count; plus the unsure share and the confusion pairs."""
    n = len(labels_true)
    accepted = [apply(thresholds, p, c) for p, c in zip(labels_pred, conf)]
    per: dict[str, dict] = {}
    for label in sorted(set(labels_true) | set(labels_pred)):
        support = sum(t == label for t in labels_true)
        pred = [i for i, p in enumerate(labels_pred) if p == label]
        acc = [i for i in pred if accepted[i]]
        per[label] = {"support": support,
                      "argmax": {"precision": round(sum(labels_true[i] == label for i in pred) / len(pred), 3) if pred else None,
                                 "recall": round(sum(labels_true[i] == label for i in pred) / support, 3) if support else None},
                      "accepted": {"n": len(acc), "precision": round(sum(labels_true[i] == label for i in acc) / len(acc), 3) if acc else None,
                                   "recall": round(sum(labels_true[i] == label for i in acc) / support, 3) if support else None}}
    wrong = Counter((t, p) for t, p in zip(labels_true, labels_pred) if t != p)
    wrong_accepted = Counter((t, p) for t, p, a in zip(labels_true, labels_pred, accepted) if a and t != p)
    return {"n": n, "unsure_share": round(1 - sum(accepted) / n, 3) if n else None,
            "argmax_accuracy": round(sum(t == p for t, p in zip(labels_true, labels_pred)) / n, 3) if n else None,
            "accepted_precision": round(sum(t == p for t, p, a in zip(labels_true, labels_pred, accepted) if a) / max(sum(accepted), 1), 3),
            "per_label": per, "confusions": [{"true": t, "predicted": p, "n": k} for (t, p), k in wrong.most_common(12)],
            "confusions_still_accepted": [{"true": t, "predicted": p, "n": k} for (t, p), k in wrong_accepted.most_common(8)]}


def top2(model, texts: list[str], contexts: list[dict]) -> list[list[tuple[str, float]]]:
    """For each text the two most probable labels with their probabilities."""
    probs = model.predict_proba(texts, contexts)
    classes = model.classes
    out = []
    for row in probs:
        idx = np.argsort(-row)[:2]
        out.append([(classes[i], float(row[i])) for i in idx])
    return out


def run(conn, data_dir: Path, prod_batches: int = 5, seed: int = 0, target: float = TARGET) -> dict:
    from voice_agent.train import corpus as corpus_mod
    from voice_agent.train.benchmarks import benchmark_sets
    from voice_agent.train.fit_corpus import context_of, fit_model
    from voice_agent.train.gold import GoldStore

    rows, _ = corpus_mod.load_corpus(conn, prod_batches=prod_batches)
    rows, _ = corpus_mod.apply_label_policy(rows)
    parts = corpus_mod.split_by_call([r for r in rows if r.get("label")], seed)
    gold = {(g.get("call_id"), g.get("turn_index")) for g in GoldStore(data_dir).confirmed().values() if g.get("label")}
    train = corpus_mod.subsample(parts["train"], "other", 1500, seed)
    train = [r for r in train if (r["call_id"], r["turn_index"]) not in gold]
    model = fit_model(train, ("prev",))

    def predict(rs):
        got = model.predict_many([r["text"] for r in rs], [context_of(r) for r in rs])
        return [r["label"] for r in rs], [p for p, _ in got], [c for _, c in got]

    val_t, val_p, val_c = predict(parts["val"])
    thresholds = pick_thresholds(val_t, val_p, val_c, target)
    test = [r for r in parts["test"] if (r["call_id"], r["turn_index"]) not in gold]
    result = {"target_precision": target, "trained_on_calls": "train split only", "thresholds": thresholds, "val_n": len(val_t), "test": evaluate(*predict(test), thresholds)}
    real = benchmark_sets(data_dir, []).get("real_bot_calls")
    if real:
        result["real_bot_calls"] = evaluate(*predict(real["rows"]), thresholds)
    return result


def report(res: dict, min_support: int = 5) -> str:
    lines = []
    for name in ("test", "real_bot_calls"):
        ev = res.get(name)
        if not ev:
            continue
        lines.append(f"{name}: n={ev['n']}, argmax accuracy {ev['argmax_accuracy']}, UNSURE share {ev['unsure_share']}, precision of the accepted readings {ev['accepted_precision']}")
        lines.append("  label: support | argmax P/R | accepted n, P/R")
        for label, m in sorted(ev["per_label"].items(), key=lambda kv: -kv[1]["support"]):
            if m["support"] >= min_support:
                a, b = m["argmax"], m["accepted"]
                lines.append(f"  {label:18} {m['support']:5} | {a['precision']}/{a['recall']} | {b['n']}, {b['precision']}/{b['recall']}")
        lines.append("  top confusions (true -> predicted): " + ", ".join(f"{c['true']}->{c['predicted']} {c['n']}" for c in ev["confusions"][:8]))
        lines.append("  still wrong after the threshold: " + (", ".join(f"{c['true']}->{c['predicted']} {c['n']}" for c in ev["confusions_still_accepted"]) or "none"))
    return "\n".join(lines)


def main() -> int:
    from voice_agent.train import corpus as corpus_mod

    ap = argparse.ArgumentParser()
    ap.add_argument("--target", type=float, default=TARGET)
    ap.add_argument("--prod-batches", type=int, default=5)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--gold-queue", type=int, metavar="N", help="instead: add the N most informative masked moments to the /gold page's candidates (unlabelled)")
    args = ap.parse_args()
    data_dir = Path(os.environ.get("DATA_DIR") or "data")
    conn = corpus_mod.connect()
    if args.gold_queue:
        try:
            print(json.dumps(queue_gold(conn, data_dir, args.gold_queue, args.prod_batches), ensure_ascii=False, indent=1))
        finally:
            conn.close()
        return 0
    try:
        res = run(conn, data_dir, args.prod_batches, 0, args.target)
    finally:
        conn.close()
    print(report(res))
    out = args.out or data_dir / "models" / "intent-thresholds.json"
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"written to {out}")
    return 0



# ---------------------------------------------------------------- the gold queue: what a person should label next
def informative(model, rows: list[dict], n: int = 200, per_label: int = 14, skip_predicted: tuple = ("other", "answer")) -> list[dict]:
    """The `n` most informative moments among rows the model has NOT trained on: where its two best labels are close (low margin) or it disagrees with the corpus label, weighted
    towards the labels that matter (objection types, question, callback, annoyance...) and spread across labels (at most `per_label` per predicted label) so the queue is not 200 hurries."""
    from voice_agent.train.fit_corpus import context_of

    rows = [r for r in rows if len((r.get("text") or "").split()) >= 3]
    tops = top2(model, [r["text"] for r in rows], [context_of(r) for r in rows])
    scored = []
    for r, (a, b) in zip(rows, tops):
        margin = a[1] - b[1]
        matters = a[0] not in ("other", "answer") or r["label"] not in ("other", "answer")
        score = (1 - margin) + (0.5 if a[0] != r["label"] else 0.0) + (0.5 if matters else 0.0)
        if a[0] in skip_predicted and r["label"] in skip_predicted:
            continue  # ordinary answers are the bulk of the corpus and already well covered: the queue is for objections, questions and handling intents
        scored.append((score, a[0], r))
    scored.sort(key=lambda x: -x[0])
    taken: Counter = Counter()
    out = []
    for score, predicted, r in scored:
        if taken[predicted] >= per_label:
            continue
        taken[predicted] += 1
        out.append(r)
        if len(out) == n:
            break
    return out


def queue_gold(conn, data_dir: Path, n: int = 200, prod_batches: int = 5, seed: int = 0) -> dict:
    """Add the `n` most informative masked moments to the /gold page's candidates (NOT labelled: a person labels them). Existing candidates and confirmed rows are kept."""
    from voice_agent.ingest.mask import MaskingError, assert_masked
    from voice_agent.ingest.mongo_calls import scrub
    from voice_agent.reply_writer.dataset import call_names
    from voice_agent.train import corpus as corpus_mod
    from voice_agent.train.fit_corpus import fit_model
    from voice_agent.train.gold import GoldStore, candidate_id

    rows, _ = corpus_mod.load_corpus(conn, prod_batches=prod_batches)
    rows, _ = corpus_mod.apply_label_policy(rows)
    parts = corpus_mod.split_by_call([r for r in rows if r.get("label")], seed)
    model = fit_model(corpus_mod.subsample(parts["train"], "other", 1500, seed), ("prev",))
    store = GoldStore(data_dir)
    known = {c.get("call_id") and (c["call_id"], c["turn_index"]) for c in store.candidates()} | {(g.get("call_id"), g.get("turn_index")) for g in store.confirmed().values()}
    unseen = [r for r in parts["val"] + parts["test"] if (r["call_id"], r["turn_index"]) not in known]
    picked = informative(model, unseen, n * 2, per_label=max(8, n // 14))  # (twice as many: some are dropped by the masking check)
    with conn.cursor() as cur:
        cur.execute("SELECT call_id, meta FROM source_calls WHERE call_id = ANY(%s)", ([r["call_id"] for r in picked],))
        names = {str(c): call_names({"meta": m}) for c, m in cur.fetchall()}
    new, dropped = [], 0
    for r in picked:
        try:
            masked = {k: (scrub(r.get(k), names.get(str(r["call_id"]), [])) if r.get(k) else r.get(k)) for k in ("text", "prev", "prev_customer")}
            for v in masked.values():
                if v:
                    assert_masked(v, names.get(str(r["call_id"]), []))
        except MaskingError:
            dropped += 1
            continue
        new.append({**masked, "llm_label": r["label"], "label": "", "call_id": r["call_id"], "turn_index": r["turn_index"], "status": "gold_candidate"})
        if len(new) == n:
            break
    path = store.candidates_path
    existing = store._read(path)
    backup = path.with_suffix(".jsonl.bak-before-informative")
    if path.exists() and not backup.exists():
        backup.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    seen = {candidate_id(c) for c in existing}
    added = [c for c in new if candidate_id(c) not in seen]
    with open(path, "w", encoding="utf-8") as f:
        f.writelines(json.dumps(c, ensure_ascii=False) + "\n" for c in existing + added)
    return {"added": len(added), "dropped_by_masking": dropped, "total_candidates": len(existing) + len(added), "by_corpus_label": dict(Counter(c["llm_label"] for c in added)), "path": str(path)}


if __name__ == "__main__":
    raise SystemExit(main())
