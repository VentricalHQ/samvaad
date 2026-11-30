"""Classify every imported call as a tele-call we train on or something we never label. No model: the call_type, stage, duration and turn count decide.

    python -m voice_agent.ingest.call_kind        # (re)classify all calls and print the counts

The rules, first match wins:
  call_type FRESH_CALL / FOLLOWUP_CALL              -> tele_fresh / tele_followup
  imported from the sheet (fresh calls, some untyped) -> tele_fresh
  fewer than 4 turns, or stage "Call Not Connected"   -> non_sales
  stage Meeting Done* / Booking* / Order Confirmed*, or longer than 15 minutes -> in_person
  anything else                                       -> unknown
The view training_calls is the tele_fresh and tele_followup calls (the 347 sheet calls included).
"""
import os

KINDS = ("tele_fresh", "tele_followup", "in_person", "non_sales", "unknown")
IN_PERSON_MIN_S = 15 * 60

_SQL = """
UPDATE source_calls s SET call_kind = CASE
  WHEN s.call_type = 'FRESH_CALL' THEN 'tele_fresh'
  WHEN s.call_type = 'FOLLOWUP_CALL' THEN 'tele_followup'
  WHEN s.meta->>'call_type_source' IS NOT NULL THEN 'tele_fresh'
  WHEN (SELECT count(*) FROM call_turns t WHERE t.call_id = s.call_id) < 4 OR s.stage ILIKE 'Call Not Connected%%' THEN 'non_sales'
  WHEN s.stage ILIKE ANY (ARRAY['Meeting Done%%', 'Booking%%', 'Order Confirmed%%']) OR s.duration_s > %s THEN 'in_person'
  ELSE 'unknown' END
"""


def apply(conn) -> dict:
    """Set call_kind on every call; returns {kind: count}."""
    conn.execute(_SQL, (IN_PERSON_MIN_S,))
    counts = dict(conn.execute("SELECT call_kind, count(*) FROM source_calls GROUP BY 1").fetchall())
    return {k: counts[k] for k in KINDS if k in counts}


def main() -> None:
    import psycopg
    from dotenv import load_dotenv

    load_dotenv()
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        for kind, n in apply(conn).items():
            print(f"{kind}: {n}")


if __name__ == "__main__":
    main()
