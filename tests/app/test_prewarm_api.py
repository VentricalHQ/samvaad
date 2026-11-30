from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from voice_agent.app import prewarm as prewarm_mod


class FakeTts:
    voice_key = "v"

    def __init__(self, fail=False):
        self.fail, self.done, self.private = fail, [], []

    def add_private_terms(self, name):
        self.private.append(name)

    def prewarm(self, text, tone):
        if self.fail:
            raise RuntimeError("sarvam down")
        self.done.append((text, tone))
        return len(text)


class FakeLibrary:
    def __init__(self):
        self.asked = []

    def peek(self, line_id, mood="normal", **values):
        self.asked.append((line_id, values))
        if line_id == "identity_again":
            return SimpleNamespace(text=f"{values['name']} जी से बात?", tone="warm", audio_path="/x.wav")  # has a recording: needs nothing
        return SimpleNamespace(text=f"नमस्ते {values['name']} जी", tone="warm", audio_path=None)


def make(fail=False, settle_s=0.0):
    tts, lib = FakeTts(fail), FakeLibrary()
    app = FastAPI()
    app.include_router(prewarm_mod.create_router(SimpleNamespace(agent_name="Pari"), tts_factory=lambda: tts, library_factory=lambda t, v: lib, settle_s=settle_s))
    return TestClient(app), tts, lib


def test_prewarm_synthesises_the_opening_in_the_background_and_skips_recorded_lines():
    client, tts, lib = make()
    r = client.post("/api/calls/prewarm", json={"lead_name": " Ashwin "})
    assert r.status_code == 200 and r.json()["status"] == "started"
    assert tts.done == [("नमस्ते Ashwin जी", "warm")] and tts.private == ["Ashwin"]  # the name is private; the recorded line is not synthesised
    assert [a[0] for a in lib.asked] == ["greet_identity", "identity_again"] and lib.asked[0][1]["agent"] == "Pari"


def test_the_same_name_is_prewarmed_at_most_once_a_minute():
    client, tts, _ = make()
    assert client.post("/api/calls/prewarm", json={"lead_name": "Ashwin"}).json()["status"] == "started"
    assert client.post("/api/calls/prewarm", json={"lead_name": "ashwin"}).json()["status"] == "already"
    assert client.post("/api/calls/prewarm", json={"lead_name": "Pankaj"}).json()["status"] == "started"
    assert len(tts.done) == 2


def test_a_failing_tts_never_fails_the_request():
    client, tts, _ = make(fail=True)
    assert client.post("/api/calls/prewarm", json={"lead_name": "Ashwin"}).status_code == 200
    assert tts.done == []


def test_a_blank_name_is_rejected():
    client, *_ = make()
    assert client.post("/api/calls/prewarm", json={"lead_name": "  "}).status_code == 422


def test_a_request_that_is_overtaken_while_it_waits_is_dropped(monkeypatch):
    app = FastAPI()
    tts, lib = FakeTts(), FakeLibrary()
    router = prewarm_mod.create_router(SimpleNamespace(agent_name="Pari"), tts_factory=lambda: tts, library_factory=lambda t, v: lib, settle_s=1.5)
    app.include_router(router)
    waited = []

    def newer_request_arrives(seconds):  # stands in for the wait: the operator types another letter meanwhile
        waited.append(seconds)
        router.latest["token"] += 1

    monkeypatch.setattr(prewarm_mod.time, "sleep", newer_request_arrives)
    assert TestClient(app).post("/api/calls/prewarm", json={"lead_name": "Ash"}).json()["status"] == "started"
    assert waited == [1.5] and tts.done == []  # the partial name was never synthesised
