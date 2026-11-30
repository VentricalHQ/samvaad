import os
import uuid

import pytest

psycopg = pytest.importorskip("psycopg")


@pytest.fixture
def pg():
    """A connection to a throwaway schema in the local Postgres (DATABASE_URL); the test is skipped when there is none."""
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("DATABASE_URL is not set")
    schema = "t_" + uuid.uuid4().hex[:10]
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute(f"CREATE SCHEMA {schema}")
    conn = psycopg.connect(url, autocommit=True, options=f"-csearch_path={schema}")
    try:
        yield conn
    finally:
        conn.close()
        with psycopg.connect(url, autocommit=True) as admin:
            admin.execute(f"DROP SCHEMA {schema} CASCADE")
