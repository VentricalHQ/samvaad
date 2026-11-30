"""Replay the customer side of a REAL human tele-call (the training corpus, masked text, read-only) against a script version, offline.

Each customer turn goes to the question it answered (the human agent's act before it: ask_bill, ask_meter...), and a detour (an objection, a question,
an intent) is delivered at the same point of the call as the human customer raised it. Parsers and the Q&A bank only: no model is called, so a run is
free and the same every time. Where the bot asks something the human customer was never asked, the customer says a neutral line and it is counted as
"diverged".

    nice -n 15 python -m voice_agent.sim.humancalls --out data/human_replay.json
"""
import argparse
import asyncio
import json
import os
import re
import tempfile
from pathlib import Path

from voice_agent.nlu.types import Intent, Interpretation
from voice_agent.sim.realcalls import family
from voice_agent.textsim import TextCall

ACT_FAMILY = {"greet": "identity", "identity_check": "identity", "self_intro": "opening", "enquiry_hook": "opening", "pitch_visit": "opening",
              "permission": "opening", "ask_bill": "bill", "ask_meter": "meter", "ask_roof": "roof", "ask_area": "roof", "ask_property": "property",
              "ask_noc": "noc", "ask_location": "location", "ask_timeline": "timeline", "slot_offer": "slot", "slot_confirm": "close",
              "callback_set": "callback", "close": "close", "ask_name": "name"}
ANSWER_FAMILY = {"bill": "bill", "meter": "meter", "roof": "roof", "area": "roof", "property": "property", "location": "location", "timeline": "timeline",
                 "noc": "noc"}
YES_FAMILIES = {"identity", "opening", "open", "permission", "close", "confirm", "callback", "slot"}
FACT_FIELDS = {"bill": ("bill_amount", "bill_over_1500"), "meter": ("meter_status",), "roof": ("roof_type", "roof_area_sqft"),
               "property": ("property_type",), "noc": ("noc_ok",), "location": ("city", "pincode"), "timeline": ("timeline", "loan_interest"),
               "slot": ("slot", "visit_date")}
FALLBACK_YES = "haan"
# What a cooperative customer says to a question the human customer was never asked (counted as "diverged"): the typical answer, so the call goes on
FILL = {"bill": "3000", "meter": "mere naam par hai", "roof": "lanter ki hai, 400 sqft", "property": "independent house hai", "noc": "haan mil jayega",
        "location": "pune 411038", "timeline": "dekhte hain", "slot": "shaam", "house": "haan mere naam par", "discom": "msedcl", "close": "nahi bas"}
MAX_STEPS = 90
DETOUR_KINDS = ("objection", "question", "intent")
IGNORED_INTENTS = {"other", "unspecified"}


def load_calls(conn, call_ids: list[str]) -> list[dict]:
    """The calls with their turns and labels, read-only."""
    calls = []
    for call_id in call_ids:
        head = conn.execute("SELECT call_id, lead_classification, stage, pitch_sop_score, duration_s FROM source_calls WHERE call_id = %s", (call_id,)).fetchone()
        turns = conn.execute("SELECT idx, role, text FROM call_turns WHERE call_id = %s ORDER BY idx", (call_id,)).fetchall()
        labels: dict[int, list[tuple[str, str]]] = {}
        for r in conn.execute("SELECT idx, label_kind, label FROM turn_labels WHERE call_id = %s", (call_id,)):
            labels.setdefault(r["idx"], []).append((r["label_kind"], r["label"]))
        calls.append({"call_id": call_id, "class": head["lead_classification"], "stage": head["stage"], "pitch_score": float(head["pitch_sop_score"] or 0),
                      "duration_s": float(head["duration_s"] or 0),
                      "turns": [{"idx": t["idx"], "role": t["role"], "text": t["text"], "labels": labels.get(t["idx"], [])} for t in turns]})
    return calls


def customer_items(call: dict) -> list[dict]:
    """The customer's side as items: {kind: slot | detour, family, text, human: [what the agent said next], detour: label}. Consecutive customer turns
    are one answer. The family is what the agent asked last."""
    items: list[dict] = []
    asked = "identity"
    turns = call["turns"]
    for n, turn in enumerate(turns):
        if turn["role"] == "agent":
            for kind, label in turn["labels"]:
                if kind == "agent_act" and label in ACT_FAMILY:
                    asked = ACT_FAMILY[label]
            if items and items[-1].get("_open"):
                items[-1]["human"].append(turn["text"])
            continue
        if turn["role"] != "customer":
            continue
        previous = turns[n - 1] if n else None
        detours = [(k, l) for k, l in turn["labels"] if k in DETOUR_KINDS and l not in IGNORED_INTENTS]
        if not detours and words(turn["text"]) <= 4 and not any(k == "answer" for k, _ in turn["labels"]):
            continue  # "Hmm hmm.", "Achha achha.": a backchannel the human agent talks over and the call's speech layer would not hand to the bot
        if items and previous and previous["role"] == "customer":  # the same breath
            items[-1]["text"] += " " + turn["text"]
            items[-1]["detour"] = items[-1]["detour"] or (detours[0] if detours else None)
            continue
        for item in items:
            item["_open"] = False
        family_now = asked
        if family_now in ("identity", "opening", "close", "callback", "name", "slot") and not detours:  # nothing asked pins a fact: the slot the answer was labelled with
            labelled = next((ANSWER_FAMILY[l] for k, l in turn["labels"] if k == "answer" and l in ANSWER_FAMILY and ANSWER_FAMILY[l] in FACT_FIELDS), None)
            family_now = labelled or family_now
        items.append({"kind": "detour" if detours else "slot", "family": family_now, "text": turn["text"], "detour": detours[0] if detours else None,
                      "human": [], "_open": True})
    for item in items:
        item.pop("_open", None)
    return items


def silent_reading():
    async def interpret(text, record):
        return Interpretation(Intent.OTHER, {}, source="parser")  # no model: only what the parsers and the Q&A bank understand
    return interpret


def words(text: str) -> int:
    return len(text.split())


async def replay(call: dict, lines, library) -> dict:
    """Two queues: the customer's detours, which are spread through the call (one every second turn from the third, in the order the human customer
    raised them: they can come anywhere), and the answers, each given to the question it answered (or filled in typically where the human was never
    asked)."""
    items = customer_items(call)
    detours = [i for i in items if i["kind"] == "detour"][:12]
    answers = [i for i in items if i["kind"] == "slot"]
    tc = TextCall("Pankaj", lines, silent_reading(), objections=library)
    reply = tc.start()
    rows, diverged, steps = [], 0, 0
    bot_turns = [[(u.line_id, u.text) for u in reply.utterances]]
    asked_family = "identity"
    while not tc.ended and steps < MAX_STEPS and (answers or detours or steps < 3):
        steps += 1
        questions = [u.line_id for u in reply.utterances if family(u.line_id) != "other"]
        asked_family = family(questions[-1]) if questions else asked_family
        note = ""
        if detours and steps >= 3 and steps % 2 == 1:
            item = detours.pop(0)
        else:
            match = next((i for i in answers if i["family"] == asked_family or (i["family"] == "opening" and asked_family in ("open", "permission", "opening"))), None)
            if match is not None:
                answers.remove(match)
                item = match
            else:
                diverged += 1
                item = {"kind": "filler", "family": asked_family, "text": FILL.get(asked_family, FALLBACK_YES), "human": [], "detour": None}
                note = "diverged"
        reply = await tc.say(item["text"])
        lines_said = [(u.line_id, u.text) for u in reply.utterances]
        bot_turns.append(lines_said)
        rows.append({"customer": item["text"], "kind": item["kind"], "family": item["family"], "detour": item.get("detour"), "human": item["human"],
                     "bot": lines_said, "branch": reply.branch, "note": note})
        collected = bot_families(list(tc.record.fields))
        answers[:] = [i for i in answers if i["family"] not in collected]  # an answer to something the bot already has: not given again
    r = tc.record
    asked_lines = [i for turn in bot_turns for i, _ in turn if i.startswith(("ask_", "close_offer", "offer_slots"))]
    given = [row for row in rows if row["kind"] == "detour"]
    handled = [row for row in given if row["branch"] in ("faq", "rebuttal", "hold", "callback") or any(i.startswith("ack_negative") for i, _ in row["bot"])]
    return {"rows": rows, "unused_customer_answers": len(answers), "undelivered_detours": len(detours), "diverged": diverged, "ended": tc.ended,
            "outcome": r.outcome.value if r.outcome else None, "sub_outcome": r.sub_outcome, "fields": sorted(r.fields), "flags": list(r.flags),
            "bot_turns": len(bot_turns), "questions_asked": len(asked_lines), "repeated_asks": len(asked_lines) - len(set(asked_lines)),
            "detours_given": len(given), "detours_handled": len(handled),
            "faq_misses": sum(1 for turn in bot_turns for i, _ in turn if i == "question_noted"),
            "words_per_turn": round(sum(words(t) for turn in bot_turns for _, t in turn) / max(1, len(bot_turns)), 1),
            "max_words": max((sum(words(t) for _, t in turn) for turn in bot_turns), default=0)}


def human_metrics(call: dict, items: list[dict]) -> dict:
    families = {i["family"] for i in items if i["kind"] == "slot" and i["family"] in FACT_FIELDS}
    agent = [t for t in call["turns"] if t["role"] == "agent"]
    asks = sum(1 for t in agent for k, l in t["labels"] if k == "agent_act" and l.startswith("ask_"))
    return {"customer_turns": len(items), "agent_turns": len(agent), "questions_asked": asks, "fact_families": sorted(families),
            "detours": sum(1 for i in items if i["kind"] == "detour"), "words_per_turn": round(sum(words(t["text"]) for t in agent) / max(1, len(agent)), 1)}


def bot_families(fields: list[str]) -> list[str]:
    return sorted(f for f, keys in FACT_FIELDS.items() if any(k in fields for k in keys))


async def run(calls: list[dict], scripts: dict[str, Path], assets: Path) -> list[dict]:
    from voice_agent.lines import LineLibrary, content_file
    from voice_agent.objections import ObjectionLibrary, bank_paths

    library = ObjectionLibrary(tempfile.mkdtemp(), seed_path=content_file("objections.yaml"), questions_seed_path=content_file("questions.yaml"),
                               extra_seed_paths=bank_paths("objections"), extra_questions_paths=bank_paths("questions"))
    out = []
    for call in calls:
        entry = {"call_id": call["call_id"], "tier": call.get("tier"), "class": call["class"], "stage": call["stage"], "pitch_score": call["pitch_score"],
                 "human": human_metrics(call, customer_items(call)), "bot": {}}
        for name, path in scripts.items():
            result = await replay(call, LineLibrary.load(path, "text", assets), library)
            result["fact_families"] = bot_families(result["fields"])
            entry["bot"][name] = result
        out.append(entry)
    return out


def cut(text: str, n: int = 90) -> str:
    text = " ".join((text or "").split()).replace("|", "/")
    return text if len(text) <= n else text[: n - 1] + "…"


def bot_cell(lines: list) -> str:
    return "<br>".join(f"`{i}` {cut(t, 70)}" for i, t in lines) or "(nothing)"


def report(results: list[dict]) -> str:
    """The side-by-side tables and metrics as markdown (masked text only)."""
    out = ["# Bot against real human calls: replay of nine calls", "",
           "Customer turns of real tele-calls (masked, from the training corpus) replayed against script 1.0.0 and 3.0.0. Parsers and the Q&A bank only: no model, "
           "so a run is free and always the same. Each human answer goes to the question it answered; detours (objections, questions, intents) are spread "
           "through the call in the order the human customer raised them; where the bot asks something the human customer never was, a cooperative "
           "customer gives the typical answer and it is counted as **diverged**. Read it as a stress test of the bot's own handling, not a prediction.", ""]
    for tier in ("best", "average", "worst"):
        group = [e for e in results if e["tier"] == tier]
        out += [f"## {tier.capitalize()} tier", ""]
        for e in group:
            h = e["human"]
            out += [f"### {e['call_id'][:12]} — {e['class']}, human outcome: {e['stage']}", "",
                    f"Human call: {h['customer_turns']} customer turns, {h['agent_turns']} agent turns, {h['questions_asked']} questions asked, "
                    f"{h['detours']} detours, {h['words_per_turn']} words per agent turn; facts the customer gave: {', '.join(h['fact_families']) or 'none'}.", "",
                    "| metric | human | bot 1.0.0 | bot 3.0.0 |", "|---|---|---|---|"]
            b1, b3 = e["bot"]["1.0.0"], e["bot"]["3.0.0"]
            rows = [("bot turns to the end", h["agent_turns"], b1["bot_turns"], b3["bot_turns"]),
                    ("questions asked", h["questions_asked"], b1["questions_asked"], b3["questions_asked"]),
                    ("repeated asks", "-", b1["repeated_asks"], b3["repeated_asks"]),
                    ("detours handled / given", f"{h['detours']} / {h['detours']}", f"{b1['detours_handled']} / {b1['detours_given']}", f"{b3['detours_handled']} / {b3['detours_given']}"),
                    ("FAQ misses", "-", b1["faq_misses"], b3["faq_misses"]),
                    ("fact groups collected", len(h["fact_families"]), len(b1["fact_families"]), len(b3["fact_families"])),
                    ("diverged questions", "-", b1["diverged"], b3["diverged"]),
                    ("words per bot turn (max)", h["words_per_turn"], f"{b1['words_per_turn']} ({b1['max_words']})", f"{b3['words_per_turn']} ({b3['max_words']})"),
                    ("outcome", e["stage"], b1["sub_outcome"] or "(not ended)", b3["sub_outcome"] or "(not ended)")]
            out += [f"| {a} | {b} | {c} | {d} |" for a, b, c, d in rows] + [""]
            out += ["| customer (masked) | human agent next | bot 1.0.0 | bot 3.0.0 |", "|---|---|---|---|"]
            r1, r3 = b1["rows"], b3["rows"]
            for n in range(max(len(r1), len(r3))):
                x1, x3 = (r1[n] if n < len(r1) else None), (r3[n] if n < len(r3) else None)
                lead = x3 or x1
                label = f" *[{lead['detour'][0]}:{lead['detour'][1]}]*" if lead and lead.get("detour") else (" *[diverged]*" if lead and lead["note"] == "diverged" else "")
                human = cut(" ".join(lead["human"]), 110) if lead else ""
                cust = cut(lead["customer"], 70) + label if lead else ""
                out.append(f"| {cust} | {human} | {bot_cell(x1['bot']) if x1 else '-'} | {bot_cell(x3['bot']) if x3 else '-'} |")
            out += [""]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    import psycopg
    from dotenv import load_dotenv
    from psycopg.rows import dict_row

    from voice_agent.lines import assets_dir, content_file, content_path

    ap = argparse.ArgumentParser(prog="voice_agent.sim.humancalls")
    ap.add_argument("picks", type=Path, help="a JSON file {tier: [call ids]}")
    ap.add_argument("--json", type=Path, default=Path("data/human_replay.json"))
    ap.add_argument("--md", type=Path)
    ap.add_argument("--script", action="append", metavar="NAME=PATH", help="replay against these script files instead of 1.0.0 and 3.0.0 (repeatable); the markdown report needs the default two")
    args = ap.parse_args(argv)
    load_dotenv()
    picks = json.loads(args.picks.read_text(encoding="utf-8"))
    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5, row_factory=dict_row) as conn:
        conn.read_only = True
        calls = []
        for tier, ids in picks.items():
            for call in load_calls(conn, ids):
                call["tier"] = tier
                calls.append(call)
    scripts = {n: Path(p) for n, _, p in (a.partition("=") for a in args.script)} if args.script else {"1.0.0": content_path(), "3.0.0": content_file("v3/lead_qualification.yaml")}
    results = asyncio.run(run(calls, scripts, assets_dir()))
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    if args.md:
        args.md.write_text(report(results), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
