import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from voice_agent.app.models import create_router
from voice_agent.train import registry


@pytest.fixture(autouse=True)
def _no_database(monkeypatch):
    """These tests never touch a real Postgres, even when the developer's .env or shell has DATABASE_URL."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(registry, "get_conn", lambda url=None: None)


def rec(version, kind="release", acc=0.6, h="abc", **extra):
    return {"version": version, "kind": kind, "created_at": "2026-11-27T10:00:00", "bump": "minor", "bump_reason": "training data changed", "note": "n",
            "git_commit": "abc123", "groups": [], "contract": {"classes": ["answer", "price"], "groups": []}, "latency": {"p50_ms": 1.0, "p95_ms": 5.0},
            "data": {"total_rows": 10, "hash": "d1", "sources": [{"name": "a.jsonl", "rows": 10, "hash": "x"}]},
            "benchmarks": {"real_bot_calls": {"hash": h, "n": 57, "accuracy": acc, "macro_f1": acc / 2,
                                              "per_class": {"answer": {"f1": acc, "precision": 1, "recall": 1, "support": 5}}}}, **extra}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    d = tmp_path / "models"
    d.mkdir()
    registry._write(d, {"current": "1.1.0", "runs": {"1.0.0": rec("1.0.0", acc=0.4, aliases=["v1"]), "1.1.0": rec("1.1.0", acc=0.6),
                                                    "2.0.0-exp.1": rec("2.0.0-exp.1", "experiment", 0.7, released_as=None)}})
    app = FastAPI()
    app.include_router(create_router(tmp_path))
    return TestClient(app)


def test_list_shows_releases_newest_first_and_hides_experiments(client):
    body = client.get("/api/models", params={"view": "components"}).json()
    assert [m["version"] for m in body["models"]] == ["1.1.0", "1.0.0"] and body["current"] == "1.1.0" and body["source"] == "file"
    assert body["experiments_hidden"] == 1
    m = body["models"][0]
    assert m["is_current"] and m["bump"] == "minor" and m["bump_reason"] and m["latency"] == {"p50_ms": 1.0, "p95_ms": 5.0}
    assert m["benchmarks"]["real_bot_calls"] == {"accuracy": 0.6, "macro_f1": 0.3, "n": 57, "hash": "abc", "by_language": None} and m["data"]["sources"] == [{"name": "a.jsonl", "rows": 10}]
    assert "per_class" not in json.dumps(m)  # the list stays small
    assert [m["version"] for m in client.get("/api/models", params={"view": "components", "all": 1}).json()["models"]] == ["2.0.0-exp.1", "1.1.0", "1.0.0"]


def test_one_version_has_the_full_record_and_accepts_an_old_name(client):
    body = client.get("/api/models/v1").json()
    assert body["version"] == "1.0.0" and body["record"]["benchmarks"]["real_bot_calls"]["per_class"]["answer"]["f1"] == 0.4
    assert client.get("/api/models/9.9.9").status_code == 404


def test_compare_gives_deltas_per_class_and_flags_a_changed_benchmark(client, tmp_path):
    body = client.get("/api/models/compare", params={"a": "1.0.0", "b": "1.1.0"}).json()
    bench = body["benchmarks"]["real_bot_calls"]
    assert bench["comparable"] and bench["delta"]["accuracy"] == 0.2 and bench["per_class_f1_delta"]["answer"] == 0.2
    assert body["data_diff"] is None and "manifests" in body["data_diff_note"]
    d = tmp_path / "models"
    runs_ = registry._read(d)
    runs_["runs"]["1.1.0"]["benchmarks"]["real_bot_calls"]["hash"] = "other"
    registry._write(d, runs_)
    changed = client.get("/api/models/compare", params={"a": "1.0.0", "b": "1.1.0"}).json()["benchmarks"]["real_bot_calls"]
    assert changed["comparable"] is False and "delta" not in changed and "changed" in changed["reason"]
    assert client.get("/api/models/compare", params={"a": "1.0.0", "b": "nope"}).status_code == 404


def test_compare_includes_the_data_diff_when_both_manifests_exist(client, tmp_path):
    d = tmp_path / "models"
    registry.write_manifest([{"text": "mehenga", "label": "price", "source": "a.jsonl"}], d / "m1.gz")
    registry.write_manifest([{"text": "mehenga", "label": "price", "source": "a.jsonl"}, {"text": "kal", "label": "answer", "source": "b.jsonl"}], d / "m2.gz")
    state = registry._read(d)
    state["runs"]["1.0.0"]["files"], state["runs"]["1.1.0"]["files"] = {"manifest": "m1.gz"}, {"manifest": "m2.gz"}
    registry._write(d, state)
    diff = client.get("/api/models/compare", params={"a": "1.0.0", "b": "1.1.0"}).json()["data_diff"]
    assert diff == {"a.jsonl": {"added": 0, "removed": 0, "kept": 1}, "b.jsonl": {"added": 1, "removed": 0, "kept": 0}}


def test_an_empty_registry_is_an_empty_list(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    app = FastAPI()
    app.include_router(create_router(tmp_path))
    assert TestClient(app).get("/api/models").json()["models"] == []


def test_options_list_the_releases_whose_files_are_here(tmp_path, monkeypatch):
    from voice_agent.train.classifier import IntentClassifier

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("SHADOW_MODEL", raising=False)
    d = tmp_path / "models"
    d.mkdir()
    model = IntentClassifier().fit(["mehenga", "haan"] * 4, ["price", "answer"] * 4)
    for v in ("1.2.0", "2.0.0", "2.0.0-exp.1"):
        model.meta["version"] = v
        model.save(d / f"intent-{v}.joblib")
    registry._write(d, {"current": "2.0.0", "runs": {}})
    app = FastAPI()
    app.include_router(create_router(tmp_path))
    assert TestClient(app).get("/api/models/options").json() == {
        "models": [{"version": "2.0.0", "is_current": True, "status": "candidate"}, {"version": "1.2.0", "is_current": False, "status": "candidate"}], "default_model": "2.0.0"}


def test_call_options_provider_and_check(tmp_path, monkeypatch):
    from voice_agent.app.models import call_options_provider
    from voice_agent.train.classifier import IntentClassifier

    monkeypatch.delenv("SHADOW_MODEL", raising=False)
    d = tmp_path / "models"
    d.mkdir()
    model = IntentClassifier().fit(["mehenga", "haan"] * 4, ["price", "answer"] * 4)
    for v in ("1.2.0", "2.0.0"):
        model.meta["version"] = v
        model.save(d / f"intent-{v}.joblib")
    registry._write(d, {"current": "2.0.0", "runs": {}})
    provider, check = call_options_provider(tmp_path)
    assert provider()["default_model"] == "2.0.0" and [m["version"] for m in provider()["models"]] == ["2.0.0", "1.2.0"]
    assert check({}) is None and check({"model_version": "1.2.0"}) is None and check({"model_version": "v3"}) is None  # v3 is 1.2.0
    assert check({"model_version": "9.9.9"}) == "unknown model 9.9.9"


def test_the_model_selector_joins_the_shared_call_options(tmp_path, monkeypatch):
    from voice_agent.app.models import call_options_provider
    from voice_agent.call_options import CallOptions
    from voice_agent.train.classifier import IntentClassifier

    monkeypatch.delenv("SHADOW_MODEL", raising=False)
    d = tmp_path / "models"
    d.mkdir()
    model = IntentClassifier().fit(["mehenga", "haan"] * 4, ["price", "answer"] * 4)
    model.meta["version"] = "2.0.0"
    model.save(d / "intent-2.0.0.joblib")
    registry._write(d, {"current": "2.0.0", "runs": {}})
    options = CallOptions()
    options.add(*call_options_provider(tmp_path))
    assert options.as_dict()["models"] == [{"version": "2.0.0", "is_current": True, "status": "candidate"}] and options.as_dict()["default_model"] == "2.0.0"
    assert options.problem({"model_version": "9.9.9"}) == "unknown model 9.9.9" and options.problem({"model_version": "2.0.0"}) is None


def test_the_reply_chooser_family_is_served_beside_the_intent_models(client, tmp_path):
    d = tmp_path / "models"
    registry._write(d, {"current": "1.0.0", "runs": {"1.0.0": {**rec("1.0.0"), "family": "reply-chooser"}}}, "reply-chooser")
    assert client.get("/api/models", params={"family": "reply-chooser"}).json()["models"][0]["family"] == "reply-chooser"
    assert [m["version"] for m in client.get("/api/models", params={"view": "components"}).json()["models"]] == ["1.1.0", "1.0.0"]  # the default is still the intent family
    families = {f["family"]: f for f in client.get("/api/models/families").json()["families"]}
    assert families["reply-chooser"]["models"] == 1 and families["reply-chooser"]["current"] == "1.0.0" and families["intent"]["models"] == 3
    assert client.get("/api/models/1.0.0", params={"family": "reply-chooser"}).json()["family"] == "reply-chooser"
    assert client.get("/api/models", params={"family": "nope"}).status_code == 404


def test_a_models_languages_and_per_language_accuracy_are_served(client, tmp_path):
    d = tmp_path / "models"
    state = registry._read(d)
    state["runs"]["1.1.0"]["languages"] = {"supported": ["hi", "hi-Latn", "hi-en"], "partial": ["en"], "unsupported": ["mr", "other"], "training_rows": {"hi": 3}}
    state["runs"]["1.1.0"]["benchmarks"]["real_bot_calls"]["by_language"] = {"hi-Latn": {"n": 40, "accuracy": 0.7}}
    registry._write(d, state)
    body = client.get("/api/models", params={"view": "components"}).json()["models"][0]
    assert body["languages"]["supported"] == ["hi", "hi-Latn", "hi-en"] and body["languages"]["unsupported"] == ["mr", "other"]
    assert body["benchmarks"]["real_bot_calls"]["by_language"] == {"hi-Latn": {"n": 40, "accuracy": 0.7}}


def test_family_display_names_and_newest_first_order(client, tmp_path):
    body = client.get("/api/models", params={"view": "components"}).json()
    assert body["family_name"] == "Samvaad Samjho" and body["models"][0]["family_name"] == "Samvaad Samjho"
    families = {f["family"]: f["name"] for f in client.get("/api/models/families").json()["families"]}
    assert families == {"intent": "Samvaad Samjho", "reply-chooser": "Samvaad Chuno", "reply-writer": "Samvaad Likho", "suno": "Samvaad Suno"}
    d = tmp_path / "models"
    registry._write(d, {"current": None, "runs": {"1.0.0": {**rec("1.0.0"), "family": "reply-chooser"}}}, "reply-chooser")
    chooser = client.get("/api/models", params={"family": "reply-chooser"}).json()
    assert chooser["family_name"] == "Samvaad Chuno" and chooser["models"][0]["family_name"] == "Samvaad Chuno"
    versions = [m["version"] for m in client.get("/api/models", params={"view": "components", "all": 1}).json()["models"]]
    assert versions == sorted(versions, key=registry.semver_key, reverse=True)  # semver, newest first (an experiment sorts before its release)


def test_status_and_display_text_are_served_and_the_selector_lists_stable_first(client, tmp_path):
    from voice_agent.app.models import call_options_provider
    from voice_agent.train.classifier import IntentClassifier

    d = tmp_path / "models"
    state = registry._read(d)
    state["runs"]["1.0.0"]["lifecycle"] = {"status": "deprecated", "note": "superseded by 1.1.0"}
    state["runs"]["1.1.0"]["lifecycle"] = {"status": "stable", "since": "2026-11-27T10:00:00", "note": "passed the stable gates", "gates": [{"gate": "c_latency", "ok": True}]}
    registry._write(d, state)
    body = client.get("/api/models", params={"view": "components", "all": 1}).json()["models"]
    by = {m["version"]: m for m in body}
    assert by["1.1.0"]["status"] == "stable" and by["1.1.0"]["display"] == "Samvaad Samjho 1.1.0 · stable · current" and by["1.1.0"]["gates"]
    assert by["1.0.0"]["status"] == "deprecated" and by["2.0.0-exp.1"]["status"] == "experimental" and by["1.1.0"]["origin"] is None
    model = IntentClassifier().fit(["mehenga", "haan"] * 4, ["price", "answer"] * 4)
    for v in ("1.0.0", "1.1.0", "1.2.0"):
        model.meta["version"] = v
        model.save(d / f"intent-{v}.joblib")
    state["runs"]["1.2.0"] = {"version": "1.2.0"}  # a candidate (no lifecycle yet)
    registry._write(d, state)
    options = call_options_provider(tmp_path)[0]()
    assert [(m["version"], m["status"]) for m in options["models"]] == [("1.1.0", "stable"), ("1.2.0", "candidate"), ("1.0.0", "deprecated")]  # stable first


# ---- Samvaad bundles are the default view

@pytest.fixture
def bundled(tmp_path, monkeypatch):
    from voice_agent.train import bundle
    from voice_agent.train.chooser import ReplyChooser
    from voice_agent.train.classifier import IntentClassifier

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("SHADOW_MODEL", raising=False)
    d = tmp_path / "models"
    d.mkdir()
    model = IntentClassifier().fit(["mehenga", "haan"] * 4, ["price", "answer"] * 4)
    pairs = [{"call_id": f"c{i}", "turn_index": 1, "label": l, "summary": "", "prev_act": None, "act": a, "worked": True} for i in range(20) for l, a in (("price", "rebuttal:price"), ("answer", "echo_ack"))]
    for v in ("2.0.0", "2.1.0"):
        model.meta["version"] = v
        model.save(d / f"intent-{v}.joblib")
        registry.register({**rec(v), "lifecycle": {"status": "stable" if v == "2.0.0" else "candidate"}, "changelog": {"summary": f"intent {v}"}}, d)
    chooser = ReplyChooser().fit(pairs)
    chooser.meta["version"] = "1.0.0"
    chooser.save(d / "reply-chooser-1.0.0.joblib")
    registry.register({**rec("1.0.0"), "family": "reply-chooser", "lifecycle": {"status": "stable"}}, d)
    bundle.create_bundle(d, "2.0.0", "1.0.0", first_version="2.0.0")
    bundle.create_bundle(d, "2.1.0", "1.0.0", bump="minor")
    bundle.promote_bundle("2.0.0", d)
    app = FastAPI()
    app.include_router(create_router(tmp_path))
    return TestClient(app), tmp_path


def test_the_default_list_is_the_samvad_bundles_newest_first(bundled):
    c, _ = bundled
    body = c.get("/api/models").json()
    assert body["view"] == "bundles" and body["family_name"] == "Samvaad" and body["current"] == "2.0.0"
    assert [m["version"] for m in body["models"]] == ["2.1.0", "2.0.0"]
    current = body["models"][1]
    assert current["is_current"] and current["status"] == "stable" and current["display"] == "Samvaad 2.0.0 · stable · current"
    assert current["components"] == [{"family": "intent", "family_name": "Samvaad Samjho", "version": "2.0.0", "status": "stable"},
                                     {"family": "reply-chooser", "family_name": "Samvaad Chuno", "version": "1.0.0", "status": "stable"}]
    newest = body["models"][0]
    assert newest["status"] == "candidate" and newest["bump"] == "minor" and "Samvaad Samjho 2.0.0 -> 2.1.0" in newest["changelog"]["summary"]
    assert c.get("/api/models", params={"view": "components"}).json()["view"] == "components"


def test_a_bundle_detail_includes_each_components_full_record(bundled):
    c, _ = bundled
    body = c.get("/api/models/2.1.0").json()
    assert body["view"] == "bundles" and body["version"] == "2.1.0" and [p["version"] for p in body["components"]] == ["2.1.0", "1.0.0"]
    assert body["components"][0]["model"]["record"]["benchmarks"]["real_bot_calls"]["per_class"] is not None and body["components"][1]["model"]["family"] == "reply-chooser"
    assert c.get("/api/models/1.2.9").status_code == 404  # neither a bundle nor an intent version


def test_a_plain_intent_version_still_has_a_detail_page(bundled):
    c, _ = bundled
    assert c.get("/api/models/2.0.0", params={"view": "components"}).json()["family"] == "intent"


def test_the_call_selector_lists_bundles_with_their_components_stable_first(bundled):
    from voice_agent.app.models import call_options_provider

    _, tmp = bundled
    provider, check = call_options_provider(tmp)
    options = provider()
    assert options["default_model"] == "2.0.0"
    assert [(m["version"], m["status"], m["is_current"]) for m in options["models"]] == [("2.0.0", "stable", True), ("2.1.0", "candidate", False)]
    assert options["models"][0]["components"] == {"intent": "2.0.0", "reply-chooser": "1.0.0"}
    assert check({"model_version": "2.1.0"}) is None and check({"model_version": "9.9.9"}) == "unknown model 9.9.9"


def test_a_call_resolves_a_bundle_to_its_two_components(bundled, monkeypatch):
    from voice_agent.train import shadow

    _, tmp = bundled
    monkeypatch.setenv("SHADOW_MODEL", str(tmp / "models" / "intent-current.joblib"))
    monkeypatch.setenv("CHOOSER_MODEL", str(tmp / "models" / "reply-chooser-current.joblib"))
    assert shadow.resolve_call_models("2.1.0") == {"bundle": "2.1.0", "intent": "2.1.0", "chooser": "1.0.0", "writer": None, "suno": None}
    assert shadow.resolve_call_models(None) == {"bundle": "2.0.0", "intent": "2.0.0", "chooser": "1.0.0", "writer": None, "suno": None}  # the current bundle
    assert shadow.resolve_call_models("1.2.0") == {"bundle": None, "intent": "1.2.0", "chooser": None, "writer": None, "suno": None}  # a plain intent version, as before
    assert shadow.load_for_call("2.1.0").version == "2.1.0" and shadow.load_chooser_for_call("1.0.0").version == "1.0.0"
    assert shadow.load_chooser_for_call("9.9.9").version == "1.0.0"  # missing: the current one


def _saved_call(tmp_path, started, models, turns):
    from voice_agent.flow.record import CallRecord, Turn
    from voice_agent.store import CallStore

    record = CallRecord(call_id=f"c{started}", lead_name="x", started_at=float(started), models=models)
    for intent, shadow, chooser in turns:
        record.turns.append(Turn("customer", "t", 0.0, intent=intent, shadow=shadow, chooser=chooser))
    CallStore(tmp_path).save(record)


def test_live_agreement_groups_saved_calls_by_samvad_bundle_then_by_component(tmp_path):
    bundle = {"bundle": "2.1.0", "intent": "2.1.0", "chooser": "1.1.0"}
    _saved_call(tmp_path, 1000, bundle, [("answer", {"label": "answer", "model_version": "2.1.0"}, {"agree": True, "guess": False, "chooser_version": "1.1.0"}),
                                         ("price", {"label": "answer", "model_version": "2.1.0"}, {"agree": False, "guess": True, "chooser_version": "1.1.0"})])
    _saved_call(tmp_path, 2000, bundle, [("answer", {"label": "answer", "model_version": "2.1.0"}, None)])
    _saved_call(tmp_path, 3000, None, [("answer", {"label": "answer", "model_version": "v4"}, None)])  # an older call: no bundle, a legacy name
    _saved_call(tmp_path, 4000, None, [("answer", None, None)])  # no readings: ignored
    app = FastAPI()
    app.include_router(create_router(tmp_path))
    body = TestClient(app).get("/api/models/live-agreement").json()
    by = {v["version"]: v for v in body["versions"]}
    assert by["2.1.0"]["family"] == "samvad" and by["2.0.0"]["family"] == "intent"
    s = by["2.1.0"]
    assert s["calls"] == 2 and s["intent"] == {"n": 3, "agree": 2, "pct": 66.7}
    assert s["chooser"] == {"n": 2, "agree": 1, "pct": 50.0, "guessing": 1} and s["since"].startswith("1970-01-01T00:16:40")
    assert by["2.0.0"]["calls"] == 1 and by["2.0.0"]["chooser"] is None and by["2.0.0"]["intent"]["n"] == 1  # v4 is 2.0.0
    assert len(body["versions"]) == 2


def test_live_agreement_can_be_limited_to_one_script_version(tmp_path):
    from voice_agent.flow.record import CallRecord, Turn
    from voice_agent.store import CallStore

    for n, script in enumerate(("5.0.0", "5.0.0", "2.0.0")):
        record = CallRecord(call_id=f"s{n}", lead_name="x", started_at=1000.0 + n, models={"bundle": "2.1.0"}, script={"version": script})
        record.turns.append(Turn("customer", "t", 0.0, intent="answer", shadow={"label": "answer"}))
        CallStore(tmp_path).save(record)
    app = FastAPI()
    app.include_router(create_router(tmp_path))
    client = TestClient(app)
    assert client.get("/api/models/live-agreement").json()["versions"][0]["calls"] == 3
    assert client.get("/api/models/live-agreement?script=5.0.0").json()["versions"][0]["calls"] == 2
    assert client.get("/api/models/live-agreement?script=9.9.9").json() == {"versions": []}
