"""call_kind: which calls are tele-calls we train on, and which we never label (in-person meetings, non-sales, unknown)."""
import pytest

from voice_agent.db import migrate
from voice_agent.ingest import call_kind as ck
from voice_agent.ingest import label_calls as lc
from voice_agent.ingest import language as lg
from test_label_calls import fake_chat, turns, TOPICS  # noqa: E402


def add(pg, call_id, *, call_type=None, stage=None, duration=None, n_turns=10, original=False, source="transcription_v3"):
    pg.execute("insert into source_calls (call_id, source, call_type, stage, duration_s, meta) values (%s, %s, %s, %s, %s, %s::jsonb)",
               (call_id, source, call_type, stage, duration, '{"call_type_source": "FRESH_CALL (classified)"}' if original else '{"call_type_source": null}'))
    for i in range(n_turns):
        pg.execute("insert into call_turns (call_id, idx, role, text) values (%s, %s, %s, 't')", (call_id, i, "agent" if i % 2 == 0 else "customer"))


CASES = [
    ("fresh", dict(call_type="FRESH_CALL", duration=3000), "tele_fresh"),                         # the type wins, whatever the length
    ("followup", dict(call_type="FOLLOWUP_CALL", stage="Meeting Done - Hot"), "tele_followup"),
    ("orig_untyped", dict(original=True, source="transcription_LRM_v1"), "tele_fresh"),            # the sheet's calls are fresh calls
    ("orig_followup", dict(original=True, call_type="FOLLOWUP_CALL"), "tele_followup"),
    ("meet_done", dict(stage="Meeting Done - Moderate", duration=300), "in_person"),
    ("booking", dict(stage="Booking Processing"), "in_person"),
    ("order", dict(stage="Order Confirmed"), "in_person"),
    ("long", dict(duration=901), "in_person"),
    ("not_connected", dict(stage="Call Not Connected", duration=120), "non_sales"),
    ("tiny", dict(n_turns=2, duration=5000), "non_sales"),                                          # nothing to learn from, whatever the length
    ("unknown_short", dict(stage="Followup On Call", duration=600), "unknown"),
    ("unknown_blank", dict(), "unknown"),
]


def test_classification(pg):
    migrate.run(pg)
    for cid, kw, _ in CASES:
        add(pg, cid, **kw)
    counts = ck.apply(pg)
    got = dict(pg.execute("select call_id, call_kind from source_calls").fetchall())
    assert got == {cid: kind for cid, _, kind in CASES}
    assert counts == {"tele_fresh": 2, "tele_followup": 2, "in_person": 4, "non_sales": 2, "unknown": 2}
    assert ck.apply(pg) == counts                                                                  # idempotent


def test_the_training_calls_view_is_the_tele_calls(pg):
    migrate.run(pg)
    for cid, kw, _ in CASES:
        add(pg, cid, **kw)
    ck.apply(pg)
    lg.apply(pg)
    assert {r[0] for r in pg.execute("select call_id from training_calls")} == {"fresh", "followup", "orig_untyped", "orig_followup"}
    assert "call_kind" in [d.name for d in pg.execute("select * from training_calls limit 0").description]


def test_the_labelling_never_touches_calls_outside_the_training_set(pg, tmp_path):
    migrate.run(pg)
    add(pg, "tele", call_type="FRESH_CALL", n_turns=4)
    add(pg, "meeting", stage="Meeting Done - Hot", n_turns=4)
    ck.apply(pg)
    for cid in ("tele", "meeting"):
        pg.execute("update call_turns set text = 'x' where call_id = %s", (cid,))
    assert lc.run(pg, fake_chat(lambda i: "other"), TOPICS, data_dir=tmp_path, call_ids=["tele", "meeting"])["calls"] == 1     # even when named
    assert pg.execute("select call_id from call_analyses").fetchall() == [("tele",)]
    pg.execute("insert into call_analyses (call_id) values ('meeting')")                                                        # as if it had been analysed
    assert lc.run_agent(pg, fake_chat(lambda i: "other"), TOPICS, call_ids=["meeting"])["calls"] == 0
