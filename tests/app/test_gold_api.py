import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from voice_agent.app.gold import create_router


@pytest.fixture
def client(tmp_path):
    (tmp_path / "gold").mkdir()
    rows = [{"text": f"remark {i}", "prev": "agent line", "llm_label": "answer", "call_id": f"c{i}", "turn_index": 1} for i in range(3)]
    (tmp_path / "gold/candidates.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    app = FastAPI()
    app.include_router(create_router(tmp_path))
    return TestClient(app), tmp_path


def test_list_confirm_and_progress(client):
    c, tmp = client
    body = c.get("/api/gold/candidates").json()
    assert body["total"] == 3 and "price" in body["labels"] and set(body["candidates"][0]) == {"id", "text", "prev", "prev_customer", "llm_label", "label"}
    cid = body["candidates"][1]["id"]
    done = c.post(f"/api/gold/{cid}", json={"label": "price"}).json()
    assert done["label"] == "price" and done["confirmed"] == 1 and done["remaining"] == 2
    assert c.get("/api/gold/progress").json() == {"candidates": 3, "confirmed": 1, "remaining": 2, "target": 150, "active": False, "by_label": {"price": 1},
                                                  "agree_with_llm_pct": 0.0}
    assert c.get("/api/gold/candidates", params={"unlabelled": 1}).json()["total"] == 2
    assert json.loads((tmp / "gold/confirmed.jsonl").read_text())["label"] == "price"
    assert c.post(f"/api/gold/{cid}", json={"label": None}).json()["confirmed"] == 0


def test_bad_requests(client):
    c, _ = client
    cid = c.get("/api/gold/candidates").json()["candidates"][0]["id"]
    assert c.post(f"/api/gold/{cid}", json={"label": "nonsense"}).status_code == 422
    assert c.post("/api/gold/doesnotexist", json={"label": "price"}).status_code == 404
    assert c.get("/api/gold/candidates", params={"limit": 1}).json()["candidates"].__len__() == 1
