"""Switchable agent persona (Pari, Rohit): the persona files, a live script per persona, the persona per call (name, voice, grammar), the picker's list."""
import asyncio
import copy
from types import SimpleNamespace

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

import voice_agent.script_store as ss
from voice_agent.app.script import create_router
from voice_agent.call_options import CallOptions
from voice_agent.human_calls import wrong_gender_form
from voice_agent.lines import content_file, content_path
from voice_agent.nlu.rewrite import system_for
from voice_agent.objections import ObjectionLibrary
from voice_agent.personas import DEFAULT, list_personas, load_persona, script_persona


def rohit_script(version_line="v7"):
    data = yaml.safe_load(content_file(f"{version_line}/lead_qualification.yaml").read_text(encoding="utf-8"))
    data["persona"] = "rohit"
    return data


@pytest.fixture
def store():
    s = ss.ScriptStore(ss.MemoryRepo())
    s.seed(content_path())
    return s


def stable_live(store, version):
    store.mark(version, "candidate", note="checks", by="checks")
    store.mark(version, "stable", note="tested", by="Ashwin")
    return store.set_live(version)


# ---------------------------------------------------------------- the persona files

def test_the_personas_are_pari_and_rohit_with_their_gender_and_voice():
    found = {p.id: p for p in list_personas()}
    assert list(found)[0] == DEFAULT == "pari" and {"pari", "rohit"} <= set(found)
    assert found["pari"].name == "Pari" and found["pari"].gender == "female" and found["pari"].tts_speaker
    assert found["rohit"].gender == "male" and found["rohit"].name == "Rohit"
    assert load_persona().id == "pari" and load_persona("rohit").female is False
    with pytest.raises(KeyError):
        load_persona("nobody")


def test_a_script_says_which_persona_it_is_for_and_none_means_pari():
    assert script_persona({}) == "pari" and script_persona({"persona": "rohit"}) == "rohit" and script_persona(None) == "pari"


# ---------------------------------------------------------------- live is per persona

def test_going_live_only_replaces_the_live_script_of_the_same_persona(store):
    store.import_content(copy.deepcopy(yaml.safe_load(content_file("v2/lead_qualification.yaml").read_text(encoding="utf-8"))), "2.0.0", note="pari v2")
    stable_live(store, "2.0.0")
    assert store.live()["version"] == "2.0.0"
    store.import_content(rohit_script(), "3.0.0", note="rohit copy")
    meta = store.versions()
    assert {v["version"]: v["persona"] for v in meta} == {"3.0.0": "rohit", "2.0.0": "pari", "1.0.0": "pari"}
    stable_live(store, "3.0.0")
    assert store.live("rohit")["version"] == "3.0.0" and store.live()["version"] == "2.0.0"  # pari's live script is untouched
    assert store.get("2.0.0")["is_live"] is True and store.get("1.0.0")["status"] == "deprecated"  # (only the same persona's older stable are deprecated)


def test_a_persona_without_a_live_script_has_none(store):
    with pytest.raises(KeyError, match="rohit"):
        store.live("rohit")


def test_the_deprecation_is_per_persona(store):
    store.import_content(rohit_script(), "3.0.0", note="rohit")
    stable_live(store, "3.0.0")
    assert store.get("1.0.0")["status"] == "stable"  # pari's seed is not superseded by rohit's script


# ---------------------------------------------------------------- the grammar follows the persona

def test_the_gender_check_and_the_rewrite_follow_the_persona():
    assert wrong_gender_form("मैं बता सकता हूँ") is True and wrong_gender_form("मैं बता सकती हूँ") is False
    assert wrong_gender_form("मैं बता सकती हूँ", "male") is True and wrong_gender_form("मैं बता सकता हूँ", "male") is False
    female, male = system_for("Pari", "female"), system_for("Rohit", "male")
    assert "feminine first person" in female and "The agent is Pari, a woman" in female
    assert "masculine first person" in male and "The agent is Rohit, a man" in male and "feminine first person" not in male and "Rohit can say it" in male


def test_a_script_edit_is_checked_against_its_personas_gender(store):
    store.import_content(rohit_script(), "3.0.0", note="rohit")
    male = store.edit("3.0.0", [{"line_id": "ask_bill", "mood": "normal", "index": 0, "text": "और आपका महीने का बिल लगभग कितना आता है, बताइए?"}], "n", "t")
    assert male["version"].startswith("3.0.")
    with pytest.raises(ss.Invalid, match="masculine"):
        store.edit("3.0.1", [{"line_id": "ask_bill", "mood": "normal", "index": 0, "text": "मैं पूछ रही हूँ, आपका बिल कितना आता है?"}], "n", "t")


# ---------------------------------------------------------------- the call options, the picker, the call start

def test_the_call_options_list_the_personas_and_refuse_a_wrong_pairing(store):
    store.import_content(rohit_script(), "3.0.0", note="rohit")
    opts = CallOptions(store)
    assert opts.problem({"persona": "nobody"}) and "unknown persona" in opts.problem({"persona": "nobody"})
    assert "no live script" in opts.problem({"persona": "rohit"})
    stable_live(store, "3.0.0")
    assert opts.problem({"persona": "rohit"}) is None and opts.problem({"persona": "pari"}) is None
    assert "written for rohit" in opts.problem({"persona": "pari", "script_version": "3.0.0"})
    assert opts.problem({"persona": "rohit", "script_version": "3.0.0"}) is None
    body = opts.as_dict()
    assert body["default_persona"] == "pari" and {p["id"]: p["default_script"] for p in body["personas"]}["rohit"] == "3.0.0"
    assert {s["version"]: s["persona"] for s in body["scripts"]}["3.0.0"] == "rohit"


def test_the_personas_endpoint_says_who_can_speak_and_whether_they_can_start(store):
    app = FastAPI()
    app.include_router(create_router(store))
    client = TestClient(app)
    body = client.get("/api/personas").json()
    pari, rohit = (next(p for p in body["personas"] if p["id"] == i) for i in ("pari", "rohit"))
    assert body["default"] == "pari" and pari["has_live_script"] is True and pari["live_script"] == "1.0.0" and pari["gender"] == "female" and pari["name"] == "Pari"
    assert rohit["has_live_script"] is False and rohit["live_script"] is None and rohit["gender"] == "male"
    store.import_content(rohit_script(), "3.0.0", note="rohit")
    stable_live(store, "3.0.0")
    rohit = next(p for p in client.get("/api/personas").json()["personas"] if p["id"] == "rohit")
    assert rohit["has_live_script"] is True and rohit["live_script"] == "3.0.0"


# ---------------------------------------------------------------- the persona per call (name, voice, script)

def test_a_call_with_a_persona_has_its_own_name_voice_and_script(store, monkeypatch, tmp_path):
    from voice_agent.audio.hub import AudioHub  # noqa: F401
    from voice_agent.config import Settings
    from voice_agent.events import EventBus
    from voice_agent.session import build_session

    monkeypatch.setattr("voice_agent.nlu.interpreter.sarvam_chat", lambda settings, **kw: (lambda m: "{}"))
    monkeypatch.setattr("voice_agent.speech.tts.Tts.clone_available", lambda self: True)  # the call-start check of the clone is a network read: not in this test
    store.import_content(rohit_script(), "3.0.0", note="rohit")
    stable_live(store, "3.0.0")
    live = ss.LiveScript(store, ss.baseline_texts(content_path(), "Pari"))
    settings = Settings(sarvam_api_key="x", agent_name="Pari", tts_speaker="pari_voice", voice_id="pari_cloned_voice", data_dir=tmp_path)
    calls = SimpleNamespace(recording_path=lambda i: tmp_path / i, save=lambda r: None)

    class Library(ObjectionLibrary):
        pass

    lib = Library(tmp_path / "lib")

    def build(persona=None):
        return build_session(settings, EventBus(), calls, "Pankaj", mic_factory=lambda: None, player=SimpleNamespace(), objections=lib, script=live, persona=persona)

    pari, rohit = build(), build("rohit")
    assert pari.settings.agent_name == "Pari" and pari.persona_id == "pari" and pari.tts.voice_key == "pari_cloned_voice" and pari.lines.script["version"] == "1.0.0"
    assert rohit.settings.agent_name == "Rohit" and rohit.persona_id == "rohit" and rohit.lines.agent_name == "Rohit" and rohit.lines.script["version"] == "3.0.0"
    who = load_persona("rohit")
    assert rohit.tts.voice_key == (who.voice_id or who.tts_speaker) and rohit.tts.voice_key != "pari_cloned_voice"  # his own voice (his clone when he has one, else his stock speaker): never pari's cloned voice
    assert settings.agent_name == "Pari" and settings.voice_id == "pari_cloned_voice"  # the server's own settings are not changed by a call


def test_the_start_call_request_carries_the_persona_to_the_session_factory(tmp_path):
    from voice_agent.app.server import create_app
    from voice_agent.config import Settings
    from voice_agent.events import EventBus

    started = []

    class FakeSession:
        record = SimpleNamespace(agent_name="Rohit", persona="rohit")

        async def run(self):
            await asyncio.sleep(30)  # (a running call)

        def stop(self):
            pass

    def factory(lead_name, mode, **chosen):
        started.append(chosen)
        return FakeSession()

    store = ss.ScriptStore(ss.MemoryRepo())
    store.seed(content_path())
    store.import_content(rohit_script(), "3.0.0", note="rohit")
    stable_live(store, "3.0.0")
    app = create_app(Settings(sarvam_api_key="x"), EventBus(), SimpleNamespace(list=lambda: []), factory, call_options=CallOptions(store), dist_dir=tmp_path / "nodist")
    with TestClient(app) as client:
        assert client.post("/api/calls", json={"lead_name": "Pankaj", "persona": "nobody"}).status_code == 422
        r = client.post("/api/calls", json={"lead_name": "Pankaj", "persona": "rohit"})
        assert r.status_code == 200 and started[-1]["persona"] == "rohit"
        health = client.get("/api/health").json()
        assert health["agent_name"] == "Rohit" and health["persona"] == "rohit"  # (the running call's own, not the server's)


# ---------------------------------------------------------------- replies by persona

def test_a_reply_written_for_one_persona_is_not_said_by_another(tmp_path):
    lib = ObjectionLibrary(tmp_path)
    lib.add("trust", "rebuttal", "मैं आपकी बात समझती हूँ।", persona="pari")
    lib.add("trust", "rebuttal", "आपकी चिंता सही है।")  # shared: no persona
    texts = lambda who: {i["text"] for i in lib.items("trust", "rebuttal", "approved", None, None) if lib.for_persona(who)._applies(i, 7)}  # noqa: E731
    assert texts("pari") == {"मैं आपकी बात समझती हूँ।", "आपकी चिंता सही है।"}
    assert texts("rohit") == {"आपकी चिंता सही है।"}
    assert texts(None) == texts("pari")  # (no persona = pari)


def test_prewarm_takes_the_persona_and_uses_its_name_voice_and_script(store, tmp_path):
    from voice_agent.app.prewarm import create_router as prewarm_router
    from voice_agent.config import Settings

    store.import_content(rohit_script(), "3.0.0", note="rohit")
    stable_live(store, "3.0.0")
    seen = []

    class FakeTts:
        voice_key = "k"

        def __init__(self, settings=None):
            self.settings = settings
            seen.append(("tts", settings.agent_name, settings.voice_id, settings.tts_speaker))

        def add_private_terms(self, name):
            pass

        def prewarm(self, text, tone):
            seen.append(("say", text))
            return len(text)

    import voice_agent.speech.tts as tts_module

    settings = Settings(sarvam_api_key="x", agent_name="Pari", voice_id="pari_cloned", tts_speaker="pari_voice", data_dir=tmp_path)
    original = tts_module.Tts
    tts_module.Tts = FakeTts
    try:
        app = FastAPI()
        app.include_router(prewarm_router(settings, script=ss.LiveScript(store, ss.baseline_texts(content_path(), "Pari")), settle_s=0.0))
        client = TestClient(app)
        assert client.post("/api/calls/prewarm", json={"lead_name": "Pankaj", "persona": "rohit"}).json()["status"] == "started"
        assert client.post("/api/calls/prewarm", json={"lead_name": "Pankaj"}).json()["status"] == "started"  # (the same name for pari is its own prewarm)
    finally:
        tts_module.Tts = original
    tts_calls = [s for s in seen if s[0] == "tts"]
    assert ("tts", "Rohit", load_persona("rohit").voice_id, load_persona("rohit").tts_speaker) in tts_calls and ("tts", "Pari", "pari_cloned", "pari_voice") in tts_calls


def test_options_and_personas_list_the_live_script_of_each_family_and_a_call_may_use_either(store):
    sop = rohit_script()
    sop["family"] = "sop"
    own = rohit_script()
    store.import_content(own, "3.0.0", note="rohit own")
    stable_live(store, "3.0.0")
    store.import_content(sop, "4.0.0", note="rohit sop")
    stable_live(store, "4.0.0")
    expected = [{"family": "own", "version": "3.0.0", "label": "Our script"}, {"family": "sop", "version": "4.0.0", "label": "SOP script"}]
    opts = CallOptions(store)
    body = opts.as_dict()
    assert next(p for p in body["personas"] if p["id"] == "rohit")["scripts"] == expected
    assert {s["version"]: s["family"] for s in body["scripts"]}["4.0.0"] == "sop"
    assert opts.problem({"persona": "rohit", "script_version": "4.0.0"}) is None and opts.problem({"persona": "rohit", "script_version": "3.0.0"}) is None
    app = FastAPI()
    app.include_router(create_router(store))
    rohit = next(p for p in TestClient(app).get("/api/personas").json()["personas"] if p["id"] == "rohit")
    assert rohit["scripts"] == expected


def test_the_default_script_is_the_own_family_live_one_whichever_is_newer_and_agrees_with_personas(store):
    own, sop = rohit_script(), rohit_script()
    sop["family"] = "sop"
    store.import_content(own, "3.0.0", note="own")
    stable_live(store, "3.0.0")
    store.import_content(sop, "4.0.0", note="sop")
    stable_live(store, "4.0.0")  # (the newer one is the SOP script)
    body = CallOptions(store).as_dict()
    app = FastAPI()
    app.include_router(create_router(store))
    rohit = next(p for p in TestClient(app).get("/api/personas").json()["personas"] if p["id"] == "rohit")
    assert {p["id"]: p["default_script"] for p in body["personas"]}["rohit"] == "3.0.0" == rohit["live_script"]
