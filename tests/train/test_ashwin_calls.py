from voice_agent.train import ashwin_calls as ac


def rows():
    out = []
    for c in range(40):
        out.append({"call_id": f"call{c}", "turn_index": 1, "text": "kiraye ka ghar hai", "label": "tenant", "confidence": "high"})
        out.append({"call_id": f"call{c}", "turn_index": 3, "text": "bahut mehenga hai", "label": "price", "confidence": "medium" if c % 2 else "low"})
        out.append({"call_id": f"call{c}", "turn_index": 5, "text": "kya bola", "label": "clarify_bot_question", "confidence": "high", "swapped": c == 7})
    return out


def test_whole_calls_are_held_out_one_in_four_deterministically_and_swapped_or_unlabelled_turns_are_dropped():
    train, test = ac.split(rows())
    held = {r["call_id"] for r in test}
    assert held and not held & {r["call_id"] for r in train}  # a call is never in both
    assert 0.1 < len(held) / 40 < 0.45 and ac.split(rows())[1] == test
    assert all(r["confidence"] in ("high", "medium") for r in train) and any(r["confidence"] == "low" for r in test)  # train: high+medium; the test keeps every confidence
    assert not any(r.get("swapped") for r in train + test)


def test_a_new_class_needs_five_training_examples_otherwise_it_is_mapped_to_the_nearest_class():
    train, test = ac.split(rows())
    mt, mtest, report = ac.map_labels(train, test, {"price", "answer", "repeat", "other"})
    assert report["new_classes"] == ["clarify_bot_question", "tenant"]  # plenty of examples each
    few = [{"call_id": "z1", "turn_index": 1, "text": "x", "label": "off_topic", "confidence": "high"}, {"call_id": "z2", "turn_index": 1, "text": "y", "label": "slot_other_day", "confidence": "high"}]
    mt, _, report = ac.map_labels(few, [], {"price", "answer", "repeat", "other"})
    assert report["new_classes"] == [] and report["mapped"] == {"off_topic->other": 1, "slot_other_day->answer": 1} and [r["label"] for r in mt] == ["other", "answer"]


def test_per_label_precision_and_recall():
    class M:
        def predict_many(self, texts, contexts):
            return [("price", 0.9) if "mehenga" in t else ("answer", 0.6) for t in texts]

    rs = [{"text": "mehenga", "label": "price"}, {"text": "mehenga hai", "label": "tenant"}, {"text": "haan", "label": "answer"}]
    t = ac.per_label(M(), rs)
    assert t["price"] == {"support": 1, "predicted": 2, "precision": 0.5, "recall": 1.0} and t["tenant"]["recall"] == 0.0 and t["answer"]["precision"] == 1.0
    assert ac.as_training_rows(rs[:1])[0]["source"] == "ashwin_calls"
