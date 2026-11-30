"""A training set for an utterance classifier: every labelled customer utterance the project has, deduplicated.

    python -m voice_agent.train.export --out data/train/<ts>.jsonl [--data-dir data] [--no-personas]

One JSON object per line: {text, label, label_kind, source, status}.
- label_kind: "objection" (the nine objection types), "intent" (annoyance, hurry, hold, ... and the controller's own intents), "question" (a Q&A topic).
- label: the type, or "none" for a look-alike or an ordinary answer (a negative).
- source: seed (shipped lists and what the operator wrote), synthetic (written by a model or the dataset authors), real_call, human_call.
- status: approved | suggested | rejected (only approved rows are certain; the rest is for the reader to filter).
Sources: the objections library (examples and look-alikes), evals/*.jsonl, and the customer lines of the personas, labelled by what the
parsers make of them."""
import argparse
import asyncio
import json
import tempfile
import time
from collections import Counter
from pathlib import Path

import yaml

from voice_agent.nlu.parsers import normalize
from voice_agent.objections import INTENT_TYPE_OF_VALUE, INTENT_TYPES, TYPES

ROOT = Path(__file__).resolve().parents[3]
SOURCE_OF_CREATOR = {"seed": "seed", "console": "seed", "ai": "synthetic", "real_call": "real_call", "human_call": "human_call"}
SOURCE_RANK = {"real_call": 0, "human_call": 1, "seed": 2, "synthetic": 3}  # which copy of a duplicate is kept
STATUS_RANK = {"approved": 0, "suggested": 1, "rejected": 2}
OBJECTION_INTENTS = {"objection", "not_interested", "ask_family", "competitor"}


def _kind_of(label: str) -> str:
    return "objection" if label in TYPES else "intent" if label in INTENT_TYPES else "question"


def library_rows(items: list[dict]) -> list[dict]:
    """The library's customer phrasings: examples under their type, look-alikes as "none" under the kind of the type they resemble."""
    rows = []
    for i in items:
        if i["kind"] not in ("example", "negative"):
            continue  # a rebuttal is something the bot says
        rows.append({"text": i["text"], "label": i["type"] if i["kind"] == "example" else "none", "label_kind": _kind_of(i["type"]),
                     "source": SOURCE_OF_CREATOR.get(i.get("created_by"), "seed"), "status": i["status"]})
    return rows


def _load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip() and not x.startswith("#")]


def eval_rows(root: Path) -> list[dict]:
    rows = []
    for case in _load_jsonl(root / "evals" / "utterances.jsonl") + _load_jsonl(root / "evals" / "objections.jsonl"):
        expect, text = case["expect"], case["text"]
        source = "real_call" if case.get("source") == "real" else "synthetic"
        if expect.get("no_objection"):
            label, kind = "none", "objection"
        elif expect.get("objection_type"):
            label, kind = expect["objection_type"], "objection"
        else:
            intent = expect.get("intent")
            intent = intent[0] if isinstance(intent, list) else intent
            if intent in OBJECTION_INTENTS and intent in TYPES:
                label, kind = intent, "objection"
            elif intent == "objection":
                continue  # an objection nobody named a type for is no label
            elif intent in ("answer", "other"):
                label, kind = "none", "intent"
            elif intent == "question" and expect.get("faq_id"):
                label, kind = expect["faq_id"], "question"
            elif intent:
                label, kind = INTENT_TYPE_OF_VALUE.get(intent, intent), "intent"
            else:
                continue
        rows.append({"text": text, "label": label, "label_kind": kind, "source": source, "status": "approved"})
    for case in _load_jsonl(root / "evals" / "questions.jsonl"):
        topic = case["expect"]["answer_id"]
        rows.append({"text": case["text"], "label": topic or "none", "label_kind": "question", "source": "synthetic", "status": "approved"})
    return rows


async def _run_persona(name: str, lines: list[str], library) -> list[dict]:
    from voice_agent.textsim import load_lines, offline_interpret, run_script

    record, _ = await run_script(name, lines, load_lines(), offline_interpret)
    rows = []
    for t in record.turns:
        if t.speaker != "customer" or not t.intent or t.text.startswith("<"):
            continue
        if t.intent in OBJECTION_INTENTS and (t.detected or t.intent) in TYPES:
            label, kind = t.detected or t.intent, "objection"
        elif t.intent == "question" and t.detected:
            label, kind = t.detected.removeprefix("qa:"), "question"
        elif t.intent == "answer":
            label, kind = "none", "intent"
        elif t.intent in INTENT_TYPE_OF_VALUE:
            label, kind = INTENT_TYPE_OF_VALUE[t.intent], "intent"
        else:
            continue  # "other": nobody knows what it was
        rows.append({"text": t.text, "label": label, "label_kind": kind, "source": "synthetic", "status": "approved"})
    return rows


def persona_rows(root: Path) -> list[dict]:
    """The customer lines of the personas (tests/personas, evals/sim_personas.yaml), each labelled with what the controller took it for."""
    runs = []
    for path in sorted((root / "tests" / "personas").glob("*.yaml")):
        p = yaml.safe_load(path.read_text(encoding="utf-8"))
        runs.append((p["name"], [str(x) for x in p["lines"]]))
    sim = root / "evals" / "sim_personas.yaml"
    if sim.exists():
        runs += [(p["name"], [str(x) for x in p.get("script", [])]) for p in yaml.safe_load(sim.read_text(encoding="utf-8")) or []]

    async def go():
        out = []
        for name, lines in runs:
            out += await _run_persona(name, lines, None)
        return out

    return asyncio.run(go())


def human_call_rows(data_dir: Path) -> list[dict]:
    """What the analysis of each finished human tele-caller call labelled in the customer's words: objections (with their type) and
    questions (with their topic). The analysis is a model's reading, so these are "suggested" until a person approves them; the texts are
    already scrubbed of personal data there. The raw transcripts are not exported (they carry no labels and are not scrubbed)."""
    from voice_agent.human_calls import HumanCallStore

    store, rows = HumanCallStore(data_dir), []
    for summary in store.list():
        if summary["status"] != "done":
            continue
        analysis = store.read(summary["id"]).get("analysis") or {}
        for o in analysis.get("objections") or []:
            if o.get("customer_text") and o.get("type") in TYPES + INTENT_TYPES:
                rows.append({"text": o["customer_text"], "label": o["type"], "label_kind": _kind_of(o["type"]), "source": "human_call", "status": "suggested"})
        for q in analysis.get("questions") or []:
            if q.get("text") and q.get("topic"):
                rows.append({"text": q["text"], "label": q["topic"], "label_kind": "question", "source": "human_call", "status": "suggested"})
    return rows


def dedupe(rows: list[dict]) -> list[dict]:
    """One row per (text, label, label_kind): the best source, then the best status, wins."""
    best: dict[tuple, dict] = {}
    for r in rows:
        key = (normalize(r["text"]), r["label"], r["label_kind"])
        if not key[0]:
            continue
        rank = (SOURCE_RANK.get(r["source"], 9), STATUS_RANK.get(r["status"], 9))
        if key not in best or rank < best[key][0]:
            best[key] = (rank, r)
    return [r for _, r in best.values()]


def summarize(rows: list[dict], before: int) -> dict:
    return {"total": len(rows), "duplicates_removed": before - len(rows),
            "by_label_kind": dict(Counter(r["label_kind"] for r in rows)), "by_source": dict(Counter(r["source"] for r in rows)),
            "by_status": dict(Counter(r["status"] for r in rows)),
            "by_label": {f"{kind}/{label}": n for (kind, label), n in sorted(Counter((r["label_kind"], r["label"]) for r in rows).items())}}


def library_items(data_dir: Path) -> list[dict]:
    """The deployment's library entries, read without touching them; without one, what a fresh start would seed."""
    path = Path(data_dir) / "objections.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    from voice_agent.lines import content_file
    from voice_agent.objections import ObjectionLibrary

    scratch = ObjectionLibrary(tempfile.mkdtemp(), seed_path=content_file("objections.yaml"), questions_seed_path=content_file("questions.yaml"))
    return scratch.items(status=None)


def build(data_dir: Path, root: Path = ROOT, personas: bool = True) -> tuple[list[dict], dict]:
    rows = library_rows(library_items(data_dir)) + eval_rows(root) + human_call_rows(data_dir) + (persona_rows(root) if personas else [])
    unique = dedupe(rows)
    return unique, summarize(unique, len(rows))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="voice_agent.train.export", description="Export the labelled utterances as a training set")
    ap.add_argument("--out", type=Path, default=Path("data/train") / (time.strftime("%Y%m%d-%H%M%S") + ".jsonl"))
    ap.add_argument("--data-dir", type=Path, default=Path("data"))
    ap.add_argument("--no-personas", action="store_true", help="skip running the personas (faster)")
    args = ap.parse_args(argv)
    rows, summary = build(args.data_dir, personas=not args.no_personas)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    args.out.with_suffix(".summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{summary['total']} utterances ({summary['duplicates_removed']} duplicates removed) -> {args.out}")
    print("by kind:", summary["by_label_kind"], "| by source:", summary["by_source"], "| by status:", summary["by_status"])
    for label, n in summary["by_label"].items():
        print(f"  {label}: {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
