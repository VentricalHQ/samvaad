"""Learning from every call: instances, stats and suggested library entries. The reviewing LLM is a fake."""
import json

import pytest

from voice_agent import learning
from voice_agent.flow.record import CallRecord, Outcome, Turn
from voice_agent.nlu import parsers
from voice_agent.objections import ObjectionLibrary


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


def customer(text, intent="answer", detected=None, source="parser"):
    return Turn("customer", text, 0.0, intent=intent, detected=detected, source=source)


def bot(line_id, text):
    return Turn("bot", text, 0.0, line_id=line_id)


def call(outcome=Outcome.QUALIFIED, sub="Meeting Scheduled"):
    return CallRecord("c1", "Pankaj", 100.0, outcome=outcome, sub_outcome=sub, turns=[
        bot("greet_identity", "नमस्ते Pankaj जी"),                                            # 0
        customer("haan boliye"),                                                              # 1
        bot("ask_open", "तो बताइए, solar के बारे में क्या सोच रहे थे?"),                         # 2
        customer("solar mehenga hota hai", "objection", "price"),                             # 3  detected, parser
        bot("rebuttal_price", "EMI के options हैं"),                                          # 4
        customer("achha aur batao", "other", None, "llm"),                                    # 5  other
        bot("pitch_short", "हम free visit करते हैं"),                                          # 6
        customer("sab theek lekin panel ka kharcha kaun dega bijli gayi toh", "other", None, "llm"),  # 7  missed
        bot("ask_bill", "आपका bill कितना आता है?"),                                           # 8
        customer("nahi pata", "dont_know"),                                                   # 9
        bot("ask_roof_type_help", "ऊपर छत पर लेंटर है या टीन?"),                               # 10
        customer("kya inverter ka warranty alag se milta hai", "question", None, "llm"),      # 11 unanswered
        bot("question_noted", "आपका सवाल note कर लिया"),                                      # 12
        customer("3000"),                                                                     # 13
        bot("close_offer", "कल सुबह, दोपहर या शाम?"),                                         # 14
    ])


def lib(tmp_path):
    L = ObjectionLibrary(tmp_path / "lib")
    L.add("price", "rebuttal", "EMI के options हैं")
    L.add("warranty_general", "example", "warranty kitni milti hai")  # a topic of the Q&A bank
    L.add("warranty_general", "rebuttal", "warranty expert visit पर बताई जाती है", defer=True)
    return L


REVIEW = {  # the shape of nlu.review.run_review's "review"
    "missed": [{"turn_index": 7, "text": "sab theek lekin panel ka kharcha kaun dega bijli gayi toh", "suggested_type": "maintenance",
                "reason": "asks who pays for repair"}],
    "mislabeled": [],
    "false_alarms": [{"turn_index": 3, "text": "solar mehenga hota hai", "detected": "price", "reason": "a remark, not a refusal"}],
    "unanswered_questions": [{"turn_index": 11, "text": "kya inverter ka warranty alag se milta hai", "topic": "warranty_general",
                              "reason": "a bank topic exists but nothing matched"}],
}


def fake_review(result=REVIEW, seen=None, model="fake-model"):
    def review(chat, turns, detected, scrub_terms=()):
        if seen is not None:
            seen.update(turns=turns, detected=detected, scrub_terms=scrub_terms)
        return {"model": model, "review": result}
    return review


def test_every_objection_question_dont_know_or_other_turn_becomes_an_instance(tmp_path):
    L = lib(tmp_path)
    r = learning.analyze_call_sync(call(), L, chat=None, data_dir=tmp_path)
    rows = [json.loads(x) for x in (tmp_path / "learning" / "instances.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [x["turn_index"] for x in rows] == [3, 5, 7, 9, 11] and r.instances == 5
    first = rows[0]
    assert first["call_id"] == "c1" and first["text"] == "solar mehenga hota hai" and first["detected"] == {"intent": "objection", "type": "price"}
    assert first["source"] == "parser" and first["response_line_id"] == "rebuttal_price" and first["next"] == "continued"
    assert rows[-1]["next"] == "continued" and rows[1]["source"] == "llm" and rows[3]["detected"]["intent"] == "dont_know"


def test_the_last_instance_ends_with_how_the_call_ended(tmp_path):
    rec = call(Outcome.CALLBACK, "Call Back - Interested")
    rec.turns = rec.turns[:6]
    rec.turns.append(customer("baad mein baat karte hain", "objection", "think_later"))
    rec.turns.append(bot("ask_callback_time", "kab call karun?"))
    rows = learning.instances_for(rec)
    assert rows[-1]["next"] == "callback"
    for outcome, sub, want in [(Outcome.HANDOVER, "Handover", "handover"), (Outcome.NOT_QUALIFIED, "Not Interested", "ended"),
                               (Outcome.QUALIFIED, "Meeting Scheduled", "booked")]:
        rec.outcome, rec.sub_outcome = outcome, sub
        assert learning.instances_for(rec)[-1]["next"] == want


def test_the_review_findings_become_suggested_library_entries_never_approved(tmp_path):
    L = lib(tmp_path)
    seen = {}
    r = learning.analyze_call_sync(call(), L, chat=object(), review=fake_review(seen=seen), data_dir=tmp_path)
    assert r.status == "ok" and len(r.suggestions) == 3
    kinds = {(s["type"], s["kind"]): s for s in r.suggestions}
    ex = kinds[("maintenance", "example")]
    assert ex["status"] == "suggested" and ex["source"] == "real_call" and ex["call_id"] == "c1" and ex["turn_index"] == 7
    assert ex["reason"] == "asks who pays for repair" and ex["context"]["line"] == ex["text"]
    assert ex["context"]["before"] == "हम free visit करते हैं"
    neg = kinds[("price", "negative")]  # detected as price, the review says it is not an objection
    assert neg["turn_index"] == 3 and neg["status"] == "suggested"
    q = kinds[("warranty_general", "example")]  # an existing bank topic
    assert q["turn_index"] == 11
    assert all(i["status"] == "suggested" for i in L.items(kind="example") if i["created_by"] == "real_call")
    assert L.pick("maintenance", "rebuttal") is None  # nothing is spoken: no approval, no rebuttal text was made
    assert parsers.parse_objection("sab theek lekin panel ka kharcha kaun dega bijli gayi toh") is None
    assert seen["detected"][3] == "price" and seen["detected"][1] == "answer" and seen["turns"][0].speaker == "bot"
    assert seen["scrub_terms"] == ("Pankaj",)


def test_an_unknown_topic_goes_to_the_questions_inbox_and_an_unknown_type_is_skipped(tmp_path):
    L = lib(tmp_path)
    review = {"missed": [{"turn_index": 7, "text": "x y z w", "suggested_type": "weather", "reason": "r"}], "mislabeled": [],
              "false_alarms": [], "unanswered_questions": [{"turn_index": 11, "text": "kya ye sab kuch alag hai", "topic": "brand_new_topic", "reason": "r"}]}
    r = learning.analyze_call_sync(call(), L, chat=object(), review=fake_review(review), data_dir=tmp_path)
    assert [(s["type"], s["kind"]) for s in r.suggestions] == [("questions", "example")]


def test_near_duplicates_of_existing_entries_and_rejected_ones_are_not_suggested_again(tmp_path):
    L = lib(tmp_path)
    L.add("maintenance", "example", "sab theek lekin panel ka kharcha kaun dega bijli gayi toh")  # already known (approved)
    rej = L.add("price", "negative", "solar mehenga hota hai ", status="suggested")
    L.update(rej["id"], status="rejected")
    r = learning.analyze_call_sync(call(), L, chat=object(), review=fake_review(), data_dir=tmp_path)
    assert [(s["type"], s["kind"]) for s in r.suggestions] == [("warranty_general", "example")]
    again = learning.analyze_call_sync(call(), L, chat=object(), review=fake_review(), data_dir=tmp_path)
    assert again.suggestions == []  # the same call analysed twice suggests nothing twice


def test_the_cost_is_recorded_on_the_run_and_in_the_record(tmp_path):
    rec = call()
    rec.cost_inr = 1.0
    r = learning.analyze_call_sync(rec, lib(tmp_path), chat=object(), review=fake_review(), data_dir=tmp_path)
    assert r.cost_inr > 0 and rec.cost_inr == pytest.approx(1.0 + r.cost_inr, abs=1e-3)
    runs = learning.runs(tmp_path)
    assert runs[0]["call_id"] == "c1" and runs[0]["suggestions"] == 3 and runs[0]["status"] == "ok" and runs[0]["cost_inr"] == r.cost_inr
    assert runs[0]["lead_name"] == "Pankaj" and runs[0]["id"] and runs[0]["at"] and runs[0]["model"] == "fake-model"


def test_a_failing_review_still_stores_instances_and_stats_and_reports_the_error(tmp_path):
    def broken(chat, turns, detected, scrub_terms=()):
        raise RuntimeError("llm down")

    r = learning.analyze_call_sync(call(), lib(tmp_path), chat=object(), review=broken, data_dir=tmp_path)
    assert r.status == "error" and "llm down" in r.error and r.instances == 5 and r.suggestions == [] and r.cost_inr == 0
    assert learning.runs(tmp_path)[0]["status"] == "error" and learning.runs(tmp_path)[0]["error"]


def test_without_a_chat_only_the_deterministic_part_runs(tmp_path):
    r = learning.analyze_call_sync(call(), lib(tmp_path), chat=None, data_dir=tmp_path)
    assert r.status == "ok" and r.cost_inr == 0 and r.instances == 5
    assert [(s["source"], s["type"], s["turn_index"], s.get("draft_answer")) for s in r.suggestions] == [("new_question", "questions", 11, None)]  # (the question the bot noted: no review, no draft)


def test_stats_count_what_was_shown_recovered_and_booked_per_rebuttal_entry_and_are_idempotent(tmp_path):
    L = lib(tmp_path)
    entry_id = L.items(kind="rebuttal", type="price")[0]["id"]
    learning.analyze_call_sync(call(), L, chat=None, data_dir=tmp_path)
    learning.analyze_call_sync(call(), L, chat=None, data_dir=tmp_path)  # a re-run does not count twice
    lost = call(Outcome.NOT_QUALIFIED, "Not Interested")
    lost.call_id = "c2"
    lost.turns = lost.turns[:5]  # ends right after the rebuttal
    learning.analyze_call_sync(lost, L, chat=None, data_dir=tmp_path)
    stats = {v["id"]: v for v in learning.stats(tmp_path)["variants"]}
    assert stats[entry_id] == {"id": entry_id, "shown": 2, "recovered": 1, "booked": 1}


def test_a_line_that_is_not_in_the_library_is_keyed_by_line_id_and_text(tmp_path):
    rec = call()
    rec.turns[4] = bot("rebuttal_price", "कोई और शब्द")
    learning.analyze_call_sync(rec, ObjectionLibrary(tmp_path / "empty"), chat=None, data_dir=tmp_path)
    ids = [v["id"] for v in learning.stats(tmp_path)["variants"]]
    assert len(ids) == 1 and ids[0].startswith("rebuttal_price:")


def test_the_estimate_is_small_and_needs_no_model(tmp_path):
    est = learning.estimate_inr(call())
    assert 0 < est < 1


# ---- both sides real: Track B's run_review and the async hook the session calls, with only the model faked

async def test_the_session_hook_runs_the_real_reviewer_and_stores_suggestions(tmp_path):
    from types import SimpleNamespace

    from voice_agent.store import CallStore

    replies = []

    def chat(messages):  # the model: it sees the numbered transcript and answers in the contract's JSON
        replies.append(messages)
        return json.dumps({
            "missed": [{"turn_index": 7, "suggested_type": "maintenance", "reason": "asks who pays for repair"}],
            "mislabeled": [{"turn_index": 3, "suggested_type": "maintenance", "reason": "about upkeep, not cost"}],
            "false_alarms": [{"turn_index": 5, "reason": "not an objection"}],
            "unanswered_questions": [{"turn_index": 11, "topic": "Inverter Warranty!", "reason": "a real question"}],
        })

    chat.model_name = "fake-reviewer"
    settings = SimpleNamespace(data_dir=tmp_path)
    L = lib(tmp_path)
    rec = call()
    rec.lead_name = "Pankaj"
    rec.turns[1] = customer("haan Pankaj bol raha hoon, number 9876543210", "answer")
    CallStore(tmp_path).save(rec)
    count = await learning.analyze_call(rec, chat=chat, library=L, settings=settings)
    assert count == 3 and "[5]" in replies[0][1]["content"]
    suggested = L.items(status="suggested")
    by = {(s["type"], s["kind"], s["turn_index"]) for s in suggested}
    assert ("maintenance", "example", 7) in by and ("maintenance", "example", 3) in by and ("questions", "example", 11) in by
    assert all(s["source"] in ("real_call", "new_question") and s["call_id"] == "c1" and s["reason"] for s in suggested)
    assert next(s for s in suggested if s["turn_index"] == 11)["source"] == "new_question"
    assert not any(s["kind"] == "rebuttal" for s in suggested)
    run = learning.runs(tmp_path)[0]
    assert run["model"] == "fake-reviewer" and run["suggestions"] == 3 and run["status"] == "ok"
    assert CallStore(tmp_path).load("c1").cost_inr > 0  # the review's cost was saved with the call


async def test_a_reviewer_that_returns_junk_stores_nothing_and_does_not_fail_the_hook(tmp_path):
    from types import SimpleNamespace

    rec = call()
    count = await learning.analyze_call(rec, chat=lambda m: "this is not json", library=lib(tmp_path), settings=SimpleNamespace(data_dir=tmp_path))
    assert count == 1 and learning.runs(tmp_path)[0]["status"] == "ok"  # (junk from the reviewer: only the noted question is listed, with no draft)


# ---- calls recorded before the controller kept intent/detected: read off the next bot line

def legacy_call():
    def c(text):
        return Turn("customer", text, 0.0)

    return CallRecord("old", "Pankaj", 100.0, outcome=Outcome.NOT_QUALIFIED, sub_outcome="Not Interested", turns=[
        bot("greet_identity", "नमस्ते"),                                   # 0
        c("haan"),                                                          # 1 answer
        bot("ask_open", "बताइए"),                                           # 2
        c("अभी तो possible नहीं available नहीं अभी"),                         # 3 -> not_interested
        bot("rebuttal_not_interested", "समझ सकती हूँ"),                      # 4
        bot("ask_open", "तो बताइए"),                                         # 5
        c("kya warranty milti hai"),                                        # 6 -> faq question
        bot("faq_warranty_general", "warranty ..."),                         # 7
        c("net metering kya hai"),                                          # 8 -> bank question
        bot("qa_net_metering", "grid ..."),                                  # 9
        c("hmm kuch alag sawal"),                                           # 10 -> noted
        bot("question_noted", "note kar liya"),                              # 11
        c("kal shaam 5 baje"),                                              # 12 -> callback
        bot("ask_callback_time", "kab"),                                    # 13
        c("blah blah"),                                                     # 14 -> the same ask again
        bot("ask_callback_time", "kab"),                                    # 15
        c("hold karo"),                                                     # 16
        bot("hold_ok", "ok"),                                               # 17
        c("pehle visit hui thi koi nahi aaya"),                             # 18
        bot("issue_ack", "samajh sakti hoon"), bot("issue_route", "support"),  # 19, 20
        c("call mat karo"),                                                 # 21
        bot("dnc_close", "ok"),                                             # 22
    ])


def test_a_legacy_record_gets_its_detections_from_the_bot_line_that_followed(tmp_path):
    rows = learning.instances_for(legacy_call())
    got = [(r["turn_index"], r["detected"]["intent"], r["detected"]["type"], r["source"]) for r in rows]
    assert got == [(3, "objection", "not_interested", "inferred"), (6, "question", "warranty_general", "inferred"),
                   (8, "question", "net_metering", "inferred"), (10, "question", None, "inferred"), (14, "other", None, "inferred")]
    assert rows[0]["response_line_id"] == "rebuttal_not_interested"


def test_the_reviewer_is_told_the_inferred_labels_too(tmp_path):
    seen = {}
    learning.analyze_call_sync(legacy_call(), lib(tmp_path), chat=object(), review=fake_review({"missed": [], "mislabeled": [], "false_alarms": [],
                                                                                                 "unanswered_questions": []}, seen=seen),
                               data_dir=tmp_path)
    d = seen["detected"]
    assert d[3] == "not_interested" and d[6] == "warranty_general" and d[12] == "callback" and d[16] == "hold" and d[18] == "issue"
    assert d[21] == "dnc" and d[1] == "nothing" and d[14] == "other"


def test_recorded_detections_win_over_inference(tmp_path):
    rec = legacy_call()
    rec.turns[3].intent, rec.turns[3].detected, rec.turns[3].source = "objection", "trust", "llm"
    row = learning.instances_for(rec)[0]
    assert row["detected"] == {"intent": "objection", "type": "trust"} and row["source"] == "llm"


# ---- the inbox says what approving does

def test_every_suggestion_says_what_the_bot_thought_what_the_review_found_and_what_approving_does(tmp_path):
    r = learning.analyze_call_sync(call(), lib(tmp_path), chat=object(), review=fake_review(), data_dir=tmp_path)
    by = {s["turn_index"]: s for s in r.suggestions}
    missed, false_alarm, question = by[7], by[3], by[11]
    assert (missed["finding"], missed["detected"]) == ("missed", "other")
    assert missed["effect"] == "Approve adds this as a 'Maintenance' customer example, so similar remarks are recognised as that."
    assert (false_alarm["finding"], false_alarm["detected"]) == ("false_alarm", "price")
    assert false_alarm["effect"] == ("Approve adds this as a look-alike for 'Price', so similar remarks are no longer treated as a price "
                                     "objection.")
    assert (question["finding"], question["detected"]) == ("unanswered_question", "question")
    assert question["effect"] == "Approve adds this as a customer question for 'warranty general'."


def test_a_mislabeled_finding_and_a_new_question_topic_have_their_own_wording(tmp_path):
    review = {"missed": [], "false_alarms": [], "mislabeled": [{"turn_index": 3, "text": "solar mehenga hota hai", "suggested_type": "think_later",
                                                                  "detected": "price", "reason": "wants time"}],
              "unanswered_questions": [{"turn_index": 11, "text": "kya inverter ka warranty alag se milta hai", "topic": "new_topic", "reason": "r"}]}
    r = learning.analyze_call_sync(call(), lib(tmp_path), chat=object(), review=fake_review(review), data_dir=tmp_path)
    by = {s["turn_index"]: s for s in r.suggestions}
    assert by[3]["finding"] == "mislabeled" and by[3]["detected"] == "price"
    assert by[3]["effect"] == "Approve adds this as a 'Think it over (later)' customer example, so similar remarks are recognised as that."
    assert by[11]["type"] == "questions" and "Questions inbox" in by[11]["effect"]


def test_older_suggestions_are_explained_when_the_library_loads_once_only(tmp_path):
    from voice_agent.store import CallStore

    CallStore(tmp_path).save(call())
    d = tmp_path
    L = ObjectionLibrary(d)
    old = [L.add("maintenance", "example", "sab theek lekin kharcha kaun dega", status="suggested", created_by="real_call", call_id="c1",
                 turn_index=7, reason="r"),
           L.add("price", "negative", "solar mehenga hota hai", status="suggested", created_by="real_call", call_id="c1", turn_index=3),
           L.add("questions", "example", "inverter ka warranty", status="suggested", created_by="real_call", call_id="c1", turn_index=11),
           L.add("trust", "example", "gone call", status="suggested", created_by="real_call", call_id="missing", turn_index=2)]
    again = ObjectionLibrary(d)
    got = {i["id"]: i for i in again.items(status="suggested")}
    assert (got[old[0]["id"]]["finding"], got[old[0]["id"]]["detected"]) == ("missed", "other")
    assert (got[old[1]["id"]]["finding"], got[old[1]["id"]]["detected"]) == ("false_alarm", "price")
    assert (got[old[2]["id"]]["finding"], got[old[2]["id"]]["detected"]) == ("unanswered_question", "question")
    assert (got[old[3]["id"]]["finding"], got[old[3]["id"]]["detected"]) == ("missed", "nothing")  # the call is gone
    assert all(i["effect"].startswith("Approve") for i in got.values())
    audit = (d / "objections_audit.jsonl").read_text(encoding="utf-8")
    ObjectionLibrary(d)  # a third load changes nothing
    assert (d / "objections_audit.jsonl").read_text(encoding="utf-8") == audit
    assert audit.count('"action": "migrate"') == 4


def test_the_migration_keeps_what_a_suggestion_already_has(tmp_path):
    L = ObjectionLibrary(tmp_path)
    e = L.add("price", "example", "kuch", status="suggested", created_by="real_call", call_id="x", turn_index=1, finding="mislabeled",
              detected="trust", effect="custom words")
    got = ObjectionLibrary(tmp_path).get(e["id"])
    assert (got["finding"], got["detected"], got["effect"]) == ("mislabeled", "trust", "custom words")


# ---- the shadow classifier's agreement is stored on the analysis

def test_the_shadow_classifiers_agreement_is_stored_on_the_run(tmp_path):
    rec = call()
    rec.turns[3].shadow = {"label": "price"}  # agrees with the live "price"
    rec.turns[5].shadow = {"label": "annoyance"}  # the live reading was "other"
    r = learning.analyze_call_sync(rec, lib(tmp_path), chat=None, data_dir=tmp_path)
    assert r.shadow["n"] == 2 and r.shadow["agree"] == 1 and r.shadow["pct"] == 50.0
    assert learning.runs(tmp_path)[0]["shadow"]["n"] == 2


def test_a_call_without_shadow_readings_has_no_agreement_and_the_turn_roundtrips(tmp_path):
    r = learning.analyze_call_sync(call(), lib(tmp_path), chat=None, data_dir=tmp_path)
    assert r.shadow is None and learning.runs(tmp_path)[0]["shadow"] is None
    rec = call()
    rec.turns[3].shadow = {"label": "price", "p": 0.9}
    assert CallRecord.from_dict(rec.to_dict()).turns[3].shadow == {"label": "price", "p": 0.9}


# ---- the shadow reply chooser's agreement with the controller is stored on the analysis

def test_the_reply_choosers_agreement_is_stored_on_the_run(tmp_path):
    rec = call()
    rec.turns[3].chooser = {"agree": True, "branch": "ask", "label": "price", "controller_pick": "ask_meter", "ranked": [{"id": "ask_meter", "score": 0.4}],
                            "guess": False, "chooser_version": "1.0.0"}
    rec.turns[5].chooser = {"agree": False, "branch": "rebuttal", "label": "other", "controller_pick": "rebuttal_price", "ranked": [{"id": "ack_1", "score": 0.3}],
                            "guess": True, "chooser_version": "1.0.0"}
    r = learning.analyze_call_sync(rec, lib(tmp_path), chat=None, data_dir=tmp_path)
    assert r.chooser["n"] == 2 and r.chooser["agree"] == 1 and r.chooser["by_branch"]["rebuttal"] == {"n": 1, "agree": 0}
    assert learning.runs(tmp_path)[0]["chooser"]["pct"] == 50.0
    (tmp_path / "b").mkdir()
    plain = learning.analyze_call_sync(call(), lib(tmp_path / "b"), chat=None, data_dir=tmp_path / "b")
    assert plain.chooser is None  # no readings: nothing reported
    from voice_agent.flow.record import CallRecord

    assert CallRecord.from_dict(rec.to_dict()).turns[3].chooser["controller_pick"] == "ask_meter"  # the field survives record.json
