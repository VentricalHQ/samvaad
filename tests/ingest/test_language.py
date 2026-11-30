"""Marathi detection by marker words (no model): hi / mixed-mr / mr per call; training_calls needs language = 'hi'."""
import pytest

from voice_agent.db import migrate
from voice_agent.ingest import call_kind as ck
from voice_agent.ingest import label_calls as lc
from voice_agent.ingest import language as lg
from test_label_calls import fake_chat, TOPICS  # noqa: E402

HINDI = "हां जी सर, मैं सोलर स्क्वायर से बोल रही हूं, आपके बिल के बारे में बात करनी थी, हम इंस्टॉलेशन करते हैं और सब्सिडी भी मिलती है"
MARATHI = "तुम्ही काय करता सर, आपण उद्या भेटू या, मला सांगा तुमचं बिल किती आहे, नाही म्हटलं तरी आम्ही काही करतो"
HINGLISH = "Sir aapka bill kitna aata hai, hum site visit karte hain aur subsidy bhi milti hai"


def test_words_hindi_also_uses_are_not_markers():
    assert lg.marker_share(["आपका बिल कितना आता है और आता रहेगा"])[0] == 0


def test_marker_share():
    assert lg.marker_share([HINDI])[0] == 0 and lg.marker_share([HINGLISH])[0] == 0
    markers, tokens = lg.marker_share([MARATHI])
    assert markers >= 8 and markers / tokens > 0.3
    assert lg.marker_share(["tumhi kay karta, mala sanga, ahe"])[0] == 3                      # romanised Marathi markers count too
    assert lg.marker_share([""]) == (0, 0)


@pytest.mark.parametrize("markers, tokens, expected", [
    (0, 1000, "hi"), (12, 1000, "hi"), (29, 1000, "hi"), (30, 1000, "mixed-mr"), (99, 1000, "mixed-mr"), (100, 1000, "mr"), (400, 1000, "mr"),
    (5, 10, "hi")])                                                                          # too little text to say: hi
def test_classify_thresholds(markers, tokens, expected):
    assert lg.classify(markers, tokens) == expected


def add(pg, call_id, text, **kw):
    pg.execute("insert into source_calls (call_id, source, call_type, meta) values (%s, 'x', %s, '{}'::jsonb)", (call_id, kw.get("call_type", "FRESH_CALL")))
    for i in range(6):
        pg.execute("insert into call_turns (call_id, idx, role, text) values (%s, %s, %s, %s)", (call_id, i, "agent" if i % 2 == 0 else "customer", text))


def test_apply_sets_language_and_the_view_needs_hindi(pg, tmp_path):
    migrate.run(pg)
    add(pg, "hindi", HINDI + " " + HINDI)
    add(pg, "marathi", MARATHI + " " + MARATHI)
    add(pg, "blank", "ok")
    ck.apply(pg)
    assert {r[0] for r in pg.execute("select call_id from training_calls")} == set()                 # language is not set yet: fail closed
    counts = lg.apply(pg)
    assert dict(pg.execute("select call_id, language from source_calls").fetchall()) == {"hindi": "hi", "marathi": "mr", "blank": "hi"}
    assert counts == {"hi": 2, "mr": 1}
    assert {r[0] for r in pg.execute("select call_id from training_calls")} == {"hindi", "blank"}
    assert lg.apply(pg) == counts


def test_marathi_calls_are_never_labelled(pg, tmp_path):
    migrate.run(pg)
    add(pg, "hindi", HINDI * 2)
    add(pg, "marathi", MARATHI * 2)
    ck.apply(pg)
    lg.apply(pg)
    out = lc.run(pg, fake_chat(lambda i: "other"), TOPICS, data_dir=tmp_path, call_ids=["hindi", "marathi"])
    assert out["calls"] == 1 and pg.execute("select call_id from call_analyses").fetchall() == [("hindi",)]
