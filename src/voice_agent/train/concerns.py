"""concern_replies (platform-cc's export, Track D's table) as labelled training rows for the intent classifier, and a held-out share of its calls to measure
recognition on (Track B). A row is a real customer concern (an objection or a question) with a topic: an objection topic is its own class (price, think_later,
trust ...), a question is the class "question" whatever its topic. Customer text is personal data: read locally, never committed.
"""
import hashlib
import json
from collections import defaultdict

OBJECTION_TOPICS = {"price", "think_later", "trust", "roof_safety", "not_interested", "competitor", "maintenance", "monsoon", "ask_family"}


def load_rows(path) -> list[dict]:
    """[{text, label, topic, call_id, turn_index, source}]: objections with a known topic and questions; blank text and unknown topics are left out."""
    out = []
    for line in open(path, encoding="utf-8"):
        try:
            r = json.loads(line)
            text = (r["concern_text"] or "").strip()
            kind, topic = r["concern_kind"], r["topic"]
            label = topic if kind == "objection" and topic in OBJECTION_TOPICS else "question" if kind == "question" else None
            if text and label:
                out.append({"text": text, "label": label, "topic": topic, "call_id": str(r["call_id"]), "turn_index": int(r["turn_idx"]), "source": "concern_replies"})
        except (ValueError, KeyError, TypeError):
            continue
    return out


def holdout_calls(rows: list[dict], share: float) -> set[str]:
    """About `share` of the calls (by a hash of the call id, so it is the same on every run): their rows are for measuring, not for training."""
    if share <= 0:
        return set()
    calls = {r["call_id"] for r in rows}
    return {c for c in calls if int(hashlib.sha1(f"concern-holdout:{c}".encode()).hexdigest(), 16) % 1000 < share * 1000}


def merge(corpus_rows: list[dict], concern_rows: list[dict], held_out: set[str]) -> list[dict]:
    """Training rows: the corpus rows without any held-out call, the concern rows replacing the corpus rows for the same (call, turn)."""
    replaced = {(r["call_id"], r["turn_index"]) for r in concern_rows}
    kept = [r for r in corpus_rows if r["call_id"] not in held_out and (r["call_id"], r["turn_index"]) not in replaced]
    return kept + concern_rows


def add_context(rows: list[dict], conn) -> list[dict]:
    """The agent's previous line for each concern turn (the classifier's +prev context), read from call_turns."""
    ids = sorted({r["call_id"] for r in rows})
    prev: dict[tuple, str | None] = {}
    with conn.cursor() as cur:
        cur.execute("SELECT t.call_id, t.idx, (SELECT p.text FROM call_turns p WHERE p.call_id = t.call_id AND p.idx < t.idx AND p.role = 'agent' "
                    "ORDER BY p.idx DESC LIMIT 1) FROM call_turns t WHERE t.call_id = ANY(%s) AND t.role = 'customer'", (ids,))
        for call_id, idx, text in cur.fetchall():
            prev[(str(call_id), idx)] = text
    return [{**r, "prev": prev.get((r["call_id"], r["turn_index"]))} for r in rows]


def recall_by_topic(rows: list[dict], predicted: list[str]) -> dict:
    """{topic: {n, recall}}: a row is right when the label read equals its class (a question topic is right when read as 'question')."""
    hit: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for r, p in zip(rows, predicted):
        hit[r["topic"]][1] += 1
        hit[r["topic"]][0] += r["label"] == p
    return {t: {"n": n, "recall": round(h / n, 3)} for t, (h, n) in hit.items()}
