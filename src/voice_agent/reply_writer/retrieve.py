"""Replies written by good human callers to moments like this one (TECH-91): `similar_replies(...)`, local, ₹0, a few milliseconds.

Serves the fast path (a language model writes a reply in the style of these examples) and few-shot prompts for the fine-tuned model. Examples come from the TRAIN
split only (the test calls are never retrieved), per persona gender (their replies already speak in that gender's grammar), and never include a reply that fails the fact
checks (a figure, a promise, "confirmed") or looks like a customer's speech filed under the agent.

Score of an example = cosine similarity of TF-IDF (character 2-4-grams, so Hinglish spellings meet) over the customer's words
 + 0.25 when its label equals the query's + 0.10 for an objection/question moment + 0.20 when the human reply satisfied the customer. One reply per call, no repeats."""
import json
import os
import re
import threading
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

LABEL_BONUS, KIND_BONUS, SATISFIED_BONUS = 0.25, 0.10, 0.20
PREFERRED_KINDS = ("objection", "question")
_ROMAN_SPACES = re.compile(r"\s+")


def _norm(text: str) -> str:
    return _ROMAN_SPACES.sub(" ", (text or "").lower()).strip()


def usable(row: dict) -> bool:
    """Only replies that pass the same checks as a training target (the dataset applies them; this guards a file made by another version)."""
    from voice_agent.reply_writer.dataset import CUSTOMER_LIKE, fact_problem

    return not CUSTOMER_LIKE.search(row["target"]) and not fact_problem(row["target"])


# Moments whose replies are never taken from the noisy human corpus, only from the hand-written set (curated.jsonl): the bot must stay calm and not push there.
CURATED_ONLY = {"annoyance", "trust", "not_interested", "dnc", "complaint"}


def load_curated(path: str | Path) -> list[dict]:
    """The hand-written pairs ({label, customer, reply, context?}, female wording) as rows for both genders; a row that fails the fact checks is skipped."""
    from voice_agent.reply_writer.dataset import both_genders

    rows = []
    for n, line in enumerate(open(path, encoding="utf-8")):
        if not line.strip():
            continue
        c = json.loads(line)
        context = c.get("context") or [{"role": "customer", "text": c["customer"]}]
        if context[-1]["role"] != "customer":
            context = [*context, {"role": "customer", "text": c["customer"]}]
        pair = {"call_id": f"curated-{n}", "turn_index": 0, "kind": "objection" if c["label"] not in ("answer", "other") else "answer", "label": c["label"],
                "context": context, "target": c["reply"], "satisfied": True, "curated": True}
        rows += both_genders(pair)
    return [r for r in rows if usable(r)]


class ReplyIndex:
    def __init__(self, rows: list[dict], curated: list[dict] | None = None, corpus: bool = True):
        """`rows`: the train examples (corpus=True: the moments in CURATED_ONLY are left out) or the hand-written ones (corpus=False)."""
        self.corpus = corpus
        self.curated = ReplyIndex(curated, corpus=False) if curated else None
        rows = [r for r in rows if not corpus or r.get("label") not in CURATED_ONLY]
        self.by_gender: dict[str, tuple[list[dict], TfidfVectorizer, object]] = {}
        for gender in ("female", "male"):
            mine = [r for r in rows if r.get("persona_gender") == gender and usable(r)]
            for r in mine:
                r["_customer"] = next((c["text"] for c in reversed(r["context"]) if c["role"] == "customer"), "")
            if not mine:
                continue
            vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), sublinear_tf=True, min_df=1)
            matrix = vec.fit_transform([_norm(r["_customer"]) for r in mine])
            self.by_gender[gender] = (mine, vec, matrix)

    @classmethod
    def load(cls, path: str | Path, curated: str | Path | None = None) -> "ReplyIndex":
        extra = load_curated(curated) if curated and Path(curated).is_file() else None
        return cls([json.loads(l) for l in open(path, encoding="utf-8") if l.strip()], extra)

    def similar(self, context_turns: list[dict], label: str | None, gender: str, k: int = 4) -> list[dict]:
        """Hand-written examples first (they outrank retrieval), then retrieved ones; for the moments in CURATED_ONLY only hand-written ones."""
        if not self.corpus:
            return self._retrieve(context_turns, label, gender, k)
        first = self.curated.similar(context_turns, label, gender, k) if self.curated else []
        if len(first) >= k or label in CURATED_ONLY:
            return first[:k]
        return (first + [r for r in self._retrieve(context_turns, label, gender, k) if r["call_id"] not in {f["call_id"] for f in first}])[:k]

    def _retrieve(self, context_turns: list[dict], label: str | None, gender: str, k: int) -> list[dict]:
        if gender not in self.by_gender:
            return []
        rows, vec, matrix = self.by_gender[gender]
        query = next((t["text"] for t in reversed(context_turns) if t.get("role") == "customer"), "")
        if not _norm(query):
            return []
        sims = (matrix @ vec.transform([_norm(query)]).T).toarray().ravel()
        bonus = np.array([(LABEL_BONUS if label and r["label"] == label else 0.0) + (KIND_BONUS if r["kind"] in PREFERRED_KINDS else 0.0)
                          + (SATISFIED_BONUS if r.get("satisfied") else 0.0) for r in rows])
        score = sims + bonus
        out, seen_calls, seen_replies = [], set(), set()
        for i in np.argsort(-score)[: max(50, 10 * k)]:
            r = rows[i]
            if sims[i] <= 0 and not (label and r["label"] == label):
                continue
            if label in CURATED_ONLY and r["label"] != label:
                continue  # a rude or trusting-doubt moment is answered by an example of that same moment, never by a look-alike
            if r["call_id"] in seen_calls or r["target"] in seen_replies:
                continue
            seen_calls.add(r["call_id"])
            seen_replies.add(r["target"])
            out.append({"customer": r["_customer"], "reply": r["target"], "label": r["label"], "call_id": r["call_id"]})
            if len(out) == k:
                break
        return out


_INDEX: ReplyIndex | None = None
_LOCK = threading.Lock()


def default_index() -> ReplyIndex:
    global _INDEX
    with _LOCK:
        if _INDEX is None:
            base = Path(os.environ.get("DATA_DIR") or "data") / "reply_writer"
            _INDEX = ReplyIndex.load(base / "train.jsonl", base / "curated.jsonl")
        return _INDEX


def similar_replies(context_turns: list[dict], label: str | None, gender: str, k: int = 4, index: ReplyIndex | None = None) -> list[dict]:
    """[{customer, reply, label, call_id}, ...] best first: what good human callers said to moments like the last customer turn of `context_turns`
    ([{role: "customer"|"agent", text}]), in `gender`'s grammar ("female"/"male")."""
    return (index or default_index()).similar(context_turns, label, gender, k)
