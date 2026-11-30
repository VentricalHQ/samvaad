"""Training data for the shadow intent classifier: reading Track A's export and the eval cases, and the label scheme.

Labels: the nine objection types, the other intents ("question", "callback", "dnc", ...), and "answer" for everything
that is just an answer or nothing to act on. An objection is labelled by its TYPE, not by the word "objection".
"""
import glob
import json
import logging
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from voice_agent.nlu.types import FIELD_DOMAINS, Intent

log = logging.getLogger(__name__)

OBJECTION_TYPES = sorted(FIELD_DOMAINS["objection_type"])
INTENT_LABELS = sorted(i.value for i in Intent if i.value not in ("objection",))
USABLE_STATUSES = {"approved", "synthetic", "real", ""}  # not "suggested" (unreviewed) or "rejected"


def label_for(intent: str | None, objection_type: str | None = None) -> str | None:
    """The class for a decision: an objection is its type, any other intent is itself."""
    if not intent:
        return None
    if intent == "objection":
        return objection_type if objection_type in OBJECTION_TYPES else None
    from voice_agent.objections import INTENT_TYPE_OF_VALUE

    return INTENT_TYPE_OF_VALUE.get(str(intent), str(intent))  # the controller's "complaint" is the library's "annoyance", "busy" is "callback"


def _first(value: Any) -> Any:
    return value[0] if isinstance(value, list) and value else value


def _clean(label: str) -> str:
    """Track A's export: "question/<topic>" is the class "question"; "none" (nothing to act on) is "answer"."""
    return "question" if label.startswith("question/") else "answer" if label == "none" else label


def row_label(row: dict) -> str | None:
    """The label of one exported row, whichever of the known shapes it has."""
    if row.get("label"):
        return "question" if row.get("label_kind") == "question" else _clean(str(row["label"]))
    if row.get("intent"):
        return label_for(row["intent"], row.get("type") or row.get("objection_type") or row.get("detected"))
    expect = row.get("expect")
    if isinstance(expect, dict) and "answer_id" in expect:  # evals/questions.jsonl: a bank question, or null = unknown (not labelled)
        return "question" if expect["answer_id"] else None
    if isinstance(expect, dict):  # an eval case
        fields = expect.get("fields") or {}
        intent = _first(expect.get("intent"))
        if expect.get("faq_id") and not intent:
            return "question"
        type_ = _first(expect.get("objection_type") or fields.get("objection_type"))
        if type_ in OBJECTION_TYPES:  # incl. the parsers' ask_family / competitor / not_interested
            return type_
        if expect.get("no_objection") and not intent:
            return "answer"
        return label_for(intent, type_)
    kind, type_ = row.get("kind"), row.get("type")
    if kind == "example" and type_:  # a Q&A-bank topic is a question, an objection type is itself
        from voice_agent.objections import INTENT_TYPES

        return str(type_) if type_ in OBJECTION_TYPES or type_ in INTENT_TYPES else "question"
    if kind == "negative":
        return "answer"  # a look-alike that is NOT that objection
    return None


def load_rows(patterns: Iterable[str | Path]) -> list[dict]:
    """{text, label, source} rows from jsonl files (globs allowed). Unlabelled, empty or unreviewed rows are skipped."""
    rows, skipped = [], 0
    for pattern in patterns:
        for path in sorted(glob.glob(str(pattern))):
            for line in Path(path).read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                try:
                    raw = json.loads(line)
                except json.JSONDecodeError:
                    skipped += 1
                    continue
                text, label = (raw.get("text") or "").strip(), row_label(raw)
                if not text or not label or str(raw.get("status", "")) not in USABLE_STATUSES:
                    skipped += 1
                    continue
                rows.append({"text": text, "label": label, "source": Path(path).name,
                             "label_source": str(raw.get("label_source") or raw.get("source") or raw.get("created_by") or "")})
    if skipped:
        log.info("skipped %d unusable rows", skipped)
    return rows


def library_rows(library) -> list[dict]:
    """The approved examples and hard negatives of an ObjectionLibrary as training rows."""
    rows = []
    for item in library.items(status="approved"):
        if label := row_label(item):
            rows.append({"text": item["text"], "label": label, "source": "library"})
    return rows
