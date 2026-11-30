"""Train one model version, measure it on the fixed benchmarks, and register it.

    python -m voice_agent.train.run [--groups prev,prev_customer,summary | --variants] [--corpus] [--other-cap 1500] [--gold-out f] [--note "why"] [--promote]

Writes DATA_DIR/models/intent-v<N>.joblib + .json and registers the run (see train.registry). Training data: the export, synthetic paraphrases,
slot answers and evals/*.jsonl (the library seeds), plus the corpus train and val calls with --corpus. The benchmarks (train.benchmarks) are
left out of training by normalised text, always. Needs sklearn only; --corpus needs DATABASE_URL.
"""
import argparse
import glob
import os
from collections import Counter
from pathlib import Path

from voice_agent.nlu.parsers import normalize
from voice_agent.train import corpus as corpus_mod
from voice_agent.train import gold as gold_mod
from voice_agent.train import registry
from voice_agent.train.benchmarks import benchmark_sets, content_hash, frozen_texts
from voice_agent.train.data import load_rows
from voice_agent.train.lang import languages_record
from voice_agent.train.fit_corpus import DEFAULT_DATA, context_of, fit_model

HYPOTHESES = {  # what each context variant of a run tests, in plain words
    "no context": ("baseline: the remark's text alone is enough", "text only (no context): the baseline the other variants are measured against"),
    "+prev": ("does the agent's previous line help?", "adds the agent's previous line as context"),
    "+prev+prev_customer": ("does the customer's previous turn help as well?", "adds the agent's previous line and the customer's previous turn"),
    "+prev+prev_customer+summary": ("does a summary of the call so far help as well?", "adds the agent's previous line, the customer's previous turn and a summary of the call so far"),
}
VARIANTS = {"no context": (), "+prev": ("prev",), "+prev+prev_customer": ("prev", "prev_customer"),
            "+prev+prev_customer+summary": ("prev", "prev_customer", "summary")}

EVALS = ["evals/utterances.jsonl", "evals/objections.jsonl", "evals/questions.jsonl"]


def collect_training(patterns: list[str], frozen: set[str], extra: list[dict] | None = None, prod_weight: int = 1) -> tuple[list[dict], list[dict]]:
    """(rows, sources): the training rows without any frozen text, and a per-file snapshot (name, rows used). `prod_weight` N counts each production-call row N times."""
    rows, sources, seen = [], [], set()
    for pattern in patterns:
        for path in sorted(glob.glob(pattern)):
            used = [r for r in load_rows([path]) if normalize(r["text"]) not in frozen]
            rows += used
            sources.append({"name": Path(path).name, "rows": len(used), "hash": content_hash(used) if used else None})
            seen.add(path)
    if extra:
        used = [{**r, "source": "prod_ozonetel" if r.get("call_source") == "prod_ozonetel" else "corpus"} for r in extra if normalize(r["text"]) not in frozen]
        used = [r for r in used for _ in range(prod_weight if r["source"] == "prod_ozonetel" else 1)]
        rows += used
        sources.append({"name": "corpus (train+val calls)", "rows": len(used), "hash": content_hash(used) if used else None,
                        **({"prod_weight": prod_weight} if prod_weight != 1 else {})})
    return rows, sources


def stable_order(rows: list[dict]) -> list[dict]:
    """The same rows in one fixed order (call, turn, text, label), so a run of a recipe is reproducible."""
    return sorted(rows, key=lambda r: (str(r.get("call_id") or ""), int(r.get("turn_index") or 0), str(r.get("text")), str(r.get("label"))))


LABEL_MAP = {"confused": "other"}  # a gold label the classifier has no class for: the customer was not understood, which the controller treats as "other"


OPUS_TRAIN_CONFIDENCE = ("high", "medium")
OPUS_WEIGHT = 2


def keyword_rows(store, frozen: set) -> list[dict]:
    """The keyword-selected Opus rows to train on (high or medium, not swapped): training only, never evaluated on."""
    rows = [{"text": g["text"], "label": LABEL_MAP.get(g["label"], g["label"]), "prev": g.get("prev"), "prev_customer": g.get("prev_customer"), "call_id": g.get("call_id"),
             "turn_index": g.get("turn_index"), "source": "opus_keyword"} for g in store.opus_keyword().values()
            if g.get("confidence") in OPUS_TRAIN_CONFIDENCE and not g.get("swapped")]
    return [r for r in rows if normalize(r["text"]) not in frozen]


def opus_rows(store, frozen: set, human: set | None = None) -> list[dict]:
    """The Opus-labelled rows that may be trained on (confidence high or medium; a turn a person has also labelled keeps the person's label), as training rows."""
    human = human or set()
    rows = [{"text": g["text"], "label": LABEL_MAP.get(g["label"], g["label"]), "prev": g.get("prev"), "prev_customer": g.get("prev_customer"), "call_id": g.get("call_id"),
             "turn_index": g.get("turn_index"), "source": "opus_gold"} for g in store.opus_labelled().values()
            if g.get("label_by", "opus") == "opus" and g.get("confidence") in OPUS_TRAIN_CONFIDENCE and not g.get("swapped")  # (a turn whose speakers are swapped is not a customer turn)
            and (str(g.get("call_id")), g.get("turn_index")) not in human]
    return [r for r in rows if normalize(r["text"]) not in frozen]


def gold_rows(store, frozen: set) -> list[dict]:
    """The confirmed gold rows (with a label) as training rows; one whose text is a frozen benchmark text stays out (a gold set big enough to be a benchmark is one)."""
    rows = [{"text": g["text"], "label": LABEL_MAP.get(g["label"], g["label"]), "prev": g.get("prev"), "prev_customer": g.get("prev_customer"), "call_id": g.get("call_id"),
             "turn_index": g.get("turn_index"), "source": "gold"} for g in store.confirmed().values() if g.get("label")]
    return [r for r in rows if normalize(r["text"]) not in frozen]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="voice_agent.train.run")
    ap.add_argument("--data", nargs="*", default=DEFAULT_DATA)
    ap.add_argument("--groups", default="", help="context groups, e.g. prev,prev_customer,summary")
    ap.add_argument("--variants", action="store_true", help="train and register one version per context variant (none, +prev, +prev+prev_customer, +summary)")
    ap.add_argument("--dropout", type=float, default=0.2)
    ap.add_argument("--prod-batches", type=int, help="with --corpus: also use production call batches 1..N (source prod_ozonetel; quality tags kept)")
    ap.add_argument("--prod-weight", type=int, default=1, help="with --prod-batches: count each production-call row this many times in training")
    ap.add_argument("--corrections", action="store_true", help="also train on the approved Samvaad intent corrections (source 'correction')")
    ap.add_argument("--concerns", help="the concern_replies export: real customer objections/questions with a topic, as labelled rows (needs --corpus)")
    ap.add_argument("--concerns-holdout", type=float, default=0.2, help="with --concerns: this share of the concern calls (and the corpus test calls) is held out of training and measured on")
    ap.add_argument("--no-concern-rows", action="store_true", help="with --concerns: hold the calls out but add no concern rows (the baseline to compare against)")
    ap.add_argument("--experiment", action="store_true", help="register even a single variant as a pre-release (<next>-exp.N), not a release")
    ap.add_argument("--hypothesis", help="what this experiment tests (single variants)")
    ap.add_argument("--corpus", action="store_true", help="add the corpus train+val calls and use its test calls as a benchmark")
    ap.add_argument("--other-cap", type=int, default=1500, help="at most this many corpus 'other' rows in training (the rest of the corpus is kept whole)")
    ap.add_argument("--gold-train", type=int, metavar="WEIGHT", help="train on the confirmed gold rows (DATA_DIR/gold/confirmed.jsonl), each repeated WEIGHT times; "
                    "meant for a gold set too small to be a benchmark; reports the model's agreement with them (a training fit, not generalisation)")
    ap.add_argument("--calls", default="", help="comma-separated call ids this training run learns from (kept in the record: what each call taught)")
    ap.add_argument("--ashwin-calls", type=Path, help="Ashwin's live test calls, labelled by Opus (jsonl): one call in four is held out (benchmark ashwin_calls_holdout), the rest trains at --ashwin-weight")
    ap.add_argument("--ashwin-weight", type=int, default=5)
    ap.add_argument("--gold-out", type=Path, help="write ~200 corpus test turns for a person to confirm (needs --corpus)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--note", default="")
    ap.add_argument("--version", help="normally omitted: the registry computes it from the parent and refuses a different one")
    ap.add_argument("--parent", help="the version this one derives from (default: the highest release)")
    ap.add_argument("--from-manifest", metavar="VERSION",
                    help="retrain on exactly the rows of that version's manifest (same data: a patch), instead of collecting data again")
    ap.add_argument("--promote", action="store_true", help="make this version current (copies it to intent-current.joblib)")
    args = ap.parse_args(argv)
    data_dir = Path(os.environ.get("DATA_DIR") or "data")
    directory = registry.models_dir(data_dir)

    corpus_train: list[dict] = []
    corpus_test: list[dict] = []
    policy: dict = {}
    if args.corpus:
        conn = corpus_mod.connect()
        try:
            corpus_rows, stats = corpus_mod.load_corpus(conn, prod_batches=args.prod_batches)
        finally:
            conn.close()
        corpus_rows, policy = corpus_mod.apply_label_policy(corpus_rows)  # train and test alike
        parts = corpus_mod.split_by_call(corpus_rows, args.seed)
        corpus_train, corpus_test = parts["train"] + parts["val"], parts["test"]
        if args.gold_train:  # gold candidates are test turns: a turn trained on is no longer a test turn
            store = gold_mod.GoldStore(data_dir)
            taken = {(g.get("call_id"), g.get("turn_index")) for g in store.confirmed().values() if g.get("label")} | {
                (g.get("call_id"), g.get("turn_index")) for g in store.opus_labelled().values() if g.get("confidence") in OPUS_TRAIN_CONFIDENCE}  # trained on, so no longer test turns
            opus_texts = {normalize(g["text"]) for g in store.opus_labelled().values() if g.get("confidence") in OPUS_TRAIN_CONFIDENCE and not g.get("swapped")}  # (the Opus file has no call ids: matched by text)
            kw_keys = {(str(g.get("call_id")), g.get("turn_index")) for g in store.opus_keyword().values() if g.get("confidence") in OPUS_TRAIN_CONFIDENCE and not g.get("swapped")}
            policy["keyword_turns_moved_from_test_to_training"] = len([r for r in corpus_test if (str(r["call_id"]), r["turn_index"]) in kw_keys])
            corpus_test = [r for r in corpus_test if (str(r["call_id"]), r["turn_index"]) not in kw_keys]  # (training only: their turns are no longer test turns)
            policy["opus_gold_texts_moved_from_test_to_training"] = len([r for r in corpus_test if normalize(r["text"]) in opus_texts])
            corpus_test = [r for r in corpus_test if normalize(r["text"]) not in opus_texts]
            policy["gold_turns_moved_from_test_to_training"] = len([r for r in corpus_test if (r["call_id"], r["turn_index"]) in taken])
            corpus_test = [r for r in corpus_test if (r["call_id"], r["turn_index"]) not in taken]
        before = len(corpus_train)
        corpus_train = corpus_mod.subsample(corpus_train, "other", args.other_cap, args.seed)
        policy.update({"other_cap": args.other_cap, "other_subsampled_out": before - len(corpus_train), "label_policy": "v1: drop noise, ack after question -> answer"})
        print(f"corpus: {stats['rows']} turns in {stats['calls']} calls; policy {policy}; test {len(corpus_test)} turns")
        if args.gold_out:
            gold = corpus_mod.gold_sample(corpus_test, 200, args.seed)
            corpus_mod.write_jsonl(args.gold_out, gold)
            print(f"gold candidates -> {args.gold_out} ({len(gold)} rows, labels empty for a person to confirm)")
    concern_holdout: list[dict] = []
    if args.concerns:
        from voice_agent.train import concerns as concerns_mod

        conn = corpus_mod.connect()
        try:
            allc = concerns_mod.add_context(concerns_mod.load_rows(args.concerns), conn)
        finally:
            conn.close()
        held = concerns_mod.holdout_calls(allc, args.concerns_holdout) | ({r["call_id"] for r in corpus_test} & {r["call_id"] for r in allc})  # never train on a test call
        concern_holdout = [r for r in allc if r["call_id"] in held]
        added = [] if args.no_concern_rows else [r for r in allc if r["call_id"] not in held]
        corpus_train = concerns_mod.merge(corpus_train, added, held)
        policy["concern_replies"] = {"rows_added": len(added), "held_out_calls": len(held), "held_out_rows": len(concern_holdout)}
        print(f"concern_replies: {len(allc)} rows; {len(added)} added to training, {len(concern_holdout)} rows in {len(held)} held-out calls")
    sets = benchmark_sets(data_dir, corpus_test)
    if concern_holdout:
        sets["concern_holdout"] = {"rows": concern_holdout, "n": len(concern_holdout), "hash": content_hash(concern_holdout)}
    ashwin_train: list[dict] = []
    ashwin_report: dict = {}
    if args.ashwin_calls:
        from voice_agent.train import ashwin_calls as ac_mod
        from voice_agent.train.classifier import IntentClassifier

        parent_classes = set(map(str, IntentClassifier.load(directory / f"intent-{args.parent}.joblib").classes)) if args.parent else set(corpus_mod.CLASSES)
        a_train, a_test = ac_mod.split(ac_mod.load(args.ashwin_calls))
        a_train, a_test, ashwin_report = ac_mod.map_labels(a_train, a_test, parent_classes)
        ashwin_train, a_test_rows = ac_mod.as_training_rows(a_train), ac_mod.as_training_rows(a_test)
        sets["ashwin_calls_holdout"] = {"rows": a_test_rows, "n": len(a_test_rows), "hash": content_hash(a_test_rows)}
        print(f"Ashwin's calls: {len(a_train)} training turns, {len(a_test)} held-out turns (whole calls); new classes {ashwin_report['new_classes']}, mapped {ashwin_report['mapped']}")
    frozen = frozen_texts(sets)
    rows, sources = collect_training(args.data, frozen, corpus_train, args.prod_weight)
    if ashwin_train:
        used = [t for t in ashwin_train if normalize(t["text"]) not in frozen]
        rows += used * args.ashwin_weight
        sources.append({"name": f"Ashwin's live test calls x{args.ashwin_weight}", "rows": len(used) * args.ashwin_weight, "hash": content_hash(used) if used else None})
    if args.from_manifest:
        all_runs, _ = registry.runs(directory, None)
        base_record = all_runs[registry.resolve(args.from_manifest, all_runs)]
        rows = registry.read_manifest(directory / base_record["files"]["manifest"])
        sources, args.parent, policy = ((base_record.get("data") or {}).get("sources", []), args.parent or base_record["version"],
                                        (base_record.get("data") or {}).get("corpus_policy", {}))
        print(f"training on the manifest of {base_record['version']}: {len(rows)} rows (data collected again is ignored)")
    if args.corrections and not args.from_manifest:
        from voice_agent.corrections import CorrectionStore, intent_rows

        extra = [r for r in intent_rows(CorrectionStore(data_dir)) if normalize(r["text"]) not in frozen]  # a turn that became gold is not trained on
        correction_calls = sorted({str(r["call_id"]) for r in extra if r.get("call_id")})
        rows += extra
        sources.append({"name": "approved Samvaad corrections", "rows": len(extra), "hash": content_hash(extra) if extra else None})
        print(f"approved intent corrections: {len(extra)} rows added")
    correction_calls = locals().get("correction_calls", [])
    gold_fit, opus_fit = [], []
    if args.gold_train and not args.from_manifest:
        gold_fit = gold_rows(gold_mod.GoldStore(data_dir), frozen)
        if args.parent:  # a label the current model has no class for would be a new class (a major version): those rows wait for a deliberate class change
            from voice_agent.train.classifier import IntentClassifier

            known = set(IntentClassifier.load(directory / f"intent-{args.parent}.joblib").classes)
            skipped = [g for g in gold_fit if g["label"] not in known]
            gold_fit = [g for g in gold_fit if g["label"] in known]
            if skipped:
                print(f"gold rows left out (label not a class of {args.parent}): {sorted({g['label'] for g in skipped})} x{len(skipped)}")
        gold_keys = {(str(g.get("call_id")), g.get("turn_index")) for g in gold_fit}
        rows = [r for r in rows if not (r.get("source") == "correction" and (str(r.get("call_id")), r.get("turn_index")) in gold_keys)]  # an approved correction is in gold too: once, not twice
        rows += gold_fit * args.gold_train
        sources.append({"name": f"confirmed gold rows x{args.gold_train}", "rows": len(gold_fit) * args.gold_train, "hash": content_hash(gold_fit) if gold_fit else None})
        print(f"gold rows: {len(gold_fit)} confirmed, trained on x{args.gold_train}")
        human_keys = {(str(g.get("call_id")), g.get("turn_index")) for g in gold_fit}
        opus_fit = opus_rows(gold_mod.GoldStore(data_dir), frozen, human_keys)
        if args.parent and opus_fit:
            left_out = Counter(g["label"] for g in opus_fit if g["label"] not in known)
            opus_fit = [g for g in opus_fit if g["label"] in known]
            if left_out:
                print(f"Opus gold rows left out (label not a class of {args.parent}): {dict(left_out)}")
        kw_fit = keyword_rows(gold_mod.GoldStore(data_dir), frozen)
        if args.parent and kw_fit:
            left = Counter(g["label"] for g in kw_fit if g["label"] not in known)
            kw_fit = [g for g in kw_fit if g["label"] in known]
            if left:
                print(f"keyword Opus rows left out (label not a class of {args.parent}): {dict(left)}")
        if kw_fit:
            rows += kw_fit * OPUS_WEIGHT
            sources.append({"name": f"Opus keyword-selected rows (high+medium) x{OPUS_WEIGHT}: training only", "rows": len(kw_fit) * OPUS_WEIGHT, "hash": content_hash(kw_fit)})
            print(f"keyword-selected Opus rows: {len(kw_fit)} (high+medium), trained on x{OPUS_WEIGHT}; never part of an evaluation")
        if opus_fit:
            rows += opus_fit * OPUS_WEIGHT
            sources.append({"name": f"Opus-labelled gold rows (high+medium) x{OPUS_WEIGHT}", "rows": len(opus_fit) * OPUS_WEIGHT, "hash": content_hash(opus_fit)})
            print(f"Opus-labelled gold rows: {len(opus_fit)} (high+medium), trained on x{OPUS_WEIGHT}; they are reported apart from the human gold and are not in any gate")
    trained = {normalize(r["text"]) for r in rows}
    seen = load_rows([p for pattern in EVALS for p in glob.glob(pattern)])
    sample = [r for s in sets.values() for r in s["rows"]] or rows
    git = registry.git_info()
    variants = VARIANTS if args.variants else {"custom": tuple(g for g in args.groups.split(",") if g)}
    rows = stable_order(rows)  # the corpus query has no ORDER BY and the context dropout draws per row: without this two runs of one recipe differ
    print(f"training on {len(rows)} rows; {len(frozen)} benchmark texts kept out")
    conn = registry.get_conn()
    try:
        trained_models = []
        for name, groups in variants.items():
            model = fit_model(rows, groups, args.dropout)
            benchmarks = {n: {"hash": s["hash"], "n": s["n"], **registry.evaluate(model, s["rows"])} for n, s in sets.items()}
            informational = {"evals (library seeds, trained on: reference only)": {
                "n": len(seen), "in_training": sum(normalize(r["text"]) in trained for r in seen), **registry.evaluate(model, seen)}} if seen else {}
            if concern_holdout:
                from voice_agent.train import concerns as concerns_mod

                predicted = [str(p) for p, _ in model.predict_many([r["text"] for r in concern_holdout], [context_of(r) for r in concern_holdout])]
                by_topic = concerns_mod.recall_by_topic(concern_holdout, predicted)
                benchmarks["concern_holdout"]["by_topic"] = by_topic
                print("  recall by topic on the held-out concerns:", {t: (v["recall"], v["n"]) for t, v in sorted(by_topic.items(), key=lambda kv: -kv[1]["n"])[:14]})
            if args.ashwin_calls and "ashwin_calls_holdout" in sets and args.parent:
                from voice_agent.train import ashwin_calls as ac_mod

                held = sets["ashwin_calls_holdout"]["rows"]
                new_t = ac_mod.per_label(model, held)
                old_t = ac_mod.per_label(IntentClassifier.load(directory / f"intent-{args.parent}.joblib"), held)
                print(f"  held-out turns of Ashwin's calls, per label (support | {args.parent} P/R | new P/R):")
                for label in sorted(new_t, key=lambda l: -new_t[l]["support"]):
                    if new_t[label]["support"]:
                        o, n = old_t.get(label, {}), new_t[label]
                        print(f"    {label:22}{n['support']:4} | {o.get('precision')}/{o.get('recall')} | {n['precision']}/{n['recall']}")
            if gold_fit:
                predicted = [str(p) for p, _ in model.predict_many([r["text"] for r in gold_fit], [context_of(r) for r in gold_fit])]
                print(f"  agreement with the {len(gold_fit)} gold labels (training fit): {sum(a == r['label'] for a, r in zip(predicted, gold_fit)) / len(gold_fit):.3f}")
            vs_parent = None
            if args.parent:  # the parent on EXACTLY the same sets, so "no worse" compares like with like
                from voice_agent.train.classifier import IntentClassifier

                parent_model = IntentClassifier.load(directory / f"intent-{args.parent}.joblib")
                vs_parent = {"parent": args.parent, "benchmarks": {n: {"parent": registry.evaluate(parent_model, s["rows"])["accuracy"], "new": benchmarks[n]["accuracy"]}
                                                                    for n, s in sets.items()}}
                def fit_on(m, rs):
                    got = [str(x) for x, _ in m.predict_many([r["text"] for r in rs], [context_of(r) for r in rs])]
                    return round(sum(a == r["label"] for a, r in zip(got, rs)) / len(rs), 4)

                if gold_fit:
                    def fit(m):
                        got = [str(x) for x, _ in m.predict_many([r["text"] for r in gold_fit], [context_of(r) for r in gold_fit])]
                        return round(sum(a == r["label"] for a, r in zip(got, gold_fit)) / len(gold_fit), 4)

                    vs_parent["gold"] = {"n": len(gold_fit), "parent": fit(parent_model), "new": fit(model), "note": "training fit: the gold rows are trained on"}
                if opus_fit:
                    vs_parent["gold_opus"] = {"n": len(opus_fit), "parent": fit_on(parent_model, opus_fit), "new": fit_on(model, opus_fit),
                                              "note": "labels made by a model, not a person: information only, never part of the promotion gate"}
            latency = registry.measure_latency(model, [r["text"] for r in sample[:50]], [context_of(r) for r in sample[:50]])
            if name == "custom":
                info = {"hypothesis": args.hypothesis or "does more training data help?",
                        "variant": f"groups {list(groups) or 'none'}" + (f", corpus plus production batches 1..{args.prod_batches}" + (f" (production rows x{args.prod_weight})" if args.prod_weight != 1 else "") if args.prod_batches else "")}
            else:
                info = dict(zip(("hypothesis", "variant"), HYPOTHESES.get(name, (args.hypothesis or "", name))))
            record = {"status": "trained", **git, "note": f"{args.note} [{name}]".strip(), "experiment": info, "groups": list(model.groups),
                      "params": {**model.params(), "dropout": args.dropout},
                      "data": {"sources": sources, "total_rows": len(rows), "hash": content_hash(rows), "corpus": args.corpus, "split_seed": args.seed,
                               "from_manifest": args.from_manifest, "prod_batches": args.prod_batches, "corpus_policy": policy},
                      "languages": languages_record([r["text"] for r in rows]),
                      "benchmarks": benchmarks, "informational": informational, "latency": latency,
                      "taught_by_calls": sorted({*correction_calls, *[c for c in args.calls.split(",") if c]}), **({"vs_parent": vs_parent} if vs_parent else {})}
            trained_models.append((name, model, record))
        experiments = len(trained_models) > 1 or args.experiment  # several variants are experiments (pre-releases): they use no release number
        base, offset = None, 0
        if experiments:  # one release number for the whole run: the biggest bump any variant needs against the parent release
            all_runs, _ = registry.runs(directory, conn)
            parent_record = all_runs[registry.resolve(args.parent, all_runs)] if args.parent else registry.highest_release(all_runs)
            base = max((registry.compute_version(parent_record, registry.contract_of(m), r["data"]["hash"])[0] for _, m, r in trained_models),
                       key=registry.semver_key)
            taken = [int(v.rsplit(".", 1)[1]) for v in all_runs if v.startswith(f"{base}-exp.")]
            offset = max(taken, default=0)  # a later run for the same release number continues the numbering
        for number, (name, model, record) in enumerate(trained_models, start=1):
            try:
                version = registry.save_version(model, record, directory, conn, manifest=rows, version=args.version, parent=args.parent,
                                                experiment=offset + number if experiments else None, base=base)
            except ValueError as exc:
                print(f"not registered: {exc}")
                return 2
            if args.promote and not experiments:
                registry.promote(version, directory, conn)
            rec = registry.runs(directory, None)[0].get(version, {})
            print(f"\nsaved {version} ({name}; groups {list(model.groups) or 'none'}): {rec.get('bump')} bump from {rec.get('parent')}: {rec.get('bump_reason')}")
            for bname, b in record["benchmarks"].items():
                print(f"  {bname} [{b['hash']}] n={b['n']}: accuracy {b['accuracy']}, macro-F1 {b['macro_f1']}")
            print(f"  latency p50 {record['latency']['p50_ms']} ms, p95 {record['latency']['p95_ms']} ms")
    finally:
        if conn is not None:
            conn.close()
    if not sets:
        print("no benchmark sets found (data/candidates.labelled.jsonl, gold.confirmed.jsonl, --corpus)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
