import base64
import io
import time
import wave

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from voice_agent.app.recording import RecordingQueue, create_router
from voice_agent.config import Settings
from voice_agent.lines import LineLibrary
from voice_agent.speech.tts import Tts


class FakeClient:
    def __init__(self):
        self.calls = []
        self.text_to_speech = self

    def convert(self, **kw):
        self.calls.append(kw["text"])
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000), w.writeframes(b"\x01\x00" * 240)
        return type("R", (), {"audios": [base64.b64encode(buf.getvalue()).decode()]})()


def content(*texts):
    return {"lines": [{"id": "ask_bill", "tone": "warm", "text": {"normal": list(texts)}},
                      {"id": "greet", "tone": "warm", "text": {"normal": ["नमस्ते {name} जी"]}}], "faq": []}


class FakeStore:
    def __init__(self, versions):
        self.rows = versions  # {version: (status, content)}

    def versions(self):
        return [{"version": v, "status": s} for v, (s, _) in self.rows.items()]

    def get(self, version):
        if version not in self.rows:
            raise KeyError(version)
        return {"version": version, "content": self.rows[version][1]}


def make(tmp_path, rows, cap=30.0):
    client = FakeClient()
    tts = Tts(Settings(sarvam_api_key="x"), client=client, cache_root=tmp_path / "cache")
    store = FakeStore(rows)
    queue = RecordingQueue(tmp_path, store, lambda v: LineLibrary.from_data(store.get(v)["content"], tts.voice_key, tmp_path / "assets", agent_name="Pari"),
                           lambda v: tts, tmp_path / "assets", cap_inr=cap, background=False)
    app = FastAPI()
    app.include_router(create_router(queue))
    return TestClient(app), queue, client, tts


def test_a_stable_version_is_queued_recorded_and_costed(tmp_path):
    c, queue, fake, tts = make(tmp_path, {"5.0.0": ("stable", content("बिल कितना?", "बिल बताइए?")), "4.0.0": ("candidate", content("x"))})
    body = c.get("/api/recording").json()  # looking also scans for stable versions that have no job yet
    assert body["cap_inr"] == 30.0 and [j["version"] for j in body["jobs"]] == ["5.0.0"]
    job = body["jobs"][0]
    assert job["state"] == "done" and job["result"]["written"] == 2 and job["result"]["inr"] == job["estimate"]["inr"] > 0 and job["estimate"]["paid"] == 2
    assert (tmp_path / "assets" / tts.voice_key / "ask_bill__normal__0.wav").exists()
    n = len(fake.calls)
    assert c.get("/api/recording").json()["jobs"][0]["state"] == "done" and len(fake.calls) == n  # a stable version is recorded once


def test_a_run_over_the_cap_waits_for_approval_and_spends_nothing_until_then(tmp_path):
    c, queue, fake, tts = make(tmp_path, {"5.0.0": ("stable", content("क" * 700, "ख" * 700))}, cap=1.0)
    job = c.get("/api/recording").json()["jobs"][0]
    assert job["state"] == "waiting_approval" and job["estimate"]["inr"] > 1.0 and fake.calls == []
    assert c.post("/api/recording/5.0.0/approve").status_code == 200
    job = c.get("/api/recording").json()["jobs"][0]
    assert job["state"] == "done" and job["result"]["written"] == 2 and len(fake.calls) == 2
    assert c.post("/api/recording/5.0.0/approve").status_code == 409  # nothing left to approve


def test_queueing_by_hand_works_for_any_saved_version_and_an_unknown_one_is_404(tmp_path):
    c, queue, fake, tts = make(tmp_path, {"4.0.0": ("candidate", content("बिल कितना?"))})
    assert c.get("/api/recording").json()["jobs"] == []  # a candidate is not recorded by itself
    assert c.post("/api/recording/4.0.0/queue").status_code == 200
    assert c.get("/api/recording").json()["jobs"][0]["state"] == "done"
    assert c.post("/api/recording/9.9.9/queue").status_code == 404


def test_the_jobs_survive_a_restart(tmp_path):
    c, queue, fake, tts = make(tmp_path, {"5.0.0": ("stable", content("बिल कितना?"))})
    c.get("/api/recording")
    c2, queue2, fake2, _ = make(tmp_path, {"5.0.0": ("stable", content("बिल कितना?"))})
    assert c2.get("/api/recording").json()["jobs"][0]["state"] == "done" and fake2.calls == []


def test_a_failure_is_recorded_not_raised(tmp_path):
    c, queue, fake, tts = make(tmp_path, {"5.0.0": ("stable", content("बिल कितना?"))})
    fake.convert = lambda **kw: (_ for _ in ()).throw(RuntimeError("no credits"))
    job = c.get("/api/recording").json()["jobs"][0]
    assert job["state"] == "failed" and job["result"]["failed"] == 1 and job["result"]["written"] == 0
    assert c.post("/api/recording/5.0.0/queue").status_code == 200  # can be retried


# ---- "Hear voice": GET /api/personas/{id}/samples plays lines that are already recorded, never live TTS ----

def voice_content():
    return {"lines": [
        {"id": "intro", "tone": "warm", "text": {"normal": ["आपकी enquiry आई थी।"]}},
        {"id": "greet_identity", "tone": "warm", "text": {"normal": ["नमस्ते {name} जी"]}},  # a placeholder: never recorded, never a sample
        {"id": "ack_bill", "tone": "warm", "text": {"normal": ["ठीक है।"], "empathetic": ["मैं समझ सकता हूँ।"]}},
        {"id": "close_offer", "tone": "warm", "text": {"normal": ["धन्यवाद, आपका दिन शुभ हो।"]}},
    ], "faq": []}


class LiveStore(FakeStore):
    def __init__(self, versions, lives):
        super().__init__(versions)
        self.lives = lives  # {persona: version}

    def live(self, persona=None):
        if persona not in self.lives:
            raise KeyError(persona)
        return self.get(self.lives[persona])


def make_voice(tmp_path, lives):
    client = FakeClient()
    tts = Tts(Settings(sarvam_api_key="x"), client=client, cache_root=tmp_path / "cache")
    store = LiveStore({"8.1.0": ("stable", voice_content())}, lives)
    queue = RecordingQueue(tmp_path, store, lambda v: LineLibrary.from_data(store.get(v)["content"], tts.voice_key, tmp_path / "assets", agent_name="Rohit"),
                           lambda v: tts, tmp_path / "assets", background=False)
    app = FastAPI()
    app.include_router(create_router(queue))
    return TestClient(app), queue, client


def test_samples_are_the_recorded_greeting_empathy_and_close_and_play_without_new_tts(tmp_path):
    c, queue, fake = make_voice(tmp_path, {"rohit": "8.1.0"})
    queue.queue("8.1.0")  # records the wavs
    spent = len(fake.calls)
    samples = c.get("/api/personas/rohit/samples").json()
    assert [x["kind"] for x in samples] == ["greeting", "empathy", "close"]
    assert samples[1]["text"] == "मैं समझ सकता हूँ।"
    assert all("{" not in x["text"] for x in samples)  # a line with a placeholder is never offered
    audio = c.get(samples[0]["url"])
    assert audio.status_code == 200 and audio.headers["content-type"] == "audio/wav" and audio.content[:4] == b"RIFF"
    assert len(fake.calls) == spent  # listing and playing spent nothing


def test_nothing_recorded_yet_means_no_samples(tmp_path):
    c, _, fake = make_voice(tmp_path, {"rohit": "8.1.0"})
    assert c.get("/api/personas/rohit/samples").json() == []
    assert fake.calls == []  # it never synthesises to fill the gap


def test_a_persona_with_no_live_script_has_no_samples_and_an_unknown_one_is_404(tmp_path):
    c, _, _ = make_voice(tmp_path, {"rohit": "8.1.0"})
    assert c.get("/api/personas/pari/samples").json() == []
    assert c.get("/api/personas/nobody/samples").status_code == 404


def test_only_listed_samples_can_be_fetched(tmp_path):
    c, queue, _ = make_voice(tmp_path, {"rohit": "8.1.0"})
    queue.queue("8.1.0")
    assert c.get("/api/personas/rohit/samples/ack_bill/normal/0").status_code == 404  # recorded, but not one of the three picked
    assert c.get("/api/personas/rohit/samples/greet_identity/normal/0").status_code == 404
