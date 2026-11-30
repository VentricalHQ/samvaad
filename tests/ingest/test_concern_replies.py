import json

from voice_agent.db import migrate
from voice_agent.ingest import concern_replies as cr


def row(**kw):
    base = {"call_id": "c1", "turn_idx": 4, "concern_kind": "objection", "topic": "price", "concern_text": "bahut mehenga hai", "reply_text": "ji samajh sakti hoon",
            "reply_acts": ["echo_ack"], "satisfied": True, "reason": "moved on", "lead_class": None, "agent_tier": "top", "call_kind": "tele_fresh", "source": "training_calls"}
    return json.dumps({**base, **kw})


def test_rows_are_loaded_again_without_duplicates_and_unmasked_text_is_skipped(pg):
    migrate.run(pg)
    lines = [row(), row(turn_idx=6, topic="trust", satisfied=False, reason="repeated"), row(turn_idx=8, concern_text="mera number 9876543210 hai"), ""]
    assert cr.load(pg, lines) == {"loaded": 2, "skipped_unmasked": 1}
    assert cr.load(pg, lines) == {"loaded": 2, "skipped_unmasked": 1}
    assert pg.execute("select count(*) from concern_replies").fetchone()[0] == 2
    got = pg.execute("select reply_acts, satisfied, lead_class from concern_replies where turn_idx = 4").fetchone()
    assert got == (["echo_ack"], True, None)
