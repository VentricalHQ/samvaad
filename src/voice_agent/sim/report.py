"""What a simulation run leaves behind: a markdown transcript per call, the grades as JSON and a summary table, worst call first."""
import json
from pathlib import Path


def transcript_md(persona: dict, result, grade: dict) -> str:
    rec = result.record
    lines = [f"# {persona['id']} ({persona['name']})", "",
             f"- goal: {persona.get('goal', '')}", f"- expected: {grade['expected_outcome']}, got: {grade['outcome']} ({grade['sub_outcome']})"
             f" {'OK' if grade['outcome_ok'] else 'MISMATCH'}", f"- customer turns: {grade['customer_turns']}, severity {grade['severity']}", "",
             "## Transcript", ""]
    for t in rec.turns:
        if t.speaker == "bot":
            lines.append(f"**bot** `{t.line_id}`: {t.text}")
        else:
            tag = f" _({t.intent}{':' + t.detected if t.detected else ''})_" if t.intent else ""
            lines.append(f"**customer**: {t.text}{tag}")
    lines += ["", "## Fields", "", "```json", json.dumps(rec.fields, ensure_ascii=False, indent=1), "```", f"flags: {rec.flags}", ""]
    problems = []
    if grade["fields_missing"]:
        problems.append(f"missing fields: {grade['fields_missing']}")
    if grade["fields_wrong"]:
        problems.append(f"wrong fields: {grade['fields_wrong']}")
    if grade["repeated_asks"]:
        problems.append(f"repeated asks: {grade['repeated_asks']}")
    if grade["loops"]:
        problems.append(f"loops: {grade['loops']}")
    problems += [f"unhandled {u}" for u in grade["unhandled"]]
    if grade["error"]:
        problems.append(f"error: {grade['error']}")
    lines += ["## Problems", ""] + ([f"- {p}" for p in problems] or ["- none"]) + [""]
    return "\n".join(lines)


def summary_md(grades: list[dict]) -> str:
    rows = sorted(grades, key=lambda g: -g["severity"])
    out = ["| persona | outcome | expected | ok | turns | quest. | missing | wrong | repeats | loops | unhandled | llm | ₹ | severity |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for g in rows:
        out.append(f"| {g['persona']} | {g['outcome']} | {g['expected_outcome']} | {'yes' if g['outcome_ok'] else 'NO'} | {g['customer_turns']} | "
                   f"{g['questionnaire_score']} | {len(g['fields_missing'])} | {len(g['fields_wrong'])} | {len(g['repeated_asks'])} | "
                   f"{len(g['loops'])} | {len(g['unhandled'])} | {g['llm_calls']} | {g['cost_inr']} | {g['severity']} |")
    ok = sum(1 for g in grades if g["outcome_ok"])
    booked = [g["turns_to_booking"] for g in grades if g["turns_to_booking"]]
    out += ["", f"{ok}/{len(grades)} calls ended as expected; "
            f"{'turns to booking: ' + str(round(sum(booked) / len(booked), 1)) + ' on average' if booked else 'no bookings'}; "
            f"cost ₹{round(sum(g['cost_inr'] for g in grades), 2)}; {sum(g['llm_calls'] for g in grades)} LLM calls", ""]
    return "\n".join(out)


def write_run(out_dir, personas: list[dict], results: list, grades: list[dict]) -> Path:
    out = Path(out_dir)
    (out / "transcripts").mkdir(parents=True, exist_ok=True)
    by_id = {p["id"]: p for p in personas}
    for result, grade in zip(results, grades):
        (out / "transcripts" / f"{grade['persona']}.md").write_text(transcript_md(by_id[grade["persona"]], result, grade), encoding="utf-8")
    (out / "grades.json").write_text(json.dumps(grades, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "summary.md").write_text(summary_md(grades), encoding="utf-8")
    return out
