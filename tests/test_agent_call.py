import asyncio
import time
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from voice_agent import agent as ag
from voice_agent import agent_controller as ac
from voice_agent.agent import AgentTurn
from voice_agent.agent_controller import AgentController
from voice_agent.app.server import create_app
from voice_agent.config import Settings
from voice_agent.events import EventBus
from voice_agent.flow.record import CallRecord, Outcome
from voice_agent.session import CallSession, build_agent_session
from voice_agent.speech.stt import Final, SpeechEnded
from voice_agent.voice import NoTts, TextVoice


class FakeMic:
    async def chunks(self):
        while True:
            yield np.zeros(1600, dtype=np.int16).tobytes()
            await asyncio.sleep(0.01)

    def close(self):
        pass


class FakePlayer:
    def __init__(self):
        self.is_playing, self.on_chunk, self.plays = False, None, []

    async def play(self, pcm, rate):
        self.plays.append(len(pcm))
        return 1.0

    def stop(self):
        pass


class FakeStore:
    def __init__(self, tmp_path):
        self.tmp, self.saved = tmp_path, []

    def recording_path(self, call_id):
        return self.tmp / call_id / "recording.wav"

    def save(self, record):
        self.saved.append(record)


class FakeAgent:
    """Stands in for AgentSession: answers from a queue of AgentTurns and keeps the same state the real one keeps."""

    def __init__(self, *turns):
        self.turns, self.fields, self.spent_inr, self.ended, self.heard = list(turns), {}, 0.0, False, []
        self.gate = {"status": "in_progress", "reason": None}

    def _take(self):
        t = self.turns.pop(0)
        self.fields.update(t.fields)
        self.gate = t.gate or self.gate
        self.spent_inr += t.meta.get("cost_inr", 0.0)
        self.ended = self.ended or t.end_call
        return t

    def opening(self):
        return self._take()

    def turn(self, text):
        self.heard.append(text)
        return self._take()


def say(reply, **kw):
    return AgentTurn(reply, meta={"cost_inr": 0.02}, **kw)


def make_call(tmp_path, agent, events, voice=None, player=None, no_input=3.0, controller_timeout=None):
    bus = EventBus()
    player = player or FakePlayer()

    class Stt:
        def run(self, audio):
            async def gen():
                async for _ in audio:
                    break
                for ev in events:
                    if asyncio.iscoroutine(ev):
                        await ev
                    else:
                        yield ev
                await asyncio.sleep(5)
            return gen()

    async def summarize(record, chat):
        return "summary"

    def factory(record):
        c = AgentController(agent, record)
        if controller_timeout:
            c.timeout_s = controller_timeout
        return c

    session = CallSession(Settings(sarvam_api_key="x", no_input_timeout_s=no_input), bus, FakeStore(tmp_path), None, SimpleNamespace(chars_in=0, chars_out=0, chat=None),
                          NoTts(), FakeMic, player, Stt, mode="agent", controller_factory=factory, voice=voice or TextVoice(), score_fn=lambda r: 42, summarize_fn=summarize)
    session._stt_billed = False  # as build_agent_session sets it: Suno listens for nothing
    return session, bus, player


def texts(record):
    return [(t.speaker, t.text) for t in record.turns]


# ---- the call: heard by Suno's events, answered as text, no voice ----

async def test_an_instruction_led_call_opens_and_answers_as_text_with_no_audio(tmp_path):
    agent = FakeAgent(say("नमस्ते, मैं Pari बोल रही हूँ।"), say("बताइए, आपका bill कितना आता है?"), say("धन्यवाद, आपका दिन शुभ हो।", end_call=True))
    events = [SpeechEnded(), Final("haan boliye"), asyncio.sleep(0.1), SpeechEnded(), Final("nahi chahiye")]
    session, bus, player = make_call(tmp_path, agent, events)
    rec = await asyncio.wait_for(session.run("Pankaj"), 5)
    assert texts(rec) == [("bot", "नमस्ते, मैं Pari बोल रही हूँ।"), ("customer", "haan boliye"), ("bot", "बताइए, आपका bill कितना आता है?"),
                          ("customer", "nahi chahiye"), ("bot", "धन्यवाद, आपका दिन शुभ हो।")]
    assert agent.heard == ["haan boliye", "nahi chahiye"] and player.plays == []   # nothing was played: the transcript is the output
    assert rec.mode == "agent" and rec.stage == "ended" and [t.line_id for t in rec.turns if t.speaker == "bot"] == ["agent:1", "agent:2", "agent:3"]
    assert [e["type"] for e in bus._history].count("turn") >= 5   # (a customer turn is published again once the controller has set its sentiment) and "session_error" not in " ".join(rec.flags)


async def test_a_qualified_call_records_the_outcome_the_fields_the_cost_and_a_stage_that_the_console_knows(tmp_path):
    fields = {"bill_amount": 3000, "meter_status": "yes", "property_type": "house", "roof_type": "rcc", "slot": "shaam"}
    agent = FakeAgent(say("नमस्ते"), say("ठीक है, visit note कर ली, team WhatsApp पर बताएगी। धन्यवाद।", fields=fields, end_call=True, gate={"status": "qualified", "reason": None}))
    session, _, _ = make_call(tmp_path, agent, [SpeechEnded(), Final("shaam ko theek hai")])
    rec = await asyncio.wait_for(session.run("Pankaj"), 5)
    assert (rec.outcome, rec.sub_outcome) == (Outcome.QUALIFIED, "Meeting Scheduled") and rec.stage == "ended"
    assert rec.fields["bill_amount"] == 3000 and rec.fields["slot_label"] == "shaam"
    assert rec.cost_inr == pytest.approx(0.04) and rec.lead_score == 42
    from voice_agent.flow.controller import STAGES
    assert rec.stage in STAGES


async def test_silence_is_asked_about_once_and_then_the_call_ends_kindly(tmp_path):
    agent = FakeAgent(say("नमस्ते"))
    session, _, _ = make_call(tmp_path, agent, [], no_input=0.05)  # (a short wait, so the test does not)
    rec = await asyncio.wait_for(session.run("Pankaj"), 5)
    bot = [t.text for t in rec.turns if t.speaker == "bot"]
    assert bot[1] == ac.REASK and bot[2] == ac.GOODBYE_SILENT
    assert (rec.outcome, rec.sub_outcome) == (Outcome.CALLBACK, "No response")


async def test_a_slow_model_gets_the_safe_line_and_is_flagged_and_the_call_goes_on(tmp_path):
    class Slow(FakeAgent):
        def turn(self, text):
            time.sleep(0.4)
            return super().turn(text)

    agent = Slow(say("नमस्ते"), say("late reply"))
    session, _, _ = make_call(tmp_path, agent, [SpeechEnded(), Final("hello")], controller_timeout=0.1)
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.6)
    session.stop()
    rec = await asyncio.wait_for(task, 5)
    assert ("bot", ag.SAFE_REPLY) in texts(rec) and "agent_timeout" in rec.flags


# ---- no text-to-speech, ever; a voice slot for Bolo ----

def test_the_stand_in_for_text_to_speech_refuses_every_use():
    tts = NoTts()
    for attr in ("synth_async", "synth", "warm", "anything"):
        with pytest.raises(AttributeError, match="text-to-speech is off"):
            getattr(tts, attr)
    assert tts.voice_key == "none"


async def test_a_voice_that_speaks_is_played_on_the_calls_player_while_the_words_stay_in_the_transcript(tmp_path):
    class FakeBolo:
        speaks, name = True, "fake-bolo"

        def __init__(self):
            self.said = []

        async def synth(self, text, tone):
            self.said.append(text)
            return np.zeros(2400, dtype=np.int16), 24000

    bolo = FakeBolo()
    agent = FakeAgent(say("नमस्ते"), say("धन्यवाद", end_call=True))
    session, _, player = make_call(tmp_path, agent, [SpeechEnded(), Final("hello")], voice=bolo)
    rec = await asyncio.wait_for(session.run("Pankaj"), 5)
    assert bolo.said == ["नमस्ते", "धन्यवाद"] and len(player.plays) == 2 and texts(rec)[0] == ("bot", "नमस्ते")


# ---- how a call ended, from what the agent learned ----

def agent_with(fields=None, gate=None, ended=True):
    a = FakeAgent()
    a.fields, a.ended = fields or {}, ended
    a.gate = gate or {"status": "in_progress", "reason": None}
    return a


@pytest.mark.parametrize("fields, gate, policy, want", [
    ({}, {"status": "in_progress", "reason": None}, ["do_not_call"], (Outcome.DO_NOT_CALL, "Do Not Call")),
    ({}, {"status": "not_qualified", "reason": "Non Qualified - Bill Amount Insufficient"}, [], (Outcome.NOT_QUALIFIED, "Non Qualified - Bill Amount Insufficient")),
    ({}, {"status": "future_follow_up", "reason": "Future Follow Up"}, [], (Outcome.CALLBACK, "Future Follow Up")),
    ({}, {"status": "routed", "reason": "x"}, [], (Outcome.CALLBACK, "Routed - Society/Commercial")),
    ({"callback_time": "kal shaam"}, {"status": "in_progress", "reason": None}, [], (Outcome.CALLBACK, "Call Back - Interested")),
    ({"slot": "subah"}, {"status": "qualified", "reason": None}, [], (Outcome.QUALIFIED, "Meeting Scheduled")),
    ({}, {"status": "qualified", "reason": None}, [], (Outcome.CALLBACK, "Qualified - slot pending")),
    ({"interested": False}, {"status": "in_progress", "reason": None}, [], (Outcome.NOT_QUALIFIED, "Not Interested")),
    ({}, {"status": "in_progress", "reason": None}, [], None),
])
def test_the_outcome_follows_the_gate_and_what_the_customer_said(fields, gate, policy, want):
    turn = AgentTurn("x", policy=policy)
    assert ac.outcome_of(agent_with(fields, gate), turn) == want


def test_the_stage_follows_how_far_the_customer_has_told_us_and_is_one_the_console_knows():
    from voice_agent.flow.controller import STAGES
    assert ac.stage_of({}, False, 0) == "identity" and ac.stage_of({}, False, 1) == "interest"
    assert ac.stage_of({"bill_amount": 1}, False, 2) == "bill" and ac.stage_of({"bill_amount": 1, "roof_type": "rcc"}, False, 3) == "roof_type"
    assert ac.stage_of({"bill_amount": 1}, True, 3) == "ended"
    assert {s for _, s in ac.PROGRESS} | {"identity", "interest", "ended"} <= set(STAGES)


# ---- building the call: Suno to listen, no Sarvam voice ----

@pytest.fixture
def wired(monkeypatch):
    from voice_agent.speech import suno
    monkeypatch.setattr(suno, "available", lambda *a, **k: True)
    monkeypatch.setattr("voice_agent.nlu.interpreter.sarvam_chat", lambda *a, **k: (lambda messages: "{}"))
    monkeypatch.setenv("SARVAM_LLM", "on")
    return suno


def build(**kw):
    return build_agent_session(Settings(sarvam_api_key="x"), EventBus(), FakeStore(None), "Pankaj", mic_factory=FakeMic, player=FakePlayer(), **kw)


def test_an_instruction_led_call_is_built_with_suno_text_only_and_no_tts_client(wired):
    s = build(instruction="You are Pari. Be brief.")
    assert s.mode == "agent" and isinstance(s.tts, NoTts) and isinstance(s.voice, TextVoice)
    assert s.listener_info["used"] == "suno" and s._stt_billed is False and s._keep_audio is False and s.learning is False
    assert s.settings.no_input_timeout_s == 45   # nobody hears the agent yet: the silence wait is long


def test_an_instruction_led_call_will_not_start_without_suno(wired, monkeypatch):
    monkeypatch.setattr(wired, "available", lambda *a, **k: False)
    with pytest.raises(ValueError, match="Suno is not running"):
        build()


def test_an_instruction_led_call_needs_the_language_model(wired, monkeypatch):
    monkeypatch.setenv("SARVAM_LLM", "off")
    with pytest.raises(ValueError, match="language model"):
        build()
    monkeypatch.setenv("SARVAM_LLM", "on")
    with pytest.raises(ValueError, match="language model"):
        build_agent_session(Settings(sarvam_api_key=""), EventBus(), FakeStore(None), "P", mic_factory=FakeMic, player=FakePlayer())


def test_build_session_hands_agent_mode_to_the_agent_builder(wired):
    from voice_agent.session import build_session
    s = build_session(Settings(sarvam_api_key="x"), EventBus(), FakeStore(None), "Pankaj", mic_factory=FakeMic, player=FakePlayer(), mode="agent", instruction="You are Pari.")
    assert s.mode == "agent" and isinstance(s.tts, NoTts)


# ---- starting one from the console ----

class RunSession:
    def __init__(self):
        self.gate = asyncio.Event()

    async def run(self):
        await self.gate.wait()

    def stop(self):
        self.gate.set()


def app(tmp_path, seen):
    def factory(lead_name, mode, **chosen):
        seen.append((mode, chosen))
        return RunSession()

    class Store:
        def list(self):
            return []

    return create_app(Settings(sarvam_api_key="x"), EventBus(), Store(), factory, dist_dir=tmp_path / "nodist")


def test_the_console_can_start_an_instruction_led_call_and_the_instruction_reaches_the_builder(tmp_path, monkeypatch):
    from voice_agent.speech import suno
    monkeypatch.setattr(suno, "available", lambda *a, **k: True)
    monkeypatch.setenv("SARVAM_LLM", "on")
    seen = []
    with TestClient(app(tmp_path, seen)) as c:
        r = c.post("/api/calls", json={"lead_name": "Pankaj", "mode": "agent", "instruction": "You are Pari."})
        assert r.status_code == 200 and seen == [("agent", {"instruction": "You are Pari."})]


def test_an_instruction_led_call_is_refused_when_suno_is_not_running(tmp_path, monkeypatch):
    from voice_agent.speech import suno
    monkeypatch.setattr(suno, "available", lambda *a, **k: False)
    monkeypatch.setenv("SARVAM_LLM", "on")
    seen = []
    with TestClient(app(tmp_path, seen)) as c:
        r = c.post("/api/calls", json={"lead_name": "Pankaj", "mode": "agent"})
        assert r.status_code == 409 and "Suno is not running" in str(r.json()["detail"]) and seen == []


def test_an_instruction_led_call_is_refused_without_the_language_model(tmp_path, monkeypatch):
    from voice_agent.speech import suno
    monkeypatch.setattr(suno, "available", lambda *a, **k: True)
    monkeypatch.setenv("SARVAM_LLM", "off")
    seen = []
    with TestClient(app(tmp_path, seen)) as c:
        r = c.post("/api/calls", json={"lead_name": "Pankaj", "mode": "agent"})
        assert r.status_code == 422 and "language model" in str(r.json()["detail"]) and seen == []


def test_the_call_options_say_whether_an_instruction_led_call_can_run_and_carry_the_default_instruction():
    from voice_agent.call_options import CallOptions, agent_options
    opts = CallOptions()
    opts.add(agent_options(lambda: True, lambda: False))
    a = opts.as_dict()["agent"]
    assert a["available"] is True and a["suno_up"] is False and "LEAD QUALIFICATION" in a["default_instruction"]
