import json

from voice_agent.train import concerns


def write(tmp_path, rows):
    p = tmp_path / "c.jsonl"
    p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows) + "not json\n")
    return p


ROWS = [{"call_id": f"call{i}", "turn_idx": str(2 + i), "concern_kind": "objection", "topic": "price", "concern_text": f"bahut mehenga hai {i}", "satisfied": True} for i in range(20)] + [
    {"call_id": "q1", "turn_idx": 3, "concern_kind": "question", "topic": "visit_free", "concern_text": "visit free hai kya", "satisfied": False},
    {"call_id": "x1", "turn_idx": 3, "concern_kind": "objection", "topic": "something_new", "concern_text": "kuch aur", "satisfied": True},
    {"call_id": "b1", "turn_idx": 3, "concern_kind": "question", "topic": "price_total", "concern_text": "  ", "satisfied": True}]


def test_rows_are_labelled_by_objection_type_or_question_and_unknown_topics_are_left_out(tmp_path):
    rows = concerns.load_rows(write(tmp_path, ROWS))
    assert len(rows) == 21  # the unknown topic and the blank text are out
    assert {r["label"] for r in rows} == {"price", "question"}
    q = next(r for r in rows if r["call_id"] == "q1")
    assert q["topic"] == "visit_free" and q["turn_index"] == 3 and q["text"] == "visit free hai kya" and q["source"] == "concern_replies"


def test_the_holdout_is_by_call_stable_and_about_the_asked_share(tmp_path):
    rows = concerns.load_rows(write(tmp_path, [{**ROWS[0], "call_id": f"c{i}", "turn_idx": 1} for i in range(500)]))
    held = concerns.holdout_calls(rows, 0.2)
    assert 70 < len(held) < 130 and held == concerns.holdout_calls(rows, 0.2)  # ~20% of 500 calls, and the same every time
    assert concerns.holdout_calls(rows, 0.0) == set()
    rows2 = rows + [{**rows[0], "turn_index": 9}]  # a second concern in a held-out call stays held out
    assert concerns.holdout_calls(rows2, 0.2) == held


def test_merge_replaces_the_corpus_rows_for_the_same_turns_and_drops_held_out_calls():
    corpus = [{"call_id": "a", "turn_index": 2, "text": "t", "label": "other"}, {"call_id": "a", "turn_index": 4, "text": "u", "label": "answer"},
              {"call_id": "h", "turn_index": 2, "text": "v", "label": "answer"}]
    new = [{"call_id": "a", "turn_index": 2, "text": "t", "label": "price", "source": "concern_replies"}]
    out = concerns.merge(corpus, new, held_out={"h"})
    assert sorted((r["call_id"], r["turn_index"], r["label"]) for r in out) == [("a", 2, "price"), ("a", 4, "answer")]
    assert [r["label"] for r in concerns.merge(corpus, [], held_out=set())] == ["other", "answer", "answer"]  # no concern rows: only the holdout idea is absent


def test_recall_by_topic_counts_a_question_topic_as_right_when_read_as_a_question():
    rows = [{"topic": "price", "label": "price"}, {"topic": "price", "label": "price"}, {"topic": "visit_free", "label": "question"}]
    out = concerns.recall_by_topic(rows, ["price", "answer", "question"])
    assert out["price"] == {"n": 2, "recall": 0.5} and out["visit_free"] == {"n": 1, "recall": 1.0}
