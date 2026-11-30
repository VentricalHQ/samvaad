import asyncio
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from voice_agent.app.server import create_app
from voice_agent.config import Settings
from voice_agent.events import EventBus


class FakeRecord:
    def __init__(self, d):
        self._d = d

    def to_dict(self):
        return self._d


class FakeStore:
    """Same surface as CallStore (Task 8): list / load / recording_path."""

    def __init__(self, root: Path):
        self.root = root
        self.calls = {
            "c1": {"call_id": "c1", "lead_name": "Pankaj", "started_at": 1.0,
                   "outcome": "qualified", "sub_outcome": "Meeting Scheduled",
                   "lead_score": 85, "turns": []},
        }

    def list(self):
        return [{"id": k, "name": v["lead_name"], "started_at": v["started_at"],
                 "outcome": v["outcome"], "sub_outcome": v["sub_outcome"],
                 "score": v["lead_score"]} for k, v in self.calls.items()]

    def load(self, call_id):
        if call_id not in self.calls:
            raise FileNotFoundError(call_id)
        return FakeRecord(self.calls[call_id])

    def recording_path(self, call_id):
        return self.root / call_id / "recording.wav"


class FakeSession:
    def __init__(self, lead_name, gate: asyncio.Event):
        self.lead_name = lead_name
        self.gate = gate
        self.stopped = False
        self.taken_over = False

    async def run(self):
        await self.gate.wait()

    def stop(self):
        self.stopped = True
        self.gate.set()

    def take_over(self):
        self.taken_over = True


@pytest.fixture
def env(tmp_path):
    settings = Settings(sarvam_api_key="x", input_device="BlackHole 2ch",
                        output_device="BlackHole 16ch", voice_id="v1", mode="bridge", natural_mode=True)
    bus = EventBus()
    store = FakeStore(tmp_path)
    sessions: list[FakeSession] = []

    def factory(lead_name, mode):
        s = FakeSession(lead_name, asyncio.Event())
        s.mode = mode
        sessions.append(s)
        return s

    app = create_app(settings, bus, store, factory, dist_dir=tmp_path / "nodist")
    with TestClient(app) as client:
        yield client, bus, store, sessions


def test_health(env):
    client, *_ = env
    body = client.get("/api/health").json()
    assert body["mode"] == "bridge"
    assert body["input_device"] == "BlackHole 2ch"
    assert body["output_device"] == "BlackHole 16ch"
    assert body["voice"] == "cloned"
    assert body["sarvam_key"] is True
    assert body["agent_name"] == "Pari"


def test_start_call_409_when_running(env):
    client, _, _, sessions = env
    r = client.post("/api/calls", json={"lead_name": "Pankaj"})
    assert r.status_code == 200
    assert sessions[0].lead_name == "Pankaj"
    assert client.post("/api/calls", json={"lead_name": "Asha"}).status_code == 409


def test_start_call_rejects_blank_name(env):
    client, *_ = env
    assert client.post("/api/calls", json={"lead_name": "  "}).status_code == 422


def test_stop_and_takeover(env):
    client, _, _, sessions = env
    assert client.post("/api/calls/current/stop").status_code == 409
    client.post("/api/calls", json={"lead_name": "Pankaj"})
    assert client.post("/api/calls/current/takeover").status_code == 200
    assert sessions[0].taken_over
    assert client.post("/api/calls/current/stop").status_code == 200
    assert sessions[0].stopped


def test_calls_list_and_get(env):
    client, *_ = env
    rows = client.get("/api/calls").json()
    assert rows[0]["id"] == "c1" and rows[0]["score"] == 85
    assert client.get("/api/calls/c1").json()["lead_name"] == "Pankaj"
    assert client.get("/api/calls/nope").status_code == 404
    assert client.get("/api/calls/..%2Fx").status_code == 404


def test_recording(env):
    client, _, store, _ = env
    assert client.get("/api/calls/c1/recording").status_code == 404
    p = store.recording_path("c1")
    p.parent.mkdir()
    p.write_bytes(b"RIFFxxxx")
    r = client.get("/api/calls/c1/recording")
    assert r.status_code == 200 and r.content == b"RIFFxxxx"


def test_events_stream_sends_published_event(env):
    client, bus, *_ = env
    bus.publish("stage", {"stage": "opening", "status": "pending"})
    with client.stream("GET", "/api/events") as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        for line in r.iter_lines():
            if line.startswith("data:"):
                ev = json.loads(line[5:])
                break
    assert ev == {"type": "stage", "data": {"stage": "opening", "status": "pending"}}


# ---- browser audio (/api/audio) -------------------------------------------------------

class FakeHub:
    """Same surface as audio.hub.AudioHub as far as the server uses it."""

    def __init__(self):
        self.connected = False
        self.fed: list[bytes] = []
        self.sent: list = []
        self.mic_factory = object()
        self.player = object()

    def connect(self, send_bytes, send_json):
        import asyncio

        self.connected = True
        loop = asyncio.get_running_loop()
        loop.create_task(send_json({"type": "format", "rate": 24000}))
        loop.create_task(send_bytes(b"\x01\x00" * 4))

    def disconnect(self):
        self.connected = False

    def feed_mic(self, chunk):
        self.fed.append(chunk)


@pytest.fixture
def hub_env(tmp_path):
    hub = FakeHub()
    built = []

    def factory(lead_name, mode):
        built.append(lead_name)
        return FakeSession(lead_name, asyncio.Event())

    app = create_app(Settings(sarvam_api_key="x"), EventBus(), FakeStore(tmp_path), factory,
                     hub=hub, dist_dir=tmp_path / "nodist")
    with TestClient(app) as client:
        yield client, hub, built


def test_audio_socket_forwards_mic_and_sends_downlink(hub_env):
    client, hub, _ = hub_env
    with client.websocket_connect("/api/audio") as ws:
        assert hub.connected
        assert client.get("/api/health").json()["audio_connected"] is True
        assert ws.receive_json() == {"type": "format", "rate": 24000}
        assert ws.receive_bytes() == b"\x01\x00" * 4
        ws.send_bytes(b"\x00" * 3200)
        ws.send_bytes(b"\x01" * 3200)
        ws.send_text("ignored")  # non-binary upstream messages are not mic audio
    assert hub.fed == [b"\x00" * 3200, b"\x01" * 3200]
    assert hub.connected is False
    assert client.get("/api/health").json()["audio_connected"] is False


def test_second_audio_socket_is_rejected(hub_env):
    from starlette.websockets import WebSocketDisconnect

    client, hub, _ = hub_env
    with client.websocket_connect("/api/audio"):
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/api/audio"):
                pass
        assert hub.connected  # the first browser stays connected


def test_start_call_409_without_browser_audio(hub_env):
    client, _, built = hub_env
    r = client.post("/api/calls", json={"lead_name": "Pankaj"})
    assert r.status_code == 409
    assert r.json()["detail"] == "Open the audio panel and connect devices first"
    assert built == []
    with client.websocket_connect("/api/audio"):
        assert client.post("/api/calls", json={"lead_name": "Pankaj"}).status_code == 200
    assert built == ["Pankaj"]


def test_console_dist_env_override(tmp_path, monkeypatch):
    dist = tmp_path / "custom"
    dist.mkdir()
    (dist / "index.html").write_text("<p>hello</p>")
    monkeypatch.setenv("CONSOLE_DIST", str(dist))
    app = create_app(Settings(sarvam_api_key="x"), EventBus(), FakeStore(tmp_path), lambda n, m: None)
    with TestClient(app) as client:
        assert "hello" in client.get("/history").text


# ---- conversation mode, stage order, callback fields ------------------------------------

def test_start_call_passes_the_chosen_mode(env, monkeypatch):
    client, _, _, sessions = env
    assert client.post("/api/calls", json={"lead_name": "Pankaj", "mode": "natural"}).status_code == 200
    assert sessions[0].mode == "natural"


def test_start_call_defaults_to_the_configured_mode(tmp_path):
    seen = []
    app = create_app(Settings(sarvam_api_key="x", conversation_mode="natural", natural_mode=True), EventBus(), FakeStore(tmp_path),
                     lambda n, m: seen.append(m) or FakeSession(n, asyncio.Event()), dist_dir=tmp_path / "nodist")
    with TestClient(app) as client:
        assert client.post("/api/calls", json={"lead_name": "Pankaj"}).status_code == 200
    assert seen == ["natural"]


def test_start_call_rejects_an_unknown_mode(env):
    client, _, _, sessions = env
    assert client.post("/api/calls", json={"lead_name": "Pankaj", "mode": "chatty"}).status_code == 422
    assert sessions == []


def test_health_reports_default_mode_and_stage_order(env):
    client, *_ = env
    body = client.get("/api/health").json()
    assert body["conversation_mode"] == "script"
    stages = body["stages"]
    assert stages[0] == "identity" and "ended" not in stages
    assert body["optional_stages"] == ["name_match", "discom", "timeline", "finance"] and set(body["optional_stages"]) <= set(stages)
    assert stages.index("location") < stages.index("discom")  # follows the controller, not a copy


# ---- objections router -----------------------------------------------------------------

def test_objections_router_is_mounted_and_not_swallowed_by_the_console(tmp_path):
    from fastapi import APIRouter

    # a console build is present, so its catch-all is registered: the router must still win for /api/objections
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<p>console</p>")
    router = APIRouter(prefix="/api/objections")

    @router.get("")
    def listing():
        return {"types": ["price"], "flows": [], "items": []}

    app = create_app(Settings(sarvam_api_key="x"), EventBus(), FakeStore(tmp_path), lambda n, m: None,
                     objections=router, dist_dir=dist)
    with TestClient(app) as client:
        assert client.get("/api/objections").json() == {"types": ["price"], "flows": [], "items": []}
        assert "console" in client.get("/objections").text  # the page itself is still the SPA


def test_no_objections_router_means_404_not_the_console(env):
    client, *_ = env
    assert client.get("/api/objections").status_code == 404


def test_real_objections_router_through_create_app(tmp_path):
    """Track A's real router mounted the way __main__ mounts it. No language model: nothing is spent."""
    from voice_agent.app.objections import create_router
    from voice_agent.objections import ObjectionLibrary

    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<p>console</p>")
    router = create_router(ObjectionLibrary(tmp_path / "lib"), chat=None, interpret=None, cases=[], data_dir=tmp_path / "lib")
    app = create_app(Settings(sarvam_api_key="x"), EventBus(), FakeStore(tmp_path), lambda n, m: None,
                     objections=router, dist_dir=dist)
    with TestClient(app) as c:
        lib = c.get("/api/objections").json()
        assert lib["types"][0] == "price" and lib["items"] == []
        created = c.post("/api/objections", json={"type": "price", "kind": "example", "text": "bahut mehenga hai"})
        assert created.status_code == 201 and created.json()["status"] == "approved"
        # claim check: the 422 detail has the reason the console shows under the input
        bad = c.post("/api/objections", json={"type": "price", "kind": "rebuttal", "text": "sirf 50000 mein lag jayega"})
        assert bad.status_code == 422
        assert bad.json()["detail"]["code"] == "claim_check" and bad.json()["detail"]["reason"]
        eid = created.json()["id"]
        assert c.patch(f"/api/objections/{eid}", json={"flows": ["lead_qualification"]}).json()["flows"] == ["lead_qualification"]
        assert c.delete(f"/api/objections/{eid}").status_code == 204
        assert c.delete(f"/api/objections/{eid}").status_code == 404
        # the costly calls: estimates only, and without a model suggestions are refused, never attempted
        assert c.post("/api/objections/suggest", json={"type": "price", "kind": "example", "n": 5, "dry_run": True}).json()["estimate_inr"] > 0
        assert c.post("/api/objections/suggest", json={"type": "price", "kind": "example", "n": 5}).status_code == 503
        assert c.post("/api/objections/eval", json={"dry_run": True}).json() == {"estimate_inr": 0.0}
        assert c.get("/api/objections/eval/last").status_code == 404
        assert "console" in c.get("/objections").text


def test_real_learning_endpoints_through_create_app(tmp_path):
    """The redesigned page's endpoints on Track A's real router: search, stats, context, runs, analyze, reject.
    No model is attached anywhere, so nothing can be spent."""
    from voice_agent.app.objections import create_router
    from voice_agent.objections import ObjectionLibrary
    from voice_agent.store import CallStore

    lib_dir = tmp_path / "lib"
    router = create_router(ObjectionLibrary(lib_dir), chat=None, interpret=None, cases=[], data_dir=lib_dir,
                           store=CallStore(tmp_path / "data"), review_chat=None)
    app = create_app(Settings(sarvam_api_key="x"), EventBus(), FakeStore(tmp_path), lambda n, m: None, objections=router)
    with TestClient(app) as c:
        ex = c.post("/api/objections", json={"type": "price", "kind": "example", "text": "bahut mehenga hai"}).json()
        # the fields the console reads on every entry
        for field in ("source", "reason", "call_id", "turn_index"):
            assert field in ex
        assert ex["source"] == "console"
        # search: ranked results with the entry inside; an empty query finds nothing
        hits = c.get("/api/objections/search?q=mehenga&k=5").json()
        assert hits["query"] == "mehenga" and hits["results"][0]["entry"]["id"] == ex["id"]
        assert 0 <= hits["results"][0]["score"] <= 1
        assert c.get("/api/objections/search?q=").json()["results"] == []
        # stats and runs are empty lists, not errors, on a fresh library
        assert c.get("/api/objections/stats").json() == {"variants": []}
        assert c.get("/api/learning/runs").json() == {"runs": []}
        # an entry that did not come from a call has no context
        assert c.get(f"/api/objections/{ex['id']}/context").status_code == 404
        # analysing a call that does not exist is refused, never attempted
        assert c.post("/api/learning/analyze/nope", json={"dry_run": True}).status_code in (404, 503)
        # reject = PATCH status rejected: the entry leaves the default list and is kept under ?status=rejected
        assert c.patch(f"/api/objections/{ex['id']}", json={"status": "rejected"}).json()["status"] == "rejected"
        assert ex["id"] not in [i["id"] for i in c.get("/api/objections").json()["items"]]
        assert [i["id"] for i in c.get("/api/objections?status=rejected").json()["items"]] == [ex["id"]]


# ---- human-call upload router ----------------------------------------------------------

def _wav(path, seconds=1):
    import wave

    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x00" * 8000 * seconds)


def test_human_calls_router_is_mounted_beside_the_console(tmp_path):
    from voice_agent.app.human_calls import create_router
    from voice_agent.human_calls import HumanCallStore
    from voice_agent.objections import ObjectionLibrary

    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<p>console</p>")
    wav = tmp_path / "call.wav"
    _wav(wav, seconds=2)
    router = create_router(HumanCallStore(tmp_path / "hc"), ObjectionLibrary(tmp_path / "lib"), transcribe=lambda p: [], chat=None)
    app = create_app(Settings(sarvam_api_key="x"), EventBus(), FakeStore(tmp_path), lambda n, m: None, human_calls=router, dist_dir=dist)
    with TestClient(app) as c:
        # the API is served, not the console's index.html
        assert c.get("/api/human-calls").json() == {"items": []}
        # a dry run reports the duration and the estimate and stores nothing
        with wav.open("rb") as f:
            est = c.post("/api/human-calls?dry_run=1", files={"file": ("call.wav", f, "audio/wav")})
        assert est.status_code == 200
        assert 1.5 < est.json()["duration_s"] < 2.5 and est.json()["estimate_inr"] > 0
        assert c.get("/api/human-calls").json() == {"items": []}
        # a refused format is a 422 with a code and a reason
        bad = c.post("/api/human-calls?dry_run=1", files={"file": ("notes.txt", b"hello", "text/plain")})
        assert bad.status_code == 422 and bad.json()["detail"]["code"] == "unsupported_format"
        assert c.get("/api/human-calls/hc-nope").status_code == 404
        assert "console" in c.get("/history/hc-nope").text  # the page itself is still the console


def test_no_human_calls_router_means_404(env):
    client, *_ = env
    assert client.get("/api/human-calls").status_code == 404


def test_a_natural_mode_call_is_refused_while_natural_mode_is_off(tmp_path):
    from voice_agent.config import Settings as S

    started = []

    def factory(lead_name, mode, **chosen):
        started.append(mode)
        return FakeSession(lead_name, asyncio.Event())

    off = TestClient(create_app(S(sarvam_api_key="x"), EventBus(), FakeStore(tmp_path), factory, dist_dir=tmp_path / "nodist"))
    with off:
        r = off.post("/api/calls", json={"lead_name": "P", "mode": "natural"})
        assert r.status_code == 422 and "natural mode is disabled" in str(r.json()["detail"]) and started == []
        assert off.post("/api/calls", json={"lead_name": "P", "mode": "script"}).status_code == 200
        off.post("/api/calls/current/stop")
    on = TestClient(create_app(S(sarvam_api_key="x", natural_mode=True), EventBus(), FakeStore(tmp_path), factory, dist_dir=tmp_path / "nodist"))
    with on:
        assert on.post("/api/calls", json={"lead_name": "P", "mode": "natural"}).status_code == 200
        on.post("/api/calls/current/stop")
    assert started == ["script", "natural"]


def test_health_active_call_is_null_when_idle_and_set_while_a_call_runs(env):
    client, _, _, sessions = env
    assert client.get("/api/health").json()["active_call"] is None
    client.post("/api/calls", json={"lead_name": "Pankaj"})
    active = client.get("/api/health").json()["active_call"]
    assert active["lead_name_masked"] is False and active["started_at"] > 0 and "call_id" in active
    client.post("/api/calls/current/stop")
    import time

    for _ in range(50):  # the session task ends once stop() releases it
        if client.get("/api/health").json()["active_call"] is None:
            break
        time.sleep(0.02)
    assert client.get("/api/health").json()["active_call"] is None
