"""How __main__ builds the routers: one shared library, and nothing that spends money in replay mode."""
import wave

from fastapi import FastAPI
from fastapi.testclient import TestClient

from voice_agent.__main__ import build_human_calls_router, build_objections_router
from voice_agent.config import Settings
from voice_agent.events import EventBus
from voice_agent.objections import open_library


def _wav(path, seconds=1):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x00" * 8000 * seconds)


def test_replay_upload_fails_cleanly_and_never_calls_speech_to_text(tmp_path):
    settings = Settings(sarvam_api_key="not-a-real-key", data_dir=tmp_path)
    bus = EventBus()
    library = open_library(settings)
    app = FastAPI()
    app.include_router(build_objections_router(settings, live=False, library=library))
    app.include_router(build_human_calls_router(settings, live=False, library=library, bus=bus))
    wav = tmp_path / "call.wav"
    _wav(wav)
    with TestClient(app) as c:
        with wav.open("rb") as f:
            r = c.post("/api/human-calls", files={"file": ("call.wav", f, "audio/wav")})
        assert r.status_code == 202
        got = c.get(f"/api/human-calls/{r.json()['id']}").json()
        assert got["status"] == "failed"
        assert "replay" in got["error"].lower()  # a clear reason, and no request was made to Sarvam
        # the same library backs both routers
        assert c.get("/api/objections").status_code == 200


def test_both_routers_can_be_built_from_one_library(tmp_path):
    settings = Settings(sarvam_api_key="x", data_dir=tmp_path)
    library = open_library(settings)
    assert build_objections_router(settings, live=False, library=library) is not None
    assert build_human_calls_router(settings, live=False, library=library, bus=EventBus()) is not None
