"""Simulated customers against the real call logic, in text.

    python -m voice_agent.sim --personas evals/sim_personas.yaml [--only id1,id2] [--live] [--estimate] [--out data/sim/<ts>/]

Offline (the default) the customer follows each persona's `script` and the bot understands with its parsers only: it tests the harness and
the flow for free. --live makes the customer an LLM playing the persona and the bot's interpreter the real one (costs money).
--estimate prints the expected live cost and exits."""
import argparse
import asyncio
import re
import tempfile
import time
from pathlib import Path

from voice_agent.sim.customer import LLMCustomer, ScriptedCustomer
from voice_agent.sim.grade import grade_call
from voice_agent.sim.personas import load_personas
from voice_agent.sim.report import summary_md, write_run
from voice_agent.sim.runner import Meter, cost_inr, run_persona

EST_TURNS = 18  # customer turns in a typical call
EST_CUSTOMER_CHARS_IN, EST_CUSTOMER_CHARS_OUT = 2600, 90  # persona prompt plus the transcript so far, and a short reply
EST_INTERPRETER_CALLS, EST_INTERPRETER_CHARS_IN, EST_INTERPRETER_CHARS_OUT = 7, 3200, 120  # the turns the parsers cannot read


def estimate_inr(n_personas: int) -> float:
    per_call = EST_TURNS * cost_inr(EST_CUSTOMER_CHARS_IN, EST_CUSTOMER_CHARS_OUT) + EST_INTERPRETER_CALLS * cost_inr(
        EST_INTERPRETER_CHARS_IN, EST_INTERPRETER_CHARS_OUT)
    return round(n_personas * per_call, 2)


def build_library(tmp: str):
    from voice_agent.lines import content_file
    from voice_agent.objections import ObjectionLibrary, bank_paths

    return ObjectionLibrary(tmp, seed_path=content_file("objections.yaml"), questions_seed_path=content_file("questions.yaml"),
                            extra_seed_paths=bank_paths("objections"), extra_questions_paths=bank_paths("questions"))


PINCODE = re.compile(r"\b\d{6}\b")


def v2_script(script: list[str]) -> list[str]:
    """What the offline customer of a 1.x persona says to the 2.x script: no open question and no permission to answer (the hook replaces
    them), and one bare answer to the timeline-and-finance turn that follows the location."""
    out = list(script)
    if len(out) > 4:
        if len(out[2].split()) < 6:
            del out[2:4]  # a short third answer was for the open question: drop it and the permission
        else:
            del out[3:4]  # a long one carried the facts: only the permission goes
    for i, said in enumerate(out):
        if PINCODE.search(said):
            out.insert(i + 1, "dekhte hain")  # a time-less, EMI-less answer: neither fact is taken
            break
    return out


async def run_all(personas: list[dict], live: bool, out_dir, script_file: Path | None = None) -> list[dict]:
    from voice_agent.lines import LineLibrary, assets_dir
    from voice_agent.textsim import load_lines, offline_interpret

    lines = LineLibrary.load(script_file, voice_key="text", assets_dir=assets_dir()) if script_file else load_lines()
    v2 = int((lines.script or {}).get("version", "1").split(".")[0]) >= 2
    library = build_library(tempfile.mkdtemp())  # a scratch copy: a simulation never touches the real library
    interpret, chat = offline_interpret, None
    if live:
        from voice_agent.config import load_settings
        from voice_agent.nlu.interpreter import Interpreter, sarvam_chat

        settings = load_settings()
        interpret = Interpreter(sarvam_chat(settings), {**lines.faq_index(), **library.question_index()}, library=library)
        chat = sarvam_chat(settings, temperature=0.8)
    results, grades = [], []
    for persona in personas:
        meter = Meter(chat) if chat else None
        customer = LLMCustomer(meter, persona) if live else ScriptedCustomer(
            persona.get("script_v2") or (v2_script(persona.get("script") or []) if v2 else persona.get("script") or []))
        result = await run_persona(persona, customer, lines, interpret, library, customer_meter=meter)
        results.append(result)
        grades.append(grade_call(persona, result))
        print(f"{persona['id']:28} {'ok ' if grades[-1]['outcome_ok'] else 'BAD'} {grades[-1]['outcome']} severity {grades[-1]['severity']}")
    write_run(out_dir, personas, results, grades)
    return grades


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="voice_agent.sim", description="Simulated customers against the call logic")
    ap.add_argument("--personas", type=Path, default=Path("evals/sim_personas.yaml"))
    ap.add_argument("--only")
    ap.add_argument("--live", action="store_true", help="an LLM customer and the real interpreter (costs money)")
    ap.add_argument("--estimate", action="store_true", help="print the expected live cost and exit")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--script", type=Path, help="a line library yaml to run against instead of the packaged one (for example content/v2/lead_qualification.yaml)")
    args = ap.parse_args(argv)
    personas = load_personas(args.personas, args.only)
    if args.estimate:
        print(f"{len(personas)} personas, live: about ₹{estimate_inr(len(personas))}")
        return 0
    out = args.out or Path("data/sim") / time.strftime("%Y%m%d-%H%M%S")
    grades = asyncio.run(run_all(personas, args.live, out, args.script))
    print("\n" + summary_md(grades))
    print(f"written to {out}")
    return 0 if all(g["outcome_ok"] for g in grades) else 1


if __name__ == "__main__":
    raise SystemExit(main())
