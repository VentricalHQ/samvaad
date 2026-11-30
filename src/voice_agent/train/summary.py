"""A structured summary of the call so far, from controller state (no LLM, microseconds): what the shadow model may use as context.

One helper, `call_summary(controller, record)`, read-only. It reads the controller defensively (getattr), so a controller without
a given attribute just gives an empty part. `summary_tokens` turns it into the words the "summary" feature group is built from;
the corpus builds the same kind of tokens from the labels of earlier turns (`history_tokens`), so a live call and the corpus share one vocabulary.
"""
from voice_agent.train.data import OBJECTION_TYPES

# the fields the SOP collects, to tell what is still pending (approximate: some calls skip some)
REQUIRED = ("bill_amount", "meter_status", "roof_type", "roof_area_sqft", "property_type", "pincode", "discom", "timeline")


def call_summary(controller, record) -> dict:
    turns = record.turns
    last = lambda speaker: next((t.text for t in reversed(turns) if t.speaker == speaker), None)  # noqa: E731
    customer = [t for t in turns if t.speaker == "customer"]
    fields = record.fields or {}
    return {
        "stage": record.stage,
        "collected": sorted(fields),
        "pending": [f for f in REQUIRED if f not in fields],
        "objections": dict(getattr(controller, "_objections", None) or {}),  # raised: kind -> how often
        "objections_handled": getattr(controller, "_rebuttals", 0),  # rebuttal and reassurance lines played
        "topics": sorted(getattr(controller, "_topics", None) or ()),  # what the customer's last turn was about
        "current_topic": getattr(controller, "current_topic", None),
        "questions_asked": sum(1 for t in customer if t.intent == "question"),
        "customer_turns": len(customer),
        "last_bot": last("bot"),
        "prev_customer": last("customer"),
    }


def summary_tokens(summary: dict) -> str:
    """The summary as space-separated tokens: stage=bill have=bill_amount need=roof_type objection=price topic=meter turns=3 ..."""
    tokens = [f"stage={summary['stage']}"] if summary.get("stage") else []
    tokens += [f"have={f}" for f in summary.get("collected", [])] + [f"need={f}" for f in summary.get("pending", [])]
    tokens += [f"objection={k}" for k in summary.get("objections", {})]
    if summary.get("objections_handled"):
        tokens.append(f"handled={min(summary['objections_handled'], 3)}")
    tokens += [f"topic={t}" for t in summary.get("topics", [])]
    if summary.get("current_topic"):
        tokens.append(f"current={summary['current_topic']}")
    if summary.get("questions_asked"):
        tokens.append(f"asked_questions={min(summary['questions_asked'], 3)}")
    tokens.append(f"turns={min(summary.get('customer_turns', 0), 8)}")
    return " ".join(tokens)


def history_tokens(prior_labels: list[str]) -> str:
    """The same vocabulary from the labels of the customer's earlier turns (the corpus has no controller state)."""
    tokens = [f"objection={label}" for label in dict.fromkeys(prior_labels) if label in OBJECTION_TYPES]
    asked = sum(1 for label in prior_labels if label == "question")
    if asked:
        tokens.append(f"asked_questions={min(asked, 3)}")
    tokens += [f"said={label}" for label in dict.fromkeys(prior_labels) if label not in OBJECTION_TYPES and label not in ("answer", "question")]
    tokens.append(f"turns={min(len(prior_labels), 8)}")
    return " ".join(tokens)
