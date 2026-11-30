import pytest

from voice_agent.train import registry


@pytest.fixture(autouse=True)
def no_database(monkeypatch):
    """Registry tests use the JSON file: never the developer's real Postgres (which may hold real model_runs)."""
    monkeypatch.setattr(registry, "get_conn", lambda url=None: None)
    monkeypatch.delenv("DATABASE_URL", raising=False)  # and nothing reads one from the environment either
