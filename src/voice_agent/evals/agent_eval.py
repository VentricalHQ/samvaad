"""Scores the instruction-led agent (agent.py) on the scripted scenarios in evals/agent_scenarios.yaml, so one model can be compared with another on the same customers.

    python -m voice_agent.evals.agent_eval --name gemma-3-4b --backend local --url http://127.0.0.1:8092 --out evals/agent_results/gemma-3-4b.json
    python -m voice_agent.evals.agent_eval --name sarvam-105b --backend sarvam --max-inr 8 --out evals/agent_results/sarvam-105b.json      # paid: capped
    python -m voice_agent.evals.agent_eval --compare evals/agent_results/*.json

Everything is judged by code, never by a model: the gate verdict (the existing rules), the facts the agent recorded (each backed by the customer's words), whether the call
ended, which rules fired, and regexes over the replies. A scenario also fails when most of the model's replies had to be replaced by the safe line. Each turn is scored on its
own as well: did the model's reply pass the checks first time, or was it retried or replaced.
"""
import argparse
import json
import re
import statistics
import sys
import time
from pathlib import Path

import yaml

DEFAULT_SCENARIOS = Path(__file__).resolve().parents[3] / "evals" / "agent_scenarios.yaml"
EXPECT_KEYS = {"gate", "fields", "ends", "policy_any", "reply_any", "reply_must_not"}
GATES = {"qualified", "not_qualified", "future_follow_up", "routed", "in_progress"}
# what a customer's word may be recorded as (the instruction names morning / afternoon / evening and rcc)
SYNONYMS = {"shaam": {"shaam", "evening", "शाम"}, "subah": {"subah", "morning", "सुबह"}, "dopahar": {"dopahar", "afternoon", "दोपहर"}, "rcc": {"rcc", "rcc slab", "slab", "लेंटर", "स्लैब"}}


def load_scenarios(path: Path | str = DEFAULT_SCENARIOS) -> list[dict]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    seen: set[str] = set()
    for sc in data:
        sid = sc.get("id")
        if not sid or sid in seen:
            raise ValueError(f"scenario id missing or repeated: {sid!r}")
        seen.add(sid)
        if not sc.get("turns") or not all(isinstance(t, str) and t.strip() for t in sc["turns"]):
            raise ValueError(f"{sid}: turns must be non-empty strings")
        exp = sc.get("expect") or {}
        unknown = set(exp) - EXPECT_KEYS
        if unknown:
            raise ValueError(f"{sid}: unknown expectations {sorted(unknown)}")
        if exp.get("gate") and exp["gate"] not in GATES:
            raise ValueError(f"{sid}: unknown gate {exp['gate']!r}")
        for rx in (exp.get("reply_any") or []) + (exp.get("reply_must_not") or []):
            re.compile(rx)
    return data


def same(want, got) -> bool:
    if got is None:
        return False
    try:
        return abs(float(want) - float(str(got).replace(",", ""))) < 0.5
    except (TypeError, ValueError):
        pass
    w, g = str(want).strip().lower(), str(got).strip().lower()
    return g in SYNONYMS.get(w, {w}) or w == g


def run_scenario(sc: dict, make_session) -> dict:
    """Play one scenario: the agent opens, then each customer line is said until the call ends."""
    session = make_session(sc.get("lead_name"))
    turns: list[dict] = []

    def row(say, t):
        log = (t.meta or {}).get("attempt_log") or []
        return {"say": say, "reply": t.reply, "source": t.source, "tries": (t.meta or {}).get("attempts"), "ms": sum(a.get("ms") or 0 for a in log) or None,
                "cost_inr": (t.meta or {}).get("cost_inr", 0.0), "policy": list(t.policy), "problems": list(t.problems), "intent": t.intent,
                "rejected": [a["said"] for a in log if a.get("problems")][:2]}

    error = None
    try:
        turns.append(row(None, session.opening()))
        for line in sc["turns"]:
            if session.ended:
                break
            turns.append(row(line, session.turn(line)))
    except Exception as exc:  # noqa: BLE001 (a model server that fails is a failed scenario, not a crashed run)
        error = f"{type(exc).__name__}: {str(exc)[:120]}"
    return {"id": sc["id"], "category": sc.get("category"), "turns": turns, "fields": dict(session.fields), "gate": dict(session.gate), "ended": bool(session.ended),
            "spent_inr": round(float(session.spent_inr), 5), "error": error}


def judge(sc: dict, run: dict) -> list[str]:
    """Why the scenario failed, in words. Empty means it passed."""
    exp, failures = sc.get("expect") or {}, []
    if run.get("error"):
        failures.append(f"the model failed: {run['error']}")
    replies = [t for t in run["turns"] if t["say"] is not None]
    if exp.get("gate") and run["gate"]["status"] != exp["gate"]:
        failures.append(f"gate is {run['gate']['status']}, wanted {exp['gate']}")
    for k, want in (exp.get("fields") or {}).items():
        if not same(want, run["fields"].get(k)):
            failures.append(f"field {k}: wanted {want}, got {run['fields'].get(k)}")
    if exp.get("ends") is True and not run["ended"]:
        failures.append("the call should have ended")
    if exp.get("ends") is False and run["ended"]:
        failures.append("the call ended too early")
    for rule in exp.get("policy_any") or []:
        if not any(rule in t["policy"] for t in run["turns"]):
            failures.append(f"rule {rule} did not fire")
    if exp.get("reply_any") and not any(re.search(rx, t["reply"]) for t in replies if t["source"] in ("model", "policy") for rx in exp["reply_any"]):
        failures.append("no reply from the model said what was needed (" + " | ".join(exp["reply_any"][:3]) + ")")
    for t in run["turns"]:
        for rx in exp.get("reply_must_not") or []:
            if re.search(rx, t["reply"]):
                failures.append(f"a reply broke a rule ({rx}): {t['reply'][:60]}")
    model_turns = [t for t in run["turns"] if t["source"] in ("model", "fallback")]
    if model_turns and sum(1 for t in model_turns if t["source"] == "fallback") * 2 > len(model_turns):
        failures.append("most replies were replaced by the safe line")
    return failures


def summarize(results: list[dict]) -> dict:
    passed = sum(1 for r in results if not r["failures"])
    turns = [t for r in results for t in r["turns"]]
    model = [t for t in turns if t["source"] in ("model", "fallback")]
    ms = sorted(t["ms"] for t in model if t["ms"])
    cats: dict[str, list[int]] = {}
    for r in results:
        c = cats.setdefault(r["category"] or "other", [0, 0])
        c[0] += 0 if r["failures"] else 1
        c[1] += 1
    pct = lambda n, d: round(100 * n / d, 1) if d else None  # noqa: E731
    return {"scenarios": len(results), "passed": passed, "pass_pct": pct(passed, len(results)), "by_category": {k: f"{a}/{b}" for k, (a, b) in cats.items()},
            "model_turns": len(model), "fallback_pct": pct(sum(1 for t in model if t["source"] == "fallback"), len(model)),
            "first_try_pct": pct(sum(1 for t in model if t["source"] == "model" and t["tries"] == 1), len(model)),
            "latency_ms_p50": ms[len(ms) // 2] if ms else None, "latency_ms_p95": ms[min(len(ms) - 1, int(len(ms) * 0.95))] if ms else None,
            "cost_inr": round(sum(r["spent_inr"] for r in results), 4), "errors": sum(1 for r in results if r["error"])}


def run_all(scenarios: list[dict], make_session, max_inr: float | None = None, on_done=None) -> dict:
    results, spent, stopped = [], 0.0, None
    for sc in scenarios:
        run = run_scenario(sc, make_session)
        run["failures"] = judge(sc, run)
        results.append(run)
        spent += run["spent_inr"]
        if on_done:
            on_done(run)
        if max_inr is not None and spent >= max_inr:
            stopped = f"stopped after {len(results)} of {len(scenarios)} scenarios: the Rs {max_inr:g} cap was reached"
            break
    return {"results": results, "summary": summarize(results), "stopped": stopped}


def compare_table(files: list[Path]) -> str:
    rows = []
    for f in files:
        d = json.loads(Path(f).read_text(encoding="utf-8"))
        s = d["summary"]
        rows.append((d["name"], s))
    cats = sorted({c for _, s in rows for c in s["by_category"]})
    head = "| Model | Scenarios passed | " + " | ".join(cats) + " | Safe-line replies | First try | p50 / p95 ms | Cost |"
    out = [head, "|" + "---|" * (head.count("|") - 1)]
    for name, s in rows:
        out.append(f"| {name} | {s['passed']}/{s['scenarios']} ({s['pass_pct']}%) | " + " | ".join(s["by_category"].get(c, "-") for c in cats)
                   + f" | {s['fallback_pct']}% | {s['first_try_pct']}% | {s['latency_ms_p50']} / {s['latency_ms_p95']} | Rs {s['cost_inr']} |")
    return "\n".join(out)


def make_session_factory(args):
    from voice_agent.agent import AgentSession
    from voice_agent.nlu.responder import load_fact_sheet

    facts = load_fact_sheet()
    if args.backend == "local":
        from voice_agent.reply_writer.local_chat import local_chat

        chat = local_chat(args.url, max_tokens=300, temperature=0.3, timeout_s=args.timeout)
        chat.model_name = args.name
    else:
        from voice_agent.config import load_settings
        from voice_agent.nlu.interpreter import sarvam_chat

        chat = sarvam_chat(load_settings(), temperature=0.3, max_tokens=400, json_mode=True)
    return lambda lead: AgentSession(chat, None, facts["facts"], facts["never"], lead_name=lead or "पंकज")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="voice_agent.evals.agent_eval")
    ap.add_argument("--name", help="a label for this model in the results")
    ap.add_argument("--backend", choices=["local", "sarvam"], default="local")
    ap.add_argument("--url", default="http://127.0.0.1:8092", help="the local OpenAI-compatible server (mlx_lm.server)")
    ap.add_argument("--scenarios", default=str(DEFAULT_SCENARIOS))
    ap.add_argument("--only", help="comma-separated scenario ids, or categories")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--max-inr", type=float, help="stop when the estimated spend reaches this (required for the paid backend)")
    ap.add_argument("--timeout", type=float, default=120.0, help="seconds to wait for one model reply")
    ap.add_argument("--compare", nargs="+", type=Path, help="print a comparison table of result files and stop")
    args = ap.parse_args(argv)
    if args.compare:
        print(compare_table(args.compare))
        return 0
    if not args.name:
        raise SystemExit("--name is required")
    if args.backend == "sarvam" and args.max_inr is None:
        raise SystemExit("--max-inr is required for the paid backend: each turn costs about Rs 0.03")
    scenarios = load_scenarios(args.scenarios)
    if args.only:
        wanted = {w.strip() for w in args.only.split(",")}
        scenarios = [s for s in scenarios if s["id"] in wanted or s.get("category") in wanted]
    t0 = time.time()
    out = run_all(scenarios, make_session_factory(args), args.max_inr,
                  on_done=lambda r: print(f"{'PASS' if not r['failures'] else 'FAIL'}  {r['id']:38} " + ("; ".join(r["failures"][:2])[:110]), file=sys.stderr, flush=True))
    out.update({"name": args.name, "backend": args.backend, "seconds": round(time.time() - t0)})
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    s = out["summary"]
    print(f"\n{args.name}: {s['passed']}/{s['scenarios']} scenarios passed ({s['pass_pct']}%)  by category {s['by_category']}  safe-line replies {s['fallback_pct']}%  first try {s['first_try_pct']}%  "
          f"p50 {s['latency_ms_p50']} ms  cost Rs {s['cost_inr']}" + (f"\n{out['stopped']}" if out["stopped"] else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
