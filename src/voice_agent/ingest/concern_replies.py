"""Load the concern_replies export (one JSON object per line, masked text) into Postgres. Rows whose text still fails the masking check are skipped, not loaded.

    python -m voice_agent.ingest.concern_replies PATH
"""
import json
import sys

from voice_agent.ingest import mask

COLUMNS = ("call_id", "turn_idx", "concern_kind", "topic", "concern_text", "reply_text", "reply_acts", "satisfied", "reason", "lead_class", "agent_tier", "call_kind", "source")
_INSERT = (f"INSERT INTO concern_replies ({', '.join(COLUMNS)}) VALUES ({', '.join(['%s'] * len(COLUMNS))}) "
           f"ON CONFLICT (call_id, turn_idx) DO UPDATE SET " + ", ".join(f"{c} = EXCLUDED.{c}" for c in COLUMNS[2:]) + ", built_at = now()")


def load(conn, lines) -> dict:
    """Upsert the rows; returns {loaded, skipped_unmasked}. Safe to run again."""
    loaded = skipped = 0
    for line in lines:
        if not line.strip():
            continue
        row = json.loads(line)
        try:
            mask.assert_masked(row["concern_text"])
            mask.assert_masked(row["reply_text"])
        except mask.MaskingError:
            skipped += 1
            continue
        conn.execute(_INSERT, [json.dumps(row[c]) if c == "reply_acts" else row.get(c) for c in COLUMNS])
        loaded += 1
    return {"loaded": loaded, "skipped_unmasked": skipped}


def main(argv=None) -> None:
    import os

    import psycopg
    from dotenv import load_dotenv

    path = (argv or sys.argv[1:])[0]
    load_dotenv()
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn, open(path, encoding="utf-8") as f:
        print(load(conn, f))
        print(conn.execute("SELECT count(*), count(*) FILTER (WHERE satisfied), count(*) FILTER (WHERE call_id NOT IN (SELECT call_id FROM source_calls)) FROM concern_replies").fetchone())


if __name__ == "__main__":
    main()
