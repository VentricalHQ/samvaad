"""The reply chooser: given what the customer just said (our intent label) and the state of the call, rank the approved replies the bot may say next.

It never writes text and never invents an id: `rank(candidates, ...)` returns the candidate ids it was given, reordered. It is trained from the
human calls (customer label -> the agent act that followed, train.acts maps acts to approved lines) and runs in shadow first.

    python -m voice_agent.train.chooser            # train on the corpus (split by call) and report offline metrics, nothing saved
"""
import argparse
import os
import random
from collections import Counter, defaultdict

import joblib
import numpy as np
from sklearn.feature_extraction.text import CountVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline

from voice_agent.train import acts as act_table
from voice_agent.train import corpus

CONTRACT = "rank(candidate line ids, customer label, call summary, previous act) -> the same ids, ranked, with scores (v1)"
NOT_A_MOVE = {None, "echo_ack", "small_talk", "other"}  # the controller's candidates leave echoes out ("an echo is not a move"), so does the target
MIN_SUPPORT = 30  # fewer training turns than this for a customer label: the ranking is a guess, and the output says so
SATISFIED_WEIGHT = {True: 2.0, False: 0.25}  # where a human reply is known to have satisfied the customer (or not), that replaces the near-constant 'worked'
WORKED_WEIGHT = {True: 1.0, None: 0.75, False: 0.5}  # 'worked' is near-constant (80-100% for most acts): only a weak tie-break


def features(customer_label: str, summary: str = "", prev_act: str | None = None) -> str:
    """Tokens: the customer's label, the previous agent act, the call summary tokens, and a few crossings of them."""
    tokens = [f"cust={customer_label}"] + [f"s:{t}" for t in summary.split()]
    if prev_act:
        tokens += [f"prev={prev_act}", f"cust+prev={customer_label}|{prev_act}"]
    tokens += [f"cust+s:{t}={customer_label}|{t}" for t in summary.split() if t.startswith(("objection=", "turns="))]
    return " ".join(tokens)


QUALITY_WEIGHTS = {"Hot": 3.0, "Moderate": 1.0, "Cold": 0.3}  # by the call's lead class: the moves of calls that went well count more
TOP_AGENT_WEIGHT = 2.0


def quality_weight(row: dict, by_class: dict | None = None, top_agent: float = TOP_AGENT_WEIGHT) -> float:
    """Multiplier for a pair from its call's lead class and agent tier (1.0 when unknown, e.g. production calls have no lead class)."""
    return (by_class or QUALITY_WEIGHTS).get(row.get("lead_class"), 1.0) * (top_agent if row.get("agent_tier") == "top" else 1.0)


def sample_weight(row: dict, satisfied_weight: dict | None = None) -> float:
    """A pair's training weight: by whether the reply satisfied the customer when that is known (concern_replies), else by the weak 'worked' flag;
    times the call-quality multiplier `qw` when the row carries one."""
    if row.get("weight") is not None:  # an approved correction: a person looked at exactly this turn
        return float(row["weight"])
    sat = row.get("satisfied")
    base = (satisfied_weight or SATISFIED_WEIGHT)[bool(sat)] if sat is not None else WORKED_WEIGHT[row.get("worked")]
    return base * float(row.get("qw", 1.0))


def load_concerns(path) -> dict[tuple[str, int], bool]:
    """{(call_id, customer turn index): satisfied} from the concern_replies export (personal data: read locally, never committed)."""
    import json

    out: dict[tuple[str, int], bool] = {}
    for line in open(path, encoding="utf-8"):
        try:
            r = json.loads(line)
            out[(str(r["call_id"]), int(r["turn_idx"]))] = bool(r["satisfied"])
        except (ValueError, KeyError, TypeError):
            continue
    return out


def satisfaction_agreement(chooser: "ReplyChooser", rows: list[dict]) -> dict:
    """On pairs whose reply is known to have satisfied the customer (or not): how often the chooser's top-1 / top-3 act is the act the human used.
    High is good for 'satisfied'; for 'unsatisfied' it is the rate of picking a move that left the customer unsatisfied, so low is good."""
    out = {}
    for name, flag in (("satisfied", True), ("unsatisfied", False)):
        known = [r for r in rows if r.get("satisfied") is flag and r["act"] in chooser.acts]
        out[name] = {"n": len(known)} | (_metrics(chooser, known, known) if known else {})
        out[name].pop("baseline_most_common", None)
    return out


def pairs_from_corpus(conn, seed: int = 0, prod_batches: int | None = None, batch_expr: str | None = None) -> tuple[list[dict], dict]:
    """Rows {call_id, turn_index, label, summary, prev_act, act, worked} for each labelled customer turn. `act` is the agent's MOVE: the first
    act that is not an echo or small talk among its next two turns (an echo-ack then the next question is common), with that turn's `worked`."""
    customers, _ = corpus.load_corpus(conn, prod_batches=prod_batches, batch_expr=batch_expr)
    customers = [c for c in customers if c.get("call_source") != corpus.PROD or c.get("quality") == "good"]  # agent moves only from good production calls
    customers, _ = corpus.apply_label_policy(customers)
    with conn.cursor() as cur:
        cur.execute("""SELECT t.call_id, t.idx, l.label, l.worked FROM call_turns t
                       JOIN training_calls tc ON tc.call_id = t.call_id
                       LEFT JOIN turn_labels l ON l.call_id = t.call_id AND l.idx = t.idx AND l.label_kind = 'agent_act'
                       WHERE t.role = 'agent' ORDER BY t.call_id, t.idx""")
        agents = cur.fetchall()
    by_call: dict[str, list[tuple]] = defaultdict(list)
    for call_id, idx, act, worked in agents:
        by_call[str(call_id)].append((idx, act, worked))
    rows, skipped = [], Counter()
    meta: dict[str, tuple] = {}
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT call_id, lead_classification, agent_tier FROM training_calls")
            meta = {str(r[0]): (r[1], r[2]) for r in cur.fetchall()}
    except Exception:  # a database without those columns: no quality weights, the pairs are the same
        meta = {}
    for c in customers:
        turns = by_call.get(c["call_id"], [])
        after = [t for t in turns if t[0] > c["turn_index"]][:2]
        nxt = next(((i, a, w) for i, a, w in after if a not in NOT_A_MOVE), None)
        prev = next((a for i, a, w in reversed(turns) if i < c["turn_index"] and a), None)
        if nxt is None:
            skipped["no move within the next two agent turns"] += 1
            continue
        rows.append({"call_id": c["call_id"], "turn_index": c["turn_index"], "label": c["label"], "summary": c.get("summary", ""),
                     "prev_act": prev, "act": nxt[1], "worked": nxt[2],
                     "lead_class": meta.get(c["call_id"], (None, None))[0], "agent_tier": meta.get(c["call_id"], (None, None))[1]})
    return rows, {"pairs": len(rows), "skipped": dict(skipped)}


class ReplyChooser:
    def __init__(self, pipeline=None, acts: list[str] | None = None, meta: dict | None = None, script_version: int = 1):
        """`script_version`: the script major whose act table is used (1 or 2); a model is trained and used for one of them."""
        self.pipeline, self.acts, self.meta, self.script_version = pipeline, acts or [], meta or {}, script_version

    def fit(self, rows: list[dict], min_act_count: int = 3, satisfied_weight: dict | None = None) -> "ReplyChooser":
        """Only acts that map to approved lines and occur at least `min_act_count` times are learned."""
        counts = Counter(r["act"] for r in rows if any(act_table.act_lines(r["act"], v) for v in act_table.ACT_LINES))  # mapped in some script version
        keep = {a for a, n in counts.items() if n >= min_act_count}
        rows = [r for r in rows if r["act"] in keep]
        if len(keep) < 2:
            raise ValueError("need at least two mapped acts to train")
        self.pipeline = Pipeline([("vec", CountVectorizer(analyzer=str.split, binary=True)),
                                  ("clf", LogisticRegression(max_iter=2000, C=1.0))])
        self.pipeline.fit([features(r["label"], r.get("summary", ""), r.get("prev_act")) for r in rows], [r["act"] for r in rows],
                          clf__sample_weight=np.array([sample_weight(r, satisfied_weight) for r in rows]))
        self.acts = list(self.pipeline.classes_)
        self.meta.update({"n_pairs": len(rows), "acts": len(self.acts), "script_version": self.script_version,
                          "label_support": dict(Counter(r["label"] for r in rows))})
        return self

    @property
    def classes(self) -> list[str]:
        """Its contract with the app: the input/output schema, NOT the internal act set. The app hands over candidate line ids and reads back a
        ranking of those same ids, so learning more acts changes nothing the app depends on (the registry bumps MAJOR only if this changes)."""
        return [CONTRACT]

    @property
    def internal(self) -> dict:
        return {"acts": len(self.acts)}

    @property
    def groups(self) -> tuple[str, ...]:
        return ()

    @property
    def version(self) -> str | None:
        return self.meta.get("version")

    def act_probabilities(self, label: str, summary: str = "", prev_act: str | None = None) -> dict[str, float]:
        probs = self.pipeline.predict_proba([features(label, summary, prev_act)])[0]
        return dict(zip(self.acts, (float(p) for p in probs)))

    def rank(self, candidates: list[str], label: str, summary: str = "", prev_act: str | None = None,
             script_version: int | None = None) -> list[tuple[str, float]]:
        """The candidates, best first, with their scores. A candidate whose line is in no act scores 0 and goes last (the order among equals is kept).
        Only ids in `candidates` are ever returned."""
        probs = self.act_probabilities(label, summary, prev_act)
        inverse = act_table.line_acts(script_version or self.script_version)  # the acts are generic; the table that maps them to lines is the call's script
        scored = [(c, max((probs.get(a, 0.0) for a in inverse.get(c, [])), default=0.0)) for c in candidates]
        return sorted(scored, key=lambda s: -s[1])

    def rank_with_info(self, candidates: list[str], label: str, summary: str = "", prev_act: str | None = None,
                       script_version: int | None = None) -> dict:
        """rank() plus how much to trust it: the training turns behind this customer label, and `guess` when that is under MIN_SUPPORT."""
        support = int(self.meta.get("label_support", {}).get(label, 0))
        ranked = self.rank(candidates, label, summary, prev_act, script_version)
        return {"ranked": [{"id": i, "score": round(score, 4)} for i, score in ranked], "label": label, "label_support": support, "guess": support < MIN_SUPPORT}

    def save(self, path) -> None:
        joblib.dump({"pipeline": self.pipeline, "acts": self.acts, "meta": self.meta, "script_version": self.script_version}, path)

    @classmethod
    def load(cls, path) -> "ReplyChooser":
        blob = joblib.load(path)
        return cls(blob["pipeline"], blob["acts"], blob.get("meta", {}), blob.get("script_version", 1))


ECHO_PREFIXES = ("ack_", "say_back_", "filler_", "bc_")


def controller_pick(utterance_ids: list[str]) -> str | None:
    """The move the controller made: its first line that is not an echo, a bridge or a filler (None for a reply that is only an echo)."""
    return next((i for i in utterance_ids if not i.startswith(ECHO_PREFIXES) and i != "bridge"), None)


def prev_act_of(line_id: str | None, script_version: int = 1) -> str | None:
    """The act the bot's previous line was, so the live call can give the chooser the same 'previous act' feature the corpus has."""
    acts_ = [a for a in act_table.line_acts(script_version).get(line_id or "", []) if a != "echo_ack"]
    return acts_[0] if acts_ else None


def reading(chooser: ReplyChooser, *, candidates: list[str], utterance_ids: list[str], label: str | None, summary: str = "",
            prev_line: str | None = None, branch: str | None = None, script_version: int = 1) -> dict | None:
    """One shadow reading for a reply: {candidates, controller_pick, ranked (top 3), agree, label, label_support, guess, chooser_version, ...}.
    None when there is nothing to compare (no customer label, no candidates, or the reply was only an echo)."""
    import time

    pick = controller_pick(utterance_ids)
    if not label or not candidates or pick is None:
        return None
    start = time.perf_counter()
    info = chooser.rank_with_info(candidates, label, summary, prev_act_of(prev_line, script_version), script_version)
    top = info["ranked"][0]["score"]
    best = {r["id"] for r in info["ranked"] if r["score"] == top}
    return {"candidates": candidates, "controller_pick": pick, "ranked": info["ranked"][:3], "agree": pick in best and top > 0,
            "label": label, "label_support": info["label_support"], "guess": info["guess"], "branch": branch, "script_version": script_version,
            "chooser_version": chooser.meta.get("version"), "ms": round(1000 * (time.perf_counter() - start), 2)}


def evaluate_against_humans(chooser: ReplyChooser, rows: list[dict]) -> dict:
    """Top-1/top-3 of the chooser's act ranking against the act the human agent used, on rows whose act the chooser knows,
    next to two baselines: the most common act overall, and the most common act for that customer label."""
    known = [r for r in rows if r["act"] in chooser.acts]
    return {"n": len(known), "of": len(rows)} | _metrics(chooser, known, rows)


def _metrics(chooser, known, all_rows) -> dict:
    top1 = top3 = 0
    for r in known:
        probs = chooser.act_probabilities(r["label"], r.get("summary", ""), r.get("prev_act"))
        ranked = sorted(probs, key=probs.get, reverse=True)
        top1 += ranked[0] == r["act"]
        top3 += r["act"] in ranked[:3]
    n = max(len(known), 1)
    overall = Counter(r["act"] for r in all_rows).most_common(1)[0][0] if all_rows else None
    return {"top1": round(top1 / n, 3), "top3": round(top3 / n, 3), "baseline_most_common": round(sum(r["act"] == overall for r in known) / n, 3)}


def register(chooser: ReplyChooser, train: list[dict], test: list[dict], result: dict, *, note: str = "", promote: bool = False,
             experiment: int | None = None, hypothesis: str = "does more training data help?", variant: str = "same recipe, more data") -> str:
    """Save the chooser as a model of the family "reply-chooser" (semantic versions, models/reply-chooser-<version>.joblib) and register it."""
    import hashlib
    import os
    import time
    from pathlib import Path

    from voice_agent.train import registry

    directory = registry.models_dir(Path(os.environ.get("DATA_DIR") or "data"))
    digest = lambda rows: hashlib.sha1("\n".join(sorted(f"{r['call_id']}:{r['turn_index']}:{r['act']}" for r in rows)).encode()).hexdigest()[:12]  # noqa: E731
    texts = [(r["label"], r.get("summary", ""), r.get("prev_act")) for r in test[:50]] or [("answer", "", None)]
    times = []
    for i in range(200):
        start = time.perf_counter()
        chooser.rank(["goodbye", "ask_meter", "rebuttal_price", "ack_1", "pitch_short"], *texts[i % len(texts)])
        times.append((time.perf_counter() - start) * 1000)
    times = times[10:]
    import statistics

    record = {"status": "trained", **registry.git_info(), "note": note, "groups": [], "experiment": {"hypothesis": hypothesis, "variant": variant}, "params": {"model": "logistic regression over customer label + call summary tokens + previous act",
                                                                                              "worked_weights": {str(k): v for k, v in WORKED_WEIGHT.items()},
                                                                                              "satisfied_weights": {str(k): v for k, v in SATISFIED_WEIGHT.items()}},
              "data": {"total_rows": len(train), "hash": digest(train), "sources": [{"name": "human-call corpus (customer label -> agent move)", "rows": len(train)}]},
              "languages": __import__("voice_agent.train.lang", fromlist=["x"]).languages_record(
                  None, "the reply chooser ranks by the customer's intent label, not by text; it inherits the intent classifier's language coverage"),
              "benchmarks": {"corpus_test": {"hash": digest(test), "n": result["n"], "accuracy": result["top1"], "macro_f1": None, "top3": result["top3"],
                                             "baseline_most_common": result["baseline_most_common"], "per_class": {}}},
              "latency": {"p50_ms": round(statistics.median(times), 2), "p95_ms": round(statistics.quantiles(times, n=100)[94], 2), "n": len(times)},
              "metric_note": "accuracy is top-1 of the act ranking against the human agent's next move (top3 and the most-common-act baseline alongside)"}
    conn = registry.get_conn()
    try:
        version = registry.save_version(chooser, record, directory, conn, family="reply-chooser", experiment=experiment)
        if promote:
            registry.promote(version, directory, conn, family="reply-chooser")
    finally:
        if conn is not None:
            conn.close()
    return version


def quality_report(chooser: "ReplyChooser", test: list[dict], compare: str, seed: int, train: list[dict], table: int = 5) -> dict:
    """Overall and Hot-call agreement with the human move for `chooser` and for the reply-chooser `compare`, plus, at the live threshold, the coverage and
    agreement on simulated candidate sets (train.calibrate) over all test turns and over Hot-call turns."""
    import os
    from pathlib import Path

    from voice_agent.train import samvad
    from voice_agent.train.calibrate import curve, scenarios
    from voice_agent.train.shadow import load_chooser

    old = load_chooser(Path(os.environ.get("DATA_DIR") or "data") / "models" / f"reply-chooser-{compare}.joblib")
    hot = [r for r in test if r.get("lead_class") == "Hot"]
    items = scenarios(train, test, table, seed)
    out = {}
    for name, m in ((compare, old), ("new", chooser)):
        res = {"all": evaluate_against_humans(m, test), "hot": evaluate_against_humans(m, hot)}
        for scope, its in (("all", items), ("hot", [i for i in items if i["row"].get("lead_class") == "Hot"])):
            res[f"at_{samvad.DEFAULT_THRESHOLD}_{scope}"] = curve(m, its, table, (samvad.DEFAULT_THRESHOLD,), (samvad.DEFAULT_MARGIN,))[0] if its else None
        out[name] = res
        print(f"  {name:8} {res}")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="voice_agent.train.chooser", description="Train the reply chooser on the corpus and report offline metrics")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", help="save the model (under DATA_DIR/models, never in git)")
    ap.add_argument("--register", action="store_true", help="register it as a model of the family reply-chooser (semantic version, registry)")
    ap.add_argument("--promote", action="store_true", help="with --register: make it the current reply chooser (copies it to reply-chooser-current.joblib)")
    ap.add_argument("--note", default="")
    ap.add_argument("--prod-batches", type=int, help="also train on production call batches 1..N (good-quality calls only for agent moves)")
    ap.add_argument("--experiment", type=int, help="with --register: register as a pre-release <next>-exp.N (no release number used)")
    ap.add_argument("--corrections", action="store_true", help="also train on the approved Samvaad corrections (move corrections, weighted)")
    ap.add_argument("--concerns", help="the concern_replies export (jsonl): weight pairs by whether the human reply satisfied the customer")
    ap.add_argument("--unsatisfied-weight", type=float, default=SATISFIED_WEIGHT[False], help="with --concerns: weight of a pair whose reply did not satisfy (0 = leave them out)")
    ap.add_argument("--quality-weights", action="store_true", help="weight pairs by call quality: Hot x3, Moderate x1, Cold x0.3, top agent x2; reports agreement with Hot-call moves")
    ap.add_argument("--compare", default="1.1.0", help="with --concerns: the reply-chooser version to compare against on the same test pairs")
    args = ap.parse_args(argv)
    conn = corpus.connect()
    try:
        rows, stats = pairs_from_corpus(conn, prod_batches=args.prod_batches)
    finally:
        conn.close()
    if args.corrections:
        from voice_agent.corrections import CorrectionStore, chooser_pairs

        extra = chooser_pairs(CorrectionStore(os.environ.get("DATA_DIR") or "data"))
        rows += extra
        print(f"approved corrections: {len(extra)} move pairs added")
    weights = None
    if args.concerns:
        concerns = load_concerns(args.concerns)
        for r in rows:
            r["satisfied"] = concerns.get((r["call_id"], int(r["turn_index"])))
        weights = {True: SATISFIED_WEIGHT[True], False: args.unsatisfied_weight}
        print(f"concern_replies: {len(concerns)} triples; {sum(r['satisfied'] is not None for r in rows)} of {len(rows)} pairs have a satisfaction flag")
    if args.quality_weights:
        for r in rows:
            r["qw"] = quality_weight(r)
    parts = corpus.split_by_call([r for r in rows if not r.get("weight")], args.seed)  # corrections are never test turns
    train, test = parts["train"] + parts["val"] + [r for r in rows if r.get("weight")], parts["test"]
    print(f"{stats['pairs']} (customer label -> agent act) pairs; train {len(train)} / test {len(test)} turns, split by call")
    chooser = ReplyChooser().fit(train, satisfied_weight=weights)
    result = evaluate_against_humans(chooser, test)
    print(f"learned {len(chooser.acts)} acts; test: {result}")
    if args.concerns:
        import os
        from pathlib import Path

        from voice_agent.train.shadow import load_chooser

        old = load_chooser(Path(os.environ.get("DATA_DIR") or "data") / "models" / f"reply-chooser-{args.compare}.joblib")
        print(f"\nagainst {args.compare} on the same {len(test)} test pairs:")
        for name, m in ((args.compare, old), ("new", chooser)):
            print(f"  {name:8} all: {evaluate_against_humans(m, test)}")
            print(f"  {name:8} satisfaction: {satisfaction_agreement(m, test)}")
    if args.quality_weights:
        quality_report(chooser, test, args.compare, args.seed, train)
    by_label: dict[str, Counter] = defaultdict(Counter)
    for r in test:
        by_label[r["label"]][r["act"]] += 1
    print("\nby customer label: label  n  | human's most common act | chooser's top act")
    for label, c in sorted(by_label.items(), key=lambda kv: -sum(kv[1].values()))[:12]:
        probs = chooser.act_probabilities(label)
        print(f"  {label:16}{sum(c.values()):>4}  | {c.most_common(1)[0][0]:24}| {max(probs, key=probs.get)}")
    if args.out:
        chooser.save(args.out)
        print("saved", args.out)
    if args.register:
        version = register(chooser, train, test, result, note=args.note, promote=args.promote, experiment=args.experiment,
                           hypothesis="does weighting by whether the reply satisfied the customer beat the near-constant 'worked' flag?" if args.concerns else "does more training data help?",
                           variant=(f"satisfied pairs x{SATISFIED_WEIGHT[True]}, unsatisfied x{args.unsatisfied_weight} (where known)" if args.concerns else "") + "same recipe" + (f", corpus plus production batches 1..{args.prod_batches} (good-quality calls only)" if args.prod_batches else ""))
        print(f"registered reply-chooser {version}" + (" (current)" if args.promote else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


# ---------------------------------------------------------------- the shadow report (learning analysis)
def chooser_report(turns) -> dict | None:
    """Agreement of the reply chooser with what the controller did, over a call's customer turns that carry a reading:
    {n, agree, pct, by_branch, by_label, top_disagreements, guessing}. Counts, so reports of many calls can be added with merge_chooser_reports."""
    readings = []
    for t in turns:
        r = getattr(t, "chooser", None) if not isinstance(t, dict) else t.get("chooser")
        if r:
            readings.append(r)
    if not readings:
        return None
    return _tally(readings)


def _tally(readings: list[dict]) -> dict:
    by_branch: dict[str, dict] = defaultdict(lambda: {"n": 0, "agree": 0})
    by_label: dict[str, dict] = defaultdict(lambda: {"n": 0, "agree": 0})
    misses: Counter = Counter()
    agree = guessing = 0
    versions: Counter = Counter()
    for r in readings:
        hit = bool(r.get("agree"))
        agree += hit
        guessing += bool(r.get("guess"))
        versions[str(r.get("chooser_version") or "unversioned")] += 1
        for bucket, key in ((by_branch, r.get("branch") or "?"), (by_label, r.get("label") or "?")):
            bucket[key]["n"] += 1
            bucket[key]["agree"] += hit
        if not hit:
            top = (r.get("ranked") or [{}])[0].get("id")
            misses[(r.get("controller_pick"), top, r.get("label"), r.get("branch"))] += 1
    n = len(readings)
    return {"n": n, "agree": agree, "pct": round(100 * agree / n, 1), "guessing": guessing, "versions": dict(versions),
            "by_branch": {k: dict(v) for k, v in sorted(by_branch.items())}, "by_label": {k: dict(v) for k, v in sorted(by_label.items())},
            "top_disagreements": [{"controller": c, "chooser": t, "label": lab, "branch": br, "count": k}
                                  for (c, t, lab, br), k in misses.most_common(10)]}


def merge_chooser_reports(reports: list[dict | None]) -> dict | None:
    """Add the per-call reports together: overall agreement, by branch, by customer label and the commonest disagreements."""
    reports = [r for r in reports if r and r.get("n")]
    if not reports:
        return None
    merged = {"n": sum(r["n"] for r in reports), "agree": sum(r["agree"] for r in reports), "guessing": sum(r.get("guessing", 0) for r in reports)}
    merged["pct"] = round(100 * merged["agree"] / merged["n"], 1)
    for part in ("by_branch", "by_label"):
        total: dict[str, dict] = defaultdict(lambda: {"n": 0, "agree": 0})
        for r in reports:
            for key, v in (r.get(part) or {}).items():
                total[key]["n"] += v["n"]
                total[key]["agree"] += v["agree"]
        merged[part] = {k: v | {"pct": round(100 * v["agree"] / v["n"], 1)} for k, v in sorted(total.items())}
    misses: Counter = Counter()
    versions: Counter = Counter()
    for r in reports:
        versions.update(r.get("versions") or {})
        for d in r.get("top_disagreements") or []:
            misses[(d["controller"], d["chooser"], d["label"], d["branch"])] += d["count"]
    merged["versions"] = dict(versions)
    merged["top_disagreements"] = [{"controller": c, "chooser": t, "label": lab, "branch": br, "count": k} for (c, t, lab, br), k in misses.most_common(10)]
    return merged
