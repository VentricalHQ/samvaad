"""The dataset API (read-only over the corpus in Postgres): summary, pipeline progress, a paged call list and one call with its masked turns and labels."""
import contextlib
import datetime as dt
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # for pg_support
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from pg_support import pg  # noqa: E402,F401
from voice_agent.app import dataset  # noqa: E402
from voice_agent.db import migrate  # noqa: E402


@pytest.fixture
def client(pg):
    migrate.run(pg)
    calls = [("c1", "transcription_LRM_v1", "tele_fresh", "hi", None, "FRESH_CALL"), ("c2", "prod_ozonetel", "tele_followup", "hi", "good", "FOLLOWUP_CALL"),
             ("c3", "prod_ozonetel", "tele_fresh", "hi", "bad", "FRESH_CALL"), ("c4", "transcription_v3", "in_person", "mr", None, None)]
    for cid, src, kind, lang, quality, ctype in calls:
        pg.execute("insert into source_calls (call_id, source, call_kind, language, quality, call_type, duration_s, stage) values (%s,%s,%s,%s,%s,%s, 300, 'Call Later')",
                   (cid, src, kind, lang, quality, ctype))
        for i in range(4):
            pg.execute("insert into call_turns (call_id, idx, role, speaker, text) values (%s,%s,%s,%s,%s)", (cid, i, "agent" if i % 2 == 0 else "customer", "x", f"masked text {cid} {i}"))
    labels = [("c1", 1, "answer", "bill", None), ("c1", 3, "objection", "price", None), ("c1", 0, "agent_act", "greet", True), ("c1", 2, "agent_act", "ask_bill", False),
              ("c2", 1, "question", "net_metering", None), ("c2", 0, "agent_act", "greet", None)]
    for cid, idx, kind, label, worked in labels:
        pg.execute("insert into turn_labels (call_id, idx, label, label_kind, source, model, worked) values (%s,%s,%s,%s,'llm','m',%s)", (cid, idx, label, kind, worked))
    now = dt.datetime.now(dt.timezone.utc)
    jobs = [("c1", "done", 1, now - dt.timedelta(minutes=10), now - dt.timedelta(minutes=8)), ("c2", "done", 1, now - dt.timedelta(minutes=6), now - dt.timedelta(minutes=4)),
            ("j3", "transcribing", 1, now - dt.timedelta(minutes=1), None), ("j4", "queued", 2, None, None), ("j5", "queued", 2, None, None),
            ("j6", "failed", 1, now - dt.timedelta(minutes=3), now - dt.timedelta(minutes=2))]
    for cid, stage, batch, started, finished in jobs:
        pg.execute("insert into pipeline_jobs (call_id, run_id, stage, record_ref, batch, started_at, finished_at, transcribed_at) values (%s, 'run-1', %s, 'r', %s, %s, %s, %s)",
                   (cid, stage, batch, started, finished, finished if stage == "done" else None))
    app = FastAPI()
    app.include_router(dataset.create_router(lambda: contextlib.nullcontext(pg)))
    test_client = TestClient(app)
    test_client.pg = pg
    return test_client


def test_summary(client):
    r = client.get("/api/dataset/summary").json()
    assert r["calls"] == 4 and r["training_calls"] == 3 and r["turns"] == 16
    assert r["by_source"] == {"prod_ozonetel": 2, "transcription_LRM_v1": 1, "transcription_v3": 1}
    assert r["by_kind"] == {"tele_fresh": 2, "tele_followup": 1, "in_person": 1}
    assert r["languages"] == {"hi": 3, "mr": 1}
    assert r["by_quality"] == {"good": 1, "bad": 1, "unrated": 2}
    assert r["turns_by_side"] == {"agent": 8, "customer": 8}
    assert r["labelled"]["customer"] == {"labelled": 3, "total": 6} and r["labelled"]["agent"] == {"labelled": 3, "total": 6}     # inside the training calls only
    assert r["labelled_pct"] == pytest.approx(6 / 12)
    assert r["labels"]["customer_intent"] == {"answer:bill": 1, "objection:price": 1, "question:net_metering": 1}
    assert r["labels"]["agent_act"] == {"greet": 2, "ask_bill": 1}
    assert r["by_label_kind"] == {"agent_act": 3, "answer": 1, "objection": 1, "question": 1} or r["by_label_kind"]["answer"] == 1


def test_pipeline_progress(client):
    r = client.get("/api/dataset/pipeline").json()
    assert r["total"] == 6 and r["done"] == 2 and r["failed"] == 1 and r["active"] == 1
    assert r["stages"] == r["by_stage"] == {"queued": 2, "downloading": 0, "transcribing": 1, "labelling": 0, "done": 2, "failed": 1}
    assert r["current_run"] == "run-1"
    assert r["rate_per_min"] == pytest.approx(2 / 8, abs=0.1)                   # 2 finished within the last ~8 minutes
    assert r["eta_minutes"] == pytest.approx(3 / r["rate_per_min"], rel=0.05)   # 3 left (2 queued + 1 running)
    assert r["eta_s"] == pytest.approx(r["eta_minutes"] * 60, rel=0.01)
    assert r["transcribed"] == 2 and r["labelling_pending"] == 0
    b1, b2 = r["batches"]
    assert b1 == {"batch": 1, "total": 4, "queued": 0, "transcribing": 1, "transcribed": 2, "labelled": 2, "failed": 1, "status": "transcribing", "eta_minutes": b1["eta_minutes"]}
    assert b1["eta_minutes"] == pytest.approx(1 / r["rate_per_min"], rel=0.05)
    assert b2["status"] == "queued" and b2["total"] == 2 and b2["queued"] == 2 and b2["eta_minutes"] == pytest.approx(2 / r["rate_per_min"], rel=0.05)


@pytest.mark.parametrize("stages, status", [(["done", "done"], "done"), (["done", "failed"], "done"), (["labelling", "labelling"], "labelling"), (["labelling", "done"], "labelling"),
                                            (["queued", "labelling"], "transcribing"), (["queued", "queued"], "queued"), (["downloading", "queued"], "transcribing")])
def test_batch_status(pg, stages, status):
    migrate.run(pg)
    for i, st in enumerate(stages):
        pg.execute("insert into pipeline_jobs (call_id, run_id, stage, record_ref, batch) values (%s, 'r', %s, 'r', 1)", (f"x{i}", st))
    app = FastAPI()
    app.include_router(dataset.create_router(lambda: contextlib.nullcontext(pg)))
    assert TestClient(app).get("/api/dataset/pipeline").json()["batches"][0]["status"] == status


def test_pipeline_with_nothing_queued_has_no_eta(pg):
    migrate.run(pg)
    app = FastAPI()
    app.include_router(dataset.create_router(lambda: contextlib.nullcontext(pg)))
    r = TestClient(app).get("/api/dataset/pipeline").json()
    assert r["total"] == 0 and r["rate_per_min"] == 0 and r["eta_minutes"] is None and r["current_run"] is None and r["batches"] == []


def test_calls_list_filters_and_pages(client):
    r = client.get("/api/dataset/calls?limit=2&offset=0").json()
    assert r["total"] == 4 and r["limit"] == 2 and len(r["items"]) == 2
    only = client.get("/api/dataset/calls?source=prod_ozonetel&quality=good").json()
    assert [i["call_id"] for i in only["items"]] == ["c2"] and only["total"] == 1
    assert client.get("/api/dataset/calls?call_kind=in_person").json()["total"] == 1
    assert client.get("/api/dataset/calls?language=hi&labelled=yes").json()["total"] == 2
    assert client.get("/api/dataset/calls?labelled=no").json()["total"] == 2
    item = client.get("/api/dataset/calls?source=transcription_LRM_v1").json()["items"][0]
    assert item["call_id"] == "c1" and item["turns"] == 4 and item["labelled_turns"] == 4 and item["duration_s"] == 300
    assert "text" not in item                                                    # the list carries no transcript text
    assert client.get("/api/dataset/calls?limit=100000").json()["limit"] <= 200   # paging is capped


def test_one_call_with_masked_turns_and_labels(client):
    r = client.get("/api/dataset/calls/c1").json()
    assert r["call"]["call_id"] == "c1" and r["call"]["call_kind"] == "tele_fresh"
    t = {x["idx"]: x for x in r["turns"]}
    assert t[1]["text"] == "masked text c1 1" and t[1]["role"] == "customer"
    assert t[1]["labels"] == [{"kind": "answer", "label": "bill", "source": "llm", "worked": None}]
    assert t[0]["labels"] == [{"kind": "agent_act", "label": "greet", "source": "llm", "worked": True}]
    assert client.get("/api/dataset/calls/nope").status_code == 404


def test_the_pipeline_says_when_a_worker_has_died(client):
    def seen():
        body = client.get("/api/dataset/pipeline").json()
        return body["workers"], body["labeller"], body["transcriber"]
    assert seen() == ({"transcriber": "stopped", "labeller": "stopped"}, "stopped", "stopped")          # nothing has ever run
    client.pg.execute("insert into pipeline_workers (role, status) values ('labeller', 'running'), ('transcriber', 'finished')")
    assert seen() == ({"transcriber": "finished", "labeller": "running"}, "running", "finished")
    client.pg.execute("update pipeline_workers set beat_at = now() - interval '5 minutes'")                # no beat for minutes: it died
    assert seen()[0] == {"transcriber": "finished", "labeller": "stopped"}
