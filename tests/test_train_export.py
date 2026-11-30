"""The training-set export: every labelled utterance, once."""
import json

import pytest
import yaml

from voice_agent.objections import ObjectionLibrary
from voice_agent.train import export as E


def entry(type_, kind, text, created_by="seed", status="approved"):
    return {"id": text, "type": type_, "kind": kind, "text": text, "status": status, "created_by": created_by, "flows": ["all"], "updated_at": "x"}


def test_library_examples_and_look_alikes_become_labelled_rows_and_bot_lines_are_left_out():
    rows = E.library_rows([
        entry("price", "example", "bahut mehenga hai"), entry("price", "negative", "bill mehenga aata hai"), entry("hurry", "example", "jaldi boliye"),
        entry("net_metering", "example", "net metering kya hai", "console"), entry("price", "rebuttal", "समझ सकती हूँ"),
        entry("trust", "example", "fraud lagta hai", "real_call", "suggested"), entry("trust", "example", "scam hai kya", "ai", "rejected"),
        entry("dnc", "negative", "call cut ho gayi", "human_call")])
    got = {(r["text"], r["label"], r["label_kind"], r["source"], r["status"]) for r in rows}
    assert got == {("bahut mehenga hai", "price", "objection", "seed", "approved"), ("bill mehenga aata hai", "none", "objection", "seed", "approved"),
                   ("jaldi boliye", "hurry", "intent", "seed", "approved"), ("net metering kya hai", "net_metering", "question", "seed", "approved"),
                   ("fraud lagta hai", "trust", "objection", "real_call", "suggested"), ("scam hai kya", "trust", "objection", "synthetic", "rejected"),
                   ("call cut ho gayi", "none", "intent", "human_call", "approved")}


def make_root(tmp_path):
    root = tmp_path / "root"
    (root / "evals").mkdir(parents=True)
    (root / "tests" / "personas").mkdir(parents=True)
    (root / "evals" / "utterances.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in [
        {"id": "a", "stage": "bill", "text": "pata nahi", "expect": {"intent": "dont_know"}},
        {"id": "b", "stage": "bill", "text": "aap bahut sawal puchhte hain", "expect": {"intent": "complaint"}},
        {"id": "c", "stage": "bill", "text": "baad mein call karna", "expect": {"intent": ["busy", "callback"]}},
        {"id": "d", "stage": "bill", "text": "3000", "expect": {"intent": "answer", "fields": {"bill_amount": 3000}}},
        {"id": "e", "stage": "bill", "text": "visit free hai kya", "expect": {"intent": "question", "faq_id": "visit_free"}},
        {"id": "f", "stage": "bill", "text": "papa se puchna padega", "expect": {"intent": "ask_family"}},
        {"id": "g", "stage": "bill", "text": "kuch objection", "expect": {"intent": "objection"}},
        {"id": "h", "stage": "bill", "text": "meter ka sawal", "expect": {"fields": {"meter_status": "self"}}}]), encoding="utf-8")
    (root / "evals" / "objections.jsonl").write_text("# comment\n" + "\n".join(json.dumps(x, ensure_ascii=False) for x in [
        {"id": "o1", "stage": "interest", "text": "solar bahut mehenga", "expect": {"intent": "objection", "objection_type": "price"}, "source": "real"},
        {"id": "o2", "stage": "bill", "text": "bill mehenga aata hai", "expect": {"intent": ["answer"], "no_objection": True}, "source": "synthetic"}]), encoding="utf-8")
    (root / "evals" / "questions.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in [
        {"id": "q1", "text": "net metering kya hota hai", "expect": {"answer_id": "net_metering"}},
        {"id": "q2", "text": "3000 aata hai", "expect": {"answer_id": None}}]), encoding="utf-8")
    (root / "tests" / "personas" / "p.yaml").write_text(yaml.safe_dump({"name": "Pankaj", "lines": [
        "haan", "haan", "haan", "haan", "solar toh mehenga hota hai", "haan", "3000", "आप बहुत सवाल पूछ रहे हैं"], "expect": {"outcome": "x"}}, allow_unicode=True),
        encoding="utf-8")
    return root


def test_the_evals_are_labelled_by_their_expectations(tmp_path):
    rows = {(r["text"], r["label"], r["label_kind"], r["source"]) for r in E.eval_rows(make_root(tmp_path))}
    assert ("pata nahi", "dont_know", "intent", "synthetic") in rows and ("aap bahut sawal puchhte hain", "annoyance", "intent", "synthetic") in rows
    assert ("baad mein call karna", "callback", "intent", "synthetic") in rows and ("3000", "none", "intent", "synthetic") in rows
    assert ("visit free hai kya", "visit_free", "question", "synthetic") in rows and ("papa se puchna padega", "ask_family", "objection", "synthetic") in rows
    assert ("solar bahut mehenga", "price", "objection", "real_call") in rows and ("bill mehenga aata hai", "none", "objection", "synthetic") in rows
    assert ("net metering kya hota hai", "net_metering", "question", "synthetic") in rows and ("3000 aata hai", "none", "question", "synthetic") in rows
    assert not any(r[0] in ("kuch objection", "meter ka sawal") for r in rows)  # no label to give


def test_the_personas_customer_lines_are_labelled_by_what_the_controller_took_them_for(tmp_path):
    rows = {(r["text"], r["label"], r["label_kind"]) for r in E.persona_rows(make_root(tmp_path))}
    assert ("solar toh mehenga hota hai", "price", "objection") in rows and ("3000", "none", "intent") in rows
    assert ("आप बहुत सवाल पूछ रहे हैं", "annoyance", "intent") in rows


def test_duplicates_collapse_to_the_best_source_and_status():
    rows = [{"text": "Bahut mehenga hai", "label": "price", "label_kind": "objection", "source": "synthetic", "status": "suggested"},
            {"text": "bahut  mehenga hai", "label": "price", "label_kind": "objection", "source": "real_call", "status": "approved"},
            {"text": "bahut mehenga hai", "label": "trust", "label_kind": "objection", "source": "seed", "status": "approved"},
            {"text": "  ", "label": "price", "label_kind": "objection", "source": "seed", "status": "approved"}]
    out = E.dedupe(rows)
    assert len(out) == 2 and {(r["label"], r["source"]) for r in out} == {("price", "real_call"), ("trust", "seed")}  # the same words may carry two labels


def test_the_export_writes_the_jsonl_the_summary_and_reads_the_library_without_touching_it(tmp_path, capsys):
    data = tmp_path / "data"
    L = ObjectionLibrary(data)
    L.add("price", "example", "kharcha bahut hai")
    L.add("annoyance", "negative", "bill ke sawal theek hain")
    before = (data / "objections.json").read_text(encoding="utf-8")
    out = tmp_path / "train" / "t.jsonl"
    assert E.main(["--out", str(out), "--data-dir", str(data), "--no-personas"]) == 0
    rows = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()]
    assert {"text": "kharcha bahut hai", "label": "price", "label_kind": "objection", "source": "seed", "status": "approved"} in \
        [{k: r[k] for k in ("text", "label", "label_kind", "source", "status")} for r in rows]
    assert all(set(r) == {"text", "label", "label_kind", "source", "status"} for r in rows)
    summary = json.loads(out.with_suffix(".summary.json").read_text(encoding="utf-8"))
    assert summary["total"] == len(rows) and summary["by_label"]["objection/price"] >= 1 and summary["by_label_kind"]["intent"] >= 1
    assert (data / "objections.json").read_text(encoding="utf-8") == before and "utterances" in capsys.readouterr().out


def test_without_a_library_file_the_shipped_seed_is_exported(tmp_path):
    rows, summary = E.build(tmp_path / "empty", personas=False)
    assert summary["by_label"]["intent/hold"] >= 5 and summary["by_label"]["objection/price"] >= 15 and summary["by_label_kind"]["question"] > 100
    assert summary["duplicates_removed"] > 0


def test_finished_human_calls_are_exported_with_their_labelled_customer_phrasings(tmp_path):
    import json

    data = tmp_path / "data"
    folder = data / "human_calls"

    def put(call_id, status, analysis):
        (folder / call_id).mkdir(parents=True)
        (folder / call_id / "record.json").write_text(json.dumps({
            "id": call_id, "filename": "a.mp3", "status": status, "created_at": "2026-11-26T10:00:00", "duration_s": 60, "estimate_inr": 1,
            "cost": None, "suggestions": [], "analysis": analysis, "turns": [{"speaker": "customer", "text": "raw unscrubbed words", "start_s": 1}],
            "error": None}), encoding="utf-8")

    put("hc-done", "done", {"objections": [{"customer_text": "bahut mehenga hai", "type": "price", "agent_response_text": "x", "outcome_after": "recovered"},
                                           {"customer_text": "ek minute", "type": "hold", "agent_response_text": "y", "outcome_after": "recovered"},
                                           {"customer_text": "kuch", "type": "not_a_type", "agent_response_text": "z", "outcome_after": "lost"}],
                            "questions": [{"text": "subsidy kaise milti hai", "topic": "subsidy_steps", "agent_answer_text": "a"}]})
    put("hc-failed", "failed", {"objections": [{"customer_text": "should not appear", "type": "price"}]})
    rows = {(r["text"], r["label"], r["label_kind"], r["source"], r["status"]) for r in E.human_call_rows(data)}
    assert rows == {("bahut mehenga hai", "price", "objection", "human_call", "suggested"), ("ek minute", "hold", "intent", "human_call", "suggested"),
                    ("subsidy kaise milti hai", "subsidy_steps", "question", "human_call", "suggested")}
    built, summary = E.build(data, personas=False)
    assert summary["by_source"]["human_call"] >= 3 and not any("raw unscrubbed" in r["text"] or "should not appear" in r["text"] for r in built)


def test_human_calls_are_optional(tmp_path):
    assert E.human_call_rows(tmp_path / "none") == []
