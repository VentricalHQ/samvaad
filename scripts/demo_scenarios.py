"""The demo scenarios (evals/sim_personas_demo.yaml) against the new scripts, offline and free: persona x script (x persona gender). Usage:
python scripts/demo_scenarios.py [--scripts v9,v9_rohit,v10_own,v10_own_rohit] [--only id,id]"""
import argparse
import asyncio
import copy
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from voice_agent.lines import LineLibrary, content_file  # noqa: E402
from voice_agent.nlu import parsers  # noqa: E402
from voice_agent.objections import ObjectionLibrary  # noqa: E402
from voice_agent.textsim import TextCall, offline_interpret  # noqa: E402

YES = {"greet_identity": "हाँ बोलिए", "intro": "हाँ, सोच रहा हूँ", "pitch_visit": "ठीक है", "pitch_visit_2": "हाँ पूछिए", "ask_open": "हाँ", "any_more_questions": "नहीं बस"}
PERSONA_OF = {"v9": "Pari", "v9_rohit": "Rohit", "v10_own": "Pari", "v10_own_rohit": "Rohit"}


async def run(persona: dict, script: str) -> dict:
    data = yaml.safe_load(content_file(f"{script}/lead_qualification.yaml").read_text(encoding="utf-8"))
    tmp = Path(tempfile.mkdtemp())
    call = TextCall("Ashwin", LineLibrary.from_data(copy.deepcopy(data), "t", tmp), offline_interpret,
                    objections=ObjectionLibrary(tmp / "bank", questions_seed_path=content_file(f"{script}/questions.yaml")))
    call.controller.live_transfer = False
    r = call.start()
    inject, answers, asked, issues, trace = dict(persona.get("inject") or {}), persona.get("answers") or {}, 0, [], []
    said_first = persona.get("first")
    last_q, run_len = None, 0
    for _ in range(60):
        if r.end_call:
            break
        ids = [u.line_id for u in r.utterances]
        q = next((i for i in reversed(ids) if not i.startswith(("ack_", "say_back_"))), None)
        if q and q == last_q:
            run_len += 1
            if run_len >= 3:
                issues.append(f"{q} asked {run_len}x in a row")
                break
        else:
            last_q, run_len = q, 1
        if q in ("greet_identity", "intro") or q is None:
            text = YES.get(q, "हाँ")
            if q == "intro" and said_first:
                text, said_first = said_first, None
        else:
            asked += 1
            text = inject.pop(asked, None) or answers.get(q) or YES.get(q) or "हाँ"
            if said_first:
                text, said_first = said_first, None
        trace.append((text, ids))
        r = await call.say(text)
    ids_all = [t.line_id for t in call.record.turns if t.speaker == "bot"]
    rec = call.record
    exp = persona["expect"]
    ok = rec.outcome is not None and rec.outcome.value == exp["outcome"] and (not exp.get("sub_outcome") or rec.sub_outcome == exp["sub_outcome"])
    for need in exp.get("lines") or []:
        if need not in ids_all:
            ok = False
            issues.append(f"missing line {need}")
    for field in exp.get("fields") or []:
        if field not in rec.fields:
            ok = False
            issues.append(f"missing field {field}")
    for bad in ("question_noted", "reask_prefix", "noisy_line_close"):
        if bad in ids_all:
            issues.append(f"says {bad}")
    return {"persona": persona["id"], "script": script, "voice": PERSONA_OF[script], "pass": ok and not any("in a row" in i for i in issues), "outcome": rec.outcome.value if rec.outcome else None,
            "sub": rec.sub_outcome, "issues": issues, "turns": len(rec.turns), "trace": trace, "bot": [u for t in rec.turns if t.speaker == "bot" for u in [t.text]]}


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scripts", default="v9,v9_rohit,v10_own,v10_own_rohit")
    ap.add_argument("--only", default="")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    personas = yaml.safe_load(Path(__file__).resolve().parents[1].joinpath("evals/sim_personas_demo.yaml").read_text(encoding="utf-8"))
    only = {x for x in a.only.split(",") if x}
    rows = []
    for p in personas:
        if only and p["id"] not in only:
            continue
        for s in a.scripts.split(","):
            parsers.set_library_examples([], [])
            rows.append(await run(p, s))
    print(f"{'persona':<18}{'script':<15}{'voice':<7}{'pass':<6}{'outcome / sub':<58}issues")
    for x in rows:
        print(f"{x['persona']:<18}{x['script']:<15}{x['voice']:<7}{'PASS' if x['pass'] else 'FAIL':<6}{(str(x['outcome']) + ' / ' + str(x['sub']))[:56]:<58}{'; '.join(x['issues'])}")
        if a.verbose or not x["pass"]:
            for (text, ids), bot in zip(x["trace"], x["bot"]):
                print(f"    BOT {ids} | CUS {text}")
    print(f"\n{sum(x['pass'] for x in rows)}/{len(rows)} pass")


asyncio.run(main())
