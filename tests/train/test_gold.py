import json

import pytest

from voice_agent.train import benchmarks, gold


def write_candidates(tmp_path, n=3, legacy=False):
    path = tmp_path / ("gold.candidates.jsonl" if legacy else "gold/candidates.jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [{"text": f"bahut mehenga {i}", "prev": "kya aap interested hain?", "prev_customer": None, "llm_label": "price", "label": "", "call_id": f"c{i}",
             "turn_index": 2, "status": "gold_candidate"} for i in range(n)]
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    return rows


def test_candidates_get_stable_ids_and_show_the_current_gold_label(tmp_path):
    write_candidates(tmp_path)
    store = gold.GoldStore(tmp_path)
    first = store.listing()["candidates"]
    assert len(first) == 3 and all(len(c["id"]) == 12 and c["label"] is None and c["llm_label"] == "price" for c in first)
    assert [c["id"] for c in gold.GoldStore(tmp_path).listing()["candidates"]] == [c["id"] for c in first]  # stable
    store.confirm(first[0]["id"], "think_later")
    again = store.listing()
    assert again["candidates"][0]["label"] == "think_later" and again["candidates"][1]["label"] is None and "price" in again["labels"]
    assert [c["id"] for c in store.listing(only_unlabelled=True)["candidates"]] == [first[1]["id"], first[2]["id"]]


def test_confirm_writes_atomically_replaces_and_clears(tmp_path):
    write_candidates(tmp_path)
    store = gold.GoldStore(tmp_path)
    cid = store.listing()["candidates"][0]["id"]
    out = store.confirm(cid, "price")
    assert out["confirmed"] == 1 and out["remaining"] == 2 and out["by_label"] == {"price": 1} and out["agree_with_llm_pct"] == 100.0
    row = json.loads((tmp_path / "gold/confirmed.jsonl").read_text().splitlines()[0])
    assert row["label"] == "price" and row["label_by"] == "human" and row["llm_label"] == "price" and row["prev"] == "kya aap interested hain?" and row["confirmed_at"]
    assert not list((tmp_path / "gold").glob("*.tmp"))  # no half-written file left behind
    store.confirm(cid, "trust")  # again: replaced, not duplicated
    assert len((tmp_path / "gold/confirmed.jsonl").read_text().splitlines()) == 1 and store.progress()["agree_with_llm_pct"] == 0.0
    assert store.confirm(cid, None)["confirmed"] == 0
    with pytest.raises(ValueError):
        store.confirm(cid, "not_a_class")
    with pytest.raises(KeyError):
        store.confirm("nope", "price")


def test_the_old_candidates_location_still_works(tmp_path):
    write_candidates(tmp_path, legacy=True)
    assert gold.GoldStore(tmp_path).progress()["candidates"] == 3


def test_gold_becomes_a_benchmark_only_with_150_confirmed(tmp_path):
    n = benchmarks.GOLD_MIN
    write_candidates(tmp_path, n=n)
    store = gold.GoldStore(tmp_path)
    ids = [c["id"] for c in store.listing(limit=500)["candidates"]]
    for cid in ids[: n - 1]:
        store.confirm(cid, "price")
    assert "gold" not in benchmarks.benchmark_sets(tmp_path) and store.progress()["active"] is False
    store.confirm(ids[n - 1], "price")
    sets = benchmarks.benchmark_sets(tmp_path)
    assert sets["gold"]["n"] == n and store.progress()["active"] is True
    assert sets["gold"]["rows"][0]["prev"] == "kya aap interested hain?"  # the context travels with the benchmark rows
    assert "bahut mehenga 0" in {t for t in benchmarks.frozen_texts(sets)} or any("bahut mehenga" in t for t in benchmarks.frozen_texts(sets))  # and it is never trained on
