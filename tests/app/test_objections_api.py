import json

import pytest

from voice_agent.flow.record import Outcome
from fastapi import FastAPI
from fastapi.testclient import TestClient

from voice_agent.app.objections import create_router
from voice_agent.evals.run import Case
from voice_agent.nlu.parsers import set_library_examples
from voice_agent.nlu.types import Intent, Interpretation
from voice_agent.objections import ObjectionLibrary


@pytest.fixture(autouse=True)
def _clean():
    set_library_examples([], [])
    yield
    set_library_examples([], [])


CASES = [Case("p1", "interest", "solar toh bahut mehenga hota hai", {"intent": "objection", "objection_type": "price"}),
         Case("p2", "interest", "paisa vasool nahi lagta", {"intent": "objection", "objection_type": "price"}),
         Case("n1", "interest", "bijli ka bill bahut zyada aata hai", {"intent": ["answer", "other"], "no_objection": True}),
         Case("m1", "interest", "mausam kharab ho toh kya hoga", {"intent": "objection", "objection_type": "monsoon"})]


def make(tmp_path, chat=None, interpret=None):
    lib = ObjectionLibrary(tmp_path)
    app = FastAPI()
    app.include_router(create_router(lib, chat=chat, interpret=interpret, cases=CASES, data_dir=tmp_path))
    return TestClient(app), lib


def test_list_returns_types_flows_items_and_filters(tmp_path):
    client, lib = make(tmp_path)
    lib.add("price", "example", "kharcha zyada"), lib.add("trust", "rebuttal", "हम समझते हैं")
    body = client.get("/api/objections").json()
    assert body["types"][:9] == ["price", "monsoon", "maintenance", "roof_safety", "think_later", "ask_family", "competitor", "trust",
                                 "not_interested"] and "annoyance" in body["types"] and "all" not in body["flows"] and len(body["items"]) == 2
    assert len(client.get("/api/objections?type=trust&kind=rebuttal&status=approved").json()["items"]) == 1
    assert client.get("/api/objections?type=price&kind=rebuttal").json()["items"] == []


def test_create_patch_delete(tmp_path):
    client, lib = make(tmp_path)
    r = client.post("/api/objections", json={"type": "price", "kind": "example", "text": "kharcha zyada"})
    e = r.json()
    assert r.status_code == 201 and e["status"] == "approved" and e["created_by"] == "console" and e["flows"] == ["all"]
    s = lib.add("price", "example", "bahut mehenga", status="suggested", created_by="ai")
    p = client.patch(f"/api/objections/{s['id']}", json={"status": "approved", "flows": ["lead_qualification"]})
    assert p.status_code == 200 and p.json()["status"] == "approved" and p.json()["flows"] == ["lead_qualification"]
    assert client.patch("/api/objections/nope", json={"text": "x"}).status_code == 404
    assert client.delete(f"/api/objections/{e['id']}").status_code == 204
    assert client.delete(f"/api/objections/{e['id']}").status_code == 404


def test_422_with_the_reason_for_claims_and_validation(tmp_path):
    client, lib = make(tmp_path)
    r = client.post("/api/objections", json={"type": "price", "kind": "rebuttal", "text": "सिर्फ ₹500 महीना"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "claim_check" and r.json()["detail"]["field"] == "text" \
        and r.json()["detail"]["reason"]
    r = client.post("/api/objections", json={"type": "Weather!", "kind": "example", "text": "x"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "invalid"
    e = lib.add("trust", "rebuttal", "हम समझते हैं")
    r = client.patch(f"/api/objections/{e['id']}", json={"text": "पूरी guarantee"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "claim_check"
    assert client.post("/api/objections", json={"type": "price", "kind": "example"}).status_code == 422  # text missing


def test_suggest_dry_run_makes_no_call_and_real_run_saves_suggestions_and_drops_claims(tmp_path):
    calls = []

    def chat(messages):
        calls.append(messages)
        return json.dumps({"items": ["हम समझते हैं, visit में सब बताएंगे", "सिर्फ ₹500 में हो जाएगा", "आराम से देख लीजिए"]})

    client, lib = make(tmp_path, chat=chat)
    dry = client.post("/api/objections/suggest", json={"type": "price", "kind": "rebuttal", "n": 3, "dry_run": True}).json()
    assert dry["estimate_inr"] > 0 and calls == []
    r = client.post("/api/objections/suggest", json={"type": "price", "kind": "rebuttal", "n": 3}).json()
    assert len(r["items"]) == 2 and r["rejected"] == 1 and r["cost_inr"] > 0
    assert all(i["status"] == "suggested" and i["created_by"] == "ai" for i in r["items"]) and len(lib.items(status="suggested")) == 2
    assert lib.pick("price", "rebuttal") is None  # suggestions are not spoken until approved


def test_suggest_without_a_chat_or_with_a_broken_reply(tmp_path):
    client, _ = make(tmp_path)
    assert client.post("/api/objections/suggest", json={"type": "price", "kind": "example", "n": 2}).status_code == 503
    client, _ = make(tmp_path / "b", chat=lambda m: "not json")
    assert client.post("/api/objections/suggest", json={"type": "price", "kind": "example", "n": 2}).status_code == 502
    assert client.post("/api/objections/suggest", json={"type": "price", "kind": "example", "n": 99}).status_code == 422


def test_eval_reports_per_type_hard_negatives_and_confusion_and_is_stored(tmp_path):
    client, lib = make(tmp_path)
    assert client.get("/api/objections/eval/last").status_code == 404
    assert client.post("/api/objections/eval", json={"dry_run": True}).json()["estimate_inr"] == 0  # offline: no LLM
    lib.add("price", "example", "paisa vasool nahi lagta")  # the library's approved examples take part
    r = client.post("/api/objections/eval", json={}).json()
    assert r["cases"] == 4 and r["ran_at"] and r["cost_inr"] == 0
    price = next(t for t in r["per_type"] if t["type"] == "price")
    assert (price["n"], price["tp"], price["fp"], price["fn"], price["precision"], price["recall"]) == (2, 2, 0, 0, 1.0, 1.0)
    assert r["hard_negatives"] == {"total": 1, "false_alarms": []}
    assert any(c["expected"] == "monsoon" and c["taken_for"] == "none" and c["count"] == 1 and c["examples"] == ["mausam kharab ho toh kya hoga"]
               for c in r["confusion"])  # the offline parsers do not know that phrase
    assert client.get("/api/objections/eval/last").json() == r


def test_eval_dry_run_estimates_the_llm_cases_when_live(tmp_path):
    async def interpret(text, record):
        return Interpretation(Intent.OTHER, {}, source="llm")

    client, _ = make(tmp_path, interpret=interpret)
    assert client.post("/api/objections/eval", json={"dry_run": True}).json()["estimate_inr"] > 0


# ---- learning: context, stats, search, analyze, runs

class FakeStore:
    def __init__(self, records):
        self.records, self.saved = {r.call_id: r for r in records}, []

    def load(self, call_id):
        if call_id not in self.records:
            raise FileNotFoundError(call_id)
        return self.records[call_id]

    def save(self, record):
        self.saved.append(record.call_id)


def learned_app(tmp_path, review=None, chat=object()):
    from test_learning import call  # the same call the learning tests use

    store = FakeStore([call()])
    lib = ObjectionLibrary(tmp_path / "lib")
    app = FastAPI()
    app.include_router(create_router(lib, chat=chat, cases=CASES, data_dir=tmp_path, store=store, review=review))
    return TestClient(app), lib, store


def test_analyze_saves_suggestions_returns_them_and_lists_the_run(tmp_path):
    from test_learning import REVIEW, fake_review

    client, lib, store = learned_app(tmp_path, review=fake_review(REVIEW))
    dry = client.post("/api/learning/analyze/c1", json={"dry_run": True}).json()
    assert dry["estimate_inr"] > 0 and lib.items(status="suggested") == []
    r = client.post("/api/learning/analyze/c1", json={}).json()
    assert r["call_id"] == "c1" and r["analyzed_turns"] == 5 and len(r["suggestions"]) == 3 and r["cost_inr"] > 0
    assert all(s["status"] == "suggested" and s["source"] in ("real_call", "new_question") and s["call_id"] == "c1" and s["reason"] for s in r["suggestions"])
    assert store.saved == ["c1"]
    run = client.get("/api/learning/runs").json()["runs"][0]
    assert run["call_id"] == "c1" and run["lead_name"] == "Pankaj" and run["suggestions"] == 3 and run["status"] == "ok"
    assert client.post("/api/learning/analyze/nope", json={}).status_code == 404


def test_source_filter_context_and_stats(tmp_path):
    from test_learning import REVIEW, fake_review

    client, lib, _ = learned_app(tmp_path, review=fake_review(REVIEW))
    lib.add("price", "rebuttal", "EMI के options हैं")
    lib.add("price", "example", "kuch aur")
    client.post("/api/learning/analyze/c1", json={})
    items = client.get("/api/objections?source=real_call").json()["items"]
    assert len(items) == 2 and all(i["source"] == "real_call" for i in items)  # (the third finding, an unanswered question, is a new question)
    assert len(client.get("/api/objections?source=new_question").json()["items"]) == 1
    mid = next(i for i in items if i["turn_index"] == 7)
    ctx = client.get(f"/api/objections/{mid['id']}/context").json()
    assert ctx["call_id"] == "c1" and ctx["turn_index"] == 7 and ctx["lead_name"] == "Pankaj" and ctx["started_at"] == 100.0
    assert ctx["before"] == {"speaker": "bot", "text": "हम free visit करते हैं"} and ctx["line"]["speaker"] == "customer"
    assert ctx["after"] == {"speaker": "bot", "text": "आपका bill कितना आता है?"}
    plain = client.get("/api/objections").json()["items"][1]
    assert client.get(f"/api/objections/{plain['id']}/context").status_code == 404 and client.get("/api/objections/zzz/context").status_code == 404
    stats = client.get("/api/objections/stats").json()["variants"]
    assert stats == [{"id": lib.items(kind="rebuttal", type="price")[0]["id"], "shown": 1, "recovered": 1, "booked": 1}]


def test_search_ranks_across_types_kinds_and_statuses_with_highlights(tmp_path):
    client, lib, _ = learned_app(tmp_path)
    lib.add("price", "example", "solar bahut mehenga hota hai")
    lib.add("trust", "rebuttal", "हम समझते हैं")
    lib.add("monsoon", "example", "baarish mein kya hoga", status="suggested", created_by="real_call")
    gone = lib.add("price", "example", "mehenga mehenga rejected one", status="suggested")
    lib.update(gone["id"], status="rejected")
    body = client.get("/api/objections/search", params={"q": "mehenga", "k": 5}).json()
    assert body["query"] == "mehenga" and [r["entry"]["text"] for r in body["results"]] == ["solar bahut mehenga hota hai"]
    r = body["results"][0]
    assert 0 < r["score"] <= 1 and r["highlights"] == [[12, 19]]
    both = client.get("/api/objections/search", params={"q": "baarish hoga"}).json()["results"]
    assert both[0]["entry"]["status"] == "suggested"
    assert client.get("/api/objections/search", params={"q": ""}).json()["results"] == []


def test_the_old_routes_are_unchanged(tmp_path):
    client, lib, _ = learned_app(tmp_path)
    assert client.post("/api/objections", json={"type": "price", "kind": "example", "text": "kharcha zyada"}).status_code == 201
    assert client.get("/api/objections").json()["types"][:2] == ["price", "monsoon"]


# ---- the History page: per-call learning, list fields, call_id filter

def test_call_learning_lists_the_moments_the_rebuttal_the_outcome_and_the_review(tmp_path):
    from test_learning import REVIEW, fake_review

    client, lib, _ = learned_app(tmp_path, review=fake_review(REVIEW))
    rebuttal = lib.add("price", "rebuttal", "EMI के options हैं")
    assert client.get("/api/calls/c1/learning").json()["review"] is None  # never analysed
    client.post("/api/learning/analyze/c1", json={})
    body = client.get("/api/calls/c1/learning").json()
    first = body["instances"][0]
    assert first == {"turn_index": 3, "kind": "objection", "detected": "price", "rebuttal_id": rebuttal["id"],
                     "rebuttal_text": "EMI के options हैं", "outcome": "recovered"}
    question = next(i for i in body["instances"] if i["turn_index"] == 11)
    assert question["kind"] == "question" and question["rebuttal_id"] is None and question["rebuttal_text"] is None
    assert {i["turn_index"] for i in body["instances"]} == {3, 11}  # "other" and "don't know" are not objection or question moments
    review = body["review"]
    assert review["model"] == "fake-model" and review["status"] == "ok" and review["cost_inr"] > 0 and review["at"]
    assert client.get("/api/calls/nope/learning").status_code == 404


def test_the_last_moment_of_a_booked_call_is_booked_and_of_a_lost_call_is_lost(tmp_path):
    from test_learning import call

    client, lib, store = learned_app(tmp_path)
    won = call()
    won.call_id = "won"
    won.turns = won.turns[:5]  # ends right after the rebuttal, as a booking
    lost = call(Outcome.NOT_QUALIFIED, "Not Interested")
    lost.call_id = "lost"
    lost.turns = lost.turns[:5]
    store.records.update(won=won, lost=lost)
    assert client.get("/api/calls/won/learning").json()["instances"][0]["outcome"] == "booked"
    assert client.get("/api/calls/lost/learning").json()["instances"][0]["outcome"] == "lost"


def test_the_library_can_be_filtered_by_call(tmp_path):
    from test_learning import REVIEW, fake_review

    client, lib, _ = learned_app(tmp_path, review=fake_review(REVIEW))
    client.post("/api/learning/analyze/c1", json={})
    lib.add("price", "example", "kuch aur")
    assert len(client.get("/api/objections?call_id=c1").json()["items"]) == 3
    assert client.get("/api/objections?call_id=other").json()["items"] == []


def test_the_context_and_the_list_carry_detected_finding_and_effect(tmp_path):
    from test_learning import REVIEW, fake_review

    client, lib, _ = learned_app(tmp_path, review=fake_review(REVIEW))
    client.post("/api/learning/analyze/c1", json={})
    item = next(i for i in client.get("/api/objections?source=real_call").json()["items"] if i["turn_index"] == 7)
    assert item["detected"] == "other" and item["finding"] == "missed" and item["effect"].startswith("Approve adds this as a 'Maintenance'")
    ctx = client.get(f"/api/objections/{item['id']}/context").json()
    assert (ctx["detected"], ctx["finding"], ctx["effect"], ctx["reason"]) == (item["detected"], item["finding"], item["effect"], item["reason"])


def test_patch_can_move_an_entry_to_another_type_or_topic(tmp_path):
    client, lib, _ = learned_app(tmp_path)
    lib.add("warranty_general", "example", "warranty kitni hoti hai")
    lib.add("warranty_general", "rebuttal", "expert visit पर बताया जाता है")
    s = lib.add("questions", "example", "kya inverter ka warranty alag hai", status="suggested", created_by="real_call", call_id="c1", turn_index=11)
    r = client.patch(f"/api/objections/{s['id']}", json={"type": "warranty_general", "status": "approved", "text": "inverter ki warranty alag hai kya"})
    assert r.status_code == 200 and r.json()["type"] == "warranty_general" and r.json()["status"] == "approved"
    assert lib.match_question("inverter ki warranty alag hai kya")["answer_id"] == "warranty_general"
    m = lib.add("price", "example", "kuch bhi", status="suggested", created_by="real_call", call_id="c1", turn_index=3, effect="old")
    r = client.patch(f"/api/objections/{m['id']}", json={"type": "trust"})
    assert r.json()["type"] == "trust" and r.json()["effect"].startswith("Approve adds this as a 'Trust'")


def test_a_type_change_is_validated_and_checked_for_duplicates(tmp_path):
    client, lib, _ = learned_app(tmp_path)
    lib.add("trust", "example", "bharosa nahi hai")
    mine = lib.add("price", "example", "bharosa nahi hai", status="suggested")
    r = client.patch(f"/api/objections/{mine['id']}", json={"type": "no_such_topic"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "invalid_type" and r.json()["detail"]["field"] == "type"
    r = client.patch(f"/api/objections/{mine['id']}", json={"type": "Bad Type!"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "invalid_type"
    r = client.patch(f"/api/objections/{mine['id']}", json={"type": "trust"})  # trust already has this phrasing, approved: the lesson is known
    assert r.status_code == 200 and r.json()["merged_into"] and r.json()["status"] == "rejected"
    assert lib.get(mine["id"])["type"] == "price"  # the closed suggestion keeps its own type
    assert client.patch(f"/api/objections/{mine['id']}", json={"type": "questions"}).json()["type"] == "questions"
    assert client.patch("/api/objections/nope", json={"type": "trust"}).status_code == 404


# ---- the Review tab: groups and labels, kind change, POST as a suggestion, past decisions

def test_the_list_carries_groups_and_friendly_labels_and_the_intent_ids(tmp_path):
    client, lib, _ = learned_app(tmp_path)
    lib.add("net_metering", "example", "net metering kya hai")
    body = client.get("/api/objections").json()
    assert body["groups"]["intents"] == ["annoyance", "feedback", "hurry", "hold", "callback", "dont_know", "dnc", "wrong_person", "repeat"]
    assert body["groups"]["objections"][0] == "price" and body["groups"]["questions"] == ["net_metering"]
    assert body["types"][-1] == "net_metering" and "annoyance" in body["types"]
    assert body["labels"]["annoyance"] == "Complaint or annoyance" and body["labels"]["price"] == "Price" and body["labels"]["net_metering"] == "Net metering"
    assert body["labels"]["questions"] == "Questions inbox"


def test_patch_can_change_the_kind_together_with_the_type(tmp_path):
    client, lib, _ = learned_app(tmp_path)
    neg = lib.add("price", "negative", "bill mehenga aata hai", status="suggested", created_by="real_call", call_id="c1", turn_index=3, effect="old")
    r = client.patch(f"/api/objections/{neg['id']}", json={"kind": "example", "type": "trust", "status": "approved"})
    assert r.status_code == 200 and (r.json()["kind"], r.json()["type"], r.json()["status"]) == ("example", "trust", "approved")
    assert r.json()["effect"].startswith("Approve adds this as a 'Trust' customer example")
    assert client.patch(f"/api/objections/{neg['id']}", json={"kind": "joke"}).status_code == 422
    lib.add("trust", "example", "kuch aur")
    dup = lib.add("price", "negative", "kuch aur", status="suggested")
    r = client.patch(f"/api/objections/{dup['id']}", json={"kind": "example", "type": "trust"})
    assert r.status_code == 200 and r.json()["merged_into"] and r.json()["status"] == "rejected"  # already known as a trust example
    assert lib.get(dup["id"])["kind"] == "negative"


def test_post_can_create_a_suggestion_and_the_claims_check_still_applies(tmp_path):
    client, lib, _ = learned_app(tmp_path)
    r = client.post("/api/objections", json={"type": "price", "kind": "rebuttal", "text": "आराम से देख लीजिए", "status": "suggested"})
    assert r.status_code == 201 and r.json()["status"] == "suggested" and r.json()["source"] == "console" and r.json()["created_by"] == "console"
    assert lib.pick("price", "rebuttal") is None  # a proposal is not spoken until it is approved
    r = client.post("/api/objections", json={"type": "price", "kind": "rebuttal", "text": "सिर्फ ₹500", "status": "suggested"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "claim_check"
    assert client.post("/api/objections", json={"type": "price", "kind": "example", "text": "x y", "status": "rejected"}).status_code == 422
    assert client.post("/api/objections", json={"type": "price", "kind": "example", "text": "naya example"}).json()["status"] == "approved"


def test_reviewed_lists_the_decided_suggestions_newest_first_and_an_undo_removes_them(tmp_path):
    client, lib, _ = learned_app(tmp_path)
    a = lib.add("price", "example", "ek", status="suggested", created_by="real_call")
    b = lib.add("trust", "example", "do", status="suggested", created_by="ai")
    c = lib.add("trust", "example", "teen", status="suggested", created_by="ai")
    lib.add("price", "example", "approved from the start")
    client.patch(f"/api/objections/{a['id']}", json={"status": "approved"})
    client.patch(f"/api/objections/{b['id']}", json={"status": "rejected"})
    items = client.get("/api/objections/reviewed").json()["items"]
    assert [i["text"] for i in items] == ["do", "ek"] and [i["decision"] for i in items] == ["rejected", "approved"]
    assert all(i["reviewed_by"] == "console" and i["reviewed_at"] for i in items) and items[0]["source"] == "ai"
    assert c["id"] not in [i["id"] for i in items]
    r = client.patch(f"/api/objections/{b['id']}", json={"status": "suggested"})  # undo
    assert r.json()["status"] == "suggested"
    assert [i["text"] for i in client.get("/api/objections/reviewed").json()["items"]] == ["ek"]
    assert client.get("/api/objections?status=rejected").json()["items"] == []


# ---- what a person writes for the bot to say is put into the bot's Hindi

def rewriting_app(tmp_path, reply):
    from voice_agent.nlu.rewrite import rewrite_for_bot  # noqa: F401  (the module under test is used by the router)

    calls = []

    def rewrite_chat(messages):
        calls.append(messages[1]["content"])
        if isinstance(reply, Exception):
            raise reply
        return json.dumps({"text": reply})

    lib = ObjectionLibrary(tmp_path / "lib")
    app = FastAPI()
    app.include_router(create_router(lib, cases=CASES, data_dir=tmp_path, rewrite_chat=rewrite_chat))
    return TestClient(app), lib, calls


def test_an_english_answer_is_converted_before_it_is_saved_and_the_original_is_kept(tmp_path):
    client, lib, calls = rewriting_app(tmp_path, "हम free visit पर सब समझा सकती हैं.")
    r = client.post("/api/objections", json={"type": "price", "kind": "rebuttal", "text": "We can explain everything on a free visit", "status": "suggested"})
    assert r.status_code == 201
    e = r.json()
    assert e["text"] == "हम free visit पर सब समझा सकती हैं." and e["original_text"] == "We can explain everything on a free visit" and e["source"] == "console"
    assert calls == ["We can explain everything on a free visit"]


def test_hindi_text_and_customer_examples_are_stored_as_typed_with_no_original_text(tmp_path):
    client, lib, calls = rewriting_app(tmp_path, "unused")
    hindi = client.post("/api/objections", json={"type": "price", "kind": "rebuttal", "text": "हम visit पर सब समझा देंगे"}).json()
    example = client.post("/api/objections", json={"type": "price", "kind": "example", "text": "it is too expensive for me"}).json()
    assert hindi["text"] == "हम visit पर सब समझा देंगे" and "original_text" not in hindi
    assert example["text"] == "it is too expensive for me" and "original_text" not in example and calls == []


def test_the_claims_check_runs_on_the_converted_text(tmp_path):
    client, lib, calls = rewriting_app(tmp_path, "सिर्फ ₹500 में हो जाएगा")  # the model slipped a price in
    r = client.post("/api/objections", json={"type": "price", "kind": "rebuttal", "text": "We will explain it on the visit"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "claim_check"
    client, lib, calls = rewriting_app(tmp_path / "b", "हम visit पर समझा देंगे")
    assert client.post("/api/objections", json={"type": "price", "kind": "rebuttal", "text": "It will be only 500 rupees"}).status_code == 201  # the check is on what is stored


def test_a_failed_conversion_saves_the_original_with_a_reason_and_never_blocks(tmp_path):
    client, lib, calls = rewriting_app(tmp_path, RuntimeError("model down"))
    r = client.post("/api/objections", json={"type": "price", "kind": "rebuttal", "text": "We explain on the visit"})
    assert r.status_code == 201 and r.json()["text"] == "We explain on the visit" and r.json()["reason"] == "Not converted: model down"
    assert "original_text" not in r.json()
    client, lib, _ = learned_app(tmp_path / "c")  # no rewriting model at all
    r = client.post("/api/objections", json={"type": "price", "kind": "rebuttal", "text": "We explain on the visit"})
    assert r.status_code == 201 and r.json()["reason"].startswith("Not converted: ")


def test_editing_the_text_converts_again_and_a_failure_appends_to_the_existing_reason(tmp_path):
    client, lib, calls = rewriting_app(tmp_path, "हम visit पर बता देंगे")
    e = lib.add("price", "rebuttal", "पुराना जवाब", status="suggested", created_by="real_call", reason="from a call")
    r = client.patch(f"/api/objections/{e['id']}", json={"text": "We will tell you on the visit"})
    assert r.status_code == 200 and r.json()["text"] == "हम visit पर बता देंगे" and r.json()["original_text"] == "We will tell you on the visit"
    r = client.patch(f"/api/objections/{e['id']}", json={"text": "फिर से हिंदी में लिखा"})
    assert r.json()["text"] == "फिर से हिंदी में लिखा" and "original_text" not in r.json()  # Hindi now: nothing to keep
    r = client.patch(f"/api/objections/{e['id']}", json={"status": "approved"})  # no text: no call
    assert calls == ["We will tell you on the visit"] and r.json()["status"] == "approved"
    client, lib, _ = rewriting_app(tmp_path / "d", RuntimeError("down"))
    e = lib.add("price", "rebuttal", "पुराना जवाब", status="suggested", reason="from a call")
    r = client.patch(f"/api/objections/{e['id']}", json={"text": "Another English answer"})
    assert r.json()["text"] == "Another English answer" and r.json()["reason"] == "from a call. Not converted: down"


def test_a_dropped_product_term_is_flagged_in_the_reason_and_nothing_is_blocked(tmp_path):
    client, lib, calls = rewriting_app(tmp_path, "हमारे expert free visit पर सब समझा देंगे")  # the model lost "financing options"
    r = client.post("/api/objections", json={"type": "price", "kind": "rebuttal", "text": "Financing options exist and our expert explains on the free visit"})
    assert r.status_code == 201 and r.json()["reason"] == "Check: may have dropped 'financing'" and r.json()["original_text"]
    assert len(calls) == 1  # no retry
    clean = client.post("/api/objections", json={"type": "trust", "kind": "rebuttal", "text": "Our expert explains on the free visit"}).json()
    assert clean["reason"] is None
    e = lib.add("monsoon", "rebuttal", "पुराना जवाब", status="suggested", created_by="real_call", reason="from a call")
    r = client.patch(f"/api/objections/{e['id']}", json={"text": "EMI plans are explained by our expert"})
    assert r.json()["reason"] == "from a call. Check: may have dropped 'emi'"


def test_retyping_a_suggestion_into_something_already_known_closes_it_instead_of_failing(tmp_path):
    client, lib, _ = learned_app(tmp_path)
    known = lib.add("annoyance", "example", "आप बहुत सवाल पूछ रहे हैं।")  # approved, as the seed has it
    s = lib.add("think_later", "example", "आप बहुत सवाल पूछ रहे हैं", status="suggested", created_by="real_call", call_id="c1", turn_index=3)
    r = client.patch(f"/api/objections/{s['id']}", json={"type": "annoyance", "status": "approved"})
    assert r.status_code == 200
    body = r.json()
    assert body["merged_into"] == known["id"] and body["status"] == "rejected" and body["reason"] == f"Already known as Complaint or annoyance ({known['id']})"
    assert (body["type"], body["kind"]) == ("think_later", "example") and len(lib.items(type="annoyance", kind="example")) == 1  # (the closed suggestion keeps its own type)
    assert [i["id"] for i in client.get("/api/objections/reviewed").json()["items"]] == [s["id"]]
    audit = (lib.dir / "objections_audit.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(audit[-1])["action"] == "update" and json.loads(audit[-1])["after"]["status"] == "rejected"


def test_every_other_duplicate_still_fails(tmp_path):
    client, lib, _ = learned_app(tmp_path)
    lib.add("annoyance", "example", "bahut sawal")
    approved = lib.add("think_later", "example", "bahut sawal", status="approved")  # not a suggestion
    assert client.patch(f"/api/objections/{approved['id']}", json={"type": "annoyance"}).status_code == 422
    sug = lib.add("think_later", "example", "bahut sawal poochhte", status="suggested")
    lib.add("annoyance", "example", "bahut sawal poochhte", status="suggested")  # the twin is only a suggestion too
    r = client.patch(f"/api/objections/{sug['id']}", json={"type": "annoyance"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "duplicate" and lib.get(sug["id"])["type"] == "think_later"
    plain = lib.add("annoyance", "example", "ek aur", status="suggested")
    lib.add("annoyance", "example", "ek aur do", status="approved")
    r = client.patch(f"/api/objections/{plain['id']}", json={"text": "ek aur do"})  # an edit of the text, not a re-type
    assert r.status_code == 422 and r.json()["detail"]["code"] == "duplicate"
