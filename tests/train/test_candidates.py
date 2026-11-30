import json

from voice_agent.train import candidates


def write(tmp_path, call, turns):
    d = tmp_path / call
    d.mkdir()
    (d / "record.json").write_text(json.dumps({"turns": turns}), encoding="utf-8")


def test_candidates_are_new_customer_turns_with_live_and_shadow(tmp_path):
    write(tmp_path, "c1", [
        {"speaker": "bot", "text": "namaste"},
        {"speaker": "customer", "text": "kitna lagega ji", "intent": "question", "shadow": {"label": "question"}},
        {"speaker": "customer", "text": "Bahut mehenga hai", "intent": "objection", "detected": "price"},  # a known seed
        {"speaker": "customer", "text": "ok", "intent": "answer"},
        {"speaker": "customer", "text": "kitna lagega ji", "intent": "question"}])  # same phrasing again
    write(tmp_path, "c2", [{"speaker": "customer", "text": "dekhte hain", "intent": "objection", "detected": "think_later"}])
    rows = candidates.candidates(str(tmp_path / "*" / "record.json"), {"bahut mehenga hai"})
    assert [r["text"] for r in rows] == ["kitna lagega ji", "ok", "dekhte hain"]
    assert rows[0] == {"text": "kitna lagega ji", "label": "", "live": "question", "shadow": "question", "prev": "namaste", "prev_customer": None, "call": "c1", "status": "candidate"}
    assert rows[2]["live"] == "think_later" and rows[2]["shadow"] is None


def test_unreadable_records_are_skipped(tmp_path):
    (tmp_path / "bad").mkdir()
    (tmp_path / "bad" / "record.json").write_text("{", encoding="utf-8")
    assert candidates.candidates(str(tmp_path / "*" / "record.json"), set()) == []


def test_cli_with_no_calls_writes_an_empty_file(tmp_path, capsys):
    out = tmp_path / "c.jsonl"
    assert candidates.main(["--calls", str(tmp_path / "none"), "--out", str(out), "--known"]) == 0
    assert out.read_text() == "" and "0 candidate" in capsys.readouterr().out
