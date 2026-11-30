import json
import wave

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from voice_agent.app.voice_test import create_router

LINES = {"greeting": "नमस्ते", "close": "धन्यवाद"}


def wav(path):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000), w.writeframes(b"\x00\x00" * 100)


@pytest.fixture
def client(tmp_path):
    d = tmp_path / "voice_test"
    d.mkdir()
    (d / "lines.json").write_text(json.dumps(LINES, ensure_ascii=False))
    (d / "KEY.json").write_text(json.dumps({"A": "ritu_hi_customer_warm"}))
    for letter in "AB":
        for line in LINES:
            wav(d / f"{letter}_{line}.wav")
    app = FastAPI()
    app.include_router(create_router(tmp_path))
    return TestClient(app), d


def test_the_listing_has_letters_lines_and_audio_urls_and_never_the_key(client):
    c, d = client
    body = c.get("/api/voice-test").json()
    assert body["lines"] == [{"id": "greeting", "text": "नमस्ते"}, {"id": "close", "text": "धन्यवाद"}]
    assert [v["letter"] for v in body["voices"]] == ["A", "B"]
    assert body["voices"][0]["audio"] == {"greeting": "/api/voice-test/audio/A_greeting.wav", "close": "/api/voice-test/audio/A_close.wav"}
    assert "ritu" not in json.dumps(body) and "KEY" not in json.dumps(body)


def test_audio_is_served_but_only_wavs_by_plain_name(client):
    c, d = client
    r = c.get("/api/voice-test/audio/A_greeting.wav")
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    for bad in ("KEY.json", "lines.json", "..%2Fvoice_test%2FKEY.json", "A_missing.wav", "ratings.jsonl"):
        assert c.get(f"/api/voice-test/audio/{bad}").status_code == 404


def test_a_rating_is_stored_and_checked(client):
    c, d = client
    ok = c.post("/api/voice-test/rating", json={"rater": "Asha", "letter": "A", "line": "greeting", "score": 4})
    assert ok.status_code == 200
    assert c.post("/api/voice-test/rating", json={"rater": "Asha", "letter": "A", "line": "greeting", "score": 6}).status_code == 422
    assert c.post("/api/voice-test/rating", json={"rater": "Asha", "letter": "Z", "line": "greeting", "score": 3}).status_code == 422
    assert c.post("/api/voice-test/rating", json={"rater": "Asha", "letter": "A", "line": "nope", "score": 3}).status_code == 422
    assert c.post("/api/voice-test/rating", json={"rater": " ", "letter": "A", "line": "greeting", "score": 3}).status_code == 422
    assert c.post("/api/voice-test/rating", json={"rater": "Asha", "letter": "A", "line": "greeting"}).status_code == 422  # neither a score nor a favourite
    assert len((d / "ratings.jsonl").read_text().splitlines()) == 1


def test_results_average_per_voice_and_line_latest_rating_wins_and_favourites_count(client):
    c, d = client
    post = lambda **kw: c.post("/api/voice-test/rating", json=kw)  # noqa: E731
    post(rater="Asha", letter="A", line="greeting", score=2)
    post(rater="Asha", letter="A", line="greeting", score=4)  # she changed her mind
    post(rater="Ravi", letter="A", line="greeting", score=5)
    post(rater="Ravi", letter="B", line="greeting", score=3)
    post(rater="Asha", favourite="B")
    post(rater="Ravi", favourite="B")
    res = c.get("/api/voice-test/results").json()
    a = next(v for v in res["voices"] if v["letter"] == "A")
    assert a["lines"]["greeting"] == {"mean": 4.5, "n": 2} and a["mean"] == 4.5 and a["n"] == 2
    b = next(v for v in res["voices"] if v["letter"] == "B")
    assert b["favourites"] == 2 and a["favourites"] == 0
    assert res["raters"] == 2 and "ritu" not in json.dumps(res)
