"""TECH-91: the replies the writer spoke are kept for review: list, approve (optionally edited), reject; the session keeps only writer-spoken ones."""
import asyncio
import os
import uuid
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from voice_agent.app.candidate_replies import create_router
from voice_agent.candidate_replies import CandidateStore, MemoryRepo, PgRepo
from voice_agent.objections import ObjectionLibrary

PG = os.environ.get("TEST_DATABASE_URL")


@pytest.fixture(params=["memory", pytest.param("pg", marks=pytest.mark.skipif(not PG, reason="TEST_DATABASE_URL not set"))])
def store(request):
    return CandidateStore(MemoryRepo() if request.param == "memory" else PgRepo(PG, schema=f"t_{uuid.uuid4().hex[:8]}"))


def keep(store, text="समझ सकती हूँ, यह सवाल सही है। Expert visit पर पूरी जानकारी देंगे।", label="price", persona="pari", **kw):
    return store.add(call_id="c1", turn_index=3, persona=persona, label=label, customer_text="price kitna hai", reply_text=text, writer="likho", **kw)


@pytest.fixture
def client(store, tmp_path):
    app = FastAPI()
    lib = ObjectionLibrary(tmp_path / "lib")
    app.include_router(create_router(store, lib))
    c = TestClient(app)
    c.lib = lib
    return c


def test_a_kept_reply_is_listed_pending_and_the_same_reply_is_not_kept_twice(store, client):
    first = keep(store)
    assert first["status"] == "pending" and first["audio_url"] is None and keep(store) is None
    assert keep(store, persona="rohit") is not None  # another persona's grammar is its own candidate
    got = client.get("/api/candidate-replies").json()
    assert len(got) == 2 and {"id", "call_id", "turn_index", "persona", "label", "customer_text", "reply_text", "writer", "pending_question", "status", "created_at",
                              "decided_by", "decided_at", "audio_url"} <= set(got[0])
    assert client.get("/api/candidate-replies?status=approved").json() == [] and client.get("/api/candidate-replies?status=bogus").status_code == 422


def test_approving_makes_it_an_approved_answer_of_its_moment_and_keeps_who_decided(store, client):
    row = keep(store)
    r = client.post(f"/api/candidate-replies/{row['id']}/approve", json={"by": "Ashwin"})
    assert r.status_code == 200 and r.json()["status"] == "approved" and r.json()["decided_by"] == "Ashwin" and r.json()["original_text"] is None
    assert [i["text"] for i in client.lib.items("price", "rebuttal", "approved", "candidate_reply", None)] == [row["reply_text"]]
    assert client.post(f"/api/candidate-replies/{row['id']}/approve", json={"by": "Ashwin"}).status_code == 409
    assert client.post(f"/api/candidate-replies/{row['id']}/reject", json={"by": "Ashwin"}).status_code == 409
    assert client.get("/api/candidate-replies?status=approved").json()[0]["id"] == row["id"]


def test_an_edited_reply_is_checked_and_keeps_the_original(store, client):
    row = keep(store)
    bad = client.post(f"/api/candidate-replies/{row['id']}/approve", json={"by": "Ashwin", "reply_text": "आपको पच्चीस हज़ार की subsidy मिलेगी, मैं गारंटी देता हूँ"})
    assert bad.status_code == 422 and bad.json()["detail"]["field"] == "reply_text"
    assert client.get("/api/candidate-replies").json()[0]["status"] == "pending"  # nothing changed
    ok = client.post(f"/api/candidate-replies/{row['id']}/approve", json={"by": "Ashwin", "reply_text": "यह सही सवाल है। Expert visit पर आपको पूरी जानकारी देंगे।"})
    assert ok.status_code == 200 and ok.json()["original_text"] == row["reply_text"] and ok.json()["reply_text"].startswith("यह सही सवाल है")


def test_rejecting_keeps_a_reason_and_adds_nothing_to_the_bank(store, client):
    row = keep(store)
    r = client.post(f"/api/candidate-replies/{row['id']}/reject", json={"by": "Riya", "reason": "too pushy"})
    assert r.status_code == 200 and r.json()["status"] == "rejected" and r.json()["reason"] == "too pushy"
    assert client.lib.items("price", "rebuttal", "approved", "candidate_reply", None) == []
    assert keep(store) is not None  # a rejected reply may be kept again (the writer may say it again, to be judged again)


def test_unknown_ids_and_missing_who_are_refused(store, client):
    assert client.post("/api/candidate-replies/nope/approve", json={"by": "x"}).status_code == 404
    assert client.post("/api/candidate-replies/nope/reject", json={"by": "x"}).status_code == 404
    row = keep(store)
    assert client.post(f"/api/candidate-replies/{row['id']}/approve", json={"by": " "}).status_code == 422


def test_a_moment_that_is_not_a_bank_type_is_still_approved_without_a_bank_row(store, client):
    row = keep(store, label="Not A Type!")
    assert client.post(f"/api/candidate-replies/{row['id']}/approve", json={"by": "Ashwin"}).status_code == 200


def test_the_session_keeps_only_replies_the_writer_worded():
    from voice_agent.session import CallSession

    kept = []
    turns = [SimpleNamespace(speaker="customer", text="price kitna hai"), SimpleNamespace(speaker="bot", text="जवाब", writer=None)]

    def fake(writer):
        s = SimpleNamespace(candidate_sink=lambda **kw: kept.append(kw), record=SimpleNamespace(call_id="c9", turns=turns), persona_id="pari")
        turn = SimpleNamespace(speaker="bot", text="समझ सकती हूँ", writer=writer)
        CallSession._keep_for_review(s, turn, 1)

    fake({"source": "written", "backend_used": "samvad", "label": "price"})
    fake({"source": "written", "backend_used": "sarvam", "label": "trust"})
    fake({"source": "fallback", "backend_used": "script", "label": "price"})
    fake(None)
    assert [(k["writer"], k["label"], k["customer_text"], k["call_id"]) for k in kept] == [("likho", "price", "price kitna hai", "c9"), ("sarvam", "trust", "price kitna hai", "c9")]
    broken = SimpleNamespace(candidate_sink=lambda **kw: 1 / 0, record=SimpleNamespace(call_id="c", turns=turns), persona_id="pari")
    CallSession._keep_for_review(broken, SimpleNamespace(speaker="bot", text="x y z", writer={"backend_used": "samvad"}), 1)  # (never breaks the call)


@pytest.mark.skipif(not PG, reason="TEST_DATABASE_URL not set")
def test_the_table_does_not_collide_with_the_call_corpus_table_of_migration_001():
    """001_corpus.sql already owns a table named candidate_replies (other columns): the review table must be created next to it, not silently skipped."""
    import psycopg

    from voice_agent.candidate_replies import MIGRATION

    schema = f"t_{uuid.uuid4().hex[:8]}"
    corpus = (MIGRATION.parent / "001_corpus.sql").read_text(encoding="utf-8")
    with psycopg.connect(PG, autocommit=True) as c:
        c.execute(f'CREATE SCHEMA "{schema}"')
        c.execute(f'SET search_path TO "{schema}"')
        c.execute(corpus)  # the corpus tables first, as on a database that already has them
        cols = {r[0] for r in c.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = %s AND table_name = 'candidate_replies'", (schema,))}
        assert "reply_idx" in cols and "status" not in cols  # (the corpus's own table, other columns)
    store = CandidateStore(PgRepo(PG, schema=schema))  # runs migration 022 on that schema: it must not fail
    row = keep(store)
    assert row is not None and store.list("pending")[0]["id"] == row["id"]
    with psycopg.connect(PG, autocommit=True) as c:
        c.execute(f'SET search_path TO "{schema}"')
        assert c.execute("SELECT count(*) FROM writer_reply_candidates").fetchone()[0] == 1
        assert c.execute("SELECT count(*) FROM candidate_replies").fetchone()[0] == 0  # the corpus table is untouched
