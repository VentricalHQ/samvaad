from voice_agent.train.run import collect_training


def test_production_rows_can_count_several_times_in_training():
    extra = [{"text": "bahut mehenga hai", "label": "price", "call_source": "prod_ozonetel"}, {"text": "haan theek hai", "label": "answer", "call_source": None}]
    rows, sources = collect_training([], set(), extra, prod_weight=3)
    assert [r["text"] for r in rows].count("bahut mehenga hai") == 3 and [r["text"] for r in rows].count("haan theek hai") == 1
    assert sources[0]["rows"] == 4 and sources[0]["prod_weight"] == 3
    rows, sources = collect_training([], set(), extra)
    assert len(rows) == 2 and "prod_weight" not in sources[0]  # the default recipe is unchanged
    rows, _ = collect_training([], {"bahut mehenga hai"}, extra, prod_weight=3)  # a frozen text is out whatever the weight
    assert len(rows) == 1


def test_confirmed_gold_rows_become_training_rows_unless_frozen(tmp_path):
    from voice_agent.train.gold import GoldStore
    from voice_agent.train.run import gold_rows

    store = GoldStore(tmp_path)
    store.dir.mkdir(parents=True, exist_ok=True)
    store._write([{"id": "a", "text": "bahut mehenga hai", "label": "price", "prev": "p", "call_id": "c1", "turn_index": 3},
                  {"id": "b", "text": "haan", "label": None}, {"id": "c", "text": "frozen text", "label": "answer"}])
    rows = gold_rows(store, {"frozen text"})
    assert [(r["text"], r["label"], r["source"]) for r in rows] == [("bahut mehenga hai", "price", "gold")]
    store._write([{"id": "d", "text": "uh", "label": "confused"}])
    assert [r["label"] for r in gold_rows(store, set())] == ["other"]  # confused is trained as other


def test_training_rows_come_in_one_fixed_order_whatever_order_they_were_read_in():
    import random

    from voice_agent.train.run import stable_order

    rows = [{"call_id": f"c{i % 4}", "turn_index": i, "text": f"t{i}", "label": "answer"} for i in range(20)] + [{"text": "seed row", "label": "price"}]
    shuffled = rows[:]
    random.Random(1).shuffle(shuffled)
    assert stable_order(shuffled) == stable_order(rows)


def test_opus_labelled_rows_are_trained_on_only_when_high_or_medium_and_a_persons_label_wins(tmp_path):
    from voice_agent.train.gold import GoldStore
    from voice_agent.train.run import opus_rows

    store = GoldStore(tmp_path)
    store.dir.mkdir(parents=True, exist_ok=True)
    rows = [{"id": "a", "text": "bahut mehenga hai", "label": "price", "label_by": "opus", "confidence": "high", "call_id": "c1", "turn_index": 3},
            {"id": "b", "text": "shayad baad mein", "label": "think_later", "label_by": "opus", "confidence": "medium", "call_id": "c2", "turn_index": 4},
            {"id": "c", "text": "pata nahi kya hai ye", "label": "other", "label_by": "opus", "confidence": "low", "call_id": "c3", "turn_index": 5},
            {"id": "d", "text": "ek aur", "label": "trust", "label_by": "opus", "confidence": "high", "call_id": "c4", "turn_index": 6}]
    store.opus_path.write_text("\n".join(__import__("json").dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    got = opus_rows(store, set(), human={("c4", 6)})  # c4 was also labelled by a person
    assert sorted(r["label"] for r in got) == ["price", "think_later"] and all(r["source"] == "opus_gold" for r in got)  # low confidence is not trained on
    assert opus_rows(store, {"bahut mehenga hai"}, set()) and [r["text"] for r in opus_rows(store, {"bahut mehenga hai"}, set())] != ["bahut mehenga hai"]  # a frozen text stays out
    assert len(store.opus_labelled()) == 4 and store.confirmed() == {}  # kept apart from what people confirmed


def test_keyword_selected_opus_rows_are_training_only_high_or_medium_not_swapped(tmp_path):
    import json

    from voice_agent.train.gold import GoldStore
    from voice_agent.train.run import keyword_rows

    store = GoldStore(tmp_path)
    store.dir.mkdir(parents=True, exist_ok=True)
    rows = [{"id": "a", "text": "mehenga hai bahut", "label": "price", "confidence": "high", "call_id": "c1", "turn_index": 3, "selection": "keyword"},
            {"id": "b", "text": "baad mein dekhte hain", "label": "think_later", "confidence": "low", "call_id": "c2", "turn_index": 4, "selection": "keyword"},
            {"id": "c", "text": "ye galat hai", "label": "other", "confidence": "medium", "swapped": True, "call_id": "c3", "turn_index": 5, "selection": "keyword"},
            {"id": "d", "text": "complaint hai meri", "label": "complaint", "confidence": "medium", "call_id": "c4", "turn_index": 6, "selection": "keyword"}]
    store.keyword_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    got = keyword_rows(store, set())
    assert sorted(r["text"] for r in got) == ["complaint hai meri", "mehenga hai bahut"] and all(r["source"] == "opus_keyword" for r in got)  # low and swapped are out (class filtering happens in train.run)
    assert store.opus_labelled() == {} and len(store.opus_keyword()) == 4  # a separate file: never part of the evaluation sets
