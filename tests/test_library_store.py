"""The replies library (objections.json, its audit log and seeded keys) in Postgres next to script_versions, with the JSON files as a read-only
backup and the same behaviour either way."""
import copy
import json
import os
import uuid
from types import SimpleNamespace

import pytest

from voice_agent.lines import content_file
from voice_agent.nlu import parsers
from voice_agent.objections import JsonBackend, ObjectionLibrary, PgBackend, open_library

PG = os.environ.get("TEST_DATABASE_URL")
pg = pytest.mark.skipif(not PG, reason="TEST_DATABASE_URL not set")


@pytest.fixture(autouse=True)
def _clean_parsers():
    parsers.set_library_examples([], [])
    yield
    parsers.set_library_examples([], [])


@pytest.fixture
def schema():
    name = f"t_{uuid.uuid4().hex[:8]}"
    yield name
    if PG:
        PgBackend(PG, schema=name).drop()


def seeds():
    return dict(seed_path=content_file("objections.yaml"), questions_seed_path=content_file("questions.yaml"),
                extra_seed_paths=[content_file("v2/objections.yaml")], extra_questions_paths=[content_file("v2/questions.yaml")])


def json_lib(path, **kw):
    return ObjectionLibrary(path, **seeds(), **kw)


def pg_lib(path, schema, **kw):
    return ObjectionLibrary(path, backend=PgBackend(PG, schema=schema, import_dir=path), **seeds(), **kw)


def key(items):
    return sorted(items, key=lambda i: i["id"])


@pytest.fixture(params=["json", pytest.param("pg", marks=pg)])
def opener(request, tmp_path, schema):
    return (lambda: json_lib(tmp_path)) if request.param == "json" else (lambda: pg_lib(tmp_path, schema))


def test_a_fresh_library_is_seeded_and_survives_a_reopen(opener):
    first = opener()
    assert len(first._items) > 600 and first.pick("price", "rebuttal", major=2)
    second = opener()
    assert key(second._items) == key(first._items) and [i["id"] for i in second._items] == [i["id"] for i in first._items]  # (the same order too)


def test_add_update_delete_and_the_audit_log_survive_a_reopen(opener):
    lib = opener()
    entry = lib.add("price", "example", "bahut mehenga lag raha hai ye sab", created_by="console")
    sug = lib.add("monsoon", "example", "baarish mein kaam karega kya yeh", status="suggested", created_by="real_call", reason="missed", call_id="c1",
                  turn_index=3, context={"before": "q", "line": "x"}, detected="nothing", finding="missed")
    lib.update(sug["id"], status="approved", by="Ashwin")
    gone = lib.add("trust", "example", "pata nahi aap sach bol rahe ho kya", created_by="console")
    assert lib.delete(gone["id"])
    again = opener()
    assert again.get(entry["id"])["text"] == "bahut mehenga lag raha hai ye sab" and again.get(gone["id"]) is None
    kept = again.get(sug["id"])
    assert kept["status"] == "approved" and kept["call_id"] == "c1" and kept["turn_index"] == 3 and kept["context"] == {"before": "q", "line": "x"}
    assert [r["id"] for r in again.reviewed()][:1] == [sug["id"]] and again.reviewed()[0]["reviewed_by"] == "Ashwin"


def test_a_deleted_seed_row_is_not_seeded_again_and_an_edit_is_kept(opener):
    lib = opener()
    row = next(i for i in lib._items if i["created_by"] == "seed" and i["kind"] == "example")
    keep = next(i for i in lib._items if i["created_by"] == "seed" and i["kind"] == "example" and i["id"] != row["id"])
    kept_text = keep["text"]
    lib.delete(row["id"])
    lib.update(keep["id"], text=kept_text + " ji", by="Ashwin")
    again = opener()
    assert again.get(row["id"]) is None and again.get(keep["id"])["text"] == kept_text + " ji"
    assert not any(i["text"] == row["text"] and i["type"] == row["type"] and i["kind"] == row["kind"] for i in again._items)


def test_every_shape_of_item_round_trips_exactly(opener):
    lib = opener()
    entry = lib.add("price", "example", "ek aur tareeka", created_by="console")
    entry_in_memory = next(i for i in lib._items if i["id"] == entry["id"])
    entry_in_memory.update(original_text="in English", reason="r", extra_field={"a": [1, 2]}, script="2", defer=True)
    lib._save()
    again = opener()
    assert next(i for i in again._items if i["id"] == entry["id"]) == entry_in_memory


@pg
def test_the_json_files_are_imported_once_and_stay_as_a_read_only_backup(tmp_path, schema):
    import shutil

    old = json_lib(tmp_path)
    old.add("price", "example", "ye to bahut mehenga hai", created_by="console")
    sug = old.add("monsoon", "example", "baarish mein chalega kya", status="suggested", created_by="real_call", call_id="c9")
    old.update(sug["id"], status="approved", by="Ashwin")
    before = {p.name: p.read_bytes() for p in tmp_path.glob("objections*")}
    assert {"objections.json", "objections_audit.jsonl", "objections_seeded.json"} <= set(before)
    reference_dir = tmp_path.parent / (tmp_path.name + "_ref")
    reference_dir.mkdir()
    for name in before:
        shutil.copy(tmp_path / name, reference_dir / name)
    reference = json_lib(reference_dir)  # what the JSON library itself makes of those files when it opens them
    new = pg_lib(tmp_path, schema)
    assert key(new._items) == key(reference._items) and [i["id"] for i in new._items] == [i["id"] for i in reference._items]
    assert new.reviewed()[0]["id"] == sug["id"] and len(new.backend.read_audit()) >= len(old.backend.read_audit())
    count = len(new._items)
    new.add("trust", "example", "sach bol rahe ho kya aap", created_by="console")
    again = pg_lib(tmp_path, schema)  # a second start imports nothing and seeds nothing again
    assert len(again._items) == count + 1
    assert {p.name: p.read_bytes() for p in tmp_path.glob("objections*")} == before  # the JSON was never touched


@pg
def test_emptying_the_library_does_not_bring_the_json_back(tmp_path, schema):
    json_lib(tmp_path)
    lib = pg_lib(tmp_path, schema)
    for item in list(lib._items):
        lib.delete(item["id"])
    assert pg_lib(tmp_path, schema)._items == []


@pg
def test_a_call_that_adds_a_suggestion_does_not_undo_a_console_edit_and_the_console_sees_it_after_a_refresh(tmp_path, schema):
    console = pg_lib(tmp_path, schema)
    call = pg_lib(tmp_path, schema)  # a call's own copy, opened before the edit below
    victim = next(i for i in console._items if i["created_by"] == "seed" and i["kind"] == "example")
    console.update(victim["id"], text=victim["text"] + " edited", by="Ashwin")
    sug = call.add("price", "example", "kitna paisa lagega pura", status="suggested", created_by="real_call", call_id="c2")
    reopened = pg_lib(tmp_path, schema)
    assert reopened.get(victim["id"])["text"].endswith(" edited") and reopened.get(sug["id"])
    assert console.get(sug["id"]) is None  # the console's copy is only as fresh as its last read...
    console.refresh()
    assert console.get(sug["id"]) is not None and console.get(victim["id"])["text"].endswith(" edited")


@pg
def test_the_banks_follow_the_script_version_from_the_database_too(tmp_path, schema):
    lib = pg_lib(tmp_path, schema)
    assert {lib.pick("price", "rebuttal", major=2) for _ in range(20)} <= {i["text"] for i in lib._items if i.get("script") == "2" and i["type"] == "price"}


def test_without_a_database_url_the_json_library_is_used(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    lib = open_library(SimpleNamespace(data_dir=tmp_path))
    assert isinstance(lib.backend, JsonBackend) and (tmp_path / "objections.json").exists()


@pg
def test_open_library_uses_postgres_when_told_to(tmp_path, schema):
    lib = open_library(SimpleNamespace(data_dir=tmp_path), url=PG, schema=schema)
    assert isinstance(lib.backend, PgBackend) and len(lib._items) > 600 and not (tmp_path / "objections.json").exists()


def test_a_test_run_never_reaches_a_database_from_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://nobody@127.0.0.1:1/none")
    assert isinstance(open_library(SimpleNamespace(data_dir=tmp_path)).backend, JsonBackend)


@pg
def test_the_objections_api_works_the_same_on_the_database_and_the_console_sees_a_calls_suggestion(tmp_path, schema):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from voice_agent.app.objections import create_router

    library = pg_lib(tmp_path, schema)
    app = FastAPI()
    app.include_router(create_router(library))
    client = TestClient(app)
    made = client.post("/api/objections", json={"type": "price", "kind": "example", "text": "bahut mehenga lagta hai yaar"})
    assert made.status_code == 201
    pg_lib(tmp_path, schema).add("monsoon", "example", "baarish mein kaam karega", status="suggested", created_by="real_call", call_id="c5")  # a call
    listed = client.get("/api/objections", params={"status": "suggested"}).json()["items"]
    assert any(i["text"] == "baarish mein kaam karega" for i in listed)  # seen without a restart
    item = next(i for i in listed if i["text"] == "baarish mein kaam karega")
    assert client.patch(f"/api/objections/{item['id']}", json={"status": "approved"}).status_code == 200
    assert any(i["id"] == item["id"] for i in client.get("/api/objections/reviewed").json()["items"])
    assert pg_lib(tmp_path, schema).get(made.json()["id"])["text"] == "bahut mehenga lagta hai yaar"
