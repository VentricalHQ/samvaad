"""The dataset router is mounted by create_app (before the console's catch-all) and built from DATABASE_URL, and is skipped when there is none."""
import contextlib
import sys
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # for pg_support
from pg_support import pg  # noqa: E402,F401
from test_server import FakeStore  # noqa: E402
from voice_agent.__main__ import build_dataset_router  # noqa: E402
from voice_agent.app import dataset  # noqa: E402
from voice_agent.app.server import create_app  # noqa: E402
from voice_agent.config import Settings  # noqa: E402
from voice_agent.db import migrate  # noqa: E402
from voice_agent.events import EventBus  # noqa: E402


def test_the_router_has_only_get_endpoints():
    router = dataset.create_router(lambda: contextlib.nullcontext(None))
    methods = {m for r in router.routes if isinstance(r, APIRoute) for m in r.methods}
    assert methods == {"GET"}


def test_create_app_mounts_it_before_the_console_catch_all(pg, tmp_path):
    migrate.run(pg)
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>console</html>")
    router = dataset.create_router(lambda: contextlib.nullcontext(pg))
    app = create_app(Settings(sarvam_api_key="x"), EventBus(), FakeStore(tmp_path), lambda n, m: None, dist_dir=dist, dataset=router)
    c = TestClient(app)
    r = c.get("/api/dataset/pipeline")
    assert r.status_code == 200 and r.json()["total"] == 0                       # the API, not index.html
    assert c.get("/api/dataset/summary").status_code == 200
    assert "console" in c.get("/some/page").text                                 # the console still works


def test_without_the_router_the_endpoints_do_not_exist(tmp_path):
    app = create_app(Settings(sarvam_api_key="x"), EventBus(), FakeStore(tmp_path), lambda n, m: None, dist_dir=tmp_path / "nodist")
    assert TestClient(app).get("/api/dataset/pipeline").status_code == 404


def test_main_builds_the_router_only_when_database_url_is_set(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert build_dataset_router() is None
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@localhost:1/db")          # nothing connects until a request comes in
    router = build_dataset_router()
    assert router is not None and router.prefix == "/api/dataset"
