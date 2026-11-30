import json

from voice_agent.train import augment


class Lib:
    def items(self, **kw):
        return [{"kind": "example", "type": "price", "text": "bahut mehenga hai", "status": "approved"},
                {"kind": "example", "type": "trust", "text": "fraud to nahi", "status": "approved"},
                {"kind": "negative", "type": "price", "text": "bill 3000 hai", "status": "approved"}]


def test_seeds_skip_negatives_and_filter_by_label():
    assert [s["label"] for s in augment.seeds(Lib())] == ["price", "trust"]
    assert [s["label"] for s in augment.seeds(Lib(), {"trust"})] == ["trust"]
    assert len(augment.seeds(Lib(), limit=1)) == 1


def test_estimate_counts_calls_and_money():
    e = augment.estimate(100, 5)
    assert e["calls"] == 100 and e["paraphrases_max"] == 500 and 0 < e["approx_inr"] < 5


def test_parse_paraphrases_is_forgiving():
    assert augment.parse_paraphrases('x {"paraphrases": ["a b", "c d", 3, "e"]} y', 5) == ["a b", "c d"]
    assert augment.parse_paraphrases("not json", 5) == []


def test_augment_labels_dedupes_and_survives_a_failed_call():
    calls = []

    def chat(messages):
        calls.append(messages)
        if len(calls) == 2:
            raise RuntimeError("timeout")
        return json.dumps({"paraphrases": ["bahut costly hai", "bahut mehenga hai", "BAHUT costly hai"]})

    rows = augment.augment(chat, augment.seeds(Lib()), 3, {"bahut mehenga hai"})
    assert [r["text"] for r in rows] == ["bahut costly hai"]
    assert rows[0]["status"] == "synthetic" and rows[0]["label"] == "price" and rows[0]["seed"] == "bahut mehenga hai"
    assert len(calls) == 2


def test_cli_without_run_makes_no_call(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(augment, "open_library", lambda settings: Lib())
    monkeypatch.setattr("voice_agent.nlu.interpreter.sarvam_chat", lambda *a, **k: (_ for _ in ()).throw(AssertionError("live call")))
    assert augment.main([]) == 0
    assert "estimate only" in capsys.readouterr().out


def test_questions_are_skipped_unless_asked_for():
    class L:
        def items(self, **kw):
            return [{"kind": "example", "type": "visit_prep", "text": "kab aaoge", "status": "approved"},
                    {"kind": "example", "type": "price", "text": "mehenga", "status": "approved"}]
    assert [s["label"] for s in augment.seeds(L())] == ["price"]
    assert [s["label"] for s in augment.seeds(L(), {"question"})] == ["question"]


def test_a_run_of_failures_stops_the_run_and_reports_it():
    calls, stats = [], {}

    def chat(messages):
        calls.append(1)
        raise RuntimeError("402 insufficient_quota_error")

    assert augment.augment(chat, augment.seeds(Lib()) * 5, 3, set(), stats) == []
    assert len(calls) == 3 and stats["ok"] == 0 and stats["failed"] == 3 and "402" in stats["error"]
