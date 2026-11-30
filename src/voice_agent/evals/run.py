"""Utterance eval harness: how well do the parsers, and the real interpreter, understand real customer answers?

    python -m voice_agent.evals.run              # offline: parsers only, reports coverage (no API calls)
    python -m voice_agent.evals.run --live       # also runs the real Interpreter on what the parsers miss (costs money)
    python -m voice_agent.evals.run --only id1,id2

Cases live in evals/utterances.jsonl, one per line:
    {"id", "stage", "text", "expect": {...}, "collected": {...optional context fields...}}
expect may hold:
    intent     "answer" or ["busy", "callback"]            acceptable intent(s)
    fields     {"bill_amount": 3000, "slot": [1, 2], "timeline": "*"}   value, list of acceptable values, or "*" (any)
               (stage "preferred_day" is read against 2026-11-26: {"visit_date": "2026-11-28", "slot": 3})
    no_fields  ["bill_amount"]                              fields that must NOT be extracted (invented numbers)
    forbid     {"meter_status": "will_apply"}               values that must not appear
    faq_id     "visit_free" | null                          null = no FAQ may be triggered
    sentiment  "irritated" | [...]
    objection_type  "price" ...  the kind of objection it must be recognised as (the parsers' ask_family / competitor / not_interested
                    intents count as those types, like the LLM's objection + objection_type)
    no_objection    true         a hard negative: must NOT be recognised as an objection
Objection cases also carry "source": "synthetic" | "real". The report adds precision/recall per objection type and a confusion summary.
"""
import argparse
import asyncio
import json
import os
import statistics
from collections import Counter
import time
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime
from pathlib import Path
from typing import Any

from voice_agent.flow.controller import NUMERIC_FIELDS, OBJECTION_TYPES, Controller
from voice_agent.flow.record import CallRecord
from voice_agent.nlu.parsers import has_number, parse_day_slot, parse_for_stage, substantive_words
from voice_agent.nlu.types import Intent, Interpretation

DEFAULT_CASES = Path(__file__).resolve().parents[3] / "evals" / "utterances.jsonl"
EARLY_STAGES = ("identity", "opening", "interest", "pitch")
EVAL_TODAY = date(2026, 11, 26)  # a Thursday: the fixed "today" for stage "preferred_day" cases
_MISSING = object()


@dataclass
class Case:
    id: str
    stage: str
    text: str
    expect: dict[str, Any]
    collected: dict[str, Any] = field(default_factory=dict)  # what the call record already holds (context for the LLM)
    source: str = ""  # objection datasets: "synthetic" or "real"


@dataclass
class CaseResult:
    id: str
    stage: str
    text: str
    source: str  # parser | rule | llm | needs_llm (offline: the parsers could not answer)
    passed: bool | None  # None = not evaluated (needs the LLM and this is an offline run)
    failures: list[str] = field(default_factory=list)
    fields_expected: int = 0
    fields_correct: int = 0
    latency_ms: float | None = None
    actual: dict[str, Any] | None = None
    error_type: str | None = None  # the exception that escaped the interpreter for this case, if any
    expected_objection: str | None = None  # the objection type this case must be recognised as, "none" for a hard negative


def load_cases(path: Path = DEFAULT_CASES) -> list[Case]:
    cases = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        obj = json.loads(line)
        stage = obj["stage"]
        collected = obj.get("collected")
        if collected is None:  # by mid-call the greeting, interest and visit questions have been answered
            collected = {} if stage in EARLY_STAGES else {"identity_ok": True, "consent": True, "interested": True, "permission": True}
        cases.append(Case(obj["id"], stage, obj["text"], obj["expect"], collected, obj.get("source", "")))
    return cases


# ---------------------------------------------------------------- checking

def _same(expected: Any, got: Any) -> bool:
    if isinstance(expected, bool) or isinstance(got, bool):
        return isinstance(expected, bool) and isinstance(got, bool) and expected == got
    return expected == got


def _matches(expected: Any, got: Any) -> bool:
    if got is _MISSING:
        return False
    if expected == "*":
        return got not in (None, "", [], {})
    if isinstance(expected, list):
        return any(_same(e, got) for e in expected)
    return _same(expected, got)


def _as_list(value: Any) -> list:
    return value if isinstance(value, list) else [value]


def predicted_objection(actual: Interpretation) -> str | None:
    """The objection type the system would act on for this interpretation (the controller's own mapping), else None."""
    return Controller._objection_type(actual.intent, actual)


def _expected_objection(expect: dict[str, Any]) -> str | None:
    return expect.get("objection_type") or ("none" if expect.get("no_objection") else None)


def check_expectations(expect: dict[str, Any], actual: Interpretation) -> tuple[list[str], int, int]:
    """(failures, fields_expected, fields_correct)."""
    failures: list[str] = []
    if "intent" in expect and actual.intent.value not in _as_list(expect["intent"]):
        failures.append(f"intent {actual.intent.value!r} not in {_as_list(expect['intent'])}")
    expected_fields = expect.get("fields", {})
    correct = 0
    for name, want in expected_fields.items():
        got = actual.fields.get(name, _MISSING)
        if _matches(want, got):
            correct += 1
        else:
            failures.append(f"{name}: got {None if got is _MISSING else got!r}, want {want!r}")
    for name in expect.get("no_fields", []):
        if name in actual.fields:
            failures.append(f"{name} must not be extracted (got {actual.fields[name]!r})")
    for name, banned in expect.get("forbid", {}).items():
        if name in actual.fields and any(_same(b, actual.fields[name]) for b in _as_list(banned)):
            failures.append(f"{name} must not be {actual.fields[name]!r}")
    seen = predicted_objection(actual)
    if "objection_type" in expect and seen != expect["objection_type"]:
        failures.append(f"objection {seen!r}, want {expect['objection_type']!r}")
    if expect.get("no_objection") and seen is not None:
        failures.append(f"recognised as a {seen!r} objection, want none")
    if "faq_id" in expect and actual.faq_id != expect["faq_id"]:
        failures.append(f"faq_id {actual.faq_id!r}, want {expect['faq_id']!r}")
    if "sentiment" in expect and actual.sentiment.value not in _as_list(expect["sentiment"]):
        failures.append(f"sentiment {actual.sentiment.value!r} not in {_as_list(expect['sentiment'])}")
    return failures, len(expected_fields), correct


# ---------------------------------------------------------------- running

def _solve(case: Case) -> tuple[Interpretation | None, str]:
    """What the rules alone make of the utterance, mirroring Controller._interpret (parsers, then filler-only)."""
    if case.stage == "preferred_day":  # "which day suits you?": expect {"fields": {"visit_date": "2026-11-28", "slot": 3}}
        day, slot = parse_day_slot(case.text, EVAL_TODAY)
        if day is not None:
            return Interpretation(Intent.ANSWER, {"visit_date": day.isoformat(), **({"slot": slot} if slot else {})}), "parser"
        return (None, "needs_llm") if substantive_words(case.text) else (Interpretation(Intent.OTHER, {}), "rule")
    parsed = parse_for_stage(case.stage, case.text)
    if parsed is not None:
        return parsed, "parser"
    if not substantive_words(case.text):
        return Interpretation(Intent.OTHER, {}), "rule"
    return None, "needs_llm"


def solve_offline(case: Case) -> Interpretation | None:
    return _solve(case)[0]


async def run_eval(cases: list[Case], interpret=None, only: set[str] | None = None, clock=time.perf_counter) -> list[CaseResult]:
    """Offline when `interpret` is None. Otherwise `interpret` (the real Interpreter, or a fake) handles what the
    parsers could not, with the controller's rule that numbers the customer never said are dropped."""
    results = []
    for c in cases:
        if only and c.id not in only:
            continue
        got, source = _solve(c)
        latency, errored = None, False
        if got is None:
            if interpret is None:
                results.append(CaseResult(c.id, c.stage, c.text, "needs_llm", None, expected_objection=_expected_objection(c.expect)))
                continue
            record = CallRecord("eval", "Pankaj", 0.0, stage=c.stage, fields=dict(c.collected))
            errors_before = getattr(interpret, "errors", 0)
            started = clock()
            try:
                got = await interpret(c.text, record)
            except Exception as exc:  # one bad case must not abort the run; a crash fails that case only
                results.append(CaseResult(
                    c.id, c.stage, c.text, "llm", False, [f"interpreter error ({type(exc).__name__}): {str(exc)[:80]}"],
                    len(c.expect.get("fields", {})), 0, (clock() - started) * 1000, None, type(exc).__name__,
                    _expected_objection(c.expect)))
                continue
            latency = (clock() - started) * 1000
            errored = getattr(interpret, "errors", 0) > errors_before
            source = "llm"
            if got.source == "llm" and not has_number(c.text):
                got = replace(got, fields={k: v for k, v in got.fields.items() if k not in NUMERIC_FIELDS})
        failures, expected, correct = check_expectations(c.expect, got)
        if errored:
            failures.insert(0, "interpreter error (API failure, timeout or invalid reply)")
        results.append(CaseResult(
            c.id, c.stage, c.text, source, not failures, failures, expected, correct, latency,
            {"intent": got.intent.value, "fields": got.fields, "faq_id": got.faq_id,
             "sentiment": got.sentiment.value, "ack": got.ack}, None, _expected_objection(c.expect)))
    return results


# ---------------------------------------------------------------- reporting

def _approx_inr(interpreter) -> float:
    from voice_agent import session  # the same cost model the call session uses

    chars_in, chars_out = getattr(interpreter, "chars_in", 0), getattr(interpreter, "chars_out", 0)
    return round(chars_in / session.CHARS_PER_TOKEN * session.LLM_IN_PER_TOKEN
                 + chars_out / session.CHARS_PER_TOKEN * session.LLM_OUT_PER_TOKEN, 4)


def objection_report(results: list[CaseResult]) -> dict[str, Any] | None:
    """Precision and recall per objection type, what each type was mistaken for, and false alarms on the hard negatives."""
    labelled = [r for r in results if r.expected_objection]
    if not labelled:
        return None
    scored = [r for r in labelled if r.actual is not None]
    unevaluated = dict(Counter(r.expected_objection for r in labelled if r.actual is None))

    def predicted(r: CaseResult) -> str:
        got = Interpretation(Intent(r.actual["intent"]), r.actual.get("fields", {}))
        return predicted_objection(got) or "none"

    pairs = [(r.expected_objection, predicted(r)) for r in scored]
    types = {}
    for kind in sorted(OBJECTION_TYPES):
        tp = sum(1 for e, p in pairs if e == kind and p == kind)
        fp = sum(1 for e, p in pairs if e != kind and p == kind)
        fn = sum(1 for e, p in pairs if e == kind and p != kind)
        types[kind] = {"tp": tp, "fp": fp, "fn": fn, "support": tp + fn,
                       "precision": tp / (tp + fp) if tp + fp else None, "recall": tp / (tp + fn) if tp + fn else None}
    confusion: dict[str, dict[str, int]] = {}
    for expected, got in pairs:
        confusion.setdefault(expected, {})
        confusion[expected][got] = confusion[expected].get(got, 0) + 1
    negatives = [(e, p) for e, p in pairs if e == "none"]
    return {"types": types, "confusion": confusion, "unevaluated": unevaluated,
            "negatives": {"total": len(negatives), "false_alarms": sum(1 for _, p in negatives if p != "none")}}


def summarize(results: list[CaseResult], interpreter=None) -> dict[str, Any]:
    solved = [r for r in results if r.source in ("parser", "rule")]
    llm = [r for r in results if r.source == "llm"]
    evaluated = [r for r in results if r.passed is not None]
    expected = sum(r.fields_expected for r in evaluated)
    parser = {"passed": sum(1 for r in solved if r.passed), "failed": sum(1 for r in solved if not r.passed)}
    live = None
    if interpreter is not None or llm:
        latencies = [r.latency_ms for r in llm if r.latency_ms is not None]
        crashed = sum(1 for r in llm if r.error_type)  # exceptions the Interpreter did not catch and count itself
        errors = getattr(interpreter, "errors", None)
        if errors is None:
            errors = sum(1 for r in llm if any("interpreter error" in f for f in r.failures))
        else:
            errors += crashed
        live = {
            "cases": len(llm), "passed": sum(1 for r in llm if r.passed), "failed": sum(1 for r in llm if not r.passed),
            "calls": len(llm), "errors": errors,
            "latency_median_ms": round(statistics.median(latencies), 1) if latencies else None,
            "latency_max_ms": round(max(latencies), 1) if latencies else None,
            "approx_inr": _approx_inr(interpreter) if interpreter is not None else 0.0,
        }
    return {
        "total": len(results), "solved_offline": len(solved),
        "needs_llm": sum(1 for r in results if r.source == "needs_llm"),
        "coverage_pct": round(100 * len(solved) / len(results), 1) if results else 0.0,
        "parser": parser, "live": live,
        "evaluated": len(evaluated), "passed": sum(1 for r in evaluated if r.passed),
        "failed": sum(1 for r in evaluated if not r.passed),
        "field_accuracy_pct": round(100 * sum(r.fields_correct for r in evaluated) / expected, 1) if expected else None,
        "ok": parser["failed"] == 0 and (live is None or live["errors"] == 0),
        "objections": objection_report(results),
    }


def shadow_report(results: list[CaseResult], model) -> dict[str, Any] | None:
    """Shadow classifier vs the live decision (parser or LLM) on the cases that were decided; additive, None without a model."""
    if model is None:
        return None
    from voice_agent.train.shadow import agreement, live_label

    pairs = []
    for r in results:
        if r.actual is None:
            continue
        got = Interpretation(Intent(r.actual["intent"]), r.actual.get("fields", {}))
        live = predicted_objection(got) or live_label(r.actual["intent"])
        pairs.append((live, model.predict(r.text)[0]))
    return agreement(pairs)


def format_table(summary: dict[str, Any], results: list[CaseResult]) -> str:
    s = summary
    out = [f"Parser coverage: {s['solved_offline']}/{s['total']} = {s['coverage_pct']}%  "
           f"(parser right {s['parser']['passed']}, wrong {s['parser']['failed']}; {s['needs_llm']} need the LLM)"]
    if s["live"]:
        v = s["live"]
        out.append(f"LLM: {v['passed']}/{v['cases']} pass, {v['errors']} interpreter errors, latency median "
                   f"{v['latency_median_ms']} ms / max {v['latency_max_ms']} ms, ~Rs {v['approx_inr']} for {v['calls']} calls")
    if s["field_accuracy_pct"] is not None:
        out.append(f"Field accuracy: {s['field_accuracy_pct']}% over {s['evaluated']} evaluated cases")
    if s.get("shadow"):
        v = s["shadow"]
        out.append(f"Shadow classifier agrees with the live decision on {v['agree']}/{v['n']} = {v['pct']}%"
                   + "".join(f"; {d['live']}->{d['shadow']} x{d['count']}" for d in v["top_disagreements"][:3]))
    if s.get("objections"):
        o = s["objections"]
        out += ["", "Objections (per type):", f"  {'type':14} {'support':>7} {'precision':>9} {'recall':>7}"]
        pct = lambda v: "-" if v is None else f"{100 * v:.0f}%"  # noqa: E731
        for kind, m in o["types"].items():
            out.append(f"  {kind:14} {m['support']:>7} {pct(m['precision']):>9} {pct(m['recall']):>7}")
        n = o["negatives"]
        out.append(f"  hard negatives: {n['total']} evaluated, {n['false_alarms']} wrongly taken for an objection")
        for expected, row in o["confusion"].items():
            wrong = {k: v for k, v in row.items() if k != expected}
            if wrong:
                out.append(f"  {expected} was taken for: " + ", ".join(f"{k} x{v}" for k, v in sorted(wrong.items())))
        if o["unevaluated"]:
            out.append("  still need the LLM: " + ", ".join(f"{k} x{v}" for k, v in sorted(o["unevaluated"].items())))
    out.append("")
    out.append(f"{'id':32} {'stage':10} {'source':10} result  note")
    for r in results:
        mark = "-" if r.passed is None else "PASS" if r.passed else "FAIL"
        note = "; ".join(r.failures)[:90] if r.failures else ""
        out.append(f"{r.id[:32]:32} {r.stage:10} {r.source:10} {mark:6}  {note}")
    return "\n".join(out)


def write_results(summary: dict[str, Any], results: list[CaseResult], out_dir: Path, now: str | None = None) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{now or datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps({"summary": summary, "results": [asdict(r) for r in results]},
                               ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="voice_agent.evals.run", description="Utterance understanding eval")
    ap.add_argument("--live", action="store_true", help="also run the real LLM interpreter on what the parsers miss (costs money)")
    ap.add_argument("--only", help="comma-separated case ids")
    ap.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    ap.add_argument("--out", type=Path, default=Path(os.environ.get("DATA_DIR") or "data") / "evals")
    args = ap.parse_args(argv)

    interpreter = None
    if args.live:
        from voice_agent.config import load_settings
        from voice_agent.nlu.interpreter import Interpreter, sarvam_chat
        from voice_agent.textsim import load_lines

        interpreter = Interpreter(sarvam_chat(load_settings()), load_lines().faq_index())
    only = {i.strip() for i in args.only.split(",")} if args.only else None
    results = asyncio.run(run_eval(load_cases(args.cases), interpreter, only))
    summary = summarize(results, interpreter)
    from voice_agent.train.shadow import load_shadow

    if shadow := shadow_report(results, load_shadow()):  # only when SHADOW_MODEL is set
        summary["shadow"] = shadow
    print(format_table(summary, results))
    if interpreter is not None:
        print("interpreter:", interpreter.diagnostics())
    print(f"\nresults: {write_results(summary, results, args.out)}")
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
