import pytest

psycopg = pytest.importorskip("psycopg")
from voice_agent.db import migrate  # noqa: E402


def tables(conn):
    return {r[0] for r in conn.execute("select table_name from information_schema.tables where table_schema = current_schema()")}


def test_migrations_create_the_corpus_tables_and_are_idempotent(pg):
    applied = migrate.run(pg)
    assert applied[:4] == ["001_corpus", "002_label_kinds", "003_model_runs", "004_call_flows"]   # later migrations (other tracks) may follow
    assert {"source_calls", "call_turns", "turn_labels", "candidate_replies", "call_analyses", "model_runs", "schema_migrations"} <= tables(pg)
    assert migrate.run(pg) == []  # nothing left to apply


def test_a_turn_label_needs_its_turn_and_follows_it_on_delete(pg):
    migrate.run(pg)
    pg.execute("insert into source_calls (call_id, source) values ('c1', 'x')")
    pg.execute("insert into call_turns (call_id, idx, role, text) values ('c1', 0, 'customer', 'hello')")
    pg.execute("insert into turn_labels (call_id, idx, label, label_kind, source) values ('c1', 0, 'price', 'objection', 'llm')")
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        pg.execute("insert into turn_labels (call_id, idx, label, label_kind, source) values ('c1', 9, 'price', 'objection', 'llm')")
    with pytest.raises(psycopg.errors.CheckViolation):
        pg.execute("insert into turn_labels (call_id, idx, label, label_kind, source) values ('c1', 0, 'x', 'objection', 'guess')")
    pg.execute("delete from source_calls where call_id = 'c1'")
    assert pg.execute("select count(*) from turn_labels").fetchone()[0] == 0


def test_every_customer_turn_label_kind_is_allowed(pg):
    migrate.run(pg)
    pg.execute("insert into source_calls (call_id, source) values ('c1', 'x')")
    pg.execute("insert into call_turns (call_id, idx, role, text) values ('c1', 0, 'customer', 'hello')")
    for kind, label in (("answer", "bill"), ("other", "other"), ("intent", "language"), ("question", "net_metering"), ("objection", "price")):
        pg.execute("insert into turn_labels (call_id, idx, label, label_kind, source) values ('c1', 0, %s, %s, 'llm')", (label, kind))
