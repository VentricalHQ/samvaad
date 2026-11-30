import json
import statistics
import time

import pytest

from voice_agent.train import data, fit, shadow
from voice_agent.train.classifier import IntentClassifier

ROWS = [
    ("bahut mehenga hai", "price"), ("itna paisa nahi hai", "price"), ("budget nahi hai", "price"), ("costly lag raha hai", "price"),
    ("baad mein sochenge", "think_later"), ("abhi nahi sochna", "think_later"), ("later baat karte hain", "think_later"),
    ("kal bata dunga", "think_later"), ("mere bete se puchna padega", "ask_family"), ("ghar walon se baat karni hai", "ask_family"),
    ("wife se puchna hai", "ask_family"), ("papa se baat karke bataunga", "ask_family"),
    ("तीन हजार बिल आता है", "answer"), ("haan ji bataiye", "answer"), ("ठीक है", "answer"), ("mera bill 2500 hai", "answer"),
]


def trained():
    return IntentClassifier().fit([t for t, _ in ROWS], [label for _, label in ROWS])


def write_jsonl(path, rows):
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")


def test_label_scheme():
    assert data.label_for("objection", "price") == "price"
    assert data.label_for("objection", "nonsense") is None
    assert data.label_for("question") == "question"
    assert data.label_for(None) is None
    assert data.label_for("complaint") == "annoyance" and data.label_for("busy") == "callback" and data.label_for("wrong_number") == "wrong_person"


def test_row_label_shapes():
    assert data.row_label({"label": "price"}) == "price"
    assert data.row_label({"label": "visit_prep", "label_kind": "question"}) == "question"
    assert data.row_label({"expect": {"faq_id": "visit_free"}}) == "question"
    assert data.row_label({"label": "question/visit_prep"}) == "question" and data.row_label({"label": "none"}) == "answer"
    assert data.row_label({"intent": "objection", "type": "trust"}) == "trust"
    assert data.row_label({"intent": "answer"}) == "answer"
    assert data.row_label({"expect": {"intent": "objection", "objection_type": "price"}}) == "price"
    assert data.row_label({"kind": "example", "type": "monsoon"}) == "monsoon"
    assert data.row_label({"kind": "example", "type": "subsidy_amount"}) == "question"
    assert data.row_label({"kind": "example", "type": "annoyance"}) == "annoyance"
    assert data.row_label({"kind": "negative", "type": "price"}) == "answer"
    assert data.row_label({"text": "x"}) is None


def test_load_rows_skips_unreviewed_and_junk(tmp_path):
    write_jsonl(tmp_path / "a.jsonl", [
        {"text": "mehenga", "label": "price", "status": "approved"}, {"text": "synth", "label": "price", "status": "synthetic"},
        {"text": "maybe", "label": "price", "status": "suggested"}, {"text": "", "label": "price"}, {"text": "no label"}])
    (tmp_path / "a.jsonl").write_text((tmp_path / "a.jsonl").read_text() + "\nnot json\n")
    assert [r["text"] for r in data.load_rows([tmp_path / "*.jsonl"])] == ["mehenga", "synth"]


def test_predicts_label_and_confidence():
    label, confidence = trained().predict("bahut mehenga hai ji")
    assert label == "price" and 0 < confidence <= 1


def test_prediction_is_fast():
    model = trained()
    times = []
    for _ in range(50):
        start = time.perf_counter()
        model.predict("ghar walon se puchna padega")
        times.append(1000 * (time.perf_counter() - start))
    assert statistics.median(times) < 5


def test_one_class_is_refused():
    with pytest.raises(ValueError):
        IntentClassifier().fit(["a", "b"], ["x", "x"])


def test_save_and_load_roundtrip(tmp_path):
    path = trained().save(tmp_path / "models" / "m.joblib")
    assert IntentClassifier.load(path).predict("budget nahi hai")[0] == "price"


def test_fit_cli_prints_per_class_report_and_saves(tmp_path, capsys):
    write_jsonl(tmp_path / "t.jsonl", [{"text": t, "label": label, "status": "approved"} for t, label in ROWS * 2 if True])
    write_jsonl(tmp_path / "e.jsonl", [{"id": "1", "text": "kitna mehenga hai ye", "expect": {"intent": "objection", "objection_type": "price"}}])
    out = tmp_path / "out" / "m.joblib"
    assert fit.main(["--data", str(tmp_path / "t.jsonl"), "--evals", str(tmp_path / "e.jsonl"), "--out", str(out)]) == 0
    text = capsys.readouterr().out
    assert "precision" in text and "recall" in text and "Hold-out" in text and "Eval sets" in text
    assert out.exists() and out.with_suffix(".metrics.json").exists()


def test_fit_cli_refuses_without_data(tmp_path, capsys):
    assert fit.main(["--data", str(tmp_path / "none.jsonl"), "--evals"]) == 1


def test_load_shadow_unset_or_broken_is_none(tmp_path, monkeypatch):
    monkeypatch.delenv("SHADOW_MODEL", raising=False)
    assert shadow.load_shadow() is None
    (tmp_path / "bad.joblib").write_text("junk")
    assert shadow.load_shadow(tmp_path / "bad.joblib") is None


def test_load_shadow_is_cached_and_reloads_on_change(tmp_path):
    path = trained().save(tmp_path / "m.joblib")
    first = shadow.load_shadow(path)
    assert shadow.load_shadow(path) is first
    import os
    trained().save(path)
    os.utime(path, (time.time() + 5, time.time() + 5))
    assert shadow.load_shadow(path) is not first


def test_shadow_predict_never_raises():
    class Broken:
        def timed_predict(self, text, context=None):
            raise RuntimeError("x")
    assert shadow.shadow_predict(Broken(), "hello") is None
    assert shadow.shadow_predict(None, "hello") is None
    assert shadow.shadow_predict(trained(), "  ") is None
    assert set(shadow.shadow_predict(trained(), "budget nahi hai")) == {"label", "confidence", "ms", "model_version"}


def test_live_label_and_agreement():
    assert shadow.live_label("objection", "price") == "price"
    assert shadow.live_label("question", "visit_free") == "question"
    assert shadow.live_label(None) is None
    result = shadow.agreement([("price", "price"), ("answer", "price"), ("answer", "price"), (None, "x"), ("a", None)])
    assert result["n"] == 3 and result["agree"] == 1 and result["pct"] == 33.3
    assert result["top_disagreements"][0] == {"live": "answer", "shadow": "price", "count": 2}
    assert shadow.agreement([])["pct"] is None


def test_turns_agreement_reads_dicts_and_objects():
    class T:
        intent, detected, shadow = "objection", "price", {"label": "price"}
    result = shadow.turns_agreement([T(), {"intent": "answer", "shadow": {"label": "price"}}, {"intent": "answer"}])
    assert result["n"] == 2 and result["agree"] == 1


def test_a_missing_model_file_is_ignored(tmp_path):
    assert shadow.load_shadow(tmp_path / "models" / "intent-current.joblib") is None


def test_question_words_are_features_and_questions_eval_cases_are_labelled():
    from voice_agent.train.classifier import question_features

    assert question_features(["warranty kitni hai", "3000 आता है", "क्या loan मिलेगा", "ok?"]) == [[1.0, 0.0], [0.0, 0.0], [1.0, 0.0], [1.0, 1.0]]
    assert data.row_label({"expect": {"answer_id": "warranty_general"}}) == "question"
    assert data.row_label({"expect": {"answer_id": None}}) is None


def test_readings_carry_the_model_version_and_agreement_is_reported_per_version():
    model = trained()
    assert model.timed_predict("budget nahi hai")["model_version"] is None
    model.meta["version"] = "2.0.0"
    assert model.version == "2.0.0" and model.timed_predict("budget nahi hai")["model_version"] == "2.0.0"
    turns = [{"intent": "objection", "detected": "price", "shadow": {"label": "price", "model_version": "v1"}},  # an old name: counts under 1.0.0
             {"intent": "answer", "shadow": {"label": "price", "model_version": "2.0.0"}},
             {"intent": "answer", "shadow": {"label": "answer", "model_version": "2.0.0"}},
             {"intent": "answer", "shadow": {"label": "answer"}}]
    result = shadow.turns_agreement(turns)
    assert result["n"] == 4 and result["by_version"]["1.0.0"]["pct"] == 100.0 and result["by_version"]["2.0.0"]["pct"] == 50.0
    assert result["by_version"]["unversioned"]["n"] == 1


def test_a_call_can_pick_its_model_version_and_falls_back_to_the_current_one(tmp_path, monkeypatch):
    for version in ("1.2.0", "2.0.0", "2.0.0-exp.1"):
        m = trained()
        m.meta["version"] = version
        m.save(tmp_path / f"intent-{version}.joblib")
    m = trained()
    m.meta["version"] = "2.0.0"
    m.save(tmp_path / "intent-current.joblib")
    monkeypatch.setenv("SHADOW_MODEL", str(tmp_path / "intent-current.joblib"))
    assert shadow.load_for_call("1.2.0").version == "1.2.0"
    assert shadow.load_for_call("v3").version == "1.2.0"  # an old name
    assert shadow.load_for_call(None).version == "2.0.0" and shadow.load_for_call("9.9.9").version == "2.0.0"  # none asked for / missing: current
    assert shadow.load_for_call("../etc/passwd").version == "2.0.0"  # only intent-<semver>.joblib files are ever opened
    options = shadow.available_models()
    assert options == {"models": [{"version": "2.0.0", "is_current": True, "status": "candidate"}, {"version": "1.2.0", "is_current": False, "status": "candidate"}], "default_model": "2.0.0"}
