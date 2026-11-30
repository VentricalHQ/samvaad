"""Replay the real customer concerns (objections and questions from the training calls, masked) through the controller offline: rules and the Q&A bank, the language model off,
Samvaad's intent assist on when a model is loaded. Per topic: RECOGNISED (the controller took it for that topic), REPLIED (an approved reply, not "noted for the expert" or a re-ask)
and how often the reply is the approach that satisfied customers most (blueprint §12). Read-only on Postgres (concern_replies, call_turns, turn_labels).

    python -m voice_agent.sim.concerns --script 5.0.1=content/v5/lead_qualification.yaml --script 7.0.0=content/v7/lead_qualification.yaml [--md data/concern_eval.md]
"""
import argparse
import asyncio
import json
import os
import re
import tempfile
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

STAGE_OF_ACT = {"pitch_visit": "pitch", "pitch_other": "pitch", "pitch_expert": "pitch", "pitch_subsidy": "pitch", "pitch_finance": "pitch",
                "enquiry_hook": "opening", "self_intro": "opening", "greet": "opening", "identity_check": "identity", "ask_timeline": "timeline",
                "ask_bill": "bill", "ask_location": "location", "ask_roof": "roof_type", "ask_area": "roof_type", "slot_offer": "slot"}
DEFAULT_STAGE = "timeline"
ANSWERS = {"identity": "haan", "opening": "haan", "interest": "haan", "pitch": "haan", "timeline": "kuch mahine mein", "bill": "3000", "meter": "mere naam par",
           "property": "independent house", "noc": "haan", "roof_type": "lanter 400 sqft", "roof_pipe": "lanter", "roof_area": "400 sqft", "name_match": "mere naam par",
           "location": "pune 411038", "slot": "kal subah"}
REPLY_PREFIXES = ("rebuttal_", "reassure_", "qa_", "faq_", "price_deflect", "price_factors", "price_bridge_ask", "price_size", "price_quote", "price_handover", "expert_callback_offer",
                  "offer_callback_later", "refuse_close", "ack_negative", "callback_offer")
NOT_A_REPLY = ("question_noted", "reask_prefix")
# the approach that satisfied customers most (blueprint §12), recognised in our reply's words
BEST = {"price": ("the size bridge (asks the bill or size)", re.compile(r"बिल|size|साइज़|kW|unit")),
        "price_total": ("the size bridge (asks the bill or size)", re.compile(r"बिल|size|साइज़|kW|unit")),
        "trust": ("a concrete next step (who comes, at the visit)", re.compile(r"visit|team|expert|consultant|इंजीनियर")),
        "think_later": ("free / no commitment", re.compile(r"free|commitment|कोई ज़रूरत नहीं|फ्री|बिना")),
        "not_interested": ("a soft question about the future", re.compile(r"आगे|बाद में|कभी|future|फ्यूचर"))}


async def reach(call, stage: str, limit: int = 14) -> bool:
    call.start()
    for _ in range(limit):
        if call.ended:
            return False
        if call.record.stage == stage:
            return True
        await call.say(ANSWERS.get(call.record.stage, "haan"))
    return call.record.stage == stage and not call.ended


def fetch(limit: int | None = None) -> list[dict]:
    import psycopg
    from dotenv import load_dotenv
    from psycopg.rows import dict_row

    load_dotenv(Path(__file__).resolve().parents[3] / ".env")
    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5, row_factory=dict_row) as conn:
        conn.read_only = True
        return conn.execute("""SELECT cr.call_id, cr.turn_idx, cr.concern_kind, cr.topic, cr.concern_text, cr.satisfied,
                                      (SELECT string_agg(label, ',') FROM turn_labels tl WHERE tl.call_id = cr.call_id AND tl.idx = prev.idx AND tl.label_kind = 'agent_act') AS prev_acts
                               FROM concern_replies cr LEFT JOIN call_turns prev ON prev.call_id = cr.call_id AND prev.idx = cr.turn_idx - 1
                               ORDER BY cr.call_id, cr.turn_idx""" + (f" LIMIT {int(limit)}" if limit else "")).fetchall()


def stage_for(prev_acts: str | None) -> str:
    for act in (prev_acts or "").split(","):
        if act in STAGE_OF_ACT:
            return STAGE_OF_ACT[act]
    return DEFAULT_STAGE


def recognised(turn, row: dict) -> bool:
    detected = (turn.detected or "")
    if row["concern_kind"] == "objection":
        return turn.intent == "objection" and detected == row["topic"]
    return turn.intent == "question" and detected.split(":")[-1] == row["topic"]


async def replay_one(row: dict, lines, library, assist) -> dict:
    from voice_agent.textsim import TextCall, offline_interpret

    call = TextCall("Pankaj", lines, offline_interpret, objections=library)
    call.controller.live_transfer = False
    if assist is not None:
        call.controller.assist = assist
    stage = stage_for(row["prev_acts"])
    if not await reach(call, stage):
        stage = "timeline"
        call = TextCall("Pankaj", lines, offline_interpret, objections=library)
        call.controller.live_transfer = False
        if assist is not None:
            call.controller.assist = assist
        if not await reach(call, stage):
            return {"ok": False}
    before = len(call.record.turns)
    reply = await call.say(row["concern_text"])
    turn = next(t for t in call.record.turns[before:] if t.speaker == "customer")
    said = [(u.line_id, u.text) for u in reply.utterances]
    replied = any(i.startswith(REPLY_PREFIXES) for i, _ in said) and not any(i in NOT_A_REPLY or i.startswith(NOT_A_REPLY) for i, _ in said)
    best = BEST.get(row["topic"])
    return {"ok": True, "stage": stage, "recognised": recognised(turn, row), "replied": replied, "said": [i for i, _ in said], "intent": turn.intent, "detected": turn.detected,
            "best": None if best is None else bool(any(best[1].search(t) for i, t in said if i.startswith(REPLY_PREFIXES)))}


FILLER = {"haan", "han", "ha", "ji", "nahi", "nhi", "na", "theek", "thik", "hai", "hain", "ok", "okay", "achha", "accha", "acha", "yes", "no", "hmm", "ho", "to", "toh", "bas", "aap", "aapko", "mujhe",
          "main", "mai", "ye", "yeh", "wo", "woh", "kya", "hi", "bhi", "samjhe", "samjha", "samajh", "sir", "madam", "mam", "maam", "ma'am", "bhai", "arre", "are", "dekhiye", "suniye",
          "हाँ", "हां", "जी", "नहीं", "नही", "ठीक", "है", "हैं", "ओके", "अच्छा", "ना", "तो", "बस", "आप", "मुझे", "मैं", "ये", "यह", "वो", "क्या", "भी", "समझे", "सर", "मैडम", "भाई"}


def is_clean(text: str) -> bool:
    """A concern line that says something about a topic: at least three words, two of them more than an ack, a yes, a no or a bare complaint."""
    from voice_agent.nlu.parsers import normalize

    words = normalize(text).split()
    return len(words) >= 3 and sum(1 for w in words if w not in FILLER) >= 2


def summarise(results: list[dict]) -> dict:
    by = defaultdict(lambda: {"n": 0, "recognised": 0, "replied": 0, "best_n": 0, "best": 0, "unrecognised": []})
    for r in results:
        if not r["ok"]:
            continue
        t = by[r["topic"]]
        t["n"] += 1
        t["recognised"] += r["recognised"]
        t["replied"] += r["replied"]
        if r["best"] is not None:
            t["best_n"] += 1
            t["best"] += r["best"]
        if not r["recognised"]:
            t["unrecognised"].append(r["text"])
    return by


def report(summaries: dict[str, dict], clean: dict[str, dict] | None = None) -> str:
    if clean is not None:
        return report(clean, None).replace("# Real customer concerns", "# CLEAN SUBSET (three or more words, two of them about something): real customer concerns", 1) + "\n\n---\n\n" + report(summaries, None).replace("# Real customer concerns", "# FULL SET, for reference: real customer concerns", 1)
    names = list(summaries)
    topics = sorted({t for s in summaries.values() for t in s}, key=lambda t: -max(s.get(t, {"n": 0})["n"] for s in summaries.values()))
    pct = lambda a, b: "-" if not b else f"{100 * a / b:.0f}%"  # noqa: E731
    out = ["# Real customer concerns replayed through the controller (rules + Q&A bank" + (", Samvaad assist on" if os.environ.get("_ASSIST_ON") else ", Samvaad assist off") + ", no language model)", ""]
    for name in names:
        s = summaries[name]
        n = sum(t["n"] for t in s.values())
        out.append(f"- **{name}**: {n} concerns, recognised {pct(sum(t['recognised'] for t in s.values()), n)}, replied {pct(sum(t['replied'] for t in s.values()), n)}")
    out += ["", "| topic | n | " + " | ".join(f"{n}: recognised / replied / best approach" for n in names) + " |", "|---|---|" + "---|" * len(names)]
    for topic in topics:
        n = max(s.get(topic, {"n": 0})["n"] for s in summaries.values())
        cells = []
        for name in names:
            t = summaries[name].get(topic)
            cells.append("-" if not t else f"{pct(t['recognised'], t['n'])} / {pct(t['replied'], t['n'])} / {pct(t['best'], t['best_n'])}")
        out.append(f"| {topic} | {n} | " + " | ".join(cells) + " |")
    out += ["", "## Unrecognised phrasings (first script listed last, for the bank and the intent training)", ""]
    last = summaries[names[-1]]
    for topic in topics:
        miss = (last.get(topic) or {}).get("unrecognised") or []
        if not miss:
            continue
        out.append(f"**{topic}** ({len(miss)} of {last[topic]['n']} not recognised)")
        out += [f"- {' '.join(m.split())[:140]}" for m in sorted(miss, key=len)[:8]]
        out.append("")
    return "\n".join(out)


async def run(rows: list[dict], scripts: dict[str, Path], assist, flags: dict | None = None) -> dict[str, dict]:
    from voice_agent.lines import LineLibrary, assets_dir, content_file
    from voice_agent.objections import ObjectionLibrary, bank_paths

    library = ObjectionLibrary(tempfile.mkdtemp(), seed_path=content_file("objections.yaml"), questions_seed_path=content_file("questions.yaml"),
                               extra_seed_paths=bank_paths("objections"), extra_questions_paths=bank_paths("questions"))
    summaries, clean = {}, {}
    for name, path in scripts.items():
        if flags:  # extra flow flags for this run (a script's own block is otherwise used as it is)
            import copy

            import yaml

            data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
            data["flow"] = {**(data.get("flow") or {}), **flags}
            lines = LineLibrary.from_data(copy.deepcopy(data), "text", assets_dir())
        else:
            lines = LineLibrary.load(path, "text", assets_dir())
        results = []
        for row in rows:
            result = await replay_one(row, lines, library, assist)
            results.append({**result, "topic": row["topic"], "text": row["concern_text"]})
        summaries[name] = summarise(results)
        clean[name] = summarise([r for r in results if is_clean(r["text"])])
        Path("data").mkdir(exist_ok=True)
        (Path("data") / f"concern_eval_{name}.json").write_text(json.dumps([{k: v for k, v in r.items()} for r in results], ensure_ascii=False), encoding="utf-8")
    return summaries, clean


def main(argv=None) -> int:
    from voice_agent.nlu import parsers
    from voice_agent.session import CallSession
    from voice_agent.train.shadow import load_for_call

    ap = argparse.ArgumentParser(prog="voice_agent.sim.concerns")
    ap.add_argument("--script", action="append", required=True, metavar="NAME=PATH")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--md", type=Path)
    ap.add_argument("--no-assist", action="store_true")
    ap.add_argument("--flag", action="append", default=[], metavar="NAME", help="turn this flow flag on for every script of the run (repeatable)")
    args = ap.parse_args(argv)
    parsers.set_library_examples([], [])
    model = None if args.no_assist else load_for_call(None)
    assist = None
    if model is not None:
        os.environ["_ASSIST_ON"] = "1"
        shim = SimpleNamespace(shadow=model, _shadow_context=lambda: {})
        assist = lambda text, stage: CallSession._samvad_assist(shim, text, stage)  # noqa: E731
    scripts = {n: Path(p) for n, _, p in (a.partition("=") for a in args.script)}
    summaries, clean = asyncio.run(run(fetch(args.limit), scripts, assist, {f: True for f in args.flag} or None))
    text = report(summaries, clean)
    print(text)
    if args.md:
        args.md.parent.mkdir(parents=True, exist_ok=True)
        args.md.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
