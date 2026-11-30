"""TECH-92: the Bots tab's backend: versioned personas, seeded from the yaml, validated, live per bot, and what a call speaks with."""
import os
import uuid
from types import SimpleNamespace

import numpy as np
import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

import voice_agent.personas as personas
from voice_agent.app.bots import create_router
from voice_agent.bots import BotStore, Conflict, Invalid, MemoryRepo, NotStable, PgRepo, bump_for, content_from_yaml, style_of
from voice_agent.personas import load_persona, personas_dir

PG = os.environ.get("TEST_DATABASE_URL")


@pytest.fixture(params=["memory", pytest.param("pg", marks=pytest.mark.skipif(not PG, reason="TEST_DATABASE_URL not set"))])
def repo(request):
    return MemoryRepo() if request.param == "memory" else PgRepo(PG, schema=f"t_{uuid.uuid4().hex[:8]}")


@pytest.fixture(autouse=True)
def _no_global_source():
    personas.set_bot_source(None)
    yield
    personas.set_bot_source(None)


@pytest.fixture
def events():
    return []


@pytest.fixture
def bots(repo, events):
    store = BotStore(repo, audit=lambda key, old, new, by: events.append((key, old, new, by)))
    store.seed(personas_dir())
    return store


def test_the_yaml_files_seed_1_0_0_stable_and_live_with_their_real_values(bots):
    assert bots.ids() == ["pari", "rohit"]
    pari, rohit = bots.live("pari"), bots.live("rohit")
    assert (pari["version"], pari["status"], pari["is_live"], pari["by"]) == ("1.0.0", "stable", True, "seed")
    raw = yaml.safe_load((personas_dir() / "rohit.yaml").read_text(encoding="utf-8"))
    c = rohit["content"]
    assert c["gender"] == "male" and c["voice"]["tts_speaker"] == raw["tts_speaker"] and c["voice"]["voice_id"] == raw["voice_id"] and c["language"] == "hi-IN"
    assert c["tone"]["voice"] == raw["voice"].strip() and c["tone"]["style"] == raw["style"] and c["tone"]["good_examples"] == raw["good_examples"]
    bots.seed(personas_dir())  # seeding again adds nothing
    assert len(bots.versions("pari")) == 1


def test_a_persona_from_the_live_version_is_the_same_as_the_file_it_was_seeded_from(bots):
    from_yaml = load_persona("rohit")
    personas.set_bot_source(bots)
    from_bot = load_persona("rohit")
    assert from_bot.version == "1.0.0" and from_yaml.version == "yaml"
    assert (from_bot.name, from_bot.gender, from_bot.tts_speaker, from_bot.voice_id) == (from_yaml.name, from_yaml.gender, from_yaml.tts_speaker, from_yaml.voice_id)
    for key in ("voice", "style", "good_examples", "bad_examples", "company"):
        assert from_bot.style[key] == (from_yaml.style[key].strip() if key == "voice" else from_yaml.style[key])  # the responder's style guide is unchanged
    assert [p.id for p in personas.list_personas()] == ["pari", "rohit"]


def test_an_edit_is_a_new_candidate_version_and_the_server_picks_the_bump(bots):
    tone = bots.update("pari", {"tone": {"voice": "You are Pari, a calm woman calling from SolarSquare."}}, "wording", "Riya")
    assert (tone["version"], tone["status"], tone["is_live"], tone["bump_reason"].split(":")[0]) == ("1.0.1", "candidate", False, "patch")
    voice = bots.update("pari", {"voice": {"pace": 1.1}}, "a little faster", "Riya")
    assert voice["version"] == "1.1.0" and voice["bump_reason"].startswith("minor")
    assert bots.live("pari")["version"] == "1.0.0" and bots.live("pari")["content"]["voice"]["pace"] == 1.0  # nothing in place, nothing live yet
    assert bump_for(bots.live("pari")["content"], {**bots.live("pari")["content"], "language": "hi-IN", "gender": "male"})[0] == "major"
    with pytest.raises(Invalid) as same:
        bots.update("pari", {"name": "Pari"}, "", "Riya")
    assert same.value.errors[0]["reason"] == "no changes"
    with pytest.raises(Conflict):
        bots.update("pari", {"name": "Pari 2"}, "", "Riya", base_version="1.0.0")  # 1.1.0 is the latest


def test_only_a_stable_version_goes_live_and_the_older_stable_ones_are_deprecated(bots):
    new = bots.update("pari", {"tone": {"voice": "You are Pari, a calm woman calling from SolarSquare."}}, "", "Riya")
    with pytest.raises(NotStable):
        bots.set_live("pari", new["version"], "Ashwin")
    with pytest.raises(Invalid):
        bots.mark("pari", new["version"], "stable", "", "Ashwin")  # a note is needed
    assert bots.mark("pari", new["version"], "stable", "listened to the sample", "Ashwin")["status"] == "stable"
    with pytest.raises(Invalid):
        bots.mark("pari", new["version"], "candidate", "back", "Ashwin")  # statuses only move on
    assert bots.set_live("pari", new["version"], "Ashwin")["is_live"] is True
    assert bots.versions("pari")[-1]["status"] == "deprecated" and bots.live("pari")["version"] == new["version"]
    with pytest.raises(Invalid):
        bots.mark("pari", new["version"], "deprecated", "no", "Ashwin")  # the live one cannot be deprecated
    back = bots.set_live("pari", "1.0.0", "Ashwin", rollback=True)  # a rollback may return to a deprecated one
    assert back["is_live"] and bots.live("pari")["version"] == "1.0.0"


def test_the_validator_names_each_problem_and_saves_nothing(bots):
    with pytest.raises(Invalid) as bad:
        bots.update("pari", {"voice": {"pace": 3, "pitch": 1, "tts_speaker": " "}, "language": "en-US", "tone": {"warmth": "hot", "style": "no"}}, "", "Riya")
    fields = {e["field"] for e in bad.value.errors}
    assert {"voice.pace", "voice.pitch", "voice.tts_speaker", "language", "tone.warmth", "tone.style"} <= fields
    assert len(bots.versions("pari")) == 1
    with pytest.raises(Invalid):
        bots.update("pari", {"name": "Pari 2"}, "", " ")  # who


def test_a_changed_good_example_must_pass_the_writers_checks(bots):
    bad = {"customer": "kitna kharch hoga", "reply": "आपको पच्चीस हज़ार की subsidy मिलेगी, गारंटी है।"}
    with pytest.raises(Invalid) as err:
        bots.update("pari", {"tone": {"good_examples": [*bots.live("pari")["content"]["tone"]["good_examples"], bad]}}, "", "Riya")
    assert any(e["field"].startswith("tone.good_examples[") and "writer's checks" in e["reason"] for e in err.value.errors)
    ok = {"customer": "kitna kharch hoga", "reply": "यह सही सवाल है। Expert visit पर आपको पूरी जानकारी देंगे।"}
    assert bots.update("pari", {"tone": {"good_examples": [*bots.live("pari")["content"]["tone"]["good_examples"], ok]}}, "", "Riya")["version"] == "1.0.1"


def test_a_gender_change_needs_slotted_scripts_and_the_examples_in_the_new_gender(repo, events):
    scripts = {"pari": [{"persona": None, "script_version": "12.2.0"}]}
    store = BotStore(repo, audit=lambda *a: events.append(a), scripts_of=lambda i: scripts.get(i, []))
    store.seed(personas_dir())
    with pytest.raises(Invalid) as err:
        store.update("pari", {"gender": "male"}, "", "Riya")
    assert any(e["field"] == "gender" and "slotted" in e["reason"] for e in err.value.errors)
    scripts["pari"] = [{"persona": "any", "script_version": "12.2.1"}]  # slotted: fine for the scripts, but the feminine examples now fail in the masculine
    with pytest.raises(Invalid) as err2:
        store.update("pari", {"gender": "male"}, "", "Riya")
    assert any(e["field"].startswith("tone.good_examples[") for e in err2.value.errors)
    male_examples = [{"customer": "mehenga hoga na", "reply": "यह सही सवाल है। Expert visit पर आपको पूरी जानकारी देंगे।"}]
    done = store.update("pari", {"gender": "male", "tone": {"good_examples": male_examples}}, "", "Riya")
    assert done["version"] == "2.0.0" and done["bump_reason"].startswith("major")


def test_a_new_bot_is_a_candidate_and_every_change_is_audited(bots, events):
    content = {"name": "Meera", "gender": "female", "voice": {"tts_speaker": "ritu_hi_customer_warm"}, "tone": {"voice": "You are Meera, a calm woman calling from SolarSquare."}}
    row = bots.create("meera", content, "a new voice", "Riya")
    assert row["status"] == "candidate" and row["version"] == "1.0.0" and row["content"]["language"] == "hi-IN" and row["content"]["voice"]["pace"] == 1.0
    with pytest.raises(Conflict):
        bots.create("meera", content, "", "Riya")
    with pytest.raises(Invalid):
        bots.create("Bad Id", content, "", "Riya")
    bots.mark("meera", "1.0.0", "stable", "checked", "Ashwin")
    bots.set_live("meera", "1.0.0", "Ashwin")
    assert [e[0] for e in events] == ["bot:meera"] * 3 and events[-1][2] == {"live": "1.0.0", "rollback": False}
    personas.set_bot_source(bots)
    assert load_persona("meera").name == "Meera" and "meera" in [p.id for p in personas.list_personas()]  # a bot with no yaml file


def test_the_warmth_and_formality_choices_become_short_style_lines(bots):
    c = bots.live("pari")["content"]
    plain = style_of("pari", c)["style"]
    assert plain == c["tone"]["style"]  # nothing chosen: the file's own style
    chosen = style_of("pari", {**c, "tone": {**c["tone"], "warmth": "crisp", "formality": "formal"}})["style"]
    assert len(chosen) == len(plain) + 2 and chosen[-2].startswith("Sound brisk") and chosen[-1].startswith("Be formal")


# ---- the API --------------------------------------------------------------------------------------------------------

@pytest.fixture
def client(bots, events):
    calls = []

    def synth(content, text):
        calls.append((content["voice"]["tts_speaker"], text))
        return np.zeros(240, dtype=np.int16), 24000

    app = FastAPI()
    app.include_router(create_router(bots, scripts_of_persona=lambda i: [{"family": "own", "version": "10.6.1", "label": "Our script"}], synth=synth,
                                     audit=lambda key, old, new, by: events.append((key, old, new, by)), speakers=lambda: ["ritu_hi_customer_warm"]))
    c = TestClient(app)
    c.synth_calls = calls
    return c


def test_the_api_lists_bots_versions_and_options(client):
    got = client.get("/api/bots").json()
    assert [b["id"] for b in got["bots"]] == ["pari", "rohit"] and got["bots"][0]["live_version"] == "1.0.0" and got["bots"][0]["scripts"][0]["family"] == "own"
    assert got["bots"][1]["gender"] == "male" and set(got["bots"][0]["voice"]) == {"tts_speaker", "voice_id", "pace", "pitch", "temperature"}
    v = client.get("/api/bots/pari/versions").json()
    assert v[0]["version"] == "1.0.0" and v[0]["content"]["name"] == "Pari" and client.get("/api/bots/nobody/versions").status_code == 404
    o = client.get("/api/bots/options").json()
    assert o["languages"] == [{"value": "hi-IN", "label": "Hindi"}] and o["ranges"]["pace"] == [0.7, 1.3] and o["tts_speakers"] == [{"value": "ritu_hi_customer_warm", "label": "ritu_hi_customer_warm"}]
    assert o["genders"] == [{"value": "female", "label": "Female"}, {"value": "male", "label": "Male"}] and {"value": "crisp", "label": "Crisp"} in o["warmth"]
    assert o["tts_inr_per_1000_chars"] == 2.0  # the rate the sample's cost_inr uses


def test_the_api_saves_a_new_version_checks_status_and_goes_live(client):
    r = client.put("/api/bots/pari", json={"changes": {"voice": {"pace": 1.1}}, "note": "faster", "by": "Riya"})
    assert r.status_code == 201 and r.json()["version"] == "1.1.0" and r.json()["status"] == "candidate"
    bad = client.put("/api/bots/pari", json={"changes": {"voice": {"pace": 5}}, "by": "Riya"})
    assert bad.status_code == 422 and bad.json()["detail"]["errors"][0]["field"] == "voice.pace"
    assert client.put("/api/bots/pari", json={"changes": {"name": "P"}, "by": "Riya", "base_version": "1.0.0"}).status_code == 409
    assert client.post("/api/bots/pari/live", json={"version": "1.1.0", "by": "Ashwin"}).status_code == 409  # not stable
    assert client.post("/api/bots/pari/status", json={"version": "1.1.0", "status": "stable", "note": "ok", "by": "Ashwin"}).json()["status"] == "stable"
    assert client.post("/api/bots/pari/live", json={"version": "1.1.0", "by": "Ashwin"}).json()["is_live"] is True
    assert client.post("/api/bots/pari/rollback", json={"version": "1.0.0", "by": "Ashwin"}).json()["version"] == "1.0.0"
    assert client.post("/api/bots/pari/live", json={"version": "9.9.9", "by": "Ashwin"}).status_code == 404
    created = client.post("/api/bots", json={"id": "meera", "content": {"name": "Meera", "gender": "female", "voice": {"tts_speaker": "ritu_hi_customer_warm"},
                                                                       "tone": {"voice": "You are Meera."}}, "by": "Riya"})
    assert client.post("/api/bots", json={"id": "meera-devi", "content": {"name": "Meera Devi", "gender": "female", "voice": {"tts_speaker": "ritu_hi_customer_warm"}, "tone": {"voice": "You are Meera."}}, "by": "Riya"}).status_code == 201  # (the console's slug of a name)
    assert created.status_code == 201 and client.post("/api/bots", json={"id": "meera", "content": {}, "by": "Riya"}).status_code in (409, 422)


def test_the_sample_is_paid_voice_made_only_on_request_and_its_cost_is_recorded(client, events):
    assert client.synth_calls == []
    client.get("/api/bots")
    client.get("/api/bots/pari/versions")
    assert client.synth_calls == []  # nothing is synthesised by looking
    r = client.post("/api/bots/rohit/sample", json={"text": "नमस्ते, मैं बोल रहा हूँ।", "by": "Riya"})
    body = r.json()
    assert r.status_code == 200 and body["chars"] == len("नमस्ते, मैं बोल रहा हूँ।") and body["cost_inr"] == round(body["chars"] * 0.002, 4) and body["audio_b64"]
    assert client.synth_calls == [("shubh_hi_customer", "नमस्ते, मैं बोल रहा हूँ।")]
    assert events[-1][0] == "bot:rohit" and events[-1][2]["cost_inr"] == body["cost_inr"] and events[-1][2]["sample"] == "1.0.0"
    assert client.post("/api/bots/rohit/sample", json={"text": "x" * 301}).status_code == 422
    assert client.post("/api/bots/nobody/sample", json={}).status_code == 404


def test_without_a_database_the_yaml_bots_are_read_only(bots):
    bots.editable = False
    app = FastAPI()
    app.include_router(create_router(bots))
    c = TestClient(app)
    assert c.get("/api/bots").json()["editable"] is False and c.get("/api/bots").status_code == 200
    assert c.put("/api/bots/pari", json={"changes": {"name": "X"}, "by": "r"}).status_code == 409
    assert c.post("/api/bots/pari/live", json={"version": "1.0.0", "by": "r"}).status_code == 409


def test_the_voice_delivery_reaches_the_tts_request_and_its_cache_key():
    from voice_agent.config import Settings
    from voice_agent.speech.tts import Tts

    plain = Tts(Settings(sarvam_api_key="x"))
    tuned = Tts(Settings(sarvam_api_key="x", tts_pace=1.1, tts_pitch=0.05, tts_temperature=0.5))
    assert plain.voice_key == "ritu_hi_customer_warm" and tuned.voice_key != plain.voice_key and tuned.voice_key.startswith("ritu_hi_customer_warm@")
    assert plain._params("warm") == {"pace": 1.0, "pitch": 0.0, "temperature": 0.7}
    assert tuned._params("brisk") == {"pace": 1.21, "pitch": 0.05, "temperature": 0.5}
    clone = Tts(Settings(sarvam_api_key="x", voice_id="svc-1", tts_pace=1.2))
    assert clone.voice_key == "svc-1"  # a clone takes none of them


def test_a_call_records_the_bot_version_it_spoke_with(bots):
    from voice_agent.flow.record import CallRecord

    rec = CallRecord(call_id="c", lead_name="x", started_at=1.0)
    rec.persona_version = "1.1.0"
    assert CallRecord.from_dict(rec.to_dict()).persona_version == "1.1.0"
    personas.set_bot_source(bots)
    assert load_persona("pari").version == "1.0.0"
    personas.set_bot_source(None)
    assert load_persona("pari").version == "yaml"  # no store: the file
