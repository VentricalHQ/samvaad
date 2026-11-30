"""NEW QUESTIONS: a question the bot noted for the expert becomes an item with a DRAFT answer from the post-call review; a person approves it (any language) and it becomes a Q&A topic."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from voice_agent.app.objections import create_router
from voice_agent.nlu import review
from voice_agent.nlu.parsers import set_library_examples
from voice_agent.objections import ObjectionLibrary

DRAFT = "हम किसी एक ब्रांड पर ज़ोर नहीं देते, visit पर consultant आपके घर के हिसाब से बताएँगे।"


@pytest.fixture(autouse=True)
def _clean():
    set_library_examples([], [])
    yield
    set_library_examples([], [])


def make(tmp_path):
    lib = ObjectionLibrary(tmp_path)
    app = FastAPI()
    app.include_router(create_router(lib, data_dir=tmp_path))
    return TestClient(app), lib


def new_question(lib, text="panel ka brand kaun sa lagate ho", draft=DRAFT):
    return lib.add("questions", "example", text, status="suggested", created_by="new_question", call_id="c1", turn_index=7,
                   context={"before": "bot line", "line": text}, reason="The bot noted this question.", draft_answer=draft)


def test_the_list_shows_the_customers_words_the_context_and_a_flagged_draft(tmp_path):
    client, lib = make(tmp_path)
    a, b = new_question(lib), new_question(lib, "inverter ka warranty kitna", draft=None)
    lib.add("price", "example", "bahut mehenga", status="suggested", created_by="real_call")  # (not a new question)
    items = {i["id"]: i for i in client.get("/api/new-questions").json()["items"]}
    assert set(items) == {a["id"], b["id"]}
    first = items[a["id"]]
    assert first["question"] == "panel ka brand kaun sa lagate ho" and first["draft_answer"] == DRAFT and "check the facts" in first["draft_note"]
    assert first["call_id"] == "c1" and first["turn_index"] == 7 and first["context"]["before"] == "bot line" and first["status"] == "suggested"
    assert items[b["id"]]["draft_answer"] is None and items[b["id"]]["draft_note"] is None


def test_approving_makes_a_topic_with_the_answer_and_the_question_as_an_example(tmp_path):
    client, lib = make(tmp_path)
    q = new_question(lib)
    r = client.post(f"/api/new-questions/{q['id']}/approve", json={"topic": "panel_brand", "script": 7})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["topic"] == "panel_brand" and body["answer"]["kind"] == "rebuttal" and body["answer"]["text"] == DRAFT and body["answer"]["status"] == "approved"
    assert body["answer"]["script"] == "7" and body["question"]["status"] == "approved" and body["question"]["topic"] == "panel_brand"
    assert "panel_brand" in lib.topics()
    assert [i["text"] for i in lib.items("panel_brand", "example", "approved", None, None)] == ["panel ka brand kaun sa lagate ho"]
    assert client.get("/api/new-questions").json()["items"] == []
    assert len(client.get("/api/new-questions?status=approved").json()["items"]) == 1


def test_an_edited_answer_replaces_the_draft_and_a_deferring_answer_is_marked(tmp_path):
    client, lib = make(tmp_path)
    q = new_question(lib)
    mine = "हमारे consultant visit पर इसकी पूरी जानकारी देंगे।"
    r = client.post(f"/api/new-questions/{q['id']}/approve", json={"topic": "panel_brand", "answer": mine, "defer": True})
    assert r.status_code == 200 and r.json()["answer"]["text"] == mine and r.json()["answer"].get("defer") is True


def test_an_answer_is_needed_and_the_claims_check_applies(tmp_path):
    client, lib = make(tmp_path)
    no_draft = new_question(lib, "kya subsidy milegi mujhe", draft=None)
    r = client.post(f"/api/new-questions/{no_draft['id']}/approve", json={"topic": "subsidy_mine"})
    assert r.status_code == 422 and r.json()["detail"]["field"] == "answer"
    r = client.post(f"/api/new-questions/{no_draft['id']}/approve", json={"topic": "subsidy_mine", "answer": "आपको 100% subsidy guaranteed मिलेगी।"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "claim_check"
    assert lib.get(no_draft["id"])["status"] == "suggested" and "subsidy_mine" not in lib.topics()  # nothing half-done


def test_approving_twice_an_unknown_id_or_a_bad_topic(tmp_path):
    client, lib = make(tmp_path)
    q = new_question(lib)
    assert client.post(f"/api/new-questions/{q['id']}/approve", json={"topic": "Bad Topic!"}).status_code == 422
    assert client.post(f"/api/new-questions/{q['id']}/approve", json={"topic": "panel_brand"}).status_code == 200
    assert client.post(f"/api/new-questions/{q['id']}/approve", json={"topic": "panel_brand"}).status_code == 409
    assert client.post("/api/new-questions/nope/approve", json={"topic": "panel_brand"}).status_code == 404
    other = lib.add("price", "example", "mehenga", status="suggested", created_by="real_call")
    assert client.post(f"/api/new-questions/{other['id']}/approve", json={"topic": "panel_brand"}).status_code == 404  # only new questions


def test_rejecting_closes_it(tmp_path):
    client, lib = make(tmp_path)
    q = new_question(lib)
    assert client.post(f"/api/new-questions/{q['id']}/reject").json()["status"] == "rejected"
    assert client.get("/api/new-questions").json()["items"] == []
    assert client.post("/api/new-questions/nope/reject").status_code == 404


def test_the_review_draft_is_kept_scrubbed_and_dropped_when_it_carries_a_claim():
    turns = [{"speaker": "customer", "text": "panel ka brand kaun sa hai"}, {"speaker": "bot", "text": "noted", "line_id": "question_noted"},
             {"speaker": "customer", "text": "kitna subsidy milega"}, {"speaker": "bot", "text": "noted", "line_id": "question_noted"}]
    data = {"unanswered_questions": [
        {"turn_index": 0, "topic": "panel_brand", "reason": "asks about the brand", "draft_answer": "हम brand पर visit में बताएँगे, 9876543210 पर call कीजिए।"},
        {"turn_index": 2, "topic": "subsidy_cap", "reason": "asks the subsidy", "draft_answer": "आपको 100% subsidy guaranteed मिलेगी।"}]}
    out = review.validate_review(data, turns, {0: "question", 2: "question"})["unanswered_questions"]
    assert "9876543210" not in out[0]["draft_answer"] and "[number]" in out[0]["draft_answer"] and "draft_answer" not in out[1]
    assert out[0]["topic"] == "panel_brand"
