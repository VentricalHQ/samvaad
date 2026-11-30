"""The real sales-call corpus (Track D's local Postgres) as training data: customer turns, their labels, and the agent line before each.

Read-only. Never commit anything read from here: customer text is personal data.
Calls are read ONLY through the `training_calls` view (Track D: the original calls plus the tele-sales ones). In-person meeting recordings, non-sales
and unclassified calls (source_calls.call_kind) are never in it, so no model trains on them: every query here must join that view.

Schema (Track D): call_turns(call_id, idx, start_s, end_s, speaker, role 'agent'|'customer', text, text_en, sentiment) and
    turn_labels(call_id, idx, label, label_kind, source 'llm'|'human'|'parser', confidence, model, created_at); key (call_id, idx).
A turn can carry several labels; the corpus keeps one row per turn: a human label wins over llm, llm over parser, and the llm label
stays in "llm_label" so agreement with it can still be reported.
"""
import hashlib
import json
import re
import os
import random
from collections import Counter, defaultdict
from pathlib import Path

from voice_agent.objections import INTENT_TYPES
from voice_agent.train.summary import history_tokens
from voice_agent.train.data import INTENT_LABELS, OBJECTION_TYPES, _clean

_QUERY = """
SELECT t.call_id, t.idx, t.text, l.label, l.label_kind, l.source, l.confidence,
       (SELECT p.text FROM call_turns p WHERE p.call_id = t.call_id AND p.idx < t.idx AND p.role = 'agent'
        ORDER BY p.idx DESC LIMIT 1) AS prev_agent,
       (SELECT c.text FROM call_turns c WHERE c.call_id = t.call_id AND c.idx < t.idx AND c.role = 'customer'
        ORDER BY c.idx DESC LIMIT 1) AS prev_customer,
       EXISTS (SELECT 1 FROM call_analyses a WHERE a.call_id = t.call_id) AS analysed,
       tc.source AS call_source, (SELECT sc.quality FROM source_calls sc WHERE sc.call_id = tc.call_id) AS call_quality  -- (the view has no quality column)
FROM call_turns t
JOIN training_calls tc ON tc.call_id = t.call_id
LEFT JOIN turn_labels l ON l.call_id = t.call_id AND l.idx = t.idx
WHERE t.role = 'customer' AND t.text IS NOT NULL
  AND {calls}
"""
PROD = "prod_ozonetel"


def build_query(prod_batches: int | None = None, batch_expr: str | None = None) -> str:
    """The corpus query. Production (Ozonetel) calls are left out unless `prod_batches` names how many batches to take (1..N): the training recipe
    for the original corpus does not change when more production batches are labelled."""
    if prod_batches and batch_expr:  # a batch column or expression on the call (tests, other schemas)
        calls = f"(tc.source IS DISTINCT FROM '{PROD}' OR (tc.source = '{PROD}' AND {batch_expr} BETWEEN 1 AND {int(prod_batches)}))"
    elif prod_batches:  # Track D's pipeline_jobs: a call is in once its job is 'done' (transcribed and fully labelled); the 10-call test set has batch NULL
        calls = (f"(tc.source IS DISTINCT FROM '{PROD}' OR (tc.source = '{PROD}' AND tc.call_id IN "
                 f"(SELECT j.call_id FROM pipeline_jobs j WHERE j.stage = 'done' AND (j.batch BETWEEN 1 AND {int(prod_batches)} OR j.batch IS NULL))))")
    else:
        calls = f"tc.source IS DISTINCT FROM '{PROD}'"
    return _QUERY.format(calls=calls)


QUERY = build_query()
PRIORITY = {"human": 0, "llm": 1, "parser": 2, "implicit": 3}
KIND_RANK = {"objection": 0, "intent": 1, "question": 2, "answer": 3, "other": 4}  # when one source labels a turn twice, the objection is the more specific
CLASSES = set(OBJECTION_TYPES) | set(INTENT_TYPES) | set(INTENT_LABELS) | {"question", "answer", "other", "issue", "already_installed", "language"}
ALIASES = {"complaint": "annoyance", "repeat_request": "repeat", "wrong_number": "wrong_person", "busy": "callback",
           "not_a_question": "answer", "no_intent": "answer", "none": "answer"}


def map_label(raw) -> str | None:
    """A corpus label in the classifier's classes, or None if it is not one of them."""
    if not raw:
        return None
    label = _clean(str(raw).strip().lower().removeprefix("objection:").removeprefix("intent:"))
    label = ALIASES.get(label, label)
    return label if label in CLASSES else None


def connect(url: str | None = None):
    """A psycopg connection to DATABASE_URL (the driver is imported here, so nothing else needs it)."""
    import psycopg
    from dotenv import load_dotenv

    load_dotenv()
    return psycopg.connect(url or os.environ["DATABASE_URL"])


def load_corpus(conn, implicit_answers: bool = False, prod_batches: int | None = None, batch_expr: str | None = None) -> tuple[list[dict], dict]:
    """(rows, stats): one row per customer turn {text, label, label_source, confidence, llm_label, call_id, turn_index, prev, prev_customer}.
    Labels not in our classes are counted in stats, not kept.
    The labelling run writes no "none" row: a customer turn without a label in an analysed call is "unlabelled", which is mostly an
    answer but may also be an intent the run does not produce (hold, callback ...). `implicit_answers` takes those as "answer"
    (label_source "implicit"); off by default because it is noisy.
    `prod_batches` N also takes the production-call batches 1..N (source prod_ozonetel); rows keep the call's `source` and `quality` tag."""
    query = QUERY
    if prod_batches:
        query = build_query(prod_batches, batch_expr)
    with conn.cursor() as cur:
        cur.execute(query)
        fetched = cur.fetchall()
    best: dict[tuple, dict] = {}
    dropped = Counter()
    for fields in fetched:
        call_id, idx, text, raw, kind, source, confidence, prev, prev_customer, analysed, *rest = fields
        call_source, quality = (list(rest) + [None, None])[:2]
        if raw is None:  # no label row
            if implicit_answers and analysed and (text or "").strip():
                raw, kind, source = "answer", "intent", "implicit"
            else:
                dropped["(unlabelled)"] += 1
                continue
        # kinds: question (label = topic id) and answer (label = the slot answered, or "unspecified") are one class each; other is "other"
        label = {"question": "question", "answer": "answer", "other": "other"}.get(kind) or map_label(raw)
        if not label or not (text or "").strip():
            dropped[str(raw)] += 1
            continue
        row = {"text": text.strip(), "label": label, "label_source": source, "confidence": None if confidence is None else float(confidence),
               "llm_label": label if source == "llm" else None, "slot": raw if kind == "answer" else None, "call_id": str(call_id), "turn_index": idx, "prev": prev, "prev_customer": prev_customer, "call_source": call_source, "quality": quality,
               "status": "real"}
        key = (row["call_id"], idx)
        row["_rank"] = (PRIORITY.get(source, 3), KIND_RANK.get(kind, 3))
        if key in best:
            old = best[key]
            row["llm_label"] = row["llm_label"] or old["llm_label"]
            if row["_rank"] >= old["_rank"]:
                old["llm_label"] = old["llm_label"] or row["llm_label"]
                continue
        best[key] = row
    rows = add_history(list(best.values()))
    for r in rows:
        r.pop("_rank", None)
    return rows, {"rows": len(rows), "calls": len({r["call_id"] for r in rows}), "dropped_labels": dict(dropped)}


def add_history(rows: list[dict]) -> list[dict]:
    """Give each turn a "summary" of its call so far, from the labels of the customer's earlier labelled turns (the corpus has no controller state)."""
    prior: dict[str, list[str]] = defaultdict(list)
    for row in sorted(rows, key=lambda r: (r["call_id"], r["turn_index"])):
        row["summary"] = history_tokens(prior[row["call_id"]])
        prior[row["call_id"]].append(row["label"])
    return rows


# --- label policy for "other" (65% of the labelled turns, much of it noise or a plain acknowledgement)
NOISE = re.compile(r"^\s*(\[[^\]]*\]\s*)+$|^\s*(hello|hallo|hullo|हेलो|हैलो|hi)\W*$", re.I)  # "[inaudible]", "[baby crying]", a lone "hello"
ACK_WORDS = {"haan", "han", "ha", "haa", "ji", "jee", "ok", "okay", "theek", "thik", "hai", "hmm", "hm", "achha", "accha", "acha", "bilkul", "sir", "madam",
             "mam", "maam", "ma'am", "nahi", "nahin", "no", "yes", "yeah", "right", "sahi", "ठीक", "है", "हाँ", "हां", "हा", "जी", "ओके", "ठिक", "अच्छा", "बिल्कुल",
             "सर", "मैम", "नहीं", "हम्म", "सही", "ओके।"}
QUESTION_PREV = re.compile(r"\?|\b(kya|kitn[aei]|kaise|kab|kahan|kaun|batayein|bataiye|boliye)\b|क्या|कितन[ाीे]|कैसे|कब|कहाँ|कहां|कौन|बताइए|बोलिए")


def is_noise(text: str) -> bool:
    return bool(NOISE.match(text or ""))


def is_ack(text: str) -> bool:
    """A short plain acknowledgement: "हाँ जी", "ok", "theek hai sir"."""
    words = [w for w in re.split(r"[\s,.।!?]+", (text or "").lower()) if w]
    return 0 < len(words) <= 4 and all(w in ACK_WORDS for w in words)


def apply_label_policy(rows: list[dict]) -> tuple[list[dict], dict]:
    """The rules for "other": noise ("[inaudible]", a lone hello) is dropped; a plain acknowledgement after an agent question is an answer
    in our live flow (consent, yes/no), so it becomes "answer" (label_source "other->answer"). Applied to train and test alike."""
    kept, stats = [], {"noise_dropped": 0, "acks_to_answer": 0}
    for r in rows:
        if r["label"] == "other":
            if is_noise(r["text"]):
                stats["noise_dropped"] += 1
                continue
            if is_ack(r["text"]) and QUESTION_PREV.search(r.get("prev") or ""):
                stats["acks_to_answer"] += 1
                r = {**r, "label": "answer", "label_source": "other->answer"}
        kept.append(r)
    return kept, stats


def subsample(rows: list[dict], label: str, cap: int, seed: int = 0) -> list[dict]:
    """At most `cap` rows of `label` (random, stable), so one huge class does not swamp the model; the rest are kept whole."""
    import random

    of_label = sorted((r for r in rows if r["label"] == label), key=lambda r: (r["call_id"], r["turn_index"]))
    keep = {id(r) for r in random.Random(seed).sample(of_label, min(cap, len(of_label)))}
    return [r for r in rows if r["label"] != label or id(r) in keep]


def split_of(call_id: str, seed: int = 0) -> str:
    """train / val / test for one call, 80/10/10, stable for a given id and seed (a call is never split)."""
    bucket = int(hashlib.sha1(f"{seed}:{call_id}".encode()).hexdigest(), 16) % 100
    return "train" if bucket < 80 else "val" if bucket < 90 else "test"


def split_by_call(rows: list[dict], seed: int = 0) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {"train": [], "val": [], "test": []}
    for r in rows:
        out[split_of(r["call_id"], seed)].append(r)
    return out


def gold_sample(test_rows: list[dict], n: int = 200, seed: int = 0) -> list[dict]:
    """About n distinct test turns for a person to confirm, spread across labels (rare labels first, so they are not drowned out by "answer")."""
    rng = random.Random(seed)
    by_label: dict[str, list[dict]] = defaultdict(list)
    seen = set()
    for r in rng.sample(test_rows, len(test_rows)):
        if r["text"] not in seen:
            seen.add(r["text"])
            by_label[r["label"]].append(r)
    picked: list[dict] = []
    while len(picked) < n and any(by_label.values()):
        for label in sorted(by_label, key=lambda k: len(by_label[k])):  # one from each label per round, smallest first
            if by_label[label] and len(picked) < n:
                picked.append(by_label[label].pop())
    return [{"text": r["text"], "prev": r["prev"], "prev_customer": r.get("prev_customer"), "llm_label": r["label"], "label": "", "call_id": r["call_id"], "turn_index": r["turn_index"],
             "status": "gold_candidate"} for r in picked]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    Path(path).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
