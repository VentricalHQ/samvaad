import json

import pytest

from voice_agent.train import benchmarks, registry, run
from voice_agent.train.classifier import IntentClassifier

ROWS = [("bahut mehenga hai", "price"), ("budget nahi hai", "price"), ("baad mein sochenge", "think_later"), ("kal bata dunga", "think_later"),
        ("haan ji", "answer"), ("theek hai", "answer")] * 4


def model():
    return IntentClassifier().fit([t for t, _ in ROWS], [y for _, y in ROWS])


def labelled(rows):
    return [{"text": t, "label": y} for t, y in rows]


def test_content_hash_ignores_order_and_case_and_changes_with_content():
    a = benchmarks.content_hash(labelled([("Haan Ji", "answer"), ("mehenga", "price")]))
    assert a == benchmarks.content_hash(labelled([("mehenga", "price"), ("haan ji", "answer")]))
    assert a != benchmarks.content_hash(labelled([("haan ji", "answer"), ("mehenga", "think_later")]))


def test_benchmark_sets_read_the_frozen_files(tmp_path):
    (tmp_path / "candidates.labelled.jsonl").write_text("\n".join(json.dumps(r) for r in [
        {"text": "haan ji", "label": "answer"}, {"text": "unlabelled", "label": ""}, {"text": "mehenga", "label": "price"}]))
    sets = benchmarks.benchmark_sets(tmp_path, corpus_test=[{"text": "kal", "label": "answer"}])
    assert set(sets) == {"real_bot_calls", "corpus_test"} and sets["real_bot_calls"]["n"] == 2
    assert benchmarks.frozen_texts(sets) == {"haan ji", "mehenga", "kal"}


def test_evaluate_gives_accuracy_macro_f1_and_per_class():
    result = registry.evaluate(model(), labelled([("bahut mehenga", "price"), ("haan ji", "answer"), ("baad mein", "think_later")]))
    assert result["n"] == 3 and 0 <= result["accuracy"] <= 1 and result["macro_f1"] is not None
    assert set(result["per_class"]["price"]) == {"precision", "recall", "f1", "support"}


def test_latency_has_p50_and_p95():
    lat = registry.measure_latency(model(), ["haan ji", "mehenga"], n=60)
    assert 0 < lat["p50_ms"] <= lat["p95_ms"] and lat["n"] == 50


def test_save_version_numbers_files_and_puts_the_version_in_the_model(tmp_path):
    first = registry.save_version(model(), {"status": "trained", "note": "a"}, tmp_path)
    second = registry.save_version(model(), {"status": "trained"}, tmp_path)
    assert (first, second) == ("1.0.0", "1.1.0")  # no data hash recorded: the data counts as changed
    assert (tmp_path / "intent-1.1.0.joblib").exists() and json.loads((tmp_path / "intent-1.0.0.json").read_text())["note"] == "a"
    assert IntentClassifier.load(tmp_path / "intent-1.1.0.joblib").timed_predict("mehenga")["model_version"] == "1.1.0"
    runs_ = json.loads((tmp_path / "registry.json").read_text())["runs"]
    assert set(runs_) == {"1.0.0", "1.1.0"} and runs_["1.1.0"]["parent"] == "1.0.0" and runs_["1.1.0"]["bump"] == "minor"
    assert runs_["1.1.0"]["contract"]["classes"] == ["answer", "price", "think_later"] and runs_["1.1.0"]["bump_reason"]


def contract(classes, groups=()):
    return {"classes": sorted(classes), "groups": sorted(groups)}


def parent(version="1.2.3", classes=("a", "b"), groups=(), data_hash="h1"):
    return {"version": version, "contract": contract(classes, groups), "data": {"hash": data_hash}}


def test_bump_rules_major_minor_patch():
    assert registry.compute_version(None, contract("ab"), "h") == ("1.0.0", "initial", "first model")
    assert registry.compute_version(parent(), contract("abc"), "h1")[:2] == ("2.0.0", "major")  # a class added
    assert registry.compute_version(parent(), contract("a"), "h1")[:2] == ("2.0.0", "major")  # a class removed (or renamed)
    assert registry.compute_version(parent(), contract("ab", ["prev"]), "h1")[:2] == ("1.3.0", "minor")  # an optional group added
    assert registry.compute_version(parent(groups=["prev"]), contract("ab"), "h1")[:2] == ("1.3.0", "minor")  # ... or removed
    assert registry.compute_version(parent(), contract("ab"), "h2")[:2] == ("1.3.0", "minor")  # more data
    assert registry.compute_version(parent(), contract("ab"), "h1") == ("1.2.4", "patch", "same data and contract")
    assert registry.compute_version(parent(), contract("abc", ["prev"]), "h2")[:2] == ("2.0.0", "major")  # the biggest change wins


def test_a_wrong_manual_version_is_refused_and_the_right_one_accepted(tmp_path):
    registry.save_version(model(), {"data": {"hash": "h1"}}, tmp_path)
    with pytest.raises(ValueError, match="patch bump.*1.0.1"):
        registry.save_version(model(), {"data": {"hash": "h1"}}, tmp_path, version="2.0.0")
    assert registry.save_version(model(), {"data": {"hash": "h1"}}, tmp_path, version="1.0.1") == "1.0.1"
    with pytest.raises(ValueError, match="already exists"):
        registry.save_version(model(), {"data": {"hash": "h1"}}, tmp_path, parent="1.0.0")  # 1.0.1 is taken: derive from the highest instead


def test_aliases_resolve_to_semantic_versions():
    runs_ = {"1.2.0": {"version": "1.2.0", "aliases": ["v9"]}}
    assert registry.resolve("1.2.0", runs_) == "1.2.0" and registry.resolve("v9", runs_) == "1.2.0"
    assert registry.resolve("v3", runs_) == "1.2.0"  # the history alias
    with pytest.raises(KeyError):
        registry.resolve("v8", runs_)


def test_promote_copies_the_model_and_moves_the_pointer(tmp_path, capsys):
    registry.save_version(model(), {}, tmp_path)
    registry.save_version(model(), {}, tmp_path)
    registry.promote("1.0.0", tmp_path)
    assert IntentClassifier.load(tmp_path / "intent-current.joblib").meta["version"] == "1.0.0"
    assert registry.runs(tmp_path)[1] == "1.0.0"
    registry.promote("v2", tmp_path)  # the old name of 1.1.0
    assert registry.runs(tmp_path)[1] == "1.1.0"
    with pytest.raises(SystemExit):
        registry.promote("v9", tmp_path)


def record(version, f1, h="aaa"):
    return {"version": version, "created_at": "2026-11-27T00:00:00", "git_commit": "abc", "groups": [], "latency": {"p50_ms": 1, "p95_ms": 5},
            "benchmarks": {"real_bot_calls": {"hash": h, "n": 57, "accuracy": f1, "macro_f1": f1,
                                              "per_class": {"answer": {"f1": f1}, "price": {"f1": 0.5}}}}}


def test_list_show_and_compare(tmp_path, capsys):
    registry.register(record("1.0.0", 0.4), tmp_path)
    registry.register(record("1.1.0", 0.6), tmp_path)
    all_runs, current = registry.runs(tmp_path)
    text = registry.format_list(all_runs, current)
    assert "1.0.0" in text and "1.1.0" in text and "real_bot_calls=0.6/0.6" in text
    compared = registry.compare(all_runs["1.0.0"], all_runs["1.1.0"])
    assert "accuracy 0.4 -> 0.6" in compared and "answer +0.20" in compared
    assert "not comparable" in registry.compare(record("1.0.0", 0.4, "aaa"), record("1.1.0", 0.6, "bbb"))
    assert registry.main(["--dir", str(tmp_path), "show", "1.0.0"]) == 0 and registry.main(["--dir", str(tmp_path), "show", "v9"]) == 1


class FakeConn:
    def __init__(self):
        self.executed, self.rows = [], []

    def cursor(self):
        conn = self

        class C:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def execute(self, sql, params=None):
                conn.executed.append((sql, params))

            def fetchall(self):
                return conn.rows
        return C()

    def commit(self):
        pass


def test_the_database_is_used_when_there_is_one_and_the_json_file_otherwise(tmp_path):
    conn = FakeConn()
    registry.register(record("1.0.0", 0.4), tmp_path, conn)
    assert any("INSERT INTO model_runs" in sql for sql, _ in conn.executed)
    assert (tmp_path / "registry.json").exists()  # always written
    conn.rows = [("2.0.0", record("2.0.0", 0.9), True)]
    assert registry.runs(tmp_path, conn) == ({"2.0.0": record("2.0.0", 0.9)}, "2.0.0")
    assert "1.0.0" in registry.runs(tmp_path, None)[0]


def test_run_trains_registers_and_keeps_benchmarks_out_of_training(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setattr(registry, "get_conn", lambda url=None: None)
    train = tmp_path / "t.jsonl"
    train.write_text("\n".join(json.dumps({"text": t, "label": y, "status": "approved"}) for t, y in ROWS + [("held out phrase", "price")]))
    (tmp_path / "candidates.labelled.jsonl").write_text(json.dumps({"text": "held out phrase", "label": "price"}) + "\n")
    assert run.main(["--data", str(train), "--note", "test", "--promote"]) == 0
    out = capsys.readouterr().out
    assert "1 benchmark texts kept out" in out and "saved 1.0.0" in out and "real_bot_calls" in out
    rec = json.loads((tmp_path / "models" / "intent-1.0.0.json").read_text())
    assert rec["data"]["total_rows"] == len(ROWS) and rec["data"]["hash"]  # the benchmark phrase is not among them
    assert rec["benchmarks"]["real_bot_calls"]["n"] == 1 and rec["latency"]["p95_ms"] > 0 and rec["note"] == "test [custom]"
    assert all(s["name"] != "held out phrase" for s in rec["data"]["sources"])
    assert (tmp_path / "models" / "intent-current.joblib").exists()


def test_backfill_marks_unknowns(tmp_path):
    m = model()
    m.save(tmp_path / "models" / "aug.joblib")
    (tmp_path / "candidates.labelled.jsonl").write_text(json.dumps({"text": "haan ji", "label": "answer"}) + "\n")
    assert registry.backfill(tmp_path / "models", tmp_path) == ["1.0.0"]
    rec = registry.runs(tmp_path / "models")[0]["1.0.0"]
    assert rec["aliases"] == ["v1"] and rec["bump"] == "initial"
    assert rec["status"] == "backfilled" and rec["data"]["hash"] is None and "UNKNOWN" in rec["data"]["sources"] and rec["unknowns"]
    assert rec["benchmarks"]["real_bot_calls"]["n"] == 1


def test_ddl_mentions_the_table_and_a_single_current_row():
    assert "model_runs" in registry.MODEL_RUNS_DDL and "WHERE is_current" in registry.MODEL_RUNS_DDL


def test_manifest_has_one_row_per_example_and_diffs_by_source(tmp_path):
    old = [{"text": "mehenga", "label": "price", "source": "export.jsonl", "label_source": "seed"},
           {"text": "haan ji", "label": "answer", "source": "slot.jsonl", "label_source": "real"}]
    new = [old[0], {"text": "haan ji", "label": "hold", "source": "slot.jsonl", "label_source": "real"},  # relabelled: removed + added
           {"text": "kal", "label": "answer", "source": "corpus", "label_source": "llm"}]
    registry.write_manifest(old, tmp_path / "a.gz")
    rows = registry.read_manifest(tmp_path / "a.gz")
    assert len(rows) == 2 and rows[0]["text"] == "mehenga" and rows[0]["label_source"] == "seed" and len(rows[0]["id"]) == 12
    diff = registry.diff_manifests(rows, [{**r, "id": registry.row_id(r)} for r in new])
    assert diff == {"corpus": {"added": 1, "removed": 0, "kept": 0}, "export.jsonl": {"added": 0, "removed": 0, "kept": 1},
                    "slot.jsonl": {"added": 1, "removed": 1, "kept": 0}}


def test_run_writes_a_manifest_and_compare_shows_what_changed(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setattr(registry, "get_conn", lambda url=None: None)
    train = tmp_path / "t.jsonl"
    train.write_text("\n".join(json.dumps({"text": t, "label": y, "status": "approved", "source": "seed"}) for t, y in ROWS))
    assert run.main(["--data", str(train)]) == 0
    train.write_text(train.read_text() + "\n" + json.dumps({"text": "ek nayi baat", "label": "price", "status": "approved"}))
    assert run.main(["--data", str(train)]) == 0
    directory = tmp_path / "models"
    rows = registry.read_manifest(directory / "intent-1.0.0.manifest.jsonl.gz")
    assert len(rows) == len(ROWS) and {r["source"] for r in rows} == {"t.jsonl"}
    assert json.loads((directory / "intent-1.1.0.json").read_text())["files"]["manifest"] == "intent-1.1.0.manifest.jsonl.gz"
    all_runs, _ = registry.runs(directory)
    assert "t.jsonl: +1 -0" in registry.compare(all_runs["1.0.0"], all_runs["1.1.0"], directory)
    assert "cannot diff" in registry.compare(all_runs["1.0.0"], all_runs["1.1.0"], None)


def test_variants_register_one_version_each(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setattr(registry, "get_conn", lambda url=None: None)
    train = tmp_path / "t.jsonl"
    train.write_text("\n".join(json.dumps({"text": t, "label": y, "status": "approved"}) for t, y in ROWS))
    (tmp_path / "candidates.labelled.jsonl").write_text(json.dumps({"text": "haan ji", "label": "answer", "prev": "meter?"}) + "\n")
    assert run.main(["--data", str(train), "--variants"]) == 0
    runs = registry.runs(tmp_path / "models")[0]
    assert sorted(runs) == ["1.0.0-exp.1", "1.0.0-exp.2", "1.0.0-exp.3", "1.0.0-exp.4"]  # variants are experiments: no release number used
    assert all(runs[v]["groups"] == [] and runs[v]["kind"] == "experiment" for v in runs)
    assert registry.highest_release(runs) is None  # no training row has any context here, so no group could be learned


def test_migrate_renames_old_records_files_and_aliases(tmp_path):
    # three old-style versions: v1 and v2 are history; v4 is computed from its parent (a new class makes it a major version)
    base = ROWS
    for name, extra in (("v1", []), ("v2", []), ("v4", [("nayi baat", "hold")] * 6)):
        m = IntentClassifier().fit([t for t, _ in base + extra], [y for _, y in base + extra])
        m.meta["version"] = name
        m.save(tmp_path / f"intent-{name}.joblib")
        registry.register({"version": name, "created_at": "2026-11-26T00:00:00", "files": {"model": f"intent-{name}.joblib", "record": f"intent-{name}.json"}},
                          tmp_path)
    renamed = registry.migrate(tmp_path)
    assert renamed == {"v1": "1.0.0", "v2": "1.1.0", "v4": "2.0.0"}
    assert not (tmp_path / "intent-v1.joblib").exists() and (tmp_path / "intent-1.0.0.joblib").exists() and (tmp_path / "intent-2.0.0.json").exists()
    all_runs, _ = registry.runs(tmp_path)
    assert set(all_runs) == {"1.0.0", "1.1.0", "2.0.0"} and all_runs["2.0.0"]["aliases"] == ["v4"] and all_runs["2.0.0"]["parent"] == "1.1.0"
    assert "classes changed" in all_runs["2.0.0"]["bump_reason"] and registry.resolve("v4", all_runs) == "2.0.0"
    assert IntentClassifier.load(tmp_path / "intent-2.0.0.joblib").version == "2.0.0"
    assert registry.migrate(tmp_path) == {}  # idempotent


def test_semver_order_and_release_helpers():
    keys = sorted(["2.0.0", "2.0.0-exp.2", "1.2.0", "2.0.0-exp.1", "2.0.1"], key=registry.semver_key)
    assert keys == ["1.2.0", "2.0.0-exp.1", "2.0.0-exp.2", "2.0.0", "2.0.1"]
    assert registry.is_release("2.0.0") and not registry.is_release("2.0.0-exp.1") and registry.base_of("2.0.0-exp.3") == "2.0.0"


def test_experiments_use_no_release_number_and_promote_cuts_the_release(tmp_path):
    registry.save_version(model(), {"data": {"hash": "h1"}}, tmp_path)  # 1.0.0
    one = registry.save_version(model(), {"data": {"hash": "h2"}, "aliases": ["v5"]}, tmp_path, experiment=1)
    two = registry.save_version(model(), {"data": {"hash": "h2"}}, tmp_path, experiment=2, base="1.1.0")
    assert (one, two) == ("1.1.0-exp.1", "1.1.0-exp.2")
    all_runs, _ = registry.runs(tmp_path)
    assert registry.highest_release(all_runs)["version"] == "1.0.0"  # experiments do not move the parent
    assert "1.1.0" not in registry.format_list(all_runs, None) and "1.1.0-exp.1" in registry.format_list(all_runs, None, show_all=True)
    assert "2 experiments hidden" in registry.format_list(all_runs, None)
    registry.promote("1.1.0-exp.2", tmp_path)  # cuts 1.1.0 from the chosen experiment
    all_runs, current = registry.runs(tmp_path)
    assert current == "1.1.0" and all_runs["1.1.0"]["promoted_from"] == "1.1.0-exp.2" and all_runs["1.1.0"]["kind"] == "release"
    assert all_runs["1.1.0-exp.2"]["released_as"] == "1.1.0" and all_runs["1.1.0-exp.1"].get("released_as") is None  # the others stay as records
    assert IntentClassifier.load(tmp_path / "intent-1.1.0.joblib").version == "1.1.0"
    with pytest.raises(SystemExit, match="already exists"):
        registry.promote("1.1.0-exp.1", tmp_path)  # the release number is taken
    assert registry.save_version(model(), {"data": {"hash": "h2"}}, tmp_path) == "1.1.1"  # the next patch derives from the release


def test_model_families_have_their_own_versions_files_and_pointer(tmp_path):
    from voice_agent.train.chooser import ReplyChooser

    pairs = [{"call_id": f"c{i}", "turn_index": 1, "label": label, "summary": "turns=1", "prev_act": "ask_bill", "act": act, "worked": True}
             for i in range(20) for label, act in (("price", "rebuttal:price"), ("answer", "echo_ack"), ("question", "answer_question:visit_free"))]
    chooser = ReplyChooser().fit(pairs)
    registry.save_version(model(), {"data": {"hash": "h1"}}, tmp_path)  # intent 1.0.0
    version = registry.save_version(chooser, {"data": {"hash": "d1"}}, tmp_path, family="reply-chooser")
    assert version == "1.0.0"  # the families count their versions separately
    assert (tmp_path / "reply-chooser-1.0.0.joblib").exists() and (tmp_path / "registry-reply-chooser.json").exists() and (tmp_path / "intent-1.0.0.joblib").exists()
    record = registry.runs(tmp_path, None, "reply-chooser")[0]["1.0.0"]
    assert record["family"] == "reply-chooser" and record["contract"]["classes"] == chooser.classes and record["internal"] == {"acts": 3} and record["bump"] == "initial"
    assert set(registry.runs(tmp_path)[0]) == {"1.0.0"} and registry.runs(tmp_path)[0]["1.0.0"].get("family", "intent") == "intent"
    # a second chooser with the same data is a patch
    assert registry.save_version(chooser, {"data": {"hash": "d1"}}, tmp_path, family="reply-chooser") == "1.0.1"
    registry.promote("1.0.1", tmp_path, family="reply-chooser")
    assert registry.runs(tmp_path, None, "reply-chooser")[1] == "1.0.1" and (tmp_path / "reply-chooser-current.joblib").exists()
    assert registry.runs(tmp_path)[1] is None  # the intent pointer is untouched
    loaded = ReplyChooser.load(tmp_path / "reply-chooser-current.joblib")
    assert loaded.version == "1.0.1" and loaded.rank(["rebuttal_price", "ack_1"], "price")[0][0] == "rebuttal_price"


def test_family_rows_in_the_database_do_not_mix_and_use_a_prefixed_key(tmp_path):
    conn = FakeConn()
    rec_i = record("1.0.0", 0.5)
    rec_c = {**record("1.0.0", 0.5), "family": "reply-chooser"}
    registry.register(rec_c, tmp_path, conn)
    assert conn.executed[-1][1][0] == "reply-chooser:1.0.0"  # the key
    conn.rows = [("1.0.0", rec_i, True), ("reply-chooser:1.0.0", rec_c, False)]
    assert list(registry.runs(tmp_path, conn, "intent")[0]) == ["1.0.0"] and registry.runs(tmp_path, conn, "intent")[1] == "1.0.0"
    assert registry.runs(tmp_path, conn, "reply-chooser")[0]["1.0.0"]["family"] == "reply-chooser"


def test_languages_are_recorded_on_new_models_and_backfilled_on_old_ones(tmp_path):
    from voice_agent.train import lang

    d = tmp_path / "models"
    d.mkdir()
    m = model()
    assert m.meta["languages"]["supported"] == ["hi", "hi-Latn", "hi-en"] and m.meta["languages"]["partial"] == ["en"] and "mr" in m.meta["languages"]["unsupported"]
    (tmp_path / "candidates.labelled.jsonl").write_text("\n".join(json.dumps(r) for r in [
        {"text": "bahut mehenga hai", "label": "price"}, {"text": "haan ji", "label": "answer"}, {"text": "बहुत महंगा है", "label": "price"}]))
    from voice_agent.train.benchmarks import benchmark_sets

    sets = benchmark_sets(tmp_path)
    with_manifest = registry.save_version(m, {"data": {"hash": "h1"}, "benchmarks": {"real_bot_calls": {"hash": sets["real_bot_calls"]["hash"], "n": 3}}}, d,
                                          manifest=[{"text": t, "label": y, "source": "s"} for t, y in ROWS[:6]])
    without = registry.save_version(m, {"data": {"hash": "h2"}}, d)  # no manifest
    assert "languages" not in registry.runs(d)[0][with_manifest]  # old records have none yet
    assert registry.add_languages(d, tmp_path) == [with_manifest, without]
    all_runs, _ = registry.runs(d)
    rec = all_runs[with_manifest]
    assert rec["languages"]["supported"] == ["hi", "hi-Latn", "hi-en"] and rec["languages"]["training_rows"] == lang.language_counts([t for t, _ in ROWS[:6]])
    assert set(rec["benchmarks"]["real_bot_calls"]["by_language"]) == {"hi", "hi-Latn"}  # the frozen set is unchanged, so it is sliced
    assert all_runs[without]["languages"]["training_rows"] is None and "UNKNOWN" in all_runs[without]["languages"]["training_note"]
    assert registry.evaluate(m, labelled(ROWS[:6]))["by_language"]


def test_the_reply_chooser_gets_the_same_support_statement_without_row_counts(tmp_path):
    from voice_agent.train.chooser import ReplyChooser

    pairs = [{"call_id": f"c{i}", "turn_index": 1, "label": label, "summary": "", "prev_act": None, "act": act, "worked": True}
             for i in range(20) for label, act in (("price", "rebuttal:price"), ("answer", "echo_ack"))]
    registry.save_version(ReplyChooser().fit(pairs), {"data": {"hash": "d"}}, tmp_path, family="reply-chooser")
    registry.add_languages(tmp_path, tmp_path, family="reply-chooser")
    rec = registry.runs(tmp_path, None, "reply-chooser")[0]["1.0.0"]
    assert rec["languages"]["supported"] == ["hi", "hi-Latn", "hi-en"] and rec["languages"]["training_rows"] is None and "inherits" in rec["languages"]["training_note"]


# ---- lifecycle: experimental -> candidate -> stable -> deprecated

def bench(acc, recalls=None, h="aaa", n=57):
    per = {c: {"recall": r, "support": 10, "precision": 1, "f1": r} for c, r in (recalls or {"answer": 0.8, "price": 0.6}).items()}
    return {"real_bot_calls": {"hash": h, "n": n, "accuracy": acc, "macro_f1": acc, "per_class": per}}


def release(version, acc, p95=5.0, recalls=None, h="aaa", family=None):
    r = {"version": version, "kind": "release", "created_at": "2026-11-27T10:00:00", "benchmarks": bench(acc, recalls, h), "latency": {"p50_ms": 1, "p95_ms": p95},
         "contract": {"classes": ["a"], "groups": []}, "data": {"hash": version}}
    return r | ({"family": family} if family else {})


def test_status_defaults_and_display_text():
    assert registry.status_of("2.0.0-exp.1", {}) == "experimental" and registry.status_of("2.0.0", {}) == "candidate"
    assert registry.status_of("2.0.0", {"lifecycle": {"status": "stable"}}) == "stable"
    assert registry.display_text("2.0.0", {"lifecycle": {"status": "stable"}}, "2.0.0") == "Samvaad Samjho 2.0.0 · stable · current"
    assert registry.display_text("1.0.0", {"family": "reply-chooser"}, "2.0.0") == "Samvaad Chuno 1.0.0 · candidate"


def test_the_first_stable_is_checked_against_the_previous_release_and_older_stables_are_deprecated(tmp_path):
    registry.register(release("1.2.0", 0.68), tmp_path)
    registry.register(release("2.0.0", 0.75), tmp_path)
    ok, results = registry.stabilize("2.0.0", tmp_path)
    assert ok and {r["gate"] for r in results if r["waived"]} == {"d_live"}  # live agreement is waived: nothing to hold it to yet
    registry.register(release("2.1.0", 0.80), tmp_path)
    ok, _ = registry.stabilize("2.1.0", tmp_path)
    runs_ = registry.runs(tmp_path)[0]
    assert ok and registry.status_of("2.1.0", runs_["2.1.0"]) == "stable" and registry.status_of("2.0.0", runs_["2.0.0"]) == "deprecated"
    assert runs_["2.0.0"]["lifecycle"]["note"] == "superseded by 2.1.0" and runs_["2.1.0"]["lifecycle"]["gates"]


def test_stabilize_refuses_with_reasons(tmp_path):
    registry.register(release("1.0.0", 0.75, recalls={"answer": 0.9, "price": 0.7}), tmp_path)
    registry.set_status(tmp_path, "1.0.0", "stable", "test")
    registry.register(release("1.1.0", 0.70, p95=40.0, recalls={"answer": 0.9, "price": 0.5}), tmp_path)  # worse, slow, and price recall -20 points
    ok, results = registry.stabilize("1.1.0", tmp_path)
    failed = {r["gate"]: r["detail"] for r in results if not r["ok"]}
    assert not ok and set(failed) == {"a_benchmarks:real_bot_calls", "b_recall:real_bot_calls", "c_latency"}
    assert "0.7 vs 0.75" in failed["a_benchmarks:real_bot_calls"] and "price 0.70->0.50" in failed["b_recall:real_bot_calls"] and "40.0" in failed["c_latency"]
    assert registry.status_of("1.1.0", registry.runs(tmp_path)[0]["1.1.0"]) == "candidate"  # unchanged
    assert registry.status_of("1.0.0", registry.runs(tmp_path)[0]["1.0.0"]) == "stable"


def test_a_changed_benchmark_is_not_comparable_and_small_classes_are_ignored(tmp_path):
    registry.register(release("1.0.0", 0.7), tmp_path)
    registry.register(release("1.1.0", 0.9, h="changed"), tmp_path)
    ok, results = registry.stabilize("1.1.0", tmp_path)
    assert not ok and any("not comparable" in r["detail"] for r in results if not r["ok"])
    other = tmp_path / "b"
    registry.register({**release("1.0.0", 0.7), "benchmarks": {"real_bot_calls": {**bench(0.7)["real_bot_calls"], "per_class": {"answer": {"recall": 0.9, "support": 3}}}}}, other)
    registry.register({**release("1.1.0", 0.9), "benchmarks": bench(0.9, {"answer": 0.1})}, other)
    assert registry.stabilize("1.1.0", other)[0]  # a class with only 3 rows may drop; accuracy is up


def test_live_agreement_gate_holds_a_candidate_to_the_stable_once_there_is_live_data(tmp_path):
    d = tmp_path / "models"
    runs_file = tmp_path / "learning" / "runs.jsonl"
    runs_file.parent.mkdir()
    def calls(version, n_calls, agree_each):
        return "".join(json.dumps({"shadow": {"by_version": {version: {"n": 10, "agree": agree_each, "pct": agree_each * 10}}}}) + "\n" for _ in range(n_calls))
    registry.register(release("1.0.0", 0.7), d)
    registry.set_status(d, "1.0.0", "stable", "test")
    registry.register(release("1.1.0", 0.8), d)
    assert registry.live_agreement(tmp_path, "1.0.0") == {"calls": 0, "n": 0, "agree": 0, "pct": None}
    runs_file.write_text(calls("1.0.0", 25, 8))  # the stable has 25 live calls at 80%
    ok, results = registry.stabilize("1.1.0", d, data_dir=tmp_path)
    assert not ok and "need 20" in next(r["detail"] for r in results if r["gate"] == "d_live")  # the candidate has no live data
    runs_file.write_text(calls("1.0.0", 25, 8) + calls("1.1.0", 22, 6))
    assert not registry.stabilize("1.1.0", d, data_dir=tmp_path)[0]  # 60% < 80%
    runs_file.write_text(calls("1.0.0", 25, 8) + calls("1.1.0", 22, 9))
    assert registry.stabilize("1.1.0", d, data_dir=tmp_path)[0]


def test_experiments_cannot_be_given_a_status_and_the_cli_works(tmp_path, capsys):
    registry.register({**release("1.0.0", 0.7), "kind": "experiment", "version": "1.0.0-exp.1"}, tmp_path)
    with pytest.raises(ValueError):
        registry.set_status(tmp_path, "1.0.0-exp.1", "stable", "x")
    registry.register(release("1.0.0", 0.7), tmp_path)
    assert registry.main(["--dir", str(tmp_path), "set-status", "1.0.0", "deprecated", "--note", "history"]) == 0
    assert registry.main(["--dir", str(tmp_path), "stabilize", "1.0.0"]) == 0  # (a first stable: nothing to compare with)
    out = capsys.readouterr().out
    assert "deprecated" in out and "stable" in out
    assert registry.main(["--dir", str(tmp_path), "list"]) == 0 and "stable" in capsys.readouterr().out


# ---- what's new: changelogs

def test_a_release_changelog_has_data_labels_features_and_metric_deltas(tmp_path):
    from voice_agent.train import changelog as cl

    old = {**release("1.0.0", 0.684), "files": {"manifest": "m1.gz"}, "contract": {"classes": ["a", "b"], "groups": []}, "data": {"hash": "x", "total_rows": 2}}
    new = {**release("1.1.0", 0.754), "files": {"manifest": "m2.gz"}, "contract": {"classes": ["a", "b", "c"], "groups": ["prev"]}, "data": {"hash": "y", "total_rows": 3}}
    registry.write_manifest([{"text": "mehenga", "label": "price", "source": "export"}, {"text": "haan", "label": "answer", "source": "slots"}], tmp_path / "m1.gz")
    registry.write_manifest([{"text": "mehenga", "label": "price", "source": "export"}, {"text": "kal", "label": "answer", "source": "corpus"}, {"text": "haan", "label": "answer", "source": "slots"}],
                            tmp_path / "m2.gz")
    log = cl.release_changelog(new, old, tmp_path, note="because", fixes=["a bug"])
    assert log["parent"] == "1.0.0" and log["data"]["added"] == 1 and log["data"]["by_source"] == {"corpus": {"added": 1, "removed": 0, "kept": 0}}
    assert log["labels"] == {"added": ["c"], "removed": []} and log["features"] == ["uses the context group 'prev'"] and log["fixes"] == ["a bug"] and log["notes"] == "because"
    assert log["metrics"]["real_bot_calls"]["text"] == "57 real bot turns: 68.4% -> 75.4%" and log["metrics"]["real_bot_calls"]["delta"] == 0.07
    assert "+1/-0 rows" in log["summary"] and "labels changed" in log["summary"]
    first = cl.release_changelog(old, None)
    assert first["parent"] is None and "first version" in first["summary"] and first["metrics"] == {}


def test_a_changed_benchmark_is_listed_but_not_compared():
    from voice_agent.train import changelog as cl

    a, b = release("1.0.0", 0.7, h="one"), release("1.1.0", 0.8, h="two")
    m = cl.metric_deltas(b, a)["real_bot_calls"]
    assert m["delta"] is None and "not compared" in m["text"]


def test_runs_write_changelogs_and_experiments_carry_a_hypothesis_and_a_verdict(tmp_path):
    base = release("1.0.0", 0.70)
    registry.register(base, tmp_path)
    one = registry.save_version(model(), {"data": {"hash": "h1"}, "experiment": {"hypothesis": "is text enough?", "variant": "text only"},
                                          "benchmarks": bench(0.70)}, tmp_path, experiment=1, base="1.1.0")
    two = registry.save_version(model(), {"data": {"hash": "h1"}, "experiment": {"hypothesis": "does context help?", "variant": "adds the previous line"},
                                          "benchmarks": bench(0.75)}, tmp_path, experiment=2, base="1.1.0")
    runs_ = registry.runs(tmp_path)[0]
    exp2 = runs_[two]["changelog"]
    assert exp2["hypothesis"] == "does context help?" and exp2["variant"] == "adds the previous line" and exp2["verdict"] == "pending"
    assert exp2["result"]["baseline"] == one and exp2["result"]["metrics"]["real_bot_calls"]["text"] == "57 real bot turns: 70.0% -> 75.0%"
    assert runs_[one]["changelog"]["result"]["baseline"] is None and "baseline" in runs_[one]["changelog"]["result"]["text"]
    registry.promote(two, tmp_path)  # cuts 1.1.0 from the second; the other experiment is discarded
    runs_ = registry.runs(tmp_path)[0]
    assert runs_[two]["changelog"]["verdict"] == "promoted" and runs_[one]["changelog"]["verdict"] == "discarded"
    cut = runs_["1.1.0"]["changelog"]
    assert cut["parent"] == "1.0.0" and cut["experiment"]["from"] == two and cut["experiment"]["hypothesis"] == "does context help?"
    assert cut["metrics"]["real_bot_calls"]["text"] == "57 real bot turns: 70.0% -> 75.0%"


def test_the_history_backfill_writes_plain_language_and_marks_unknowns(tmp_path):
    from voice_agent.train import history

    registry.register({**release("1.0.0", 0.37), "parent": None}, tmp_path)
    registry.register({**release("1.1.0", 0.65), "parent": "1.0.0"}, tmp_path)
    registry.register({**release("3.0.0", 0.9), "parent": "1.1.0"}, tmp_path)
    assert history.backfill_changelogs(tmp_path) == ["intent:1.0.0", "intent:1.1.0", "intent:3.0.0"]
    runs_ = registry.runs(tmp_path)[0]
    assert "slot-answer" in runs_["1.1.0"]["changelog"]["summary"] and history.NO_MANIFEST in runs_["1.1.0"]["changelog"]["unknowns"]
    assert runs_["1.1.0"]["changelog"]["metrics"]["real_bot_calls"]["text"] == "57 real bot turns: 37.0% -> 65.0%"
    assert "no hand-written history" in runs_["3.0.0"]["changelog"]["unknowns"][0]


def test_more_internal_acts_do_not_change_the_choosers_contract_with_the_app(tmp_path):
    from voice_agent.train import changelog as cl
    from voice_agent.train.chooser import ReplyChooser

    def pairs(acts):
        return [{"call_id": f"c{i}", "turn_index": 1, "label": f"l{j}", "summary": "", "prev_act": None, "act": act, "worked": True}
                for i in range(12) for j, act in enumerate(acts)]
    small = ReplyChooser().fit(pairs(["rebuttal:price", "echo_ack"]))
    big = ReplyChooser().fit(pairs(["rebuttal:price", "echo_ack", "ask_bill", "close"]))
    assert small.classes == big.classes and small.internal == {"acts": 2} and big.internal == {"acts": 4}
    registry.save_version(small, {"data": {"hash": "d1"}}, tmp_path, family="reply-chooser")
    version = registry.save_version(big, {"data": {"hash": "d2"}}, tmp_path, family="reply-chooser")
    assert version == "1.1.0"  # more data, app contract unchanged: minor, not major
    rec = registry.runs(tmp_path, None, "reply-chooser")[0]["1.1.0"]
    assert rec["bump"] == "minor" and rec["internal"] == {"acts": 4} and "internal act set 2 -> 4" in " ".join(rec["changelog"]["features"])
    assert rec["changelog"]["labels"] == {"added": [], "removed": []}


def test_rename_version_works_for_the_reply_chooser_family(tmp_path):
    from voice_agent.train.chooser import ReplyChooser

    pairs = [{"call_id": f"c{i}", "turn_index": 1, "label": f"l{j}", "summary": "", "prev_act": None, "act": a, "worked": True}
             for i in range(12) for j, a in enumerate(["rebuttal:price", "echo_ack"])]
    registry.save_version(ReplyChooser().fit(pairs), {"data": {"hash": "d1"}}, tmp_path, experiment=1, family="reply-chooser")
    old = next(iter(registry.runs(tmp_path, None, "reply-chooser")[0]))
    registry.rename_version(tmp_path, old, "1.1.0-exp.1", None, {"bump": "minor"}, family="reply-chooser")
    runs_ = registry.runs(tmp_path, None, "reply-chooser")[0]
    assert list(runs_) == ["1.1.0-exp.1"] and runs_["1.1.0-exp.1"]["bump"] == "minor" and (tmp_path / "reply-chooser-1.1.0-exp.1.joblib").exists()
    assert not (tmp_path / f"reply-chooser-{old}.joblib").exists() and ReplyChooser.load(tmp_path / "reply-chooser-1.1.0-exp.1.joblib").version == "1.1.0-exp.1"


def test_accuracy_is_split_by_call_quality_when_rows_carry_it():
    m = model()
    rows = [{"text": "bahut mehenga hai", "label": "price", "quality": "good"}, {"text": "haan ji", "label": "price", "quality": "bad"},
            {"text": "budget nahi hai", "label": "price", "quality": "good"}, {"text": "theek hai", "label": "answer"}]
    split = registry.evaluate(m, rows)["by_quality"]
    assert set(split) == {"good", "bad", "original"} and split["good"]["n"] == 2 and split["good"]["accuracy"] == 1.0 and split["bad"]["accuracy"] == 0.0
    assert "by_quality" not in registry.evaluate(m, [{"text": "haan", "label": "answer"}])  # rows without the tag: no split


def test_a_single_variant_can_be_an_experiment_and_later_runs_continue_the_numbering(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setattr(registry, "get_conn", lambda url=None: None)
    train = tmp_path / "t.jsonl"
    train.write_text("\n".join(json.dumps({"text": t, "label": y, "status": "approved"}) for t, y in ROWS))
    assert run.main(["--data", str(train)]) == 0  # 1.0.0
    train.write_text(train.read_text() + "\n" + json.dumps({"text": "ek nayi baat", "label": "price", "status": "approved"}))
    assert run.main(["--data", str(train), "--experiment", "--hypothesis", "does more data help?"]) == 0
    assert run.main(["--data", str(train), "--experiment", "--hypothesis", "again"]) == 0
    runs_ = registry.runs(tmp_path / "models")[0]
    assert sorted(runs_, key=registry.semver_key) == ["1.0.0", "1.1.0-exp.1", "1.1.0-exp.2"]  # no release number used; the numbering continues
    assert runs_["1.1.0-exp.1"]["changelog"]["hypothesis"] == "does more data help?" and runs_["1.1.0-exp.2"]["kind"] == "experiment"
    assert registry.highest_release(runs_)["version"] == "1.0.0"
