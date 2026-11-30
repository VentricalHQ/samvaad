"""TECH-92: the Settings page's backend: the store, GET/PUT /api/settings, the audit log, call defaults, the record of what a call ran with."""
import asyncio
import os
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import voice_agent.script_store as ss
from voice_agent.app.server import create_app
from voice_agent.app_settings import CATALOG, AppSettings, Invalid, MemoryRepo, PgRepo, call_defaults, settings_used
from voice_agent.call_options import CallOptions
from voice_agent.config import Settings
from voice_agent.events import EventBus
from voice_agent.lines import content_path

PG = os.environ.get("TEST_DATABASE_URL")


@pytest.fixture(params=["memory", pytest.param("pg", marks=pytest.mark.skipif(not PG, reason="TEST_DATABASE_URL not set"))])
def repo(request):
    return MemoryRepo() if request.param == "memory" else PgRepo(PG, schema=f"t_{uuid.uuid4().hex[:8]}")


def make(repo, env=None, why=None):
    return AppSettings(repo, lambda: env or {}, lambda: why or {}, lambda: ["pari", "rohit"])


def test_every_setting_has_a_default_and_says_where_its_value_comes_from(repo):
    s = make(repo, env={"stt_silence_ms": 400})
    got = s.describe()["settings"]
    assert set(got) == set(CATALOG) and {k: v["source"] for k, v in got.items()}["stt_silence_ms"] == "env" and got["writer"]["source"] == "default"
    assert got["writer"]["value"] == "sarvam" and got["stt_silence_ms"]["value"] == 400
    assert {o["value"] for o in got["writer"]["options"]} == {"sarvam", "likho", "off"} and all(o["cost_note"] is not None for o in got["writer"]["options"])
    s.put({"stt_silence_ms": 500}, "Ashwin")
    again = s.describe()["settings"]["stt_silence_ms"]
    assert again["value"] == 500 and again["source"] == "settings" and again["updated_by"] == "Ashwin" and again["updated_at"]  # a saved value beats the environment


def test_each_setting_says_whether_a_code_path_reads_it(repo):
    from voice_agent import app_settings

    got = make(repo).describe()["settings"]
    assert {k for k, v in got.items() if not v["active"]} == {"listener", "understanding_backup", "likho_backup", "voice"}
    assert all(got[k]["active"] is True for k in ("experimental_speed", "writer", "samvad_led", "stt_silence_ms", "default_persona", "default_script_family", "filler_delay_s"))
    assert app_settings.NOT_WIRED <= set(CATALOG)  # (a wired key is removed from the set: no stale names)


def test_a_bad_put_saves_nothing_and_names_each_problem(repo):
    s = make(repo)
    with pytest.raises(Invalid) as bad:
        s.put({"writer": "likho", "nope": 1, "stt_silence_ms": 450, "samvad_led": "yes", "filler_delay_s": 9, "default_persona": "zed"}, "Ashwin")
    by_key = {e["key"]: e["code"] for e in bad.value.errors}
    assert by_key == {"nope": "unknown_key", "stt_silence_ms": "bad_value", "samvad_led": "bad_value", "filler_delay_s": "bad_value", "default_persona": "bad_value"}
    assert s.saved() == {} and s.audit() == []  # the valid change in the same request was not saved either
    with pytest.raises(Invalid):
        s.put({"writer": "likho"}, "")  # who changed it is required
    with pytest.raises(Invalid):
        s.put({}, "Ashwin")


def test_an_option_that_is_not_available_shows_why_and_cannot_be_saved(repo):
    s = make(repo, why={"writer": {"likho": "the Likho server is not reachable from here"}, "samvad_led": {True: "no reply chooser model on this server"}})
    opts = {o["value"]: o for o in s.describe()["settings"]["writer"]["options"]}
    assert opts["likho"]["available"] is False and "not reachable" in opts["likho"]["reason"] and opts["sarvam"]["available"] is True and opts["sarvam"]["reason"] is None
    with pytest.raises(Invalid) as bad:
        s.put({"writer": "likho"}, "Ashwin")
    assert bad.value.errors == [{"key": "writer", "reason": "the Likho server is not reachable from here", "code": "unavailable"}]
    assert s.put({"writer": "off"}, "Ashwin")["settings"]["writer"]["value"] == "off"
    with pytest.raises(Invalid):
        s.put({"samvad_led": True}, "Ashwin")
    assert s.put({"samvad_led": False}, "Ashwin")  # (turning it off is always possible)


def test_the_audit_log_is_append_only_newest_first_and_skips_unchanged_values(repo):
    s = make(repo)
    s.put({"writer": "off"}, "Ashwin")
    s.put({"writer": "off", "stt_silence_ms": 400}, "Riya")  # writer is unchanged: no entry for it
    s.put({"writer": "sarvam"}, "Riya")
    log = s.audit()
    assert [(e["key"], e["old"], e["new"], e["by"]) for e in log] == [("writer", "off", "sarvam", "Riya"), ("stt_silence_ms", 500, 400, "Riya"), ("writer", "sarvam", "off", "Ashwin")]
    assert [e["key"] for e in s.audit(key="stt_silence_ms")] == ["stt_silence_ms"] and len(s.audit(limit=1)) == 1 and log[0]["at"]


def test_the_saved_settings_become_the_defaults_of_what_a_call_did_not_choose():
    s = make(MemoryRepo())
    assert call_defaults(s, {}) == {}  # nothing saved: the call starts as the server's own configuration says
    s.put({"writer": "likho", "samvad_led": False, "stt_silence_ms": 400, "default_persona": "rohit", "default_script_family": "sop"}, "Ashwin")
    live = lambda persona, family: f"{persona}-{family}-1.0.0"  # noqa: E731
    assert call_defaults(s, {}, live) == {"samvad_led": False, "writer_backend": "samvad", "samvad_writes": True, "stt_silence_ms": 400, "persona": "rohit", "script_version": "rohit-sop-1.0.0"}
    chosen = {"samvad_led": True, "samvad_writes": False, "stt_silence_ms": 500, "persona": "pari", "script_version": "9.9.9"}
    assert call_defaults(s, chosen, live) == {}  # what the call itself chose always wins
    assert call_defaults(s, {"persona": "pari"}, live)["script_version"] == "pari-sop-1.0.0"
    assert settings_used(s, {"writer_backend": "sarvam", "samvad_writes": True, "persona": "pari"})["writer"] == "sarvam"
    assert settings_used(s, {"samvad_writes": False})["writer"] == "off" and settings_used(s, {})["writer"] == "likho"


class FakeSession:
    def __init__(self):
        self.record = SimpleNamespace(app_settings=None, agent_name="Pari", persona="pari")
        self.filler_delay_s = 0.9

    async def run(self):
        await asyncio.sleep(30)

    def stop(self):
        pass


def test_the_api_validates_and_a_call_starts_with_the_saved_defaults_and_records_them(tmp_path):
    started, sessions = [], []

    def factory(lead_name, mode, **chosen):
        started.append(chosen)
        sessions.append(FakeSession())
        return sessions[-1]

    store = ss.ScriptStore(ss.MemoryRepo())
    store.seed(content_path())
    s = make(MemoryRepo(), why={"writer": {"likho": "the Likho server is not reachable from here"}})
    app = create_app(Settings(sarvam_api_key="x"), EventBus(), SimpleNamespace(list=lambda: []), factory, call_options=CallOptions(store), app_settings=s, dist_dir=tmp_path / "nodist")
    with TestClient(app) as client:
        got = client.get("/api/settings").json()["settings"]
        assert got["writer"]["value"] == "sarvam" and got["listener"]["options"][0]["available"] is True
        bad = client.put("/api/settings", json={"changes": {"writer": "likho", "zzz": 1}, "by": "Ashwin"})
        assert bad.status_code == 422 and {e["code"] for e in bad.json()["detail"]["errors"]} == {"unavailable", "unknown_key"}
        assert client.get("/api/settings").json()["settings"]["writer"]["value"] == "sarvam"
        ok = client.put("/api/settings", json={"changes": {"writer": "off", "stt_silence_ms": 400, "filler_delay_s": 1.5}, "by": "Ashwin"})
        assert ok.status_code == 200 and ok.json()["settings"]["writer"]["value"] == "off"
        assert {e["key"] for e in client.get("/api/settings/audit").json()} == {"filler_delay_s", "stt_silence_ms", "writer"}
        assert client.post("/api/calls", json={"lead_name": "Pankaj"}).status_code == 200
        assert started[-1]["samvad_writes"] is False and started[-1]["stt_silence_ms"] == 400  # the saved defaults
        rec = sessions[-1].record.app_settings
        assert rec["writer"] == "off" and rec["stt_silence_ms"] == 400 and rec["filler_delay_s"] == 1.5 and sessions[-1].filler_delay_s == 1.5
        client.post("/api/calls/current/stop")


def test_a_per_call_choice_overrides_the_saved_default_and_is_what_the_record_says(tmp_path):
    started, sessions = [], []

    def factory(lead_name, mode, **chosen):
        started.append(chosen)
        sessions.append(FakeSession())
        return sessions[-1]

    s = make(MemoryRepo())
    s.put({"stt_silence_ms": 400, "writer": "off"}, "Ashwin")
    app = create_app(Settings(sarvam_api_key="x"), EventBus(), SimpleNamespace(list=lambda: []), factory, call_options=CallOptions(None), app_settings=s, dist_dir=tmp_path / "nodist")
    with TestClient(app) as client:
        assert client.post("/api/calls", json={"lead_name": "Pankaj", "stt_silence_ms": 500, "samvad_writes": True, "writer_backend": "sarvam"}).status_code == 200
        assert started[-1]["stt_silence_ms"] == 500 and started[-1]["samvad_writes"] is True
        assert sessions[-1].record.app_settings["stt_silence_ms"] == 500 and sessions[-1].record.app_settings["writer"] == "sarvam"
        assert s.effective()["stt_silence_ms"] == 400  # the saved default itself is not changed by a call


def test_the_call_record_keeps_the_settings_it_ran_with():
    from voice_agent.flow.record import CallRecord

    rec = CallRecord(call_id="c", lead_name="x", started_at=1.0)
    rec.app_settings = {"writer": "likho", "stt_silence_ms": 400}
    assert CallRecord.from_dict(rec.to_dict()).app_settings == {"writer": "likho", "stt_silence_ms": 400}
    assert CallRecord.from_dict({**rec.to_dict(), "app_settings": None}).app_settings is None


def test_the_servers_own_settings_store_lists_why_an_option_is_missing(tmp_path, monkeypatch):
    from voice_agent.__main__ import build_app_settings

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("SUNO_URL", raising=False)
    monkeypatch.setattr("voice_agent.reply_writer.local_chat.available", lambda: False)
    got = build_app_settings(Settings(sarvam_api_key="x", data_dir=tmp_path)).describe()["settings"]
    suno = next(o for o in got["listener"]["options"] if o["value"] == "suno")
    likho = next(o for o in got["writer"]["options"] if o["value"] == "likho")
    assert suno["available"] is False and "SUNO_URL" in suno["reason"] and likho["available"] is False and likho["reason"]
    assert next(o for o in got["writer"]["options"] if o["value"] == "sarvam")["available"] is True


def test_experimental_speed_is_off_unless_saved_and_a_call_can_override_it():
    s = make(MemoryRepo())
    assert call_defaults(s, {}) == {} and s.effective()["experimental_speed"] is False
    s.put({"experimental_speed": True}, "Ashwin")
    assert call_defaults(s, {}) == {"experimental_speed": True}
    assert call_defaults(s, {"experimental_speed": False}) == {}  # the call's own choice wins
    assert settings_used(s, {"experimental_speed": False})["experimental_speed"] is False and settings_used(s, {})["experimental_speed"] is True


def test_build_session_takes_the_experimental_speed_flag():
    import inspect

    from voice_agent.session import build_session

    assert inspect.signature(build_session).parameters["experimental_speed"].default is False
