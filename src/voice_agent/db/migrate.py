"""Plain SQL migrations: db/migrations/NNN_name.sql, applied in name order, each once (recorded in schema_migrations).

    python -m voice_agent.db.migrate          # uses DATABASE_URL
"""
import os
from pathlib import Path

MIGRATIONS = Path(__file__).parent / "migrations"


def run(conn) -> list[str]:
    """Apply the migrations not yet applied; returns their names. The connection must be in autocommit mode (each file is one transaction)."""
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())")
    done = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
    applied = []
    for path in sorted(MIGRATIONS.glob("*.sql")):
        if path.stem in done:
            continue
        with conn.transaction():
            conn.execute(path.read_text(encoding="utf-8"))
            conn.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (path.stem,))
        applied.append(path.stem)
    return applied


def main() -> None:
    import psycopg
    from dotenv import load_dotenv

    load_dotenv()
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        applied = run(conn)
    print("applied:", ", ".join(applied) or "nothing (up to date)")


if __name__ == "__main__":
    main()
