import io
import types
import wave

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from voice_agent.app import labs
from voice_agent.speech.stt import Final, Partial, SpeechEnded, SpeechStarted, SttError


class FakeModel:
    classes = ["answer", "price", "dnc", "other"]

    def timed_predict(self, text, ctx=None):
        self.last_ctx = ctx
        return {"label": "price", "confidence": 0.81, "ms": 4, "model_version": "2.3.0"}

    def predict_proba(self, texts, contexts=None):
        return [[0.1, 0.81, 0.05, 0.04]]


class FakeIntent:
    def __init__(self, model="default"):
        self.model = FakeModel() if model == "default" else model

    def versions(self):
        return {"models": [{"version": "2.3.0", "is_current": True, "status": "candidate"}], "default_model": "2.3.0"} if self.model else {"models": [], "default_model": None}

    def get(self, version):
        return self.model


def wav_bytes(seconds=1.0, sr=16000, channels=1, width=2):
    n = int(sr * seconds)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels), w.setsampwidth(width), w.setframerate(sr)
        left = (np.sin(np.arange(n) / 20) * 8000).astype(np.int16)
        data = np.stack([left, np.zeros_like(left)], 1) if channels == 2 else left
        w.writeframes(data.tobytes() if width == 2 else (data // 256 + 128).astype(np.uint8).tobytes())
    return buf.getvalue()


# ---- decode_wav ----

def test_decode_gives_16k_mono_pcm_and_picks_the_channel():
    pcm = labs.decode_wav(wav_bytes(1.0, 16000, 2), channel=0)
    left = np.frombuffer(pcm, np.int16)
    assert len(left) == 16000 and np.abs(left).max() > 1000
    right = np.frombuffer(labs.decode_wav(wav_bytes(1.0, 16000, 2), channel=1), np.int16)
    assert np.abs(right).max() == 0


def test_decode_resamples_and_cuts():
    assert abs(len(labs.decode_wav(wav_bytes(1.0, 8000))) / 2 - 16000) <= 2
    assert abs(len(labs.decode_wav(wav_bytes(2.0), start=0.5, end=1.5)) / 2 - 16000) <= 2


@pytest.mark.parametrize("data, channel, why", [(b"not a wav", 0, "readable"), (wav_bytes(width=1), 0, "16-bit"), (wav_bytes(), 3, "channel 3")])
def test_decode_refuses_what_it_cannot_read(data, channel, why):
    with pytest.raises(ValueError, match=why):
        labs.decode_wav(data, channel)


# ---- the router ----

def make(engines=None, paid=("sarvam",), key="k", max_inr=5.0, up=None, session_factory=None, intent=None):
    calls = []

    def engine(name, out=None, boom=None):
        async def run(pcm):
            calls.append(name)
            if boom:
                raise RuntimeError(boom)
            return out or {"text": f"{name} heard it", "partials": [], "first_partial_ms": 10, "final_ms": 20}
        return run

    engines = engines or {"suno": ("Samvaad Suno", engine("suno")), "sarvam": ("Sarvam", engine("sarvam"))}
    urls = {"suno": "ws://x", "sarvam": None}

    async def reachable(url, timeout):
        return up if up is not None else True

    app = FastAPI()
    app.include_router(labs.create_router(types.SimpleNamespace(sarvam_api_key=key), listeners=engines, paid=set(paid), urls=urls, max_inr=max_inr, reachable=reachable, session_factory=session_factory, intent=intent or FakeIntent()))
    return TestClient(app), calls, engine


def post(c, engines="suno", data=None, **form):
    return c.post("/api/labs/listen", files={"file": ("a.wav", data or wav_bytes(), "audio/wav")}, data={"engines": engines, **form})


def test_the_listing_names_every_lab_and_which_engines_answer():
    c, _, _ = make(up=False, key="")
    body = c.get("/api/labs").json()
    labs_ = {x["id"]: x for x in body["labs"]}
    assert list(labs_) == ["listen", "understand", "choose", "write", "speak", "pipeline"]
    assert labs_["listen"]["status"] == "ready" and labs_["speak"]["status"] == "planned"
    engines = {e["id"]: e for e in labs_["listen"]["engines"]}
    assert engines["suno"]["available"] is False and engines["sarvam"]["available"] is False and engines["sarvam"]["paid"] is True
    ok = {e["id"]: e["available"] for e in make()[0].get("/api/labs").json()["labs"][0]["engines"]}
    assert ok == {"suno": True, "sarvam": True}


def test_a_free_engine_runs_and_reports_audio_length_and_no_cost():
    c, calls, _ = make()
    r = post(c, "suno")
    assert r.status_code == 200
    body = r.json()
    assert body["cost_inr"] == 0 and body["audio_s"] == 1.0 and calls == ["suno"]
    assert body["results"][0] | {"ok": True} == body["results"][0] and body["results"][0]["text"] == "suno heard it"


def test_engines_run_side_by_side_and_one_failure_does_not_hide_the_others():
    engine = make()[2]
    c2, _, _ = make({"suno": ("Samvaad Suno", engine("suno", boom="server down")), "whisper": ("Whisper", engine("whisper"))}, paid=())
    r = post(c2, "suno,whisper").json()
    by = {x["engine"]: x for x in r["results"]}
    assert by["suno"]["ok"] is False and "server down" in by["suno"]["error"]
    assert by["whisper"]["ok"] is True and by["whisper"]["text"] == "whisper heard it"


def test_a_paid_engine_needs_confirmation_and_nothing_is_sent_before_it():
    c, calls, _ = make()
    r = post(c, "sarvam", data=wav_bytes(6.0))
    assert r.status_code == 409 and "Rs 0.06" in r.json()["detail"] and calls == []
    ok = post(c, "sarvam", data=wav_bytes(6.0), allow_paid="true")
    assert ok.status_code == 200 and ok.json()["cost_inr"] == 0.06 and calls == ["sarvam"]


def test_a_run_over_the_rupee_cap_is_refused_even_when_confirmed():
    c, calls, _ = make(max_inr=0.01)
    r = post(c, "sarvam", data=wav_bytes(6.0), allow_paid="true")
    assert r.status_code == 422 and "cap" in r.json()["detail"] and calls == []


def test_free_engines_alongside_a_paid_one_still_wait_for_confirmation():
    c, calls, _ = make()
    assert post(c, "suno,sarvam").status_code == 409 and calls == []


@pytest.mark.parametrize("engines, data, status", [("", None, 422), ("nope", None, 422), ("suno", b"junk", 422), ("suno", wav_bytes(0.05), 422), ("suno", wav_bytes(61), 422)])
def test_bad_requests_are_refused_before_any_engine_runs(engines, data, status):
    c, calls, _ = make()
    assert post(c, engines, data=data).status_code == status and calls == []


# ---- the Suno-protocol engine ----

def fake_session(events):
    class Session:
        def __init__(self, settings, url=None, keyterms=None):
            self.url = url

        async def run(self, audio):
            async for _ in audio:
                pass
            for e in events:
                yield e
    return Session


async def run_suno(monkeypatch, events):
    monkeypatch.setattr("voice_agent.speech.suno.SunoSession", fake_session(events))
    return await labs.suno_engine(None, "ws://x")(b"\x00\x00" * 16000)


async def test_suno_engine_collects_partials_finals_and_confidence(monkeypatch):
    out = await run_suno(monkeypatch, [SpeechStarted(), Partial("मेरा"), Partial("मेरा बिल"), SpeechEnded(), Final("मेरा बिल तीन हज़ार", {"mean": 0.9, "min": 0.5}),
                                       Final("ठीक है", {"mean": 0.7, "min": 0.6})])
    assert out["text"] == "मेरा बिल तीन हज़ार ठीक है" and out["partials"] == ["मेरा", "मेरा बिल"]
    assert out["first_partial_ms"] is not None and out["final_ms"] >= out["first_partial_ms"]
    assert out["confidence"] == {"mean": 0.8, "min": 0.5}


async def test_suno_engine_raises_when_the_server_only_errors(monkeypatch):
    with pytest.raises(RuntimeError, match="down"):
        await run_suno(monkeypatch, [SttError("suno connection down", True)])


async def test_suno_engine_with_no_speech_returns_empty_text(monkeypatch):
    out = await run_suno(monkeypatch, [])
    assert out["text"] == "" and out["final_ms"] is None


async def test_sarvam_engine_wraps_the_agents_own_call():
    async def fake(settings, pcm):
        return "नमस्ते"
    out = await labs.sarvam_engine(None, fake)(b"\x00\x00" * 160)
    assert out["text"] == "नमस्ते" and out["first_partial_ms"] is None and out["final_ms"] >= 0


# ---- Understand (Samjho) ----

def understand(c, **body):
    return c.post("/api/labs/understand", json={"text": "mehenga hoga na", **body})


def test_understand_reads_a_line_with_the_models_top_candidates_and_the_rules_beside_it():
    model = FakeModel()
    c, _, _ = make(intent=FakeIntent(model))
    r = understand(c, stage="bill", prev="आपका बिजली का बिल कितना आता है?")
    assert r.status_code == 200
    body = r.json()
    assert body["label"] == "price" and body["confidence"] == 0.81 and body["version"] == "2.3.0"
    assert [t["label"] for t in body["top"]] == ["price", "answer", "dnc", "other"] and body["top"][0]["confidence"] == 0.81
    assert body["intent"] == "objection" and body["detected"] == "price"
    assert set(body["rules"]) == {"global", "stage"} and isinstance(body["acts"], bool) and body["min_conf"] == 0.6
    assert model.last_ctx["stage"] == "bill" and model.last_ctx["prev"].startswith("आपका")


def test_understand_without_a_model_says_so():
    c, _, _ = make(intent=FakeIntent(None))
    r = understand(c)
    assert r.status_code == 503 and "no Samjho model" in r.json()["detail"]


@pytest.mark.parametrize("body", [{"text": "   "}, {"text": "x" * 501}, {"version": "../etc"}])
def test_understand_refuses_bad_input(body):
    c, _, _ = make()
    r = c.post("/api/labs/understand", json={"text": "haan", **body})
    assert r.status_code == 422


def test_the_listing_offers_samjho_with_its_models_and_the_stages():
    c, _, _ = make()
    lab = {x["id"]: x for x in c.get("/api/labs").json()["labs"]}["understand"]
    assert lab["status"] == "ready" and lab["default_model"] == "2.3.0" and lab["models"][0]["version"] == "2.3.0"
    assert "bill" in lab["stages"] and "timeline" in lab["stages"]
    c2, _, _ = make(intent=FakeIntent(None))
    assert {x["id"]: x for x in c2.get("/api/labs").json()["labs"]}["understand"]["models"] == []


# ---- live listening ----

def fake_sessions(events):
    class Session:
        def __init__(self, engine):
            self.engine = engine

        async def run(self, audio):
            got = 0
            async for chunk in audio:
                got += len(chunk)
            for e in events(got):
                yield e
    return Session


def test_live_streams_words_back_as_audio_is_sent():
    sessions = fake_sessions(lambda got: [SpeechStarted(), Partial("मेरा"), Partial("मेरा बिल"), SpeechEnded(), Final("मेरा बिल तीन हज़ार", {"mean": 0.9, "min": 0.7}) if got else Final("")])
    c, _, _ = make(session_factory=sessions)
    with c.websocket_connect("/api/labs/listen/live?engine=suno") as ws:
        ws.send_bytes(b"\x01\x00" * 1600)
        ws.send_bytes(b"\x02\x00" * 1600)
        ws.send_text("end")
        seen = []
        while True:
            m = ws.receive_json()
            seen.append(m)
            if m["event"] == "done":
                break
    assert [m["event"] for m in seen] == ["speech_start", "partial", "partial", "speech_end", "final", "done"]
    assert seen[2]["text"] == "मेरा बिल" and seen[4]["text"] == "मेरा बिल तीन हज़ार" and seen[4]["confidence"] == {"mean": 0.9, "min": 0.7}


def test_live_reports_a_listener_error_and_still_ends_cleanly():
    c, _, _ = make(session_factory=fake_sessions(lambda got: [SttError("suno connection dropped, reconnecting", False)]))
    with c.websocket_connect("/api/labs/listen/live?engine=suno") as ws:
        ws.send_text("end")
        assert ws.receive_json() == {"event": "error", "message": "suno connection dropped, reconnecting"}
        assert ws.receive_json() == {"event": "done"}


@pytest.mark.parametrize("engine", ["sarvam", "nope"])
def test_live_is_only_for_free_streaming_engines(engine):
    c, _, _ = make(session_factory=fake_sessions(lambda got: []))
    with c.websocket_connect(f"/api/labs/listen/live?engine={engine}") as ws:
        assert ws.receive_json()["event"] == "error"


def test_the_listing_says_which_engines_can_listen_live():
    c, _, _ = make()
    engines = {e["id"]: e for e in {x["id"]: x for x in c.get("/api/labs").json()["labs"]}["listen"]["engines"]}
    assert engines["suno"]["live"] is True and engines["sarvam"]["live"] is False


def test_intent_models_with_no_models_folder_is_empty_and_loads_nothing(tmp_path):
    m = labs.IntentModels(tmp_path)
    assert m.versions() == {"models": [], "default_model": None}
    assert m.get(None) is None and m.get("2.3.0") is None
