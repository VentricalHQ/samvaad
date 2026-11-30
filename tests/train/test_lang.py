from voice_agent.train import lang


def test_detect_the_script_mix_and_marathi():
    assert lang.detect("बहुत महंगा है") == "hi"
    assert lang.detect("bahut mehenga hai") == "hi-Latn" and lang.detect("haan ji theek hai") == "hi-Latn"
    assert lang.detect("मेरा bill बहुत आता है") == "hi-en" and lang.detect("solar के बारे में बताइए") == "hi-en"
    assert lang.detect("what is the warranty on the panels") == "en"
    assert lang.detect("मला हे महाग आहे") == "mr" and lang.detect("आम्ही नंतर बोलू") == "mr"
    assert lang.detect("3000") == "none" and lang.detect("") == "none" and lang.detect("... !!") == "none"
    assert lang.detect("yes it is hai") == "hi-Latn"  # one Hindi word is enough to keep it Hinglish


def test_the_support_statement_and_counts():
    assert lang.LANGUAGES["supported"] == ["hi", "hi-Latn", "hi-en"] and lang.LANGUAGES["partial"] == ["en"] and "mr" in lang.LANGUAGES["unsupported"]
    record = lang.languages_record(["बहुत महंगा", "bahut mehenga", "bahut mehenga hai", "मला हे आहे"])
    assert record["training_rows"] == {"hi": 1, "hi-Latn": 2, "mr": 1} and lang.languages_record()["training_rows"] is None


def test_accuracy_by_language():
    class M:
        def predict_many(self, texts, contexts):
            return [("price" if "mehenga" in t or "महंगा" in t else "answer", 0.9) for t in texts]

    rows = [{"text": "bahut mehenga hai", "label": "price"}, {"text": "haan ji", "label": "price"}, {"text": "बहुत महंगा है", "label": "price"}]
    assert lang.by_language(M(), rows) == {"hi": {"n": 1, "accuracy": 1.0}, "hi-Latn": {"n": 2, "accuracy": 0.5}}
