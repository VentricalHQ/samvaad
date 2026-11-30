import json

import pytest
from pg_support import pg  # noqa: F401  (the fixture)
from fastapi import FastAPI
from fastapi.testclient import TestClient

from voice_agent.app.corrections import create_router
from voice_agent.corrections import CorrectionStore
from voice_agent.flow.record import CallRecord, Turn
from voice_agent.store import CallStore


@pytest.fixture(autouse=True)
def _no_real_database(monkeypatch, request):
    """Only the explicit pg test touches Postgres (in a throwaway schema), never the developer's own tables."""
    if "postgres" in request.node.name:
        return
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from voice_agent.train import registry

    monkeypatch.setattr(registry, "get_conn", lambda url=None: None)


def make_call(tmp_path, call_id="c1"):
    record = CallRecord(call_id=call_id, lead_name="x", started_at=1000.0, script={"version": "5.0.0"})
    record.turns = [Turn("bot", "नमस्ते", 1.0, line_id="intro"),
                    Turn("customer", "bahut mehenga hai", 2.0, intent="objection", detected="price"),
                    Turn("bot", "ठीक है, बिल कितना आता है?", 3.0, line_id="ask_bill"),
                    Turn("customer", "haan ji", 4.0, intent="answer")]
    CallStore(tmp_path).save(record)
    return call_id


@pytest.fixture
def client(tmp_path):
    make_call(tmp_path)
    store = CorrectionStore(tmp_path)
    app = FastAPI()
    app.include_router(create_router(store, CallStore(tmp_path), tmp_path))
    return TestClient(app), store


MOVE = {"turn_index": 2, "kind": "move", "bot_line": "ask_bill", "samvad_line": "rebuttal_price", "right_line": "rebuttal_price", "note": "price needs an answer first", "by": "Asha"}


def test_a_move_correction_is_filed_pending_with_the_context_the_models_saw(client):
    c, store = client
    r = c.post("/api/calls/c1/corrections", json=MOVE)
    assert r.status_code == 200 and "id" in r.json()
    row = c.get("/api/samvad/corrections?status=pending").json()["corrections"][0]
    assert row["status"] == "pending" and row["kind"] == "move" and row["created_by"] == "Asha" and row["right_line"] == "rebuttal_price"
    ctx = row["context"]
    assert ctx["label"] == "price" and ctx["prev_line"] == "intro" and ctx["script_table"] == 5 and ctx["summary"].startswith("turns=")


def test_an_intent_correction_keeps_the_customers_words(client):
    c, store = client
    r = c.post("/api/calls/c1/corrections", json={"turn_index": 1, "kind": "intent", "right_label": "think_later", "by": "Ravi"})
    assert r.status_code == 200
    row = c.get("/api/samvad/corrections").json()["corrections"][0]
    assert row["context"]["text"] == "bahut mehenga hai" and row["context"]["live_label"] == "price" and row["right_label"] == "think_later"


def test_the_pages_samvad_label_is_kept_in_the_context(client):
    c, _ = client
    r = c.post("/api/calls/c1/corrections", json={"turn_index": 1, "kind": "intent", "samvad_label": "price", "right_label": "think_later", "by": "R"})
    assert r.status_code == 200
    assert c.get("/api/samvad/corrections").json()["corrections"][0]["context"]["samvad_label"] == "price"


def test_bad_corrections_are_refused(client):
    c, _ = client
    post = lambda **kw: c.post("/api/calls/c1/corrections", json={**MOVE, **kw}).status_code  # noqa: E731
    assert post(by=" ") == 422 and post(kind="other") == 422
    assert post(right_line=None) == 422  # a move needs the right line
    assert post(right_line="small_talk_x") == 422  # a line the chooser cannot learn
    assert post(turn_index=1) == 422  # a move is about a bot turn (1 is the customer's)
    assert post(turn_index=99) == 422
    assert c.post("/api/calls/nope/corrections", json=MOVE).status_code == 404
    assert c.post("/api/calls/c1/corrections", json={"turn_index": 1, "kind": "intent", "right_label": "banana", "by": "A"}).status_code == 422
    assert c.post("/api/calls/c1/corrections", json={"turn_index": 2, "kind": "intent", "right_label": "price", "by": "A"}).status_code == 422  # an intent is about a customer turn


def test_review_approves_or_rejects_and_the_list_filters_by_status(client):
    c, store = client
    a = c.post("/api/calls/c1/corrections", json=MOVE).json()["id"]
    b = c.post("/api/calls/c1/corrections", json={**MOVE, "note": "second"}).json()["id"]
    assert c.post(f"/api/samvad/corrections/{a}", json={"status": "approved", "by": "Lead"}).json()["status"] == "approved"
    assert c.post(f"/api/samvad/corrections/{b}", json={"status": "rejected", "by": "Lead"}).status_code == 200
    assert [r["id"] for r in c.get("/api/samvad/corrections?status=approved").json()["corrections"]] == [a]
    assert [r["id"] for r in c.get("/api/samvad/corrections?status=rejected").json()["corrections"]] == [b]
    assert c.get("/api/samvad/corrections?status=pending").json()["corrections"] == []
    done = c.get("/api/samvad/corrections?status=approved").json()["corrections"][0]
    assert done["reviewed_by"] == "Lead" and done["reviewed_at"]
    assert c.post(f"/api/samvad/corrections/{a}", json={"status": "pending", "by": "L"}).status_code == 422
    assert c.post("/api/samvad/corrections/missing", json={"status": "approved", "by": "L"}).status_code == 404
    assert c.get("/api/samvad/corrections?status=bogus").status_code == 422


def test_only_approved_corrections_feed_training(client):
    from voice_agent.corrections import chooser_pairs, intent_rows

    c, store = client
    a = c.post("/api/calls/c1/corrections", json=MOVE).json()["id"]
    c.post("/api/calls/c1/corrections", json={**MOVE, "note": "never approved"})
    i = c.post("/api/calls/c1/corrections", json={"turn_index": 1, "kind": "intent", "right_label": "think_later", "by": "R"}).json()["id"]
    assert chooser_pairs(store) == [] and intent_rows(store) == []  # nothing approved yet
    c.post(f"/api/samvad/corrections/{a}", json={"status": "approved", "by": "L"})
    c.post(f"/api/samvad/corrections/{i}", json={"status": "approved", "by": "L"})
    (pair,) = chooser_pairs(store)
    assert pair["label"] == "price" and pair["act"] == "rebuttal:price" and pair["weight"] > 1 and pair["prev_act"] == "self_intro"  # the context -> the right act
    (row,) = intent_rows(store)
    assert row["text"] == "bahut mehenga hai" and row["label"] == "think_later" and row["source"] == "correction" and row["prev"] == "नमस्ते"


def test_an_approved_intent_correction_also_goes_into_the_gold_set(client, tmp_path):
    from voice_agent.train.gold import GoldStore

    c, store = client
    i = c.post("/api/calls/c1/corrections", json={"turn_index": 1, "kind": "intent", "right_label": "think_later", "by": "R"}).json()["id"]
    c.post(f"/api/samvad/corrections/{i}", json={"status": "approved", "by": "L"})
    done = GoldStore(tmp_path).confirmed()
    assert len(done) == 1 and next(iter(done.values()))["label"] == "think_later" and next(iter(done.values()))["call_id"] == "c1"
    c.post(f"/api/samvad/corrections/{i}", json={"status": "rejected", "by": "L"})  # changed their mind: it leaves the gold set
    assert GoldStore(tmp_path).confirmed() == {}


def test_the_store_survives_a_restart(tmp_path):
    s = CorrectionStore(tmp_path)
    cid = s.add({"call_id": "c1", "turn_index": 2, "kind": "move", "right_line": "x", "created_by": "A", "context": {"label": "price"}})
    assert CorrectionStore(tmp_path).list()[0]["id"] == cid


def test_the_postgres_backend_matches_the_file_backend(pg, tmp_path):
    class Keep:  # one connection for the test: closing it after each call would end the schema
        def __init__(self, c):
            self.c = c

        def execute(self, *a, **k):
            return self.c.execute(*a, **k)

        def commit(self):
            pass

        def close(self):
            pass

    s = CorrectionStore(tmp_path, conn_factory=lambda: Keep(pg))
    cid = s.add({"call_id": "c1", "turn_index": 2, "kind": "move", "right_line": "rebuttal_price", "created_by": "A", "context": {"label": "price", "script_table": 2}})
    assert [r["status"] for r in s.list()] == ["pending"] and s.list("approved") == []
    row = s.review(cid, "approved", "Lead")
    assert row["status"] == "approved" and row["reviewed_by"] == "Lead" and row["context"] == {"label": "price", "script_table": 2}
    assert [r["id"] for r in s.list("approved")] == [cid]
    with pytest.raises(KeyError):
        s.review("00000000-0000-0000-0000-000000000000", "approved", "x")
    assert not (tmp_path / "corrections").exists()  # nothing went to the file


class FakeTrainer:
    def __init__(self):
        self.asked = []

    def request(self, call_id, delay_s=0.0):
        self.asked.append((call_id, delay_s))
        return {"state": "running", "call_ids": [call_id]}

    def listing(self):
        return {"running": False, "pending_calls": [], "jobs": []}


def test_approving_a_correction_asks_for_training_on_that_call_but_pending_and_rejected_do_not(tmp_path):
    make_call(tmp_path)
    store, trainer = CorrectionStore(tmp_path), FakeTrainer()
    app = FastAPI()
    app.include_router(create_router(store, CallStore(tmp_path), tmp_path, trainer, debounce_s=30.0))
    c = TestClient(app)
    cid = c.post("/api/calls/c1/corrections", json=MOVE).json()["id"]
    assert trainer.asked == []  # pending corrections teach nothing
    c.post(f"/api/samvad/corrections/{cid}", json={"status": "rejected", "by": "Ashwin"})
    assert trainer.asked == []
    c.post(f"/api/samvad/corrections/{cid}", json={"status": "approved", "by": "Ashwin"})
    assert trainer.asked == [("c1", 30.0)]  # debounced: ten approvals are one run


def test_train_on_this_call_and_the_training_list(tmp_path):
    make_call(tmp_path)
    trainer = FakeTrainer()
    app = FastAPI()
    app.include_router(create_router(CorrectionStore(tmp_path), CallStore(tmp_path), tmp_path, trainer))
    c = TestClient(app)
    assert c.post("/api/calls/c1/train").json()["call_ids"] == ["c1"] and trainer.asked == [("c1", 0.0)]
    assert c.get("/api/samvad/training").json()["available"] is True
    bare = FastAPI()
    bare.include_router(create_router(CorrectionStore(tmp_path), CallStore(tmp_path), tmp_path))
    d = TestClient(bare)
    assert d.post("/api/calls/c1/train").status_code == 503 and d.get("/api/samvad/training").json()["available"] is False
