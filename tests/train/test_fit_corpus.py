import json

from voice_agent.train import corpus, fit_corpus

TURNS = [("bahut mehenga hai", "price", "क्या आप interested हैं?"), ("budget nahi hai", "price", "क्या आप interested हैं?"),
         ("baad mein sochenge", "think_later", "क्या आप interested हैं?"), ("kal bata dunga", "think_later", "क्या आप interested हैं?"),
         ("haan", "answer", "meter आपके नाम पर है?"), ("haan ji", "answer", "meter आपके नाम पर है?"),
         ("3000 aata hai", "answer", "bill कितना आता है?"), ("teen hazaar", "answer", "bill कितना आता है?")]


class Conn:
    def __init__(self, rows):
        self.rows = rows

    def cursor(self):
        rows = self.rows

        class C:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def execute(self, sql):
                pass

            def fetchall(self):
                return rows
        return C()

    def close(self):
        pass


def test_fit_corpus_end_to_end_with_fake_rows(tmp_path, monkeypatch, capsys):
    rows = [(f"call{i}", j, f"{t} {i}", y, "intent", "llm", 0.9, p, TURNS[j - 1][0] if j else None, True) for i in range(40) for j, (t, y, p) in enumerate(TURNS)]
    monkeypatch.setattr(corpus, "connect", lambda url=None: Conn(rows))
    real = tmp_path / "real.jsonl"
    real.write_text(json.dumps({"text": "bahut mehenga", "label": "price", "prev": "क्या आप interested हैं?", "status": "real"}) + "\n")
    gold, out = tmp_path / "gold.jsonl", tmp_path / "m.joblib"
    assert fit_corpus.main(["--data", str(tmp_path / "none.jsonl"), "--real", str(real), "--gold-out", str(gold), "--out", str(out), "--groups", "prev,prev_customer"]) == 0
    text = capsys.readouterr().out
    for needle in ("no context", "agent's previous line", "customer's previous turn", "(a) corpus test split", "(b) real bot-call turns", "accuracy"):
        assert needle in text
    assert out.exists() and gold.exists()
    from voice_agent.train.classifier import IntentClassifier
    assert IntentClassifier.load(out).groups == ("prev", "prev_customer")
    assert all(json.loads(line)["label"] == "" for line in gold.read_text().splitlines())
