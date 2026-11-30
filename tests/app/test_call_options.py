"""Per-call selectors: GET /api/call/options, and a script_version on the call-start request that the session builds its library from."""
import asyncio
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from voice_agent import script_store as ss
from voice_agent.app.server import create_app
from voice_agent.call_options import CallOptions
from voice_agent.config import Settings
from voice_agent.events import EventBus
from voice_agent.lines import content_file, content_path

from test_server import FakeSession, FakeStore


def make(tmp_path, options=True, stable=False):
    store = ss.ScriptStore(ss.MemoryRepo())
    store.seed(content_path())
    data = __import__("yaml").safe_load(content_file("v2/lead_qualification.yaml").read_text(encoding="utf-8"))
    store.import_content({"lines": data["lines"], "faq": data["faq"]}, "2.0.0", note="script v2")
    if stable:
        store.repo.set_meta("2.0.0", status="stable")
    started = []

    def factory(lead_name, mode, **chosen):
        started.append({"lead_name": lead_name, "mode": mode, **chosen})
        return FakeSession(lead_name, asyncio.Event())

    opts = CallOptions(store) if options else None
    app = create_app(Settings(sarvam_api_key="x"), EventBus(), FakeStore(tmp_path), factory, dist_dir=tmp_path / "nodist", call_options=opts)
    return TestClient(app), started, opts, store


def test_the_options_list_only_stable_versions_and_the_live_one_as_default(tmp_path):
    with make(tmp_path)[0] as client:
        body = client.get("/api/call/options").json()
    assert [s["version"] for s in body["scripts"]] == ["1.0.0"] and body["default_script"] == "1.0.0"  # (2.0.0 is a draft: never offered)
    with make(tmp_path, stable=True)[0] as client:
        body = client.get("/api/call/options").json()
    assert [s["version"] for s in body["scripts"]] == ["2.0.0", "1.0.0"] and {s["status"] for s in body["scripts"]} == {"stable"}


def test_a_call_never_starts_on_a_draft_or_candidate_script(tmp_path):
    client, started, _, store = make(tmp_path)
    with client:
        r = client.post("/api/calls", json={"lead_name": "Pankaj", "script_version": "2.0.0"})
        assert r.status_code == 422 and "draft" in r.json()["detail"]["reason"] and started == []
        store.mark("2.0.0", "candidate", note="checks", by="checks")
        r = client.post("/api/calls", json={"lead_name": "Pankaj", "script_version": "2.0.0"})
        assert r.status_code == 422 and "candidate" in r.json()["detail"]["reason"] and started == []


def test_the_options_follow_what_goes_live(tmp_path):
    client, _, _, store = make(tmp_path)
    store.mark("2.0.0", "candidate", note="checks", by="checks")
    store.mark("2.0.0", "stable", note="tested", by="Ashwin")
    store.set_live("2.0.0")
    with client:
        body = client.get("/api/call/options").json()
    assert body["default_script"] == "2.0.0" and [(s["version"], s["is_live"]) for s in body["scripts"]] == [("2.0.0", True)]  # (1.0.0 is deprecated now)


def test_without_a_script_store_the_options_are_empty(tmp_path):
    with make(tmp_path, options=False)[0] as client:
        assert client.get("/api/call/options").json() == {"scripts": [], "default_script": None}


def test_a_chosen_script_version_reaches_the_session_factory_and_none_chosen_changes_nothing(tmp_path):
    client, started, _, _ = make(tmp_path, stable=True)
    with client:
        assert client.post("/api/calls", json={"lead_name": "Pankaj", "script_version": "2.0.0"}).status_code == 200
        client.post("/api/calls/current/stop")
    assert started[0]["script_version"] == "2.0.0"
    client, started, _, _ = make(tmp_path)
    with client:
        client.post("/api/calls", json={"lead_name": "Pankaj"})
        client.post("/api/calls/current/stop")
    assert "script_version" not in started[0]


def test_an_unknown_script_version_is_refused_before_a_call_starts(tmp_path):
    client, started, _, _ = make(tmp_path)
    with client:
        r = client.post("/api/calls", json={"lead_name": "Pankaj", "script_version": "9.9.9"})
    assert r.status_code == 422 and "9.9.9" in r.json()["detail"]["reason"] and started == []


def test_another_track_adds_its_selector_to_the_same_answer_and_the_same_check(tmp_path):
    client, started, opts, _ = make(tmp_path)
    opts.add(lambda: {"models": [{"version": "v2"}], "default_model": "v2"}, check=lambda c: "unknown model" if c.get("model_version") == "zz" else None)
    with client:
        body = client.get("/api/call/options").json()
        assert body["default_model"] == "v2" and body["default_script"] == "1.0.0"
        assert client.post("/api/calls", json={"lead_name": "P", "script_version": "1.0.0", "model_version": "zz"}).status_code in (422,)
    assert started == []


def test_a_call_session_is_built_from_the_chosen_version_and_falls_back_to_live(monkeypatch, tmp_path):
    from voice_agent.session import build_session

    monkeypatch.setattr("voice_agent.nlu.interpreter.sarvam_chat", lambda settings, **kw: (lambda m: "{}"))
    store = ss.ScriptStore(ss.MemoryRepo())
    store.seed(content_path())
    data = __import__("yaml").safe_load(content_file("v2/lead_qualification.yaml").read_text(encoding="utf-8"))
    store.import_content({"lines": data["lines"], "faq": data["faq"]}, "2.0.0")
    live = ss.LiveScript(store, ss.baseline_texts(content_path(), "Pari"))
    calls = SimpleNamespace(recording_path=lambda i: tmp_path / i, save=lambda r: None)

    class Lib:
        def question_index(self, *a, **k):
            return {}

    def build(version):
        return build_session(Settings(sarvam_api_key="x"), EventBus(), calls, "Pankaj", mic_factory=lambda: None, player=SimpleNamespace(),
                             objections=Lib(), script=live, script_version=version)

    assert build(None).lines.script["version"] == "1.0.0"
    assert build("2.0.0").lines.script["version"] == "2.0.0"
    assert build("9.9.9").lines.script["version"] == "1.0.0"


def test_the_silence_choice_reaches_the_session_factory_and_a_bad_one_is_refused(tmp_path):
    from voice_agent.turn_taking import options_provider

    client, started, opts, _ = make(tmp_path)
    opts.add(*options_provider(Settings(sarvam_api_key="x")))
    with client:
        assert client.get("/api/call/options").json()["default_stt_silence_ms"] == 500
        assert client.post("/api/calls", json={"lead_name": "P", "stt_silence_ms": 123}).status_code == 422
        assert started == []
        assert client.post("/api/calls", json={"lead_name": "P", "stt_silence_ms": 400}).status_code == 200
        client.post("/api/calls/current/stop")
    assert started[0]["stt_silence_ms"] == 400


def test_a_call_session_runs_on_its_own_silence_setting(monkeypatch, tmp_path):
    from voice_agent.session import build_session

    monkeypatch.setattr("voice_agent.nlu.interpreter.sarvam_chat", lambda settings, **kw: (lambda m: "{}"))
    settings = Settings(sarvam_api_key="x")
    calls = SimpleNamespace(recording_path=lambda i: tmp_path / i, save=lambda r: None)

    class Lib:
        def question_index(self, *a, **k):
            return {}

    def build(ms):
        return build_session(settings, EventBus(), calls, "Pankaj", mic_factory=lambda: None, player=SimpleNamespace(), objections=Lib(), stt_silence_ms=ms)

    assert build(400).settings.stt_silence_ms == 400 and build(None).settings.stt_silence_ms == 500 and settings.stt_silence_ms == 500


def test_samvad_led_is_offered_only_with_a_chooser_and_refused_without_one(tmp_path):
    from voice_agent.call_options import samvad_led_options

    for has in (True, False):
        client, started, opts, _ = make(tmp_path)
        opts.add(*samvad_led_options(lambda has=has: has, lambda: 0.6))
        with client:
            body = client.get("/api/call/options").json()
            assert body["samvad_led"] is has and body["samvad_threshold"] == 0.6
            r = client.post("/api/calls", json={"lead_name": "Pankaj", "samvad_led": True})
            if has:
                assert r.status_code == 200 and started[0]["samvad_led"] is True
                client.post("/api/calls/current/stop")
            else:
                assert r.status_code == 422 and "chooser" in r.json()["detail"]["reason"] and started == []


def test_samvad_led_is_the_default_when_a_chooser_is_loaded_and_an_explicit_false_opts_out(tmp_path):
    from voice_agent.call_options import samvad_led_options

    for has in (True, False):
        for asked, expect in ((None, True if has else None), (False, False), (True, True if has else "refused")):
            client, started, opts, _ = make(tmp_path)
            opts.add(*samvad_led_options(lambda has=has: has, lambda: 0.6))
            with client:
                assert client.get("/api/call/options").json()["default_samvad_led"] is True
                body = {"lead_name": "Pankaj"} if asked is None else {"lead_name": "Pankaj", "samvad_led": asked}
                r = client.post("/api/calls", json=body)
                if expect == "refused":
                    assert r.status_code == 422 and started == []
                    continue
                assert r.status_code == 200 and started[0].get("samvad_led") is expect
                client.post("/api/calls/current/stop")
