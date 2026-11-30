import asyncio
from types import SimpleNamespace

from voice_agent.config import Settings
from voice_agent.speech.stt import (
    Final, Partial, SpeechEnded, SpeechStarted, SttError, SttSession,
)


def msg(event, **kw):
    return SimpleNamespace(event=event, **kw)


class FakeWs:
    def __init__(self, script, drop=False, hang=False):
        self.script, self.drop, self.hang, self.sent, self.ended = script, drop, hang, [], False

    async def send_realtime_audio_input(self, m):
        self.sent.append(m)

    async def send_realtime_end(self, m):
        self.ended = True

    async def __aiter__(self):
        for m in self.script:
            yield m
        if self.drop:
            raise ConnectionError("boom")
        if self.hang:
            await asyncio.sleep(30)  # server never closes the socket after "end"
        await asyncio.sleep(0.01)  # server closes after the client's end message


class FakeConn:
    def __init__(self, ws):
        self.ws = ws

    async def __aenter__(self):
        return self.ws

    async def __aexit__(self, *a):
        return False


def make_session(wss, connect_log=None, **settings):
    it = iter(wss)

    def connect(**kw):
        if connect_log is not None:
            connect_log.append(kw)
        return FakeConn(next(it))

    client = SimpleNamespace(speech_to_text_realtime_streaming=SimpleNamespace(connect=connect))
    return SttSession(Settings(sarvam_api_key="x", **settings), client=client)


async def chunks():
    yield b"\x00" * 3200


async def slow_chunks():
    for _ in range(50):  # audio still flowing when the connection drops
        yield b"\x00" * 3200
        await asyncio.sleep(0.01)


async def collect(s, audio=None):
    return [e async for e in s.run(audio or chunks())]


async def test_events_mapped():
    ws = FakeWs([
        msg("session.begin"),
        msg("vad.speech_start"),
        msg("transcript.partial", text="bill"),
        msg("vad.speech_end"),
        msg("transcript.final", text="bill teen hazaar"),
    ])
    events = await collect(make_session([ws]))
    assert events == [SpeechStarted(), Partial("bill"), SpeechEnded(), Final("bill teen hazaar")]


async def test_fatal_error_stops():
    ws = FakeWs([msg("error", message="bad key", is_fatal=True), msg("transcript.final", text="x")])
    events = await collect(make_session([ws]))
    assert events == [SttError("bad key", True)]


async def test_reconnects_once_after_drop():
    ws1 = FakeWs([msg("vad.speech_start")], drop=True)
    ws2 = FakeWs([msg("transcript.final", text="ok")])
    events = await collect(make_session([ws1, ws2]), slow_chunks())
    assert events[0] == SpeechStarted()
    assert events[1] == SttError("stt connection dropped, reconnecting", False)
    assert events[2] == Final("ok")


async def test_run_finishes_when_server_keeps_socket_open_after_end(monkeypatch):
    from voice_agent.speech import stt

    monkeypatch.setattr(stt, "END_GRACE_S", 0.05)
    ws = FakeWs([msg("transcript.final", text="hello")], hang=True)
    events = await asyncio.wait_for(collect(make_session([ws])), 2)
    assert events == [Final("hello")] and ws.ended


async def test_vad_params_have_defaults_and_env_overrides(monkeypatch):
    monkeypatch.delenv("STT_VAD_THRESHOLD", raising=False)
    monkeypatch.delenv("STT_MIN_SPEECH_MS", raising=False)
    log = []
    await collect(make_session([FakeWs([])], log))
    assert log[0]["threshold"] == "0.6" and log[0]["min_speech_duration_ms"] == "250"
    assert log[0]["silence_duration_ms"] == "500" and log[0]["endpointing"] == "vad"

    # overrides arrive through Settings (load_settings reads STT_VAD_THRESHOLD / STT_MIN_SPEECH_MS from the env)
    log = []
    await collect(make_session([FakeWs([])], log, stt_vad_threshold=0.75, stt_min_speech_ms=400))
    assert log[0]["threshold"] == "0.75" and log[0]["min_speech_duration_ms"] == "400"


async def test_keyterms_from_the_vocabulary_file_are_passed_as_json(monkeypatch):
    import json

    monkeypatch.delenv("CONTENT_DIR", raising=False)
    log = []
    await collect(make_session([FakeWs([])], log))
    sent = json.loads(log[0]["keyterms"])
    assert isinstance(log[0]["keyterms"], str)  # the SDK wants a JSON-encoded array
    for term in ["MSEDCL", "BESCOM", "Tata Power", "RCC", "लेंटर", "गज", "PM Surya Ghar", "NOC", "दोपहर"]:
        assert term in sent
    assert 0 < len(sent) <= 50 and all(len(t) <= 64 for t in sent) and len(set(sent)) == len(sent)
    assert log[0]["model"] == "saaras:v4" and "prompt" not in log[0]


def test_vocabulary_file_is_within_sdk_limits():
    from voice_agent.speech.stt import load_keyterms

    terms = load_keyterms()
    assert len(terms) <= 50 and all(len(t) <= 64 for t in terms)
    for term in ["MSEDCL", "BESCOM", "TPDDL", "BSES", "MPEB", "UPPCL", "PSPCL", "JVVNL", "TSSPDCL",
                 "Adani Electricity", "Tata Power", "RCC", "लेंटर", "lanter", "टीन शेड", "पतरा", "गट्टरपट्टी",
                 "लिंटर", "lenter", "linter", "गार्डर पट्टी", "पट्टी वाली छत", "चौकोर pipe", "गोल pipe",
                 "गज", "sq ft", "square feet", "solar", "panel", "subsidy", "PM Surya Ghar", "EMI", "loan",
                 "NOC", "meter", "pincode", "SolarSquare", "सुबह", "दोपहर", "शाम"]:
        assert term in terms, term


async def test_vocabulary_loaded_via_content_dir_and_limits_enforced(tmp_path, monkeypatch):
    import json

    long_term = "x" * 65
    many = [f"term{i}" for i in range(60)]
    (tmp_path / "stt_vocabulary.yaml").write_text(
        "a: [MSEDCL, MSEDCL, ' ', %s]\nb: %s\n" % (long_term, json.dumps(many)), encoding="utf-8")
    monkeypatch.setenv("CONTENT_DIR", str(tmp_path))
    log = []
    await collect(make_session([FakeWs([])], log))
    sent = json.loads(log[0]["keyterms"])
    assert sent[0] == "MSEDCL" and sent.count("MSEDCL") == 1 and long_term not in sent
    assert len(sent) == 50


async def test_missing_vocabulary_means_no_keyterms_and_no_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("CONTENT_DIR", str(tmp_path))  # no stt_vocabulary.yaml here
    log = []
    events = await collect(make_session([FakeWs([])], log))
    assert "keyterms" not in log[0] and "model" not in log[0] and events == []


# ---- reconnecting survives blips, but not a connection that keeps failing -----------------------------------

async def test_three_quick_drops_are_survived_and_a_fourth_ends_the_stream(monkeypatch):
    from voice_agent.speech import stt

    monkeypatch.setattr(stt, "RECONNECT_BACKOFF_S", 0.0)
    drops = [FakeWs([msg("vad.speech_start")], drop=True) for _ in range(3)]
    events = await collect(make_session(drops + [FakeWs([msg("transcript.final", text="ok")])]), slow_chunks())
    before_final = events[:events.index(Final("ok"))]
    assert [e.fatal for e in before_final if isinstance(e, SttError)] == [False, False, False]  # three blips, all survived

    fourth = [FakeWs([], drop=True) for _ in range(4)]
    events = await collect(make_session(fourth + [FakeWs([msg("transcript.final", text="never")])]), slow_chunks())
    assert events[-1].fatal is True and Final("never") not in events  # four drops in a minute: give up


async def test_a_failed_reconnect_is_retried_instead_of_ending_the_call(monkeypatch):
    from voice_agent.speech import stt

    monkeypatch.setattr(stt, "RECONNECT_BACKOFF_S", 0.0)
    attempts = []

    def connect(**kw):
        attempts.append(1)
        if len(attempts) == 1:
            return FakeConn(FakeWs([msg("vad.speech_start")], drop=True))
        if len(attempts) == 2:
            raise ConnectionError("handshake refused")  # the reconnect itself fails once
        return FakeConn(FakeWs([msg("transcript.final", text="back")]))

    client = SimpleNamespace(speech_to_text_realtime_streaming=SimpleNamespace(connect=connect))
    events = await collect(SttSession(Settings(sarvam_api_key="x"), client=client, keyterms=[]), slow_chunks())
    assert Final("back") in events and len(attempts) >= 3  # drop, failed reconnect, then the third connection works
    assert not any(isinstance(e, SttError) and e.fatal for e in events[: events.index(Final("back"))])


async def test_drops_spread_over_time_never_add_up_to_a_fatal_error(monkeypatch):
    from voice_agent.speech import stt

    monkeypatch.setattr(stt, "RECONNECT_BACKOFF_S", 0.04)
    monkeypatch.setattr(stt, "DROP_WINDOW_S", 0.1)  # a drop older than this no longer counts
    wss = [FakeWs([], drop=True) for _ in range(7)] + [FakeWs([msg("transcript.final", text="still here")])]

    async def long_audio():
        for _ in range(200):
            yield b"\x00" * 3200
            await asyncio.sleep(0.01)

    events = await asyncio.wait_for(collect(make_session(wss), long_audio()), 10)
    assert Final("still here") in events
    assert not any(isinstance(e, SttError) and e.fatal for e in events[: events.index(Final("still here"))])  # 7 drops, never 4 in one window


async def test_a_dropped_connection_does_not_kill_the_microphone_stream_for_the_next_one(monkeypatch):
    """The mic is an async generator; cancelling a sender inside it used to end it, so the reconnected session saw
    "no more audio" and the call ended right after the first drop."""
    from voice_agent.speech import stt

    monkeypatch.setattr(stt, "RECONNECT_BACKOFF_S", 0.0)

    async def mic():
        for i in range(60):
            yield bytes([i]) * 3200
            await asyncio.sleep(0.01)

    first = FakeWs([msg("vad.speech_start")], drop=True)
    second = FakeWs([msg("transcript.final", text="heard me")])
    events = await collect(make_session([first, second]), mic())
    assert Final("heard me") in events
    assert second.sent, "the reconnected session received the microphone audio"
    assert not second.ended or len(second.sent) > 5  # it did not get an immediate end-of-audio


async def test_the_pump_stops_with_the_session_and_no_task_is_left_running():
    ws = FakeWs([msg("transcript.final", text="x")])
    before = {t for t in asyncio.all_tasks()}
    await collect(make_session([ws]))
    await asyncio.sleep(0.05)
    leftover = [t for t in asyncio.all_tasks() if t not in before and not t.done()]
    assert leftover == []
