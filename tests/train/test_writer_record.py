import json

import pytest

from voice_agent.train import bundle, registry, shadow, writer_record


def comp(version, family="intent", status="stable"):
    return {"version": version, "family": family, "kind": "release", "created_at": "2026-11-27T10:00:00", "lifecycle": {"status": status},
            "benchmarks": {"real_bot_calls": {"hash": "h", "n": 57, "accuracy": 0.7, "macro_f1": 0.7, "per_class": {}}}, "latency": {"p95_ms": 5}, "changelog": {"summary": f"{family} {version}", "metrics": {}}}


@pytest.fixture
def d(tmp_path):
    d = tmp_path / "models"
    for v in ("2.2.0", "2.3.0"):
        registry.register(comp(v), d)
    registry.register(comp("1.1.0", "reply-chooser"), d)
    return d


def test_the_known_writers_are_registered_with_history_deprecated_and_0_4_0_a_candidate(d):
    assert writer_record.register_all(d) == ["0.2.0", "0.3.0", "0.4.0", "0.4.1", "0.4.2"]
    runs, _ = registry.runs(d, None, "reply-writer")
    assert [registry.status_of(v, runs[v]) for v in ("0.2.0", "0.3.0", "0.4.0", "0.4.1", "0.4.2")] == ["deprecated", "deprecated", "candidate", "candidate", "candidate"]
    r = runs["0.4.0"]
    assert r["base_model"] == "mlx-community/Qwen3-1.7B-4bit" and r["adapter"]["name"] == "samvad-writer-qwen3-1.7b-0.4.0-it400"
    assert r["decode"]["temperature"] == 0.0 and r["decode"]["repetition_penalty"] == 1.15 and r["evaluation"]["eval60"]["pass_harsh"] == 26 and r["evaluation"]["eval100"]["live_ok"] == 90 and r["data"]["train_rows"] == 1261 and r["data"]["hashes"]["train"] == "68c5e8cc821c2abf"
    assert writer_record.register_all(d) == []  # never overwritten


def test_bundle_2_4_0_adds_the_writer_with_minor_and_later_bundles_keep_it(d):
    writer_record.register_all(d)
    bundle.create_bundle(d, "2.3.0", "1.1.0", first_version="2.3.0")
    assert bundle.create_bundle(d, "2.3.0", "1.1.0", writer="0.4.0", bump="minor") == "2.4.0"
    rec = registry.runs(d, None, "samvad")[0]["2.4.0"]
    assert rec["components"] == {"intent": "2.3.0", "reply-chooser": "1.1.0", "reply-writer": "0.4.0"} and rec["bump"] == "minor"
    assert "reply-writer None -> 0.4.0" in rec["bump_reason"]
    registry.register(comp("2.3.1"), d)
    assert bundle.create_bundle(d, "2.3.1", "1.1.0") == "2.4.1"  # a new intent version is a patch by default; the writer is carried over
    assert registry.runs(d, None, "samvad")[0]["2.4.1"]["components"]["reply-writer"] == "0.4.0"
    assert bundle.status_of(rec, bundle.component_runs(d)) == "candidate"  # the writer is a candidate


def test_promoting_the_bundle_moves_the_writer_pointer_without_a_file_and_the_call_names_it(d):
    writer_record.register_all(d)
    bundle.create_bundle(d, "2.3.0", "1.1.0", first_version="2.3.0")
    bundle.create_bundle(d, "2.3.0", "1.1.0", writer="0.4.0", bump="minor")
    (d / "intent-2.3.0.joblib").write_bytes(b"x")
    (d / "reply-chooser-1.1.0.joblib").write_bytes(b"x")
    bundle.promote_bundle("2.4.0", d)
    assert registry.runs(d, None, "reply-writer")[1] == "0.4.0" and not list(d.glob("reply-writer-*.joblib"))
    assert json.loads((d / "registry-samvad.json").read_text())["current"] == "2.4.0"
    assert shadow.resolve_call_models(None, d) == {"bundle": "2.4.0", "intent": "2.3.0", "chooser": "1.1.0", "writer": "0.4.0", "suno": None}
    assert shadow.resolve_call_models("2.3.0", d)["writer"] is None  # an older bundle had no writer


def test_the_models_api_shows_the_writer_component(d):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from voice_agent.app.models import create_router

    writer_record.register_all(d)
    bundle.create_bundle(d, "2.3.0", "1.1.0", first_version="2.3.0")
    bundle.create_bundle(d, "2.3.0", "1.1.0", writer="0.4.0", bump="minor")
    app = FastAPI()
    app.include_router(create_router(d.parent))
    c = TestClient(app)
    body = c.get("/api/models", params={"family": "reply-writer", "all": 1}).json()
    assert body["family_name"] == "Samvaad Likho" and [m["version"] for m in body["models"]] == ["0.4.2", "0.4.1", "0.4.0", "0.3.0", "0.2.0"]
    assert body["models"][0]["status"] == "candidate" and body["models"][3]["status"] == "deprecated"
    assert {f["family"] for f in c.get("/api/models/families").json()["families"]} == {"intent", "reply-chooser", "reply-writer", "suno"}
