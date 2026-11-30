"""The topic flow of each labelled call, from the customer-turn labels (no model call), and a report across calls.

    python -m voice_agent.ingest.call_flows build      # (re)build call_flows from turn_labels
    python -m voice_agent.ingest.call_flows report [--json]

A flow is the order of what the customer's turns were about:
- main thread: an answer with a slot (slot:bill, slot:roof, ...), the same slot twice in a row counted once;
- branch (a detour): a question:<topic>, objection:<type> or intent:<id>;
- returned: a branch is "returned" when a main-thread slot follows it later in the call, i.e. the conversation got back on the thread.
Plain answers (answer:unspecified) and other are dropped. Agent acts join the flow too: stages (greet, self_intro, pitch_*, slot_offer, close, return_to_thread ...) as main items, and rebuttal / answer_question as responses to a detour; asks, acknowledgements and small talk stay out.
"""
import argparse
import json
import os
from collections import Counter, defaultdict

MAIN = "answer"
BRANCH_KINDS = ("question", "objection", "intent")
STAGE_ACTS = frozenset({"greet", "identity_check", "self_intro", "enquiry_hook", "permission", "pitch_visit", "pitch_subsidy", "pitch_finance", "pitch_expert",
                        "pitch_other", "return_to_thread", "slot_offer", "slot_confirm", "callback_set", "close"})  # agent acts that mark a stage of the call


def build_flow(labels) -> list[dict]:
    """labels = [(idx, label_kind, label)] of one call's labelled turns, in order -> the flow items.
    k="main": a slot the customer answered (slot:bill) or a stage the agent moved to (act:pitch_visit, act:return_to_thread).
    k="branch": a customer detour. k="response": how the agent answered one (rebuttal:price, answer_question:<topic>); it does not end a detour."""
    flow: list[dict] = []

    def add_main(idx: int, token: str) -> None:
        if not (flow and flow[-1]["k"] == "main" and flow[-1]["t"] == token):
            flow.append({"idx": idx, "t": token, "k": "main"})

    for idx, kind, label in sorted(labels):
        if kind == MAIN and label != "unspecified":
            add_main(idx, f"slot:{label}")
        elif kind in BRANCH_KINDS:
            flow.append({"idx": idx, "t": f"{kind}:{label}", "k": "branch"})
        elif kind == "agent_act":
            if label in STAGE_ACTS:
                add_main(idx, f"act:{label}")
            elif label.startswith(("rebuttal", "answer_question")):
                flow.append({"idx": idx, "t": label, "k": "response"})
    seen_main = False
    for item in reversed(flow):
        if item["k"] == "main":
            seen_main = True
        elif item["k"] == "branch":
            item["returned"] = seen_main
    return flow


def summarize(flow: list[dict]) -> tuple[int, list[bool]]:
    returned = [bool(f["returned"]) for f in flow if f["k"] == "branch"]
    return len(returned), returned


def build(conn) -> dict:
    """Upsert a call_flows row for every call the labelling run has finished. Returns the counts."""
    from psycopg.types.json import Jsonb

    rows = conn.execute("SELECT s.call_id, s.stage, s.lead_classification FROM source_calls s JOIN call_analyses a USING (call_id) ORDER BY s.call_id").fetchall()
    with_flow = 0
    for call_id, stage, classification in rows:
        labels = conn.execute("SELECT idx, label_kind, label FROM turn_labels WHERE call_id = %s AND source = 'llm'", (call_id,)).fetchall()
        flow = build_flow(labels)
        n, returned = summarize(flow)
        with_flow += bool(flow)
        conn.execute(
            "INSERT INTO call_flows (call_id, flow, n_branches, returned, outcome, lead_classification) VALUES (%s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (call_id) DO UPDATE SET flow = EXCLUDED.flow, n_branches = EXCLUDED.n_branches, returned = EXCLUDED.returned, "
            "outcome = EXCLUDED.outcome, lead_classification = EXCLUDED.lead_classification, built_at = now()",
            (call_id, Jsonb(flow), n, Jsonb(returned), stage, classification))
    return {"calls": len(rows), "with_flow": with_flow}


def report(conn, top: int = 10) -> dict:
    rows = conn.execute("SELECT flow, lead_classification, outcome FROM call_flows").fetchall()
    flows = [(f, c, o) for f, c, o in rows if f]
    orderings, bigrams, detours = Counter(), Counter(), Counter()
    responses: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    kinds: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    classes: dict[str, dict] = defaultdict(lambda: {"calls": 0, "branches": 0, "returned": 0, "slots": Counter(), "orderings": Counter(), "outcomes": Counter()})
    for flow, cls, outcome in flows:
        mains = [f["t"] for f in flow if f["k"] == "main"]
        orderings[tuple(mains)] += 1
        bigrams.update(zip(["start"] + mains, mains))
        where = "start"
        c = classes[cls or "unknown"]
        c["calls"] += 1
        c["orderings"][tuple(mains)] += 1
        c["slots"].update(set(t.split(":", 1)[1] for t in mains if t.startswith("slot:")))
        c["outcomes"][outcome or "unknown"] += 1
        for pos, f in enumerate(flow):
            if f["k"] == "main":
                where = f["t"]
                continue
            if f["k"] == "response":
                prior = next((g for g in reversed(flow[:pos]) if g["k"] != "response"), None)   # the detour this answered
                if prior is not None and prior["k"] == "branch":
                    responses[(prior["t"], f["t"])][0] += 1
                    responses[(prior["t"], f["t"])][1] += bool(prior["returned"])
                continue
            detours[(f"after {where}", f["t"])] += 1
            kind = f["t"].split(":", 1)[0]
            kinds[kind][0] += 1
            kinds[kind][1] += bool(f["returned"])
            c["branches"] += 1
            c["returned"] += bool(f["returned"])
    branches = sum(v[0] for v in kinds.values())
    returned = sum(v[1] for v in kinds.values())
    return {
        "calls": len(rows), "calls_with_flow": len(flows), "branches": branches,
        "return_rate": returned / branches if branches else None,
        "orderings": [(list(o), n) for o, n in orderings.most_common(top) if o],
        "transitions": [{"from": a, "to": b, "calls": n} for (a, b), n in bigrams.most_common(top)],
        "detours": [{"where": w, "detour": d, "calls": n} for (w, d), n in detours.most_common(top)],
        "responses": [{"detour": d, "response": a, "n": v[0], "returned": v[1]} for (d, a), v in sorted(responses.items(), key=lambda kv: -kv[1][0])[:top]],
        "returns": [{"kind": k, "branches": v[0], "returned": v[1], "rate": v[1] / v[0]} for k, v in sorted(kinds.items())],
        "by_class": [{"lead_classification": k, "calls": c["calls"], "branches_per_call": c["branches"] / c["calls"],
                      "return_rate": c["returned"] / c["branches"] if c["branches"] else None,
                      "slots": {s: n / c["calls"] for s, n in c["slots"].most_common()},
                      "orderings": [(list(o), n) for o, n in c["orderings"].most_common(5) if o],
                      "outcomes": dict(c["outcomes"].most_common(4))} for k, c in sorted(classes.items())],
    }


def print_report(r: dict) -> None:
    pct = lambda x: "-" if x is None else f"{x:.0%}"  # noqa: E731
    print(f"calls {r['calls']}, with a flow {r['calls_with_flow']}, branches {r['branches']}, returned to the thread {pct(r['return_rate'])}\n")
    print("most common orderings of the main thread:")
    for order, n in r["orderings"]:
        print(f"  {n:4d}  {' > '.join(order)}")
    print("\nmost common steps (from > to):")
    for t in r["transitions"]:
        print(f"  {t['calls']:4d}  {t['from']} > {t['to']}")
    print("\nwhere detours happen:")
    for d in r["detours"]:
        print(f"  {d['calls']:4d}  {d['where']}: {d['detour']}")
    print("\nhow agents answered detours (detour: response, n, returned to the thread):")
    for x in r["responses"]:
        print(f"  {x['n']:4d}  {x['detour']}: {x['response']}  returned {x['returned']}/{x['n']}")
    print("\nreturn to the thread, by detour kind:")
    for k in r["returns"]:
        print(f"  {k['kind']:10s} {k['returned']}/{k['branches']} ({pct(k['rate'])})")
    print("\nby lead class (Hot / Moderate / Cold):")
    for c in r["by_class"]:
        print(f"  {c['lead_classification']}: {c['calls']} calls, {c['branches_per_call']:.1f} detours per call, returned {pct(c['return_rate'])}")
        print("    slots reached: " + ", ".join(f"{s} {pct(v)}" for s, v in list(c["slots"].items())[:8]))
        for order, n in c["orderings"][:3]:
            print(f"    {n:3d}  {' > '.join(order)}")


def main(argv=None) -> None:
    import psycopg
    from dotenv import load_dotenv

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("command", choices=("build", "report"))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    load_dotenv()
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        if args.command == "build":
            print(build(conn))
        else:
            r = report(conn)
            print(json.dumps(r, ensure_ascii=False, indent=1) if args.json else "", end="")
            if not args.json:
                print_report(r)


if __name__ == "__main__":
    main()
