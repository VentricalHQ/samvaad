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


class FakeChoosers:
    def __init__(self, chooser="fake"):
        self.chooser = chooser

    def get(self, version):
        return self.chooser, {"bundle": version or "2.4.0", "intent": "2.3.0", "chooser": "1.1.0", "writer": "0.4.0"}


class FakeWriter:
    url = "http://127.0.0.1:9999"

    def __init__(self, up=True, text="समझ सकती हूँ जी, visit free है।"):
        self.up, self.text, self.seen = up, text, []

    def available(self):
        return self.up

    async def write(self, moves, record, persona_id="pari", topic=None):
        self.seen.append(([m.line_id for m in moves], record.turns[-1].text, record.turns[-1].intent, persona_id))
        return self.text, {"backend_used": "samvad", "writer_version": "0.4.0", "tokens_in": 0}, "female"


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

def make(engines=None, paid=("sarvam",), key="k", max_inr=5.0, up=None, session_factory=None, intent=None, choosers=None, writer=None, agent_chat=None):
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
    app.include_router(labs.create_router(types.SimpleNamespace(sarvam_api_key=key), listeners=engines, paid=set(paid), urls=urls, max_inr=max_inr, reachable=reachable, session_factory=session_factory, intent=intent or FakeIntent(), choosers=choosers or FakeChoosers(None), writer=writer or FakeWriter(), agent_chat=agent_chat))
    return TestClient(app), calls, engine


def post(c, engines="suno", data=None, **form):
    return c.post("/api/labs/listen", files={"file": ("a.wav", data or wav_bytes(), "audio/wav")}, data={"engines": engines, **form})


def test_the_listing_names_every_lab_and_which_engines_answer():
    c, _, _ = make(up=False, key="")
    body = c.get("/api/labs").json()
    labs_ = {x["id"]: x for x in body["labs"]}
    assert list(labs_) == ["pipeline", "listen", "understand", "choose", "write", "speak"]
    assert all(labs_[k]["status"] == "ready" for k in ("pipeline", "listen", "understand", "choose", "write")) and labs_["speak"]["status"] == "planned"
    engines = {e["id"]: e for e in labs_["listen"]["engines"]}
    assert engines["suno"]["available"] is False and engines["sarvam"]["available"] is False and engines["sarvam"]["paid"] is True
    ok = {e["id"]: e["available"] for e in {x["id"]: x for x in make()[0].get("/api/labs").json()["labs"]}["listen"]["engines"]}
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


# ---- Choose (Chuno) ----

def test_the_choose_lab_offers_the_releases_scripts_and_labels():
    c, _, _ = make()
    lab = {x["id"]: x for x in c.get("/api/labs").json()["labs"]}["choose"]
    assert lab["status"] == "ready" and "live" in lab["scripts"] and "price" in lab["labels"] and lab["models"][0]["version"] == "2.3.0"


def test_choose_lines_lists_a_scripts_approved_lines_without_echoes():
    c, _, _ = make()
    body = c.get("/api/labs/choose/lines?script=live").json()
    ids = [x["id"] for x in body["lines"]]
    assert "intro" in ids and not any(i.startswith(("ack_", "say_back_")) for i in ids) and body["table"] in (1, 2, 5)
    assert all(x["text"] for x in body["lines"])
    assert c.get("/api/labs/choose/lines?script=nope").status_code == 422


def test_choose_ranks_the_candidates_and_names_the_controllers_pick(monkeypatch):
    seen = {}

    def fake_rank(chooser, candidates, label, summary, prev_line, table):
        seen.update(candidates=candidates, label=label, prev=prev_line, table=table)
        return {"id": candidates[1], "score": 0.8, "guess": False, "reason": None, "ranked": [{"id": candidates[1], "score": 0.8, "raw": 0.2}, {"id": candidates[0], "score": 0.2, "raw": 0.05}], "chooser_version": "1.1.0"}

    monkeypatch.setattr("voice_agent.app.labs_flow.rank_candidates", fake_rank)
    c, _, _ = make(choosers=FakeChoosers("fake"))
    r = c.post("/api/labs/choose", json={"label": "price", "candidates": ["intro", "rebuttal_price"], "prev_line": "intro", "script": "live"})
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == "rebuttal_price" and body["controller_pick"] == "intro" and body["chuno"] == "1.1.0"
    assert set(body["texts"]) == {"intro", "rebuttal_price"} and body["texts"]["intro"]
    assert seen["candidates"] == ["intro", "rebuttal_price"] and seen["label"] == "price" and seen["prev"] == "intro"


@pytest.mark.parametrize("body, status", [({"label": "price", "candidates": ["not_a_line"]}, 422), ({"label": "price", "candidates": []}, 422), ({"label": "price", "candidates": ["intro"], "script": "zzz"}, 422)])
def test_choose_refuses_bad_input(body, status):
    c, _, _ = make()
    assert c.post("/api/labs/choose", json=body).status_code == status


def test_choose_without_a_model_says_so():
    c, _, _ = make(choosers=FakeChoosers(None))
    r = c.post("/api/labs/choose", json={"label": "price", "candidates": ["intro"]})
    assert r.status_code == 503 and "no Chuno model" in r.json()["detail"]


# ---- Write (Likho) ----

def write(c, **body):
    return c.post("/api/labs/write", json={"customer": "mehenga hoga na", "label": "price", "moves": ["rebuttal_price"], **body})


def test_the_write_lab_reports_whether_the_writers_server_is_up():
    c, _, _ = make(writer=FakeWriter(up=False))
    lab = {x["id"]: x for x in c.get("/api/labs").json()["labs"]}["write"]
    assert lab["writer_available"] is False and lab["writer_url"] == "http://127.0.0.1:9999" and lab["personas"] == ["pari", "rohit"]


def test_write_gives_the_written_reply_with_checks_and_the_fallback_line():
    fw = FakeWriter()
    c, _, _ = make(writer=fw)
    r = write(c)
    assert r.status_code == 200
    body = r.json()
    assert body["used"] is True and body["written"] == fw.text and isinstance(body["checks"], list) and body["fallback"]
    assert body["meta"]["backend_used"] == "samvad" and body["meta"]["writer_version"] == "0.4.0"
    assert fw.seen == [(["rebuttal_price"], "mehenga hoga na", "objection", "pari")]


def test_write_falls_back_when_the_writer_gives_nothing():
    c, _, _ = make(writer=FakeWriter(text=None))
    body = write(c).json()
    assert body["used"] is False and body["written"] is None and body["fallback"] and body["checks"] == []


@pytest.mark.parametrize("body, status", [({"moves": ["nope"]}, 422), ({"moves": []}, 422), ({"customer": "  "}, 422), ({"persona": "x"}, 422), ({"script": "zzz"}, 422)])
def test_write_refuses_bad_input(body, status):
    c, _, _ = make()
    assert write(c, **body).status_code == status


def test_write_says_so_when_the_writers_server_is_down():
    c, _, _ = make(writer=FakeWriter(up=False))
    r = write(c)
    assert r.status_code == 503 and "not reachable" in r.json()["detail"]


# ---- Pipeline ----

def pipe_start(c, script="live"):
    return c.post("/api/labs/pipeline", json={"script": script})


def pipe_turn(c, sid, text=None, audio=None, writer=False):
    files = {"file": ("a.wav", audio, "audio/wav")} if audio else None
    return c.post(f"/api/labs/pipeline/{sid}/turn", data={**({"text": text} if text else {}), "writer": "true" if writer else "false"}, files=files)


def test_a_pipeline_call_opens_with_the_agents_first_line():
    c, _, _ = make()
    body = pipe_start(c).json()
    assert body["script"] == "live" and "live" in body["scripts"] and body["opening"] and body["stage"] == "identity" and body["session_id"]


def test_a_typed_turn_reports_every_stage_in_order():
    c, _, _ = make()
    sid = pipe_start(c).json()["session_id"]
    r = pipe_turn(c, sid, "haan boliye")
    assert r.status_code == 200
    body = r.json()
    ids = [s["id"] for s in body["stages"]]
    assert ids == ["input", "listen", "understand", "decide", "choose", "write", "speak"]
    st = {s["id"]: s for s in body["stages"]}
    assert st["input"]["summary"] == "Typed" and st["listen"]["status"] == "skipped"
    assert st["understand"]["status"] == "ran" and "price" in st["understand"]["summary"]   # the fake Samjho always says price
    assert st["decide"]["status"] == "ran" and "identity" in st["decide"]["summary"]
    assert st["write"]["status"] == "skipped" and st["speak"]["status"] == "planned"
    assert body["text"] == "haan boliye" and body["reply"] and body["call"]["stage_before"] == "identity" and body["call"]["ended"] is False


def test_a_call_keeps_its_state_between_turns():
    c, _, _ = make()
    sid = pipe_start(c).json()["session_id"]
    first = pipe_turn(c, sid, "haan boliye").json()
    second = pipe_turn(c, sid, "haan boliye").json()
    assert second["call"]["stage_before"] == first["call"]["stage_after"]


def test_a_spoken_turn_is_listened_to_first():
    c, calls, _ = make()
    sid = pipe_start(c).json()["session_id"]
    body = pipe_turn(c, sid, audio=wav_bytes(1.5)).json()
    st = {s["id"]: s for s in body["stages"]}
    assert calls == ["suno"] and st["listen"]["status"] == "ran" and st["listen"]["summary"] == "suno heard it" and body["text"] == "suno heard it"
    assert st["input"]["summary"].startswith("Spoken")


def test_the_writer_stage_runs_when_asked_and_the_reply_is_a_writers_moment():
    fw = FakeWriter()
    c, _, _ = make(writer=fw)
    sid = pipe_start(c).json()["session_id"]
    pipe_turn(c, sid, "haan boliye")
    body = pipe_turn(c, sid, "mehenga hoga na", writer=True).json()
    w = {s["id"]: s for s in body["stages"]}["write"]
    assert w["status"] in ("ran", "skipped")   # skipped when the controller's reply is not an answer to the customer
    if w["status"] == "ran":
        assert fw.text in body["reply"]


def test_the_writer_stage_reports_a_server_that_is_down():
    c, _, _ = make(writer=FakeWriter(up=False))
    sid = pipe_start(c).json()["session_id"]
    pipe_turn(c, sid, "haan boliye")
    w = {s["id"]: s for s in pipe_turn(c, sid, "mehenga hoga na", writer=True).json()["stages"]}["write"]
    assert w["status"] in ("error", "skipped")


@pytest.mark.parametrize("sid, text, status", [("nosuchcall", "haan", 404), ("OPEN", "", 422), ("OPEN", "   ", 422)])
def test_a_pipeline_turn_needs_an_open_call_and_something_said(sid, text, status):
    c, _, _ = make()
    real = pipe_start(c).json()["session_id"]
    assert pipe_turn(c, real if sid == "OPEN" else sid, text or None).status_code == status


def test_ending_a_call_forgets_it_and_cleans_up():
    c, _, _ = make()
    sid = pipe_start(c).json()["session_id"]
    assert c.delete(f"/api/labs/pipeline/{sid}").status_code == 204
    assert pipe_turn(c, sid, "haan").status_code == 404
    assert c.delete(f"/api/labs/pipeline/{sid}").status_code == 204   # ending twice is harmless


def test_an_unknown_script_is_refused():
    c, _, _ = make()
    assert pipe_start(c, "zzz").status_code == 422


def test_pipeline_sessions_remove_their_temporary_folder():
    from voice_agent.app import labs_flow as flow

    p = flow.Pipelines(FakeIntent(None), FakeChoosers(None), FakeWriter())
    s = p.start("live")
    tmp = p.sessions[s["session_id"]].tmp
    assert tmp.is_dir()
    p.end(s["session_id"])
    assert not tmp.exists() and s["session_id"] not in p.sessions


def test_expired_pipeline_calls_are_swept_away():
    import time as _t

    from voice_agent.app import labs_flow as flow

    p = flow.Pipelines(FakeIntent(None), FakeChoosers(None), FakeWriter())
    old = p.start("live")["session_id"]
    p.sessions[old].last = _t.time() - flow.SESSION_TTL_S - 5
    p.start("live")
    assert old not in p.sessions


# ---- Pipeline: the instruction-led mode (no script) ----

class FakeLLM:
    """A language model that answers from a queue of dicts and counts how often it was asked."""

    model_name = "fake-llm"

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = 0
        self.last_meta = {"prompt_tokens": 1000, "completion_tokens": 100, "ms": 5}

    def __call__(self, messages):
        self.calls += 1
        import json as _json

        return _json.dumps(self.answers.pop(0), ensure_ascii=False)


def llm_say(reply, **extra):
    return {"reply": reply, "intent": "answer", "fields": {}, "end_call": False, "facts_used": [], **extra}


def agent_start(c, **body):
    return c.post("/api/labs/pipeline", json={"mode": "agent", "allow_paid": True, **body})


def test_the_pipeline_lab_offers_the_instruction_led_mode_with_its_default_instruction():
    c, _, _ = make(agent_chat=lambda: FakeLLM())
    lab = {x["id"]: x for x in c.get("/api/labs").json()["labs"]}["pipeline"]
    assert lab["agent_available"] is True and "LEAD QUALIFICATION" in lab["default_instruction"] and lab["agent_cap_inr"] > 0
    c2, _, _ = make(key="")
    assert {x["id"]: x for x in c2.get("/api/labs").json()["labs"]}["pipeline"]["agent_available"] is False


def test_the_instruction_led_mode_needs_confirmation_before_anything_is_asked_of_the_model():
    llm = FakeLLM(llm_say("नमस्ते, मैं Pari बोल रही हूँ।"))
    c, _, _ = make(agent_chat=lambda: llm)
    r = c.post("/api/labs/pipeline", json={"mode": "agent"})
    assert r.status_code == 409 and "Rs 0.03" in r.json()["detail"] and llm.calls == 0


def test_the_instruction_led_mode_needs_a_language_model():
    c, _, _ = make(key="")
    r = c.post("/api/labs/pipeline", json={"mode": "agent", "allow_paid": True})
    assert r.status_code == 503 and "Sarvam" in r.json()["detail"]


def test_an_instruction_led_call_opens_with_the_agents_line_and_the_recording_notice():
    llm = FakeLLM(llm_say("नमस्ते पंकज जी, क्या अभी दो मिनट बात हो सकती है?"))
    c, _, _ = make(agent_chat=lambda: llm)
    body = agent_start(c, lead_name="पंकज", instruction="You are a test caller.").json()
    assert body["mode"] == "agent" and body["script"] == "instruction" and "record" in body["opening"] and body["spent_inr"] > 0 and "recording_notice" in body["policy"]


def test_an_instruction_led_turn_reports_the_same_seven_stages():
    llm = FakeLLM(llm_say("नमस्ते, मैं Pari बोल रही हूँ।"), llm_say("बताइए, आपका bill कितना आता है?", facts_used=["free_visit"]))
    c, _, _ = make(agent_chat=lambda: llm)
    sid = agent_start(c).json()["session_id"]
    body = pipe_turn(c, sid, "haan boliye").json()
    st = {x["id"]: x for x in body["stages"]}
    assert [x["id"] for x in body["stages"]] == ["input", "listen", "understand", "decide", "choose", "write", "speak"]
    assert st["decide"]["status"] == "ran" and st["decide"]["summary"].startswith("The rules held")
    assert st["choose"]["status"] == "skipped" and "no script" in st["choose"]["summary"]
    assert st["write"]["status"] == "ran" and st["write"]["summary"] == "बताइए, आपका bill कितना आता है?" and st["write"]["detail"]["facts used"] == "free_visit"
    assert "Rs " in st["write"]["detail"]["cost of this turn"] and body["reply"] == st["write"]["summary"] and st["speak"]["status"] == "planned"
    assert body["call"]["stage_after"] == "in_progress" and body["call"]["ended"] is False


def test_a_do_not_call_request_is_answered_by_the_rule_and_ends_the_call():
    llm = FakeLLM(llm_say("नमस्ते, मैं Pari बोल रही हूँ।"))
    c, _, _ = make(agent_chat=lambda: llm)
    sid = agent_start(c).json()["session_id"]
    body = pipe_turn(c, sid, "call mat karo").json()
    st = {x["id"]: x for x in body["stages"]}
    assert st["decide"]["summary"].startswith("A fixed rule answered") and "do_not_call" in st["decide"]["summary"] and st["write"]["status"] == "skipped"
    assert body["call"]["ended"] is True and llm.calls == 1   # only the opening reached the model


def test_the_code_decides_qualification_and_closes_the_call_when_a_lead_does_not_qualify():
    low = llm_say("meter किसके नाम पर है?", fields={"bill_amount": {"value": 900, "quote": "bill 900"}})
    llm = FakeLLM(llm_say("नमस्ते, मैं Pari बोल रही हूँ।"), low, llm_say("ठीक है जी, धन्यवाद। हमारी team संपर्क करेगी।"))
    c, _, _ = make(agent_chat=lambda: llm)
    sid = agent_start(c).json()["session_id"]
    body = pipe_turn(c, sid, "mera bill 900 hai").json()
    st = {x["id"]: x for x in body["stages"]}
    assert "not_qualified" in st["decide"]["detail"]["qualification"] and "bill_amount=900" in st["decide"]["detail"]["what the customer told us"]
    assert body["call"]["ended"] is True and body["call"]["outcome"] == "not_qualified" and "धन्यवाद" in body["reply"]


def test_a_labs_call_stops_at_its_spending_cap(monkeypatch):
    monkeypatch.setenv("LABS_AGENT_MAX_INR", "0.01")
    llm = FakeLLM(llm_say("नमस्ते, मैं Pari बोल रही हूँ।"), llm_say("जी"))
    c, _, _ = make(agent_chat=lambda: llm)
    sid = agent_start(c).json()["session_id"]   # the opening alone spends about Rs 0.0125
    r = pipe_turn(c, sid, "haan boliye")
    assert r.status_code == 429 and "cap" in r.json()["detail"] and llm.calls == 1
