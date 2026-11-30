"""Ashwin's own live test calls as training data (TECH-91): customer turns labelled by Opus (data/gold/ashwin_calls_gold.jsonl, the gold row shape plus call_id, turn_index, confidence).

- split by CALL: one call in four is held out for testing (a stable hash of the call id), the rest trains (high and medium confidence only, repeated `weight` times);
- labels: a new class is added only when it has at least `min_new` training examples (tenant, clarify_bot_question, slot_other_day, off_topic ...); fewer are mapped onto the nearest existing class,
  so a label the controller cannot use is never trained from two examples;
- the held-out turns are reported per label (precision and recall) for the parent and the new model."""
import hashlib
import json
from collections import Counter
from pathlib import Path

TRAIN_CONFIDENCE = ("high", "medium")
HOLDOUT_EVERY = 4
MIN_NEW_CLASS = 5
# where a rare new label goes when it has too few examples to be a class of its own
FALLBACK_LABEL = {"tenant": "other", "clarify_bot_question": "repeat", "slot_other_day": "answer", "off_topic": "other", "complaint": "annoyance"}


def load(path: str | Path) -> list[dict]:
    return [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]


def held_out(call_id: str, every: int = HOLDOUT_EVERY) -> bool:
    return int(hashlib.sha1(str(call_id).encode("utf-8")).hexdigest(), 16) % every == 0


def split(rows: list[dict], every: int = HOLDOUT_EVERY) -> tuple[list[dict], list[dict]]:
    """(train rows, held-out rows): whole calls, labelled turns only; the held-out ones keep every confidence (an honest test), the training ones are high and medium only."""
    usable = [r for r in rows if r.get("label") and not r.get("swapped")]
    test = [r for r in usable if held_out(r.get("call_id"), every)]
    train = [r for r in usable if not held_out(r.get("call_id"), every) and r.get("confidence", "high") in TRAIN_CONFIDENCE]
    return train, test


def map_labels(train: list[dict], test: list[dict], known: set[str], min_new: int = MIN_NEW_CLASS) -> tuple[list[dict], list[dict], dict]:
    """Rows with labels that are classes (the parent's, or a new one with at least `min_new` TRAIN examples) and the report of what was added or mapped."""
    counts = Counter(r["label"] for r in train if r["label"] not in known)
    new = {l for l, n in counts.items() if n >= min_new}
    classes = known | new
    mapped: Counter = Counter()

    def fix(r):
        if r["label"] in classes:
            return r
        to = FALLBACK_LABEL.get(r["label"], "other")
        mapped[f"{r['label']}->{to}"] += 1
        return {**r, "label": to if to in classes else "other", "mapped_from": r["label"]}

    return [fix(r) for r in train], [fix(r) for r in test], {"new_classes": sorted(new), "mapped": dict(mapped), "train_counts": dict(Counter(r["label"] for r in train))}


def as_training_rows(rows: list[dict]) -> list[dict]:
    return [{"text": r["text"], "label": r["label"], "prev": r.get("prev"), "prev_customer": r.get("prev_customer"), "call_id": r.get("call_id"), "turn_index": r.get("turn_index"),
             "source": "ashwin_calls"} for r in rows]


def per_label(model, rows: list[dict], labels: list[str] | None = None) -> dict:
    """Precision and recall per label of `model` on `rows` (support, predicted count). Labels the model has no class for score recall 0."""
    from voice_agent.train.fit_corpus import context_of

    got = model.predict_many([r["text"] for r in rows], [context_of(r) for r in rows]) if rows else []
    pred = [str(p) for p, _ in got]
    out = {}
    for label in labels or sorted({r["label"] for r in rows} | set(pred)):
        support = sum(r["label"] == label for r in rows)
        n_pred = sum(p == label for p in pred)
        hit = sum(r["label"] == label and p == label for r, p in zip(rows, pred))
        out[label] = {"support": support, "predicted": n_pred, "precision": round(hit / n_pred, 3) if n_pred else None, "recall": round(hit / support, 3) if support else None}
    return out
