"""Replay a real call against a script version, offline.

The customer of the saved call is replayed adaptively: each answer goes to the question it answered (bill, meter, roof...), so a script that
asks in another order or skips a question (v2 has no open question and no permission) is still given the customer's own words. What the
customer volunteered to the open question is the answer to the v2 hook. Questions the original call never asked get a neutral "dekhte hain".

    python -m voice_agent.sim.realcalls /tmp/realcalls --script content/v2/lead_qualification.yaml
"""
import argparse
import asyncio
import json
import tempfile
from pathlib import Path

from voice_agent.nlu.types import Intent, Interpretation
from voice_agent.objections import ObjectionLibrary, bank_paths
from voice_agent.textsim import TextCall

FAMILIES = (("greet_", "identity"), ("identity", "identity"), ("intro", "opening"), ("ask_open", "open"), ("ask_permission", "permission"),
            ("pitch_visit", "pitch"), ("ask_bill", "bill"), ("ask_meter", "meter"), ("ask_roof", "roof"), ("ask_property", "property"), ("ask_noc", "noc"),
            ("ask_house", "house"), ("ask_name", "house"), ("ask_location", "location"), ("ask_discom", "discom"), ("ask_timeline", "timeline"),
            ("ask_finance", "timeline"), ("close_offer", "slot"), ("offer_slots", "slot"), ("close_confirm", "slot"), ("any_", "close"),
            ("close_whatsapp", "close"), ("ask_callback", "callback"), ("callback_confirm", "callback"), ("confirm_", "confirm"),
            ("enquiry_check", "opening"), ("ask_continue_ok", "opening"), ("ask_preferred_day", "slot"))
FALLBACK = "dekhte hain"
MAX_STEPS = 40


def family(line_id: str | None) -> str:
    return next((fam for prefix, fam in FAMILIES if (line_id or "").startswith(prefix)), "other")


def original_answers(record: dict) -> list[tuple[str, str, dict]]:
    """[(question family, customer text, the saved turn)] in order: each customer turn with the question it answered."""
    out, current = [], "identity"
    for turn in record["turns"]:
        if turn["speaker"] == "bot":
            fam = family(turn.get("line_id"))
            if fam != "other" and not (turn.get("line_id") or "").startswith(("reask", "rebuttal", "reassure", "ack_", "qa_", "faq_")):
                current = fam
        else:
            out.append((current, turn["text"], turn))
    return out


def recorded_reading(turns: list[dict]):
    """An interpreter that gives back what the original call's interpreter said (where the saved turn has it): the model's reading is not rerun."""
    saved = {t["text"]: t for t in turns if t["speaker"] == "customer" and t.get("intent")}

    async def interpret(text, record):
        t = saved.get(text)
        if t is None:
            return Interpretation(Intent.OTHER, {}, source="llm")
        try:
            intent = Intent(t["intent"])
        except ValueError:
            return Interpretation(Intent.OTHER, {}, source="llm")
        fields = {"objection_type": t["detected"]} if intent == Intent.OBJECTION and t.get("detected") else {}
        faq = t["detected"] if intent == Intent.QUESTION and t.get("detected") else None
        return Interpretation(intent, fields, faq_id=faq, source="llm")

    return interpret


async def replay(record: dict, lines, library: ObjectionLibrary, v2: bool | None = None) -> dict:
    """Run the saved customer against `lines`. Returns {bot: [(line_id, text)], outcome, sub_outcome, fields, flags, turns}."""
    answers = original_answers(record)
    queue = {}
    for fam, text, _ in answers:
        queue.setdefault(fam, []).append(text)
    call = TextCall(record["lead_name"], lines, recorded_reading(record["turns"]), objections=library)
    reply = call.start()
    asked: list[str] = []
    said, steps = [], 0
    major = int(((lines.script or {}).get("version") or "1").split(".")[0])
    hook = next((t for t in queue.get("open", []) if len(t.split()) >= 3), None) if (v2 if v2 is not None else major >= 2) else None
    while not call.ended and steps < MAX_STEPS:
        steps += 1
        questions = [u.line_id for u in reply.utterances if family(u.line_id) != "other"]
        fam = family(questions[-1]) if questions else (asked[-1] if asked else "identity")
        asked.append(fam)
        pool = queue.get(fam)
        if fam == "opening" and hook and asked.count("opening") == 1:  # the v2 hook is where what they volunteered belongs
            if pool:
                pool.pop(0)
            text = hook
        elif pool:
            text = pool.pop(0)
        elif fam == "timeline":
            text = FALLBACK  # the one question 2.0.0 asks that the original call never did
        elif fam == "pitch":
            text = "haan"  # 5.0.0's pitch is a turn of its own ending with a check: a plain yes
        else:
            break  # the original customer said nothing more to this question: the replay ends here
        said.append(text)
        reply = await call.say(text)
    r = call.record
    return {"stopped": not call.ended, "bot": [(t.line_id, t.text) for t in r.turns if t.speaker == "bot"], "customer": [t.text for t in r.turns if t.speaker == "customer"],
            "outcome": r.outcome.value if r.outcome else None, "sub_outcome": r.sub_outcome, "fields": dict(r.fields), "flags": list(r.flags),
            "ended": call.ended}


def load_records(path: Path) -> list[dict]:
    files = sorted(path.glob("*.json")) if path.is_dir() else [path]
    return [json.loads(f.read_text(encoding="utf-8")) for f in files]


def summarise(record: dict, results: dict[str, dict]) -> str:
    out = [f"### {record['call_id']} ({record['lead_name']}): recorded {record.get('sub_outcome')}"]
    original = [(t.get("line_id"), t["text"]) for t in record["turns"] if t["speaker"] == "bot"]
    for name, bot in [("recorded", original), *[(k, v["bot"]) for k, v in results.items()]]:
        lines = " | ".join(f"{i}" for i, _ in bot)
        out.append(f"- **{name}** ({len(bot)} bot lines): {lines}")
    for name, res in results.items():
        out.append(f"- {name} result: {res['sub_outcome'] or ('(customer had nothing more to say)' if res['stopped'] else '')} fields={sorted(res['fields'])} flags={res['flags']}")
    return "\n".join(out)


async def run(records: list[dict], scripts: dict[str, Path], assets: Path) -> list[tuple[dict, dict[str, dict]]]:
    from voice_agent.lines import LineLibrary, content_file

    bank_dir = tempfile.mkdtemp()
    library = ObjectionLibrary(bank_dir, seed_path=content_file("objections.yaml"), questions_seed_path=content_file("questions.yaml"),
                               extra_seed_paths=bank_paths("objections"), extra_questions_paths=bank_paths("questions"))
    out = []
    for record in records:
        results = {}
        for name, path in scripts.items():
            results[name] = await replay(record, LineLibrary.load(path, "text", assets), library)
        out.append((record, results))
    return out


def main(argv: list[str] | None = None) -> int:
    from voice_agent.lines import assets_dir, content_file, content_path

    ap = argparse.ArgumentParser(prog="voice_agent.sim.realcalls")
    ap.add_argument("calls", type=Path, help="a record.json or a directory of them")
    ap.add_argument("--script", type=Path, default=content_file("v2/lead_qualification.yaml"))
    args = ap.parse_args(argv)
    rows = asyncio.run(run(load_records(args.calls), {"v1": content_path(), "v2": args.script}, assets_dir()))
    for record, results in rows:
        print(summarise(record, results) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
