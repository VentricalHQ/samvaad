import asyncio
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from voice_agent.config import Settings
from voice_agent.events import EventBus
from voice_agent.flow.controller import Reply, Utterance
from voice_agent.flow.record import Outcome
from voice_agent.session import CallSession
from voice_agent.speech.stt import Final, Partial, SpeechEnded, SpeechStarted


def utt(line_id, text="x"):
    return Utterance(line_id, text, "warm", None)


class FakeMic:
    async def chunks(self):
        while True:
            yield np.zeros(1600, dtype=np.int16).tobytes()
            await asyncio.sleep(0.01)

    def close(self):
        self.closed = True


class FakePlayer:
    """play() runs for `duration` seconds unless stop() is called."""

    def __init__(self, duration=0.05, first=None):
        self.duration, self.is_playing, self.on_chunk = duration, False, None
        self.first = first  # duration of the first play() only
        self.plays, self.stops, self.peaks = [], 0, []
        self._stop = asyncio.Event()
        self.started = asyncio.Event()

    async def play(self, pcm, rate):
        self.plays.append(len(pcm))
        self.peaks.append(int(np.abs(pcm).max()) if len(pcm) else 0)
        self._stop.clear()
        self.is_playing = True
        self.started.set()
        try:
            d, self.first = (self.first if self.first is not None else self.duration), None
            await asyncio.wait_for(self._stop.wait(), d)
            return 0.4
        except asyncio.TimeoutError:
            return 1.0
        finally:
            self.is_playing = False
            self.started.clear()

    def stop(self):
        self.stops += 1
        self._stop.set()


class FakeTts:
    def __init__(self, delay=0.0, value=0):
        self.delay, self.value, self.calls = delay, value, []

    async def synth_async(self, text, tone="warm"):
        self.calls.append((text, asyncio.get_running_loop().time()))
        await asyncio.sleep(self.delay)
        return np.full(2400, self.value, dtype=np.int16), 24000


class FakeStore:
    def __init__(self, tmp_path):
        self.tmp, self.saved = tmp_path, []

    def recording_path(self, call_id):
        return self.tmp / call_id / "recording.wav"

    def save(self, record):
        self.saved.append(record)
        return self.tmp / "record.json"


class FakeController:
    def __init__(self, record, replies, start_reply=None):
        self.record, self.replies = record, list(replies)
        self.start_reply = start_reply or Reply([utt("intro")])
        self.heard, self.silences = [], 0

    def start(self):
        return self.start_reply

    async def on_customer(self, text):
        self.heard.append(text)
        last = self.record.turns[-1]
        assert last.speaker == "customer" and last.text == text  # turn appended first
        last.sentiment = "positive"
        self.record.fields["bill_amount"] = 3000
        return self.replies.pop(0)

    def on_silence(self):
        self.silences += 1
        if self.silences == 2:
            self.record.outcome, self.record.sub_outcome = Outcome.CALLBACK, "No response"
            self.record.stage = "ended"
            return Reply([utt("silence_close")], end_call=True)
        return Reply([utt("reprompt")])


def make_session(tmp_path, events, replies=(), player=None, timeout=0.05, start_reply=None, tts=None,
                 grace=0.02, speech_s=0.1, lines=None, controller_cls=None):
    bus = EventBus()
    player = player or FakePlayer()
    holder = {}

    class Stt:
        def run(self, audio):
            async def gen():
                async for _ in audio:  # make sure the mic is consumed like in real life
                    break
                for ev in events(player):
                    if asyncio.iscoroutine(ev):
                        await ev
                    else:
                        yield ev
                await asyncio.sleep(5)  # stream stays open until the session ends it
            return gen()

    def controller_factory(record):
        cls = controller_cls or FakeController
        holder["c"] = cls(record, replies, start_reply)
        return holder["c"]

    async def summarize(record, chat):
        return "summary"

    session = CallSession(
        Settings(sarvam_api_key="x", no_input_timeout_s=timeout), bus, FakeStore(tmp_path), lines,
        SimpleNamespace(chars_in=0, chars_out=0, chat=None), tts or FakeTts(), FakeMic, player, Stt,
        controller_factory=controller_factory, score_fn=lambda r: 42, summarize_fn=summarize,
    )
    session.barge_grace_s, session.barge_speech_s = grace, speech_s
    return session, bus, player, holder


def types(bus):
    return [e["type"] for e in bus._history]


async def test_barge_in_stops_player(tmp_path):
    def events(player):
        yield player.started.wait()
        yield asyncio.sleep(0.05)  # past the grace period
        yield SpeechStarted()
        yield Partial("haan ji")
        yield SpeechEnded()
        yield Final("haan")

    session, bus, player, _ = make_session(
        tmp_path, events, replies=[Reply([utt("goodbye")], end_call=True)],
        player=FakePlayer(first=5), start_reply=Reply([utt("intro")]))
    rec = await asyncio.wait_for(session.run("Pankaj"), 5)
    assert player.stops >= 1
    opening = next(t for t in rec.turns if t.line_id == "intro")
    assert opening.interrupted is True


async def test_final_drives_controller_and_publishes_turns(tmp_path):
    def events(player):
        yield Partial("bill")
        yield SpeechEnded()
        yield Final("bill teen hazaar")

    session, bus, _, holder = make_session(
        tmp_path, events, replies=[Reply([utt("ask_meter")], end_call=True)])
    rec = await asyncio.wait_for(session.run("Pankaj"), 5)
    assert holder["c"].heard == ["bill teen hazaar"]
    assert [t.speaker for t in rec.turns] == ["bot", "customer", "bot"]
    assert rec.turns[2].latency_ms is not None
    published = types(bus)
    assert published[0] == "call.started" and published[-1] == "call.ended"
    for needed in ("partial", "turn", "fields", "sentiment", "latency", "outcome"):
        assert needed in published
    fields = [e["data"] for e in bus._history if e["type"] == "fields"][-1]
    assert fields["fields"] == {"bill_amount": 3000}


async def test_silence_timeout_calls_on_silence(tmp_path):
    session, bus, _, holder = make_session(tmp_path, lambda p: [], timeout=0.05)
    rec = await asyncio.wait_for(session.run("Pankaj"), 5)
    assert holder["c"].silences == 2
    assert rec.outcome == Outcome.CALLBACK and rec.sub_outcome == "No response"
    assert [t.line_id for t in rec.turns] == ["intro", "reprompt", "silence_close"]


async def test_session_saves_record_on_end(tmp_path):
    def events(player):
        yield SpeechEnded()
        yield Final("ok")

    def close_reply(record):
        pass

    session, bus, player, holder = make_session(
        tmp_path, events, replies=[Reply([utt("goodbye")], end_call=True)])
    rec = await asyncio.wait_for(session.run("Pankaj"), 5)
    store = session.store
    assert store.saved == [rec]
    assert rec.outcome is not None and rec.lead_score == 42 and rec.summary == "summary"
    assert rec.ended_at is not None and rec.cost_inr > 0
    assert Path(store.recording_path(rec.call_id)).exists()
    assert types(bus)[-1] == "call.ended"
    assert player.on_chunk is not None


async def test_take_over_marks_handover(tmp_path):
    def events(player):
        yield player.started.wait()

    session, bus, player, _ = make_session(tmp_path, events, player=FakePlayer(first=5))
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.1)
    session.take_over()
    rec = await asyncio.wait_for(task, 5)
    assert rec.outcome == Outcome.HANDOVER and rec.sub_outcome == "Operator takeover"
    assert "handover" in types(bus)


async def test_real_controller_and_library_end_to_end(tmp_path):
    """Real Controller + real YAML library + fakes for audio/STT: DNC ends the call."""
    from voice_agent.flow.controller import Controller
    from voice_agent.lines import LineLibrary
    from voice_agent.nlu.types import Intent, Interpretation

    from voice_agent.lines import content_path

    lines = LineLibrary.load(content_path(), "v", tmp_path)

    async def interpret(text, record):
        return Interpretation(Intent.OTHER)

    def events(player):
        yield SpeechEnded()
        yield Final("please call mat karo")

    session, bus, _, _ = make_session(tmp_path, events)
    session.lines = lines
    session._controller_factory = lambda record: Controller(record, lines, interpret, "Pari")
    rec = await asyncio.wait_for(session.run("Pankaj"), 5)
    assert rec.outcome == Outcome.DO_NOT_CALL
    assert rec.turns[0].line_id == "greet_identity" and "Pankaj" in rec.turns[0].text
    assert rec.turns[-1].line_id == "dnc_close"


async def test_stream_ending_by_itself_is_an_audio_link_drop_not_a_technical_issue(tmp_path):
    session, bus, player, _ = make_session(tmp_path, lambda p: [])
    session.stt_factory = lambda: SimpleNamespace(run=lambda audio: _empty())
    rec = await asyncio.wait_for(session.run("Pankaj"), 5)
    assert rec.outcome == Outcome.HANDOVER and rec.sub_outcome == "Audio link dropped"
    assert "audio_dropped" in rec.flags and "error" in types(bus)


async def test_a_crash_in_the_controller_says_which_exception_in_the_sub_outcome_and_a_flag(tmp_path):
    class Crashes(FakeController):
        async def on_customer(self, text):
            raise KeyError("rebuttal_not_interested")

    def events(p):
        yield SpeechEnded()
        yield Final("nahi chahiye")

    session, bus, player, _ = make_session(tmp_path, events, controller_cls=Crashes)
    rec = await asyncio.wait_for(session.run("Pankaj"), 5)
    assert rec.outcome == Outcome.HANDOVER and rec.sub_outcome == "Technical issue: KeyError"
    assert any(f.startswith("session_error:KeyError") and "rebuttal_not_interested" in f for f in rec.flags)
    assert any(e["message"] for e in events_of(bus, "error"))  # and the error event carries the message


async def test_a_fatal_stt_error_is_labelled_speech_recognition(tmp_path):
    from voice_agent.speech.stt import SttError

    def events(p):
        yield SttError("connection refused by server", fatal=True)

    session, bus, player, _ = make_session(tmp_path, events)
    rec = await asyncio.wait_for(session.run("Pankaj"), 5)
    assert rec.outcome == Outcome.HANDOVER and rec.sub_outcome == "Technical issue: speech recognition"
    assert any(f.startswith("stt:connection refused") for f in rec.flags)


async def test_the_controllers_own_outcome_is_never_overridden_by_a_late_audio_drop(tmp_path):
    session, bus, player, holder = make_session(tmp_path, lambda p: [])
    session.stt_factory = lambda: SimpleNamespace(run=lambda audio: _empty())
    session._controller_factory = lambda record: _finished_controller(record)
    rec = await asyncio.wait_for(session.run("Pankaj"), 5)
    assert rec.outcome == Outcome.CALLBACK and rec.sub_outcome == "Call Back - Interested"


def _finished_controller(record):
    c = FakeController(record, [])
    record.outcome, record.sub_outcome = Outcome.CALLBACK, "Call Back - Interested"
    return c


async def _empty():
    return
    yield


# ---- barge-in needs real speech ------------------------------------------------------------------

def test_is_real_speech():
    from voice_agent.session import is_real_speech

    for text in ["haan", "नमस्ते", "bill teen hazaar", "ok ji", "जी"]:
        assert is_real_speech(text), text
    for text in ["", " ", "h", ".", "हम्म", "hm", "Hmm.", "hmm hmm", "umm..", "?!", "अं"]:
        assert not is_real_speech(text), text


async def test_noise_does_not_stop_the_bot(tmp_path):
    """SpeechStarted alone (and a short blip) must not cut the bot off."""
    def events(player):
        yield player.started.wait()
        yield asyncio.sleep(0.05)
        yield SpeechStarted()
        yield asyncio.sleep(0.02)  # shorter than the sustained-speech threshold
        yield SpeechEnded()

    session, bus, player, _ = make_session(
        tmp_path, events, player=FakePlayer(duration=0.3), speech_s=0.15, timeout=0.05)
    rec = await asyncio.wait_for(session.run("Pankaj"), 5)
    opening = rec.turns[0]
    assert opening.line_id == "intro" and opening.interrupted is False


async def test_filler_partial_does_not_stop_the_bot(tmp_path):
    def events(player):
        yield player.started.wait()
        yield asyncio.sleep(0.05)
        yield SpeechStarted()
        yield Partial("हम्म")
        yield Partial("hm.")
        yield SpeechEnded()

    session, bus, player, _ = make_session(
        tmp_path, events, player=FakePlayer(duration=0.3), speech_s=0.2)
    rec = await asyncio.wait_for(session.run("Pankaj"), 5)
    assert rec.turns[0].interrupted is False and rec.turns[0].line_id == "intro"


async def test_sustained_speech_stops_the_bot_without_text(tmp_path):
    def events(player):
        yield player.started.wait()
        yield asyncio.sleep(0.05)
        yield SpeechStarted()
        yield asyncio.sleep(0.3)  # keeps talking, no transcript yet

    session, bus, player, _ = make_session(
        tmp_path, events, player=FakePlayer(first=5), speech_s=0.1)
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.5)
    assert player.stops >= 1
    session.stop()
    rec = await asyncio.wait_for(task, 5)
    assert rec.turns[0].interrupted is True


async def test_no_barge_in_during_grace_period(tmp_path):
    """Real words inside the first moments of a line are ignored (turn-boundary overlap)."""
    def events(player):
        yield player.started.wait()
        yield SpeechStarted()
        yield Partial("haan bolo")  # immediately: inside the grace period
        yield SpeechEnded()

    session, bus, player, _ = make_session(
        tmp_path, events, player=FakePlayer(duration=0.15), grace=0.5, timeout=0.05)
    rec = await asyncio.wait_for(session.run("Pankaj"), 5)
    assert rec.turns[0].interrupted is False


async def test_noise_without_transcript_rearms_the_silence_timer(tmp_path):
    def events(player):
        yield player.started.wait()
        yield asyncio.sleep(0.2)  # the opening has finished
        yield SpeechStarted()
        yield SpeechEnded()  # noise: no Final follows

    session, bus, player, holder = make_session(tmp_path, events, timeout=0.1)
    rec = await asyncio.wait_for(session.run("Pankaj"), 5)
    assert holder["c"].silences == 2 and rec.outcome == Outcome.CALLBACK


async def test_next_utterance_is_synthesised_while_the_first_plays(tmp_path):
    """greet (live TTS) then a second live line: the second is prepared in parallel, so no gap."""
    tts = FakeTts(delay=0.1)
    start = Reply([utt("greet", "नमस्ते Pankaj जी,"), utt("ack_line", "अच्छा")])
    session, bus, player, _ = make_session(
        tmp_path, lambda p: [], tts=tts, start_reply=start, player=FakePlayer(duration=0.2), timeout=5)
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.15)
    assert len(tts.calls) == 2
    assert tts.calls[1][1] - tts.calls[0][1] < 0.05  # started together, not after the first finished playing
    session.stop()
    await asyncio.wait_for(task, 5)


# ---- thinking filler ------------------------------------------------------------------------------

class FakeLines:
    def __init__(self, fillers=3, bcs=2):
        self.ids = {"filler_": [f"filler_{i}" for i in range(1, fillers + 1)],
                    "bc_": [f"bc_{i}" for i in range(1, bcs + 1)]}

    def pool(self, prefix):
        return self.ids.get(prefix, [])

    def line(self, line_id, mood="normal", **values):
        return utt(line_id, f"[{line_id}]")


def llm_controller(session_holder, uses_llm):
    """A controller that calls the interpreter (like the real one when the parsers miss) or not."""
    class C(FakeController):
        async def on_customer(self, text):
            self.heard.append(text)
            if uses_llm(text):
                await session_holder["s"].interpret_with_filler(text, self.record)
            return self.replies.pop(0)
    return C


async def test_filler_plays_before_the_reply_when_the_llm_is_needed(tmp_path):
    holder = {}

    async def slow_interpreter(text, record):
        await asyncio.sleep(0.05)

    def events(player):
        yield SpeechEnded()
        yield Final("kuch alag sa jawab")

    session, bus, player, _ = make_session(
        tmp_path, events, lines=FakeLines(),
        replies=[Reply([utt("ask_meter", "meter?")], end_call=True)],
        controller_cls=llm_controller(holder, lambda t: True), player=FakePlayer(duration=0.02))
    holder["s"] = session
    session.interpreter = slow_interpreter
    session.filler_delay_s = 0.01  # the interpreter (0.05 s) is slower than this
    rec = await asyncio.wait_for(session.run("Pankaj"), 5)
    assert [t.speaker for t in rec.turns][:2] == ["bot", "customer"]
    bot = [t for t in rec.turns if t.speaker == "bot"]
    assert [t.line_id for t in bot][1].startswith("filler_") and bot[2].line_id == "ask_meter"
    assert bot[1].latency_ms is not None and bot[2].latency_ms is None  # the filler carries the latency


async def test_no_filler_when_the_parsers_handle_the_turn(tmp_path):
    holder = {}

    def events(player):
        yield SpeechEnded()
        yield Final("haan")

    session, bus, player, _ = make_session(
        tmp_path, events, lines=FakeLines(), replies=[Reply([utt("ask_meter")], end_call=True)],
        controller_cls=llm_controller(holder, lambda t: False))
    holder["s"] = session
    rec = await asyncio.wait_for(session.run("Pankaj"), 5)
    assert not [t for t in rec.turns if (t.line_id or "").startswith("filler_")]


async def test_same_filler_never_twice_in_a_row(tmp_path):
    holder = {}
    session, bus, player, _ = make_session(
        tmp_path, lambda p: [], lines=FakeLines(fillers=2), timeout=5,
        controller_cls=llm_controller(holder, lambda t: True))
    holder["s"] = session

    async def fast(text, record):
        return None

    session.interpreter = fast
    picked = []
    session.record = SimpleNamespace(turns=[])
    for _ in range(20):
        session._speak_task = None
        picked.append(session._pick("filler_", picked[-1] if picked else None))
    assert all(a != b for a, b in zip(picked, picked[1:])) and set(picked) == {"filler_1", "filler_2"}


# ---- backchannel (experimental, off by default) ------------------------------------------------------

def bc_session(tmp_path, events, enabled=True, **kw):
    session, bus, player, holder = make_session(
        tmp_path, events, lines=FakeLines(), tts=FakeTts(value=1000), timeout=5,
        player=FakePlayer(duration=0.02), **kw)
    session.backchannel = enabled
    session.bc_after_s, session.bc_lull_s, session.bc_gap_s, session.bc_tick_s = 0.1, 0.05, 5.0, 0.01
    return session, bus, player


def bc_events(final_text="मैं बता रहा हूँ कि"):
    def events(player):
        yield player.started.wait()
        yield asyncio.sleep(0.1)  # the opening has finished
        yield SpeechStarted()
        yield Partial(final_text)
        yield asyncio.sleep(0.4)  # a long pause in the transcript while the customer is still "talking"
    return events


async def test_backchannel_off_by_default(tmp_path, monkeypatch):
    monkeypatch.delenv("BACKCHANNEL", raising=False)
    from voice_agent.session import _backchannel_enabled

    assert _backchannel_enabled(SimpleNamespace()) is False
    assert _backchannel_enabled(SimpleNamespace(backchannel="on")) is True
    session, bus, player = bc_session(tmp_path, bc_events(), enabled=False)
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.6)
    session.stop()
    await asyncio.wait_for(task, 5)
    assert len(player.plays) == 1  # only the opening


async def test_backchannel_plays_once_softly_and_is_not_a_turn(tmp_path):
    session, bus, player = bc_session(tmp_path, bc_events())
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.7)
    session.stop()
    rec = await asyncio.wait_for(task, 5)
    assert player.peaks.count(600) == 1  # one backchannel at gain 0.6 (the opening is 1000)
    assert [t.line_id for t in rec.turns] == ["intro"]  # not a bot turn
    assert rec.turns[0].interrupted is False  # and it did not trigger barge-in on itself


async def test_no_backchannel_right_after_a_finished_sentence(tmp_path):
    session, bus, player = bc_session(tmp_path, bc_events("मैं बता रहा हूँ।"))
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.7)
    session.stop()
    await asyncio.wait_for(task, 5)
    assert 600 not in player.peaks


def sparse_session(tmp_path, events, **kw):
    session, bus, player = bc_session(tmp_path, events, **kw)
    session.lines = FakeLines(bcs=4)
    session.backchannel_mode = "sparse"
    session.bc_gap_s = 0.0  # only the once-per-turn rule limits it
    return session, bus, player


def long_turn_events(second_turn=False):
    def events(player):
        yield player.started.wait()
        yield asyncio.sleep(0.1)
        yield SpeechStarted()
        yield Partial("मैं बता रहा हूँ कि")
        yield asyncio.sleep(0.5)  # a long lull: the plain mode would speak again and again
        if second_turn:
            yield Final("पूरी बात")
            yield asyncio.sleep(0.2)
            yield SpeechStarted()
            yield Partial("और एक बात")
            yield asyncio.sleep(0.5)
    return events


async def test_sparse_backchannel_speaks_at_most_once_in_a_customer_turn(tmp_path):
    from voice_agent.session import _backchannel_mode

    assert _backchannel_mode(SimpleNamespace(backchannel="sparse")) == "sparse"
    assert _backchannel_mode(SimpleNamespace(backchannel="on")) == "on" and _backchannel_mode(SimpleNamespace()) == "off"
    session, bus, player = sparse_session(tmp_path, long_turn_events())
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.9)
    session.stop()
    await asyncio.wait_for(task, 5)
    assert player.peaks.count(600) == 1


async def test_sparse_backchannel_is_allowed_again_in_the_next_customer_turn(tmp_path):
    session, bus, player = sparse_session(tmp_path, long_turn_events(second_turn=True), replies=[Reply([utt("ack", "जी")])])
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(1.5)
    session.stop()
    await asyncio.wait_for(task, 5)
    assert player.peaks.count(600) == 2


async def test_sparse_backchannel_only_uses_hmm_and_ji(tmp_path):
    session, bus, player = sparse_session(tmp_path, long_turn_events())
    assert set(session._bc_pool()) == {"bc_1", "bc_4"}
    session.backchannel_mode = "on"
    assert set(session._bc_pool()) == {"bc_1", "bc_2", "bc_3", "bc_4"}


async def test_sparse_backchannel_waits_while_the_bot_is_speaking(tmp_path):
    session, bus, player = sparse_session(tmp_path, long_turn_events())
    player.duration = 3  # the opening line is still playing for the whole customer turn...
    session.barge_grace_s = 99  # ...and the customer's speech does not cut it off
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.8)
    session.stop()
    await asyncio.wait_for(task, 5)
    assert player.peaks.count(600) == 0


async def test_no_filler_when_the_interpreter_answers_within_the_delay(tmp_path):
    holder = {}

    async def quick(text, record):
        await asyncio.sleep(0.01)

    def events(player):
        yield SpeechEnded()
        yield Final("kuch alag sa jawab")

    session, bus, player, _ = make_session(
        tmp_path, events, lines=FakeLines(), replies=[Reply([utt("ask_meter", "meter?")], end_call=True)],
        controller_cls=llm_controller(holder, lambda t: True), player=FakePlayer(duration=0.02))
    holder["s"] = session
    session.interpreter = quick
    session.filler_delay_s = 0.2
    rec = await asyncio.wait_for(session.run("Pankaj"), 5)
    assert not [t for t in rec.turns if (t.line_id or "").startswith("filler_")]
    bot = [t for t in rec.turns if t.speaker == "bot"]
    assert bot[1].line_id == "ask_meter" and bot[1].latency_ms is not None  # the reply carries the latency


def test_filler_defaults_are_1200_ms_and_one_per_three_turns():
    from voice_agent.session import CallSession

    assert CallSession.FILLER_DELAY_S == 1.2 and CallSession.FILLER_EVERY_N_TURNS == 3


# ---- Natural mode ------------------------------------------------------------------------------------

class FakeResponder:
    def __init__(self, text="अच्छा जी, तो bill तीन हज़ार है. और meter किसके नाम पर है?", delay=0.0):
        from collections import Counter

        self.text, self.delay, self.calls, self.stats = text, delay, [], Counter()

    async def write(self, moves, record, history=None, topic=None):
        self.topics = getattr(self, "topics", []) + [topic]
        self.calls.append([m.line_id for m in moves])
        await asyncio.sleep(self.delay)
        return self.text


class NaturalController(FakeController):
    """The first customer turn gets an unlocked reply (and a second, locked one on the next turn)."""

    async def on_customer(self, text):
        self.heard.append(text)
        self.record.turns[-1].sentiment = "neutral"
        return self.replies.pop(0)


def unlocked(*ids, end_call=False):
    return Reply([utt(i, f"[{i} scripted?]") for i in ids], end_call=end_call)


def natural_session(tmp_path, replies, responder, lines=None, mode="natural", delay=0.35, tts=None):
    def events(player):
        yield SpeechEnded()
        yield Final("bill teen hazaar aata hai")

    session, bus, player, holder = make_session(
        tmp_path, events, replies=replies, lines=lines or FakeLines(), controller_cls=NaturalController,
        tts=tts or FakeTts(value=1000), player=FakePlayer(duration=0.02), timeout=5)
    session.mode, session.responder, session.filler_delay_s = mode, responder, delay
    return session, bus, player


async def test_natural_mode_speaks_the_generated_reply_as_one_turn(tmp_path):
    responder = FakeResponder()
    tts = FakeTts(value=1000)
    session, bus, player = natural_session(
        tmp_path, [unlocked("ack_1", "ask_meter", end_call=False)], responder, tts=tts)
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.4)
    session.stop()
    rec = await asyncio.wait_for(task, 5)
    assert responder.calls == [["ack_1", "ask_meter"]]
    gen = [t for t in rec.turns if t.speaker == "bot" and (t.line_id or "").startswith("gen:")]
    assert len(gen) == 1 and gen[0].line_id == "gen:ack_1+ask_meter" and gen[0].text == responder.text
    assert getattr(gen[0], "generated", False) is True
    assert [t.line_id for t in rec.turns if t.speaker == "bot"] == ["intro", "gen:ack_1+ask_meter"]  # script not played
    assert rec.mode == "natural" and rec.generated_turns == 1 and getattr(rec, "fallback_turns", 0) == 0
    spoken = [text for text, _ in tts.calls]
    assert spoken[-2:] == ["अच्छा जी, तो bill तीन हज़ार है.", "और meter किसके नाम पर है?"]  # sentence by sentence
    published = [e["data"] for e in bus._history if e["type"] == "turn" and e["data"]["speaker"] == "bot"]
    assert [d["generated"] for d in published][-1] is True and published[0]["generated"] is False


async def test_only_the_first_chunk_is_awaited_before_playback_and_the_rest_synthesise_while_it_plays(tmp_path):
    class SlowSecondTts(FakeTts):
        async def synth_async(self, text, tone="warm"):
            self.calls.append((text, asyncio.get_running_loop().time()))
            await asyncio.sleep(1.0 if text.startswith("और meter") else 0.1)
            return np.full(2400, self.value, dtype=np.int16), 24000

    tts = SlowSecondTts(value=1000)
    session, bus, player = natural_session(tmp_path, [unlocked("ack_1", "ask_meter")], FakeResponder(), tts=tts)
    played_at = []
    original_play = player.play

    async def timed_play(pcm, rate):
        played_at.append(asyncio.get_running_loop().time())
        return await original_play(pcm, rate)

    player.play = timed_play
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.9)  # the second sentence needs a full second, so it is not done yet
    stamps = {text: t for text, t in tts.calls}
    first, second = stamps["अच्छा जी, तो bill तीन हज़ार है."], stamps["और meter किसके नाम पर है?"]
    assert 0.08 <= second - first < 0.3  # started once the first was ready, not before
    assert len(played_at) == 2 and played_at[1] > played_at[0]  # opening, then the first sentence of the reply
    session.stop()
    await asyncio.wait_for(task, 5)


def test_speech_chunks_cut_a_long_first_sentence_at_its_comma():
    from voice_agent.session import speech_chunks

    long_sentence = "अच्छा जी बहुत बढ़िया बात है आपने बताई, तो अब meter के बारे में पूछ लेती हूँ किसके नाम पर है?"
    assert speech_chunks(long_sentence) == ["अच्छा जी बहुत बढ़िया बात है आपने बताई,",
                                            "तो अब meter के बारे में पूछ लेती हूँ किसके नाम पर है?"]
    assert speech_chunks("अच्छा, Pune से हैं आप! और meter किसके नाम पर है?") == [
        "अच्छा, Pune से हैं आप!", "और meter किसके नाम पर है?"]  # short sentences are left alone
    assert speech_chunks("एक दो तीन, चार.") == ["एक दो तीन, चार."]  # no cut that leaves a 1-word tail


async def test_locked_replies_stay_verbatim(tmp_path):
    for locked_reply in [unlocked("ask_meter"), unlocked("confirm_bill_low"), unlocked("close_recap_2")]:
        if locked_reply.utterances[0].line_id == "ask_meter":
            locked_reply.locked = True  # the controller's flag
        responder = FakeResponder()
        session, bus, player = natural_session(tmp_path, [locked_reply], responder)
        task = asyncio.create_task(session.run("Pankaj"))
        await asyncio.sleep(0.3)
        session.stop()
        rec = await asyncio.wait_for(task, 5)
        assert responder.calls == [], locked_reply.utterances[0].line_id
        assert locked_reply.utterances[0].line_id in [t.line_id for t in rec.turns]
        assert getattr(rec, "generated_turns", 0) == 0


async def test_script_mode_never_calls_the_responder(tmp_path):
    responder = FakeResponder()
    session, bus, player = natural_session(tmp_path, [unlocked("ask_meter")], responder, mode="script")
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.3)
    session.stop()
    rec = await asyncio.wait_for(task, 5)
    assert responder.calls == [] and rec.mode == "script"
    assert "ask_meter" in [t.line_id for t in rec.turns]


async def test_responder_failure_falls_back_to_the_scripted_utterances(tmp_path):
    responder = FakeResponder(text=None)
    session, bus, player = natural_session(tmp_path, [unlocked("ack_1", "ask_meter")], responder)
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.4)
    session.stop()
    rec = await asyncio.wait_for(task, 5)
    bot = [t.line_id for t in rec.turns if t.speaker == "bot"]
    assert bot == ["intro", "ack_1", "ask_meter"]  # the script, as usual
    assert rec.fallback_turns == 1 and getattr(rec, "generated_turns", 0) == 0


async def test_natural_mode_plays_no_separate_filler_for_a_slow_responder_within_the_cap(tmp_path):
    slow = FakeResponder(delay=0.3)
    session, bus, player = natural_session(tmp_path, [unlocked("ask_meter")], slow, delay=0.05)
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.8)
    session.stop()
    rec = await asyncio.wait_for(task, 5)
    bot = [t for t in rec.turns if t.speaker == "bot"]
    assert [t.line_id for t in bot] == ["intro", "gen:ask_meter"]  # no filler in front of the generated reply
    assert bot[1].latency_ms is not None  # so the generated turn carries the latency itself


def interpreter_filler_session(tmp_path, replies, interp_delay=0.2, filler_delay=0.05):
    holder = {}

    async def slow_interpreter(text, record):
        await asyncio.sleep(interp_delay)

    def events(p):
        yield SpeechEnded()
        yield Final("pehli baat")
        yield asyncio.sleep(0.45)
        yield SpeechEnded()
        yield Final("doosri baat")
        yield asyncio.sleep(0.45)
        yield SpeechEnded()
        yield Final("teesri baat")

    session, bus, player, _ = make_session(
        tmp_path, events, replies=replies, lines=FakeLines(fillers=4), controller_cls=llm_controller(holder, lambda t: True),
        tts=FakeTts(value=1000), player=FakePlayer(duration=0.02), timeout=5)
    holder["s"] = session
    session.interpreter = slow_interpreter
    session.filler_delay_s = filler_delay
    return session


async def test_at_most_one_filler_per_three_bot_turns(tmp_path):
    session = interpreter_filler_session(
        tmp_path, [unlocked("ask_a"), unlocked("ask_b"), unlocked("ask_c")], interp_delay=0.2)
    task = asyncio.create_task(session.run("Pankaj"))
    for _ in range(200):  # until all three questions were asked (not a fixed time: a loaded machine is slower), at most 10 s
        await asyncio.sleep(0.05)
        if sum(t.line_id in ("ask_a", "ask_b", "ask_c") for t in session.record.turns if t.speaker == "bot") == 3:
            break
    await asyncio.sleep(0.3)
    session.stop()
    rec = await asyncio.wait_for(task, 5)
    bot = [t.line_id for t in rec.turns if t.speaker == "bot"]
    fillers = [i for i, l in enumerate(bot) if l.startswith("filler_")]
    assert len(fillers) == 1 and fillers == [1], bot  # the first slow turn got one; the next two did not
    assert [l for l in bot if l.startswith("ask_")] == ["ask_a", "ask_b", "ask_c"]


async def test_a_filler_is_allowed_again_after_three_bot_turns(tmp_path):
    from voice_agent.session import CallSession

    session = interpreter_filler_session(tmp_path, [unlocked("ask_a"), unlocked("ask_b"), unlocked("ask_c")])
    session._bot_since_filler = 99
    assert CallSession.FILLER_EVERY_N_TURNS == 3
    session._bot_since_filler = 2
    session._start_filler()
    assert session._filler_played is False  # 2 turns since the last one: too soon
    session._bot_since_filler = 3
    session.record = SimpleNamespace(turns=[], stage="x")
    session._turn_origin = 0.0
    session._start_filler()
    assert session._filler_played is True  # 3 turns: allowed again


async def test_the_ack_is_dropped_when_a_filler_already_played_this_turn(tmp_path):
    session = interpreter_filler_session(tmp_path, [unlocked("ack_1", "ask_meter")], interp_delay=0.2)
    rec = await run_for(session, 0.9)
    bot = [t.line_id for t in rec.turns if t.speaker == "bot"][:3]
    assert bot[1].startswith("filler_") and bot[2] == "ask_meter"  # filler then the question, no ack in between
    assert "ack_1" not in [t.line_id for t in rec.turns]


async def test_the_ack_stays_when_no_filler_played(tmp_path):
    holder = {}

    async def quick(text, record):
        await asyncio.sleep(0.01)

    def events(p):
        yield SpeechEnded()
        yield Final("haan")

    session, bus, player, _ = make_session(
        tmp_path, events, replies=[unlocked("ack_1", "ask_meter")], lines=FakeLines(), controller_cls=llm_controller(holder, lambda t: True),
        tts=FakeTts(value=1000), player=FakePlayer(duration=0.02), timeout=5)
    holder["s"] = session
    session.interpreter = quick
    session.filler_delay_s = 0.5
    rec = await run_for(session, 0.6)
    assert [t.line_id for t in rec.turns if t.speaker == "bot"][1:3] == ["ack_1", "ask_meter"]


async def test_the_responder_gets_the_topic_of_the_customers_remark(tmp_path):
    responder = FakeResponder()
    reply = unlocked("ask_meter")
    reply.topic = "bill बहुत आता है"
    session, bus, player = natural_session(tmp_path, [reply], responder)
    await run_for(session, 0.5)
    assert responder.topics == ["bill बहुत आता है"]

    responder = FakeResponder()
    session, bus, player = natural_session(tmp_path, [unlocked("ask_meter")], responder)
    session.record = None
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.2)
    session.record.last_topic = "घर Pune में है"
    session.stop()
    await asyncio.wait_for(task, 5)
    assert responder.topics[0] is None or responder.topics[0] == "घर Pune में है"  # record.last_topic is the fallback source


async def test_barge_in_during_generated_speech_marks_that_turn_interrupted(tmp_path):
    def events(player):
        yield SpeechEnded()
        yield Final("bill teen hazaar aata hai")
        yield asyncio.sleep(0.15)
        yield SpeechStarted()
        yield Partial("haan ji ek minute")

    session, bus, player, holder = make_session(
        tmp_path, events, replies=[unlocked("ask_meter")], lines=FakeLines(), controller_cls=NaturalController,
        tts=FakeTts(value=1000), player=FakePlayer(duration=3.0, first=0.02), timeout=5)
    # the opening plays 0.02 s; the generated reply plays long enough to be interrupted
    session.mode, session.responder, session.filler_delay_s = "natural", FakeResponder(), 0.35
    session.barge_grace_s = 0.0
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.9)
    session.stop()
    rec = await asyncio.wait_for(task, 5)
    gen = [t for t in rec.turns if (t.line_id or "").startswith("gen:")]
    assert gen and gen[0].interrupted is True


async def test_no_generated_reply_for_end_of_call_or_handover(tmp_path):
    for reply in [unlocked("goodbye", end_call=True), Reply([utt("ask_meter")], handover=True)]:
        responder = FakeResponder()
        session, bus, player = natural_session(tmp_path, [reply], responder)
        task = asyncio.create_task(session.run("Pankaj"))
        await asyncio.sleep(0.3)
        session.stop()
        await asyncio.wait_for(task, 5)
        assert responder.calls == []


def test_reply_is_locked_by_flag_or_by_id():
    from voice_agent.session import reply_is_locked

    assert not reply_is_locked(Reply([utt("ask_meter"), utt("ack_1")]))
    for line_id in ["greet_identity", "identity_again", "intro", "recording_note", "confirm_no_noc", "close_recap_day", "close_recap_1", "dnc_close",
                    "wrong_number_close", "faq_are_you_ai", "noisy_line_close", "handover", "nq_close",
                    "callback_confirm", "ask_callback_clarify", "summary_before_slots"]:
        assert reply_is_locked(Reply([utt("ack_1"), utt(line_id)])), line_id  # a mixed reply is locked as a whole
    flagged = Reply([utt("ask_meter")])
    flagged.locked = True
    assert reply_is_locked(flagged)


# ---- payloads the console reads ----------------------------------------------------------------------

def events_of(bus, kind):
    return [e["data"] for e in bus._history if e["type"] == kind]


async def test_call_started_carries_the_mode(tmp_path):
    for mode in ["script", "natural"]:
        session, bus, player = natural_session(tmp_path, [unlocked("ask_meter")], FakeResponder(), mode=mode)
        task = asyncio.create_task(session.run("Pankaj"))
        await asyncio.sleep(0.1)
        session.stop()
        await asyncio.wait_for(task, 5)
        assert events_of(bus, "call.started")[0]["mode"] == mode


async def test_fallback_turns_are_flagged_and_generated_ones_are_not(tmp_path):
    session, bus, player = natural_session(tmp_path, [unlocked("ack_1", "ask_meter")], FakeResponder(text=None))
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.4)
    session.stop()
    rec = await asyncio.wait_for(task, 5)
    flags = {t.line_id: getattr(t, "fallback", False) for t in rec.turns if t.speaker == "bot"}
    assert flags == {"intro": False, "ack_1": True, "ask_meter": True}
    published = {d["line_id"]: d for d in events_of(bus, "turn") if d["speaker"] == "bot"}
    assert published["ask_meter"]["fallback"] is True and published["intro"]["fallback"] is False
    assert published["ask_meter"]["generated"] is False

    session, bus, player = natural_session(tmp_path, [unlocked("ask_meter")], FakeResponder())
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.4)
    session.stop()
    await asyncio.wait_for(task, 5)
    gen = [d for d in events_of(bus, "turn") if (d["line_id"] or "").startswith("gen:")]
    assert gen and gen[0]["generated"] is True and gen[0]["fallback"] is False


async def test_outcome_payload_has_counts_and_callback_details(tmp_path):
    session, bus, player = natural_session(tmp_path, [unlocked("ask_meter")], FakeResponder())
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.4)
    session.record.callback_label = "कल शाम"  # set by the controller when a callback was agreed
    session.record.callback_at = "2026-11-27T17:00:00"
    session.stop()
    await asyncio.wait_for(task, 5)
    out = events_of(bus, "outcome")[0]
    assert out["generated_turns"] == 1 and out["fallback_turns"] == 0
    assert out["callback_label"] == "कल शाम" and out["callback_at"] == "2026-11-27T17:00:00"
    for key in ["outcome", "sub_outcome", "lead_score", "summary", "cost_inr"]:
        assert key in out  # the existing keys are still there


async def test_outcome_callback_details_are_none_when_there_is_no_callback(tmp_path):
    session, bus, player, _ = make_session(tmp_path, lambda p: [], timeout=0.05)
    rec = await asyncio.wait_for(session.run("Pankaj"), 5)
    out = events_of(bus, "outcome")[0]
    assert out["callback_label"] is None and out["callback_at"] is None
    assert out["generated_turns"] == 0 and out["fallback_turns"] == 0


# ---- hard cap, timings, sticky barge-in -------------------------------------------------------------------

async def test_a_slow_generation_is_dropped_and_the_script_plays_immediately(tmp_path):
    responder = FakeResponder(delay=2.0)
    session, bus, player = natural_session(tmp_path, [unlocked("ack_1", "ask_meter")], responder, delay=0.05)
    session.natural_cap_s = 0.3
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.9)
    session.stop()
    rec = await asyncio.wait_for(task, 5)
    bot = [t.line_id for t in rec.turns if t.speaker == "bot"]
    assert "ask_meter" in bot and not any(i.startswith("gen:") for i in bot)  # the script, not the late text
    assert rec.fallback_turns == 1 and getattr(rec, "generated_turns", 0) == 0
    assert responder.stats["fallback:slow"] == 1
    fallback = [d for d in events_of(bus, "turn") if d["line_id"] == "ask_meter"]
    assert fallback and fallback[0]["fallback"] is True


async def test_the_cap_is_counted_from_the_end_of_speech_not_from_when_the_responder_started(tmp_path):
    def events(player):
        yield SpeechEnded()
        yield asyncio.sleep(0.15)  # the customer's transcript took 150 ms to arrive
        yield Final("bill teen hazaar aata hai")

    responder = FakeResponder(delay=0.2)
    session, bus, player, holder = make_session(
        tmp_path, events, replies=[unlocked("ask_meter")], lines=FakeLines(), controller_cls=NaturalController,
        tts=FakeTts(value=1000), player=FakePlayer(duration=0.02), timeout=5)
    session.mode, session.responder, session.filler_delay_s = "natural", responder, 5.0
    session.natural_cap_s = 0.25  # 0.15 already spent + 0.2 of responder time is over the 0.25 cap
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.8)
    session.stop()
    rec = await asyncio.wait_for(task, 5)
    assert rec.fallback_turns == 1 and responder.stats["fallback:slow"] == 1


async def test_turn_events_carry_a_latency_breakdown(tmp_path):
    holder = {}

    async def slow_interpreter(text, record):
        await asyncio.sleep(0.06)

    class C(NaturalController):
        async def on_customer(self, text):
            await holder["s"].interpret_with_filler(text, self.record)
            return await super().on_customer(text)

    def events(p):
        yield SpeechEnded()
        yield Final("bill teen hazaar aata hai")

    session, bus, player, _ = make_session(
        tmp_path, events, replies=[unlocked("ask_meter")], lines=FakeLines(), controller_cls=C,
        tts=FakeTts(delay=0.05, value=1000), player=FakePlayer(duration=0.02), timeout=5)
    holder["s"] = session
    session.interpreter = slow_interpreter
    session.mode, session.responder, session.filler_delay_s = "natural", FakeResponder(delay=0.08), 5.0
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.8)
    session.stop()
    rec = await asyncio.wait_for(task, 5)
    gen = [d for d in events_of(bus, "turn") if (d["line_id"] or "").startswith("gen:")][0]
    t = gen["timings"]
    assert t["interpreter_ms"] >= 50 and t["responder_ms"] >= 70 and t["tts_ms"] >= 40
    assert t["total_ms"] == gen["latency_ms"] and t["total_ms"] >= t["interpreter_ms"] + t["responder_ms"]
    first_bot = [d for d in events_of(bus, "turn") if d["line_id"] == "intro"][0]
    assert first_bot["timings"]["responder_ms"] is None and "tts_ms" in first_bot["timings"]  # script turns too


def sticky_session(tmp_path, line_id, events, player_first=0.02, grace=0.0, sticky_speech=0.3):
    session, bus, player, holder = make_session(
        tmp_path, events, replies=[unlocked(line_id)], lines=FakeLines(), controller_cls=NaturalController,
        tts=FakeTts(value=1000), player=FakePlayer(duration=1.2, first=player_first), timeout=5)
    session.barge_grace_s, session.barge_sticky_speech_s = grace, sticky_speech
    return session, bus, player


async def run_for(session, seconds):
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(seconds)
    session.stop()
    return await asyncio.wait_for(task, 5)


async def test_a_stray_ye_to_does_not_cut_off_the_summary(tmp_path):
    def events(player):
        yield SpeechEnded()
        yield Final("haan")
        yield asyncio.sleep(0.15)
        yield SpeechStarted()
        yield Partial("ये तो")
        yield Partial("ये तो haan ji")
        yield SpeechEnded()

    session, bus, player = sticky_session(tmp_path, "summary_before_slots", events)
    rec = await run_for(session, 0.9)
    summary = [t for t in rec.turns if t.line_id == "summary_before_slots"]
    assert summary and summary[0].interrupted is False


async def test_two_real_words_do_cut_off_a_sticky_line(tmp_path):
    def events(player):
        yield SpeechEnded()
        yield Final("haan")
        yield asyncio.sleep(0.15)
        yield SpeechStarted()
        yield Partial("रुकिए meter बदलना है")

    session, bus, player = sticky_session(tmp_path, "close_offer", events)
    rec = await run_for(session, 0.9)
    assert [t for t in rec.turns if t.line_id == "close_offer"][0].interrupted is True


async def test_long_speech_cuts_a_sticky_line_but_a_short_burst_does_not(tmp_path):
    def long_speech(player):
        yield SpeechEnded()
        yield Final("haan")
        yield asyncio.sleep(0.15)
        yield SpeechStarted()
        yield asyncio.sleep(0.6)  # keeps talking past 0.3 s (the sticky threshold here)

    session, bus, player = sticky_session(tmp_path, "confirm_bill_low", long_speech)
    rec = await run_for(session, 1.0)
    assert [t for t in rec.turns if t.line_id == "confirm_bill_low"][0].interrupted is True

    def short_burst(player):
        yield SpeechEnded()
        yield Final("haan")
        yield asyncio.sleep(0.15)
        yield SpeechStarted()
        yield asyncio.sleep(0.12)  # past the normal 0.1 s threshold, short of the sticky 0.3 s
        yield SpeechEnded()

    session, bus, player = sticky_session(tmp_path, "close_recap_2", short_burst)
    session.barge_speech_s = 0.1
    rec = await run_for(session, 0.9)
    assert [t for t in rec.turns if t.line_id == "close_recap_2"][0].interrupted is False


def test_sticky_ids_and_real_words():
    from voice_agent.session import STICKY_FILLERS, _sticky_id, real_words

    for line_id in ["summary_before_slots", "close_offer", "close_offer_day", "offer_slots_day", "confirm_no_noc", "close_recap_1",
                    "close_recap_day", "hold_ok", "hold_checkin"]:
        assert _sticky_id(line_id), line_id
    for line_id in ["ask_meter", "pitch", "gen:ask_meter", "intro", None]:
        assert not _sticky_id(line_id), line_id
    assert real_words("ये तो haan ji", STICKY_FILLERS) == []
    assert real_words("रुकिए meter बदलना है", STICKY_FILLERS) == ["रुकिए", "meter", "बदलना", "है"]


# ---- objections library wiring --------------------------------------------------------------------------

class FakeLibrary:
    def __init__(self):
        self.calls = []

    def similar(self, text, k=5):
        self.calls.append((text, k))
        return []


async def test_the_default_controller_gets_the_objections_library(tmp_path):
    library = FakeLibrary()
    session, bus, player, _ = make_session(tmp_path, lambda p: [], lines=FakeLines())
    session._controller_factory = None  # use the real controller factory
    session.objections = library
    captured = {}
    from voice_agent.flow import controller as controller_module

    real = controller_module.Controller

    class Spy(real):
        def __init__(self, *a, **kw):
            captured.update(kw)
            super().__init__(*a, **kw)

    controller_module.Controller = Spy
    try:
        controller = session._default_controller(SimpleNamespace(lead_name="Pankaj", turns=[], fields={}, stage="intro"))
    finally:
        controller_module.Controller = real
    assert captured["objections"] is library and controller.objections is library


def test_build_session_opens_the_library_once_or_uses_an_injected_one(monkeypatch, tmp_path):
    from voice_agent.config import Settings
    from voice_agent.events import EventBus
    from voice_agent.session import build_session

    monkeypatch.setattr("voice_agent.nlu.interpreter.sarvam_chat", lambda settings, **kw: (lambda m: "{}"))
    opened = []
    library = FakeLibrary()

    def fake_open(settings):
        opened.append(settings)
        return library

    monkeypatch.setattr("voice_agent.objections.open_library", fake_open)
    store = SimpleNamespace(recording_path=lambda i: tmp_path / i, save=lambda r: None)
    settings = Settings(sarvam_api_key="x")
    s = build_session(settings, EventBus(), store, "Pankaj", mic_factory=lambda: None, player=SimpleNamespace())
    assert opened == [settings] and s.objections is library
    assert s.interpreter.library is library  # the same library feeds the interpreter's few-shot hints

    other = FakeLibrary()
    opened.clear()
    s = build_session(settings, EventBus(), store, "Pankaj", mic_factory=lambda: None, player=SimpleNamespace(),
                      objections=other)
    assert opened == [] and s.objections is other  # an injected library is used as is


# ---- hold: the customer asked us to wait -------------------------------------------------------------------

class HoldController(FakeController):
    """First customer turn puts the call on hold; on_hold_tick(level) answers the 25 s / 50 s callbacks."""

    def __init__(self, record, replies, start_reply=None):
        super().__init__(record, replies, start_reply)
        self.ticks = []

    async def on_customer(self, text):
        self.heard.append(text)
        if "ek minute" in text:
            self.record.hold = {"item": "bill"}
            return Reply([utt("hold_ok")])
        self.record.hold = None  # "mil gaya": back to the call
        return Reply([utt("ask_meter")])

    def on_hold_tick(self, level):
        self.ticks.append(level)
        if level == 1:
            return Reply([utt("hold_checkin")])
        if level == 2:
            return Reply([utt("hold_continue_offer")])
        return Reply([utt("callback_confirm")])  # level 3: offers a callback


def hold_session(tmp_path, events, controller_cls=HoldController, **timing):
    session, bus, player, holder = make_session(
        tmp_path, events, lines=FakeLines(), controller_cls=controller_cls, tts=FakeTts(value=1000),
        player=FakePlayer(duration=0.02), timeout=0.05)
    session.hold_tick_s = 0.01
    session.hold_checkin_s = timing.get("checkin", 0.15)
    session.hold_offer_s = timing.get("offer", 0.3)
    session.hold_callback_s = timing.get("callback", 0.45)
    return session, holder


async def test_no_are_you_there_reprompt_while_on_hold(tmp_path):
    def events(p):
        yield SpeechEnded()
        yield Final("ek minute, bill dhoondh leta hoon")

    session, holder = hold_session(tmp_path, events, checkin=10, offer=20, callback=30)
    rec = await run_for(session, 0.7)
    assert holder["c"].silences == 0  # the silence timeout is 0.05 s, yet no reprompt came
    assert "reprompt" not in [t.line_id for t in rec.turns]
    assert [t.line_id for t in rec.turns if t.speaker == "bot"][:2] == ["intro", "hold_ok"]


async def test_hold_callbacks_fire_at_the_three_thresholds_and_stop_when_the_hold_ends(tmp_path):
    def events(p):
        yield SpeechEnded()
        yield Final("ek minute, bill dhoondh leta hoon")

    session, holder = hold_session(tmp_path, events)
    rec = await run_for(session, 1.2)
    assert holder["c"].ticks == [1, 2, 3]  # once each, never repeated
    bot = [t.line_id for t in rec.turns if t.speaker == "bot"]
    assert bot[:5] == ["intro", "hold_ok", "hold_checkin", "hold_continue_offer", "callback_confirm"]


async def test_customer_speech_restarts_the_hold_count(tmp_path):
    def events(p):
        yield SpeechEnded()
        yield Final("ek minute, bill dhoondh leta hoon")
        yield asyncio.sleep(0.12)
        yield SpeechStarted()  # background talk 0.12 s into the hold
        yield Partial("arre bill kahan hai")

    session, holder = hold_session(tmp_path, events, checkin=0.2, offer=5, callback=9)
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.27)  # 0.2 s after the hold began, but only 0.15 s after the last speech
    assert holder["c"].ticks == []
    await asyncio.sleep(0.4)
    assert holder["c"].ticks == [1]
    session.stop()
    await asyncio.wait_for(task, 5)


async def test_the_hold_watch_stops_when_the_customer_comes_back(tmp_path):
    def events(p):
        yield SpeechEnded()
        yield Final("ek minute, bill dhoondh leta hoon")
        yield asyncio.sleep(0.1)
        yield SpeechEnded()
        yield Final("mil gaya")

    session, holder = hold_session(tmp_path, events, checkin=0.3, offer=0.6, callback=0.9)
    rec = await run_for(session, 1.0)
    assert holder["c"].ticks == []  # the hold ended at 0.1 s, long before 0.3 s
    assert "ask_meter" in [t.line_id for t in rec.turns]
    assert session._hold_task is None or session._hold_task.done() or session._hold_task.cancelled()


async def test_a_controller_without_hold_ticks_does_not_crash(tmp_path):
    class NoTicks(HoldController):
        on_hold_tick = None

    def events(p):
        yield SpeechEnded()
        yield Final("ek minute")

    session, holder = hold_session(tmp_path, events, controller_cls=NoTicks)
    rec = await run_for(session, 0.5)
    assert "hold_ok" in [t.line_id for t in rec.turns] and rec.outcome is not None


async def test_background_speech_does_not_cut_off_a_hold_line_but_real_words_do(tmp_path):
    def chatter(p):
        yield SpeechEnded()
        yield Final("ek minute")
        yield asyncio.sleep(0.12)
        yield SpeechStarted()
        yield Partial("arre haan ji")  # talking to someone else: filler-like words only

    session, bus, player, holder = make_session(
        tmp_path, chatter, lines=FakeLines(), controller_cls=HoldController, tts=FakeTts(value=1000),
        player=FakePlayer(duration=1.0, first=0.02), timeout=5)
    session.barge_grace_s = 0.0
    session.hold_checkin_s, session.hold_offer_s, session.hold_callback_s = 30, 60, 90
    rec = await run_for(session, 0.6)
    assert [t for t in rec.turns if t.line_id == "hold_ok"][0].interrupted is False


def test_hold_defaults_are_25_50_and_90_seconds():
    from voice_agent.session import CallSession

    assert (CallSession.HOLD_CHECKIN_S, CallSession.HOLD_OFFER_S, CallSession.HOLD_CALLBACK_S) == (25.0, 50.0, 90.0)


# ---- "learn from every call": a background analysis after the call is saved ------------------------------------

def _learning_bus_types(monkeypatch):
    """The console owner adds "learning" to EVENT_TYPES; make the tests independent of whether that has merged."""
    from voice_agent import events

    monkeypatch.setattr(events, "EVENT_TYPES", events.EVENT_TYPES | {"learning"})


def _named_chat(name):
    chat = lambda messages: "{}"  # noqa: E731
    chat.model_name = name
    return chat


class Learner:
    def __init__(self, count=2, delay=0.0, boom=False):
        self.count, self.delay, self.boom, self.calls = count, delay, boom, []

    async def __call__(self, record, **kw):
        self.calls.append((record, kw))
        await asyncio.sleep(self.delay)
        if self.boom:
            raise RuntimeError("analysis failed")
        return self.count


def learning_call(tmp_path, learner, customer_turns=3, learning=True):
    """A finished call with the given number of customer turns; the last reply ends it."""
    def events(p):
        for i in range(customer_turns):
            yield SpeechEnded()
            yield Final(f"jawab {i}")
            yield asyncio.sleep(0.03)

    replies = [Reply([utt("ask_meter")]) for _ in range(max(customer_turns - 1, 0))] + [
        Reply([utt("goodbye")], end_call=True)]
    session, bus, player, holder = make_session(tmp_path, events, replies=replies, lines=FakeLines())
    session._learning_fn = learner
    session.learning = learning
    return session, bus


async def test_learning_runs_after_the_save_and_publishes_the_count(tmp_path, monkeypatch):
    _learning_bus_types(monkeypatch)
    monkeypatch.setattr("voice_agent.nlu.review.make_review_chat",
                        lambda settings, model=None: _named_chat("sarvam-105b"))
    learner = Learner(count=2)
    session, bus = learning_call(tmp_path, learner)
    rec = await asyncio.wait_for(session.run("Pankaj"), 5)
    await asyncio.wait_for(session._learning_task, 5)
    assert len(learner.calls) == 1 and learner.calls[0][0] is rec
    kw = learner.calls[0][1]
    assert kw["chat"] is session.review_chat and kw["library"] is session.objections and kw["settings"] is session.settings
    assert kw["chat"].model_name == "sarvam-105b"  # the default reviewer, not the interpreter's chat
    assert session.store.saved == [rec]  # analysis got the saved record
    kinds = types(bus)
    assert kinds.index("call.ended") < kinds.index("learning")  # announced after the call ended
    event = events_of(bus, "learning")[0]
    assert event == {"call_id": rec.call_id, "lead_name": "Pankaj", "suggestions": 2}


async def test_zero_suggestions_are_published_too(tmp_path, monkeypatch):
    _learning_bus_types(monkeypatch)
    session, bus = learning_call(tmp_path, Learner(count=0))
    await asyncio.wait_for(session.run("Pankaj"), 5)
    await asyncio.wait_for(session._learning_task, 5)
    assert events_of(bus, "learning")[0]["suggestions"] == 0


async def test_a_slow_analysis_never_delays_the_call_ending_or_the_next_call(tmp_path, monkeypatch):
    _learning_bus_types(monkeypatch)
    learner = Learner(delay=1.0)
    session, bus = learning_call(tmp_path, learner)
    started = asyncio.get_running_loop().time()
    rec = await asyncio.wait_for(session.run("Pankaj"), 5)
    took = asyncio.get_running_loop().time() - started
    assert took < 0.9 and "call.ended" in types(bus)  # run() returned long before the 1 s analysis finished
    assert "learning" not in types(bus) and not session._learning_task.done()
    # a second call starts and finishes while the first analysis is still running
    session2, bus2 = learning_call(tmp_path, Learner(delay=0.0))
    await asyncio.wait_for(session2.run("Asha"), 5)
    assert not session._learning_task.done()
    await asyncio.wait_for(session._learning_task, 5)
    assert "learning" in types(bus)


async def test_calls_with_fewer_than_three_customer_turns_are_skipped(tmp_path, monkeypatch):
    _learning_bus_types(monkeypatch)
    for turns in [0, 1, 2]:
        learner = Learner()
        session, bus = learning_call(tmp_path, learner, customer_turns=turns)
        await asyncio.wait_for(session.run("Pankaj"), 5)
        assert learner.calls == [] and session._learning_task is None and "learning" not in types(bus), turns
    learner = Learner()
    session, bus = learning_call(tmp_path, learner, customer_turns=3)
    await asyncio.wait_for(session.run("Pankaj"), 5)
    await asyncio.wait_for(session._learning_task, 5)
    assert len(learner.calls) == 1  # exactly three is enough


async def test_learning_off_skips_it_and_on_is_the_default(tmp_path, monkeypatch):
    from voice_agent.session import _learning_enabled

    monkeypatch.delenv("LEARNING", raising=False)
    assert _learning_enabled(SimpleNamespace()) is True  # default on
    assert _learning_enabled(SimpleNamespace(learning="off")) is False and _learning_enabled(SimpleNamespace(learning="on")) is True
    monkeypatch.setenv("LEARNING", "off")
    assert _learning_enabled(SimpleNamespace()) is False
    monkeypatch.setenv("LEARNING", "on")
    assert _learning_enabled(SimpleNamespace()) is True

    learner = Learner()
    session, bus = learning_call(tmp_path, learner, learning=False)
    await asyncio.wait_for(session.run("Pankaj"), 5)
    assert learner.calls == [] and session._learning_task is None


async def test_errors_in_the_analysis_are_only_logged(tmp_path, monkeypatch, caplog):
    _learning_bus_types(monkeypatch)
    session, bus = learning_call(tmp_path, Learner(boom=True))
    rec = await asyncio.wait_for(session.run("Pankaj"), 5)  # the call itself is untouched
    await asyncio.wait_for(session._learning_task, 5)  # and the task finishes cleanly, no exception escapes
    assert rec.outcome is not None and "learning" not in types(bus) and "error" not in types(bus)
    assert "learning analysis failed" in caplog.text


async def test_a_missing_learning_module_is_only_logged(tmp_path, monkeypatch, caplog):
    import sys

    _learning_bus_types(monkeypatch)
    monkeypatch.setitem(sys.modules, "voice_agent.learning", None)  # importing it raises ImportError
    session, bus = learning_call(tmp_path, None)
    session._learning_fn = None
    await asyncio.wait_for(session.run("Pankaj"), 5)
    await asyncio.wait_for(session._learning_task, 5)
    assert "learning analysis failed" in caplog.text and "learning" not in types(bus)


async def test_an_injected_review_chat_is_used_as_is(tmp_path, monkeypatch):
    _learning_bus_types(monkeypatch)
    other = _named_chat("some-other-model")
    learner = Learner()
    session, bus = learning_call(tmp_path, learner)
    session.review_chat = other
    await asyncio.wait_for(session.run("Pankaj"), 5)
    await asyncio.wait_for(session._learning_task, 5)
    assert learner.calls[0][1]["chat"] is other  # a different provider plugs in without touching the review logic


async def test_the_session_tells_the_tts_the_leads_name_so_it_stays_off_disk(tmp_path):
    session, bus, player, _ = make_session(tmp_path, lambda p: [], timeout=0.05)
    seen = []
    session.tts = SimpleNamespace(add_private_terms=seen.append, synth_async=FakeTts().synth_async)
    await asyncio.wait_for(session.run("Pankaj Kumar"), 5)
    assert seen == ["Pankaj Kumar"]


async def test_a_tts_without_private_terms_support_still_works(tmp_path):
    session, bus, player, _ = make_session(tmp_path, lambda p: [], timeout=0.05)  # FakeTts has no add_private_terms
    rec = await asyncio.wait_for(session.run("Pankaj"), 5)
    assert rec.outcome is not None


class FakeShadow:
    def __init__(self, fail=False):
        self.fail, self.seen = fail, []

    def timed_predict(self, text, context=None):
        self.seen.append(text)
        self.contexts = getattr(self, "contexts", []) + [context]
        if self.fail:
            raise RuntimeError("boom")
        return {"label": "price", "confidence": 0.9, "ms": 1.0}


async def test_the_shadow_prediction_is_stored_on_the_customer_turn(tmp_path):
    def events(player):
        yield SpeechEnded()
        yield Final("bahut mehenga hai")

    session, bus, player, holder = make_session(tmp_path, events, replies=[unlocked("ask_meter")])
    session.shadow = FakeShadow()
    await run_for(session, 0.4)
    turn = next(t for t in session.record.turns if t.speaker == "customer")
    assert turn.shadow == {"label": "price", "confidence": 0.9, "ms": 1.0}
    assert session.shadow.seen == ["bahut mehenga hai"]
    context = session.shadow.contexts[0]  # the bot's previous line (the intro) and the stage are passed as context
    assert context["prev"] and "stage" in context and context["prev_customer"] is None and "turns=" in context["summary"]


async def test_a_broken_shadow_model_changes_nothing(tmp_path):
    def events(player):
        yield SpeechEnded()
        yield Final("bahut mehenga hai")

    session, bus, player, holder = make_session(tmp_path, events, replies=[unlocked("ask_meter")])
    session.shadow = FakeShadow(fail=True)
    await run_for(session, 0.4)
    turn = next(t for t in session.record.turns if t.speaker == "customer")
    assert getattr(turn, "shadow", None) is None
    assert holder["c"].heard  # the controller still got the remark


class SlowShadow(FakeShadow):
    def timed_predict(self, text, context=None):
        import time as _time

        _time.sleep(0.5)  # a model that takes 500 ms
        return super().timed_predict(text, context)


async def test_a_slow_shadow_model_does_not_delay_the_reply(tmp_path):
    def events(player):
        yield SpeechEnded()
        yield Final("bahut mehenga hai")

    session, bus, player, holder = make_session(tmp_path, events, replies=[unlocked("ask_meter")])
    session.shadow = SlowShadow()
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.3)  # less than the model's 500 ms
    turn = next(t for t in session.record.turns if t.speaker == "customer")
    assert any(t.speaker == "bot" and t.line_id == "ask_meter" for t in session.record.turns)  # the reply is already out
    assert getattr(turn, "shadow", None) is None  # the reading is still being computed
    session.stop()
    record = await asyncio.wait_for(task, 5)
    assert next(t for t in record.turns if t.speaker == "customer").shadow["label"] == "price"  # attached before the record is saved


async def test_a_filler_always_covers_a_slow_answer_at_the_close_questions(tmp_path):
    session = interpreter_filler_session(tmp_path, [unlocked("ask_a")])
    session._bot_since_filler = 0
    session.record = SimpleNamespace(turns=[], stage="close")
    session._turn_origin = 0.0
    session._start_filler(force=session.record.stage == "close")
    assert session._filler_played is True  # no spacing rule at the close


def test_a_call_gets_the_lines_of_the_live_script_version(monkeypatch, tmp_path):
    from voice_agent import script_store as ss
    from voice_agent.lines import content_path
    from voice_agent.session import build_session

    monkeypatch.setattr("voice_agent.nlu.interpreter.sarvam_chat", lambda settings, **kw: (lambda m: "{}"))
    store = ss.ScriptStore(ss.MemoryRepo())
    store.seed(content_path())
    store.edit("1.0.0", [{"line_id": "ask_bill", "index": 0, "text": "और आपका महीने का बिजली बिल लगभग कितना आता है, बताइए?"}], "n", "t")
    live = ss.LiveScript(store, ss.baseline_texts(content_path(), "Pari"))
    calls = SimpleNamespace(recording_path=lambda i: tmp_path / i, save=lambda r: None)
    settings = Settings(sarvam_api_key="x")

    def build():
        return build_session(settings, EventBus(), calls, "Pankaj", mic_factory=lambda: None, player=SimpleNamespace(),
                             objections=FakeLibrary(), script=live)

    assert build().lines.script["version"] == "1.0.0"
    store.mark("1.0.1", "candidate", note="checks", by="checks")
    store.mark("1.0.1", "stable", note="tested", by="Ashwin")
    store.set_live("1.0.1")
    assert build().lines.script["version"] == "1.0.1" and "बताइए" in build().lines.line("ask_bill").text


class LabellingController(FakeController):
    async def on_customer(self, text):
        reply = await super().on_customer(text)
        last = self.record.turns[-1]
        last.intent, last.detected = "objection", "price"  # what the live controller took this for
        return reply


class FakeChooser:
    """Ranks the controller's second candidate first, so the reading disagrees."""
    meta = {"version": "1.0.0"}

    def __init__(self, delay=0.0, fail=False):
        self.delay, self.fail, self.calls = delay, fail, []

    def rank_with_info(self, candidates, label, summary="", prev_act=None, script_version=None):
        import time as _time

        _time.sleep(self.delay)
        if self.fail:
            raise RuntimeError("boom")
        self.calls.append((list(candidates), label, prev_act, script_version))
        ordered = sorted(candidates, key=lambda c: c != candidates[-1])
        return {"ranked": [{"id": c, "score": 1.0 - i / 10} for i, c in enumerate(ordered)], "label": label, "label_support": 12, "guess": True}


def chooser_reply():
    reply = unlocked("ask_meter")
    reply.candidates, reply.branch = ["ask_meter", "ask_roof_combo"], "ask"
    return reply


async def test_the_reply_chooser_logs_a_reading_next_to_the_controllers_pick(tmp_path):
    def events(player):
        yield SpeechEnded()
        yield Final("bahut mehenga hai")

    session, bus, player, holder = make_session(tmp_path, events, replies=[chooser_reply()], controller_cls=LabellingController)
    session.chooser = FakeChooser()
    task = asyncio.create_task(session.run("Pankaj"))
    for _ in range(5):
        await asyncio.sleep(0.05)
    turns = list(session.record.turns)
    session.stop()
    await asyncio.wait_for(task, 5)
    customer = next(t for t in turns if t.speaker == "customer")
    r = customer.chooser
    assert r["controller_pick"] == "ask_meter" and r["candidates"] == ["ask_meter", "ask_roof_combo"] and r["label"] == "price"
    assert r["ranked"][0]["id"] == "ask_roof_combo" and r["agree"] is False and r["guess"] is True and r["label_support"] == 12
    assert r["chooser_version"] == "1.0.0" and r["branch"] == "ask" and r["script_version"] == 1
    bot = next((t for t in turns if t.speaker == "bot" and t.line_id == "ask_meter"), None)
    assert bot is not None, [(t.speaker, t.line_id, t.at) for t in turns]
    assert bot.candidates == ["ask_meter", "ask_roof_combo"] and bot.branch == "ask"  # the candidate set is kept on the bot turn too


async def test_a_slow_or_broken_reply_chooser_changes_nothing(tmp_path):
    for chooser in (FakeChooser(delay=0.5), FakeChooser(fail=True)):
        def events(player):
            yield SpeechEnded()
            yield Final("bahut mehenga hai")

        session, bus, player, holder = make_session(tmp_path, events, replies=[chooser_reply()], controller_cls=LabellingController)
        session.chooser = chooser
        task = asyncio.create_task(session.run("Pankaj"))
        await asyncio.sleep(0.3)
        assert any(t.speaker == "bot" and t.line_id == "ask_meter" for t in session.record.turns)  # the reply was not delayed
        session.stop()
        record = await asyncio.wait_for(task, 5)
        customer = next(t for t in record.turns if t.speaker == "customer")
        assert (customer.chooser is None) == chooser.fail


async def test_the_call_records_which_samvad_models_it_ran_with(tmp_path):
    def events(player):
        yield SpeechEnded()
        yield Final("haan")

    session, bus, player, holder = make_session(tmp_path, events, replies=[unlocked("ask_meter")])
    session.models_info = {"bundle": "2.0.0", "intent": "2.0.0", "chooser": "1.0.0"}
    record = await run_for(session, 0.2)
    assert record.models == {"bundle": "2.0.0", "intent": "2.0.0", "chooser": "1.0.0"}
    from voice_agent.flow.record import CallRecord

    assert CallRecord.from_dict(record.to_dict()).models == record.models


async def test_the_call_records_its_turn_taking_settings(tmp_path):
    def events(player):
        yield SpeechEnded()
        yield Final("haan")

    session, bus, player, holder = make_session(tmp_path, events, replies=[unlocked("ask_meter")])
    session.settings.stt_silence_ms, session.backchannel_mode = 400, "sparse"
    record = await run_for(session, 0.2)
    assert record.turn_taking == {"stt_silence_ms": 400, "backchannel": "sparse"}
    from voice_agent.flow.record import CallRecord

    assert CallRecord.from_dict(record.to_dict()).turn_taking == record.turn_taking


# ---- speculative synthesis: a personalised line is made ahead of need, and never delays or breaks a turn

class SpecLines(FakeLines):
    """Lines with peek(): the text a personalised line would have. 'SPEC ...' texts are the ones a slow TTS delays."""

    def peek(self, line_id, mood="normal", **values):
        return SimpleNamespace(line_id=line_id, text=f"SPEC {line_id} {values.get('day', '')} {values.get('slot', '')}".strip(), tone="warm", audio_path=None)


class SpecTts(FakeTts):
    def __init__(self, spec_delay=0.0, fail_spec=False):
        super().__init__()
        self.spec_delay, self.fail_spec, self.spec_done = spec_delay, fail_spec, []

    async def synth_async(self, text, tone="warm"):
        if text.startswith("SPEC"):
            self.calls.append((text, asyncio.get_running_loop().time()))
            await asyncio.sleep(self.spec_delay)
            if self.fail_spec:
                raise RuntimeError("sarvam down")
            self.spec_done.append(text)
            return np.zeros(2400, dtype=np.int16), 24000
        return await super().synth_async(text, tone)


class DayController(FakeController):
    """Sets a visit day the way the real controller does when the customer names one."""
    today = __import__("datetime").date(2026, 11, 27)
    visit = ("2026-11-30", "सोमवार")

    async def on_customer(self, text):
        reply = await super().on_customer(text)
        self.record.fields["visit_date"], self.record.fields["visit_day_label"] = self.visit
        return reply


def spec_session(tmp_path, tts, controller_cls=DayController):
    def events(player):
        yield SpeechEnded()
        yield Final("सोमवार दोपहर")

    session, bus, player, holder = make_session(tmp_path, events, replies=[unlocked("ask_meter")], lines=SpecLines(), controller_cls=controller_cls, tts=tts)
    return session, holder


async def test_the_slot_offer_and_the_three_recaps_are_synthesised_once_a_far_day_is_named(tmp_path):
    tts = SpecTts()
    session, _ = spec_session(tmp_path, tts)
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.3)
    session.stop()
    record = await asyncio.wait_for(task, 5)
    assert sorted(tts.spec_done) == sorted(["SPEC offer_slots_day सोमवार", "SPEC close_recap_day सोमवार सुबह साढ़े नौ से साढ़े ग्यारह", "SPEC close_recap_day सोमवार दोपहर साढ़े बारह से ढाई",
                                            "SPEC close_recap_day सोमवार शाम चार से छह"])
    assert session._speculative_chars == sum(len(t) for t in tts.spec_done) and len(tts.spec_done) == 4  # each made once, however many turns pass
    assert record.cost_inr > 0


async def test_a_slow_speculation_never_delays_the_turn_and_is_cancelled_with_the_call(tmp_path):
    tts = SpecTts(spec_delay=5.0)  # the guess takes five seconds to make
    session, _ = spec_session(tmp_path, tts)
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.3)
    assert any(t.speaker == "bot" and t.line_id == "ask_meter" for t in session.record.turns)  # the real reply was out long before
    session.stop()
    await asyncio.wait_for(task, 3)  # and the call ends at once: it does not wait for the speculation
    assert not session._spec_tasks


async def test_a_failing_speculation_breaks_nothing(tmp_path):
    session, holder = spec_session(tmp_path, SpecTts(fail_spec=True))
    record = await run_for(session, 0.3)
    assert holder["c"].heard == ["सोमवार दोपहर"] and any(t.speaker == "bot" and t.line_id == "ask_meter" for t in record.turns)


async def test_nothing_is_speculated_for_tomorrow_or_after_the_slot_is_chosen_or_without_peek(tmp_path):
    class Tomorrow(DayController):
        visit = ("2026-11-28", "कल")

    class SlotChosen(DayController):
        async def on_customer(self, text):
            reply = await super().on_customer(text)
            self.record.fields["slot"] = 2
            return reply

    for cls, lines in ((Tomorrow, SpecLines()), (SlotChosen, SpecLines()), (DayController, FakeLines())):
        tts = SpecTts()

        def events(player):
            yield SpeechEnded()
            yield Final("ठीक है")

        session, *_ = make_session(tmp_path, events, replies=[unlocked("ask_meter")], lines=lines, controller_cls=cls, tts=tts)
        await run_for(session, 0.3)
        assert tts.spec_done == [] and session._speculative_chars == 0, cls.__name__


async def test_samvad_led_wires_the_chooser_into_the_controller_and_logs_the_reading_on_the_turn(tmp_path, monkeypatch):
    from voice_agent.flow.record import CallRecord, Turn

    def events(player):
        yield SpeechEnded()

    session, *_ = make_session(tmp_path, events)
    session.chooser = FakeChooser()
    session.samvad_led = False
    assert session._default_controller(CallRecord("c", "Pankaj", 0.0)).decider is None  # off unless asked for per call
    monkeypatch.setenv("SAMVAD_THRESHOLD", "0.75")
    session.samvad_led = True
    controller = session._default_controller(CallRecord("c", "Pankaj", 0.0))
    assert controller.decider == session._samvad_reading and controller.decide_threshold == 0.75
    session.record = CallRecord("c", "Pankaj", 0.0)
    session.record.turns.append(Turn("customer", "bahut mehenga hai", 0.0, intent="objection", detected="price"))
    session.controller = controller
    controller._v2, controller._major = True, 6
    reading = session._samvad_reading(chooser_reply())
    assert reading["ranked"][0]["id"] == "ask_roof_combo" and session.record.turns[0].chooser == reading
    assert session.chooser.calls[-1][3] == 5  # a 6.x script is ranked with script 5's act table (it has invite_question and the owner lines)


def test_samvad_led_needs_a_chooser_to_lead():
    import inspect

    from voice_agent.session import CallSession, build_session

    assert "samvad_led" in inspect.signature(build_session).parameters and "samvad_led" in inspect.signature(CallSession.__init__).parameters


# ---- smart barge-in: stop within ~200 ms of the customer talking over the bot; a bare "haan ji" resumes, a real remark is answered ---------

class LoudMic:
    """Quiet, then loud (the customer talks) from `after` seconds on, in 100 ms chunks like the browser's."""
    first_loud = {}

    def __init__(self, after=0.15, amp=5000):
        self.after, self.amp = after, amp

    async def chunks(self):
        t0 = asyncio.get_running_loop().time()
        while True:
            loud = asyncio.get_running_loop().time() - t0 >= self.after
            if loud:
                LoudMic.first_loud.setdefault("at", asyncio.get_running_loop().time())
            yield np.full(1600, self.amp if loud else 0, dtype=np.int16).tobytes()
            await asyncio.sleep(0.1)

    def close(self):
        pass


class DrainStt:
    """A recogniser that hears nothing but keeps reading the microphone (so the level watcher gets every chunk)."""
    def run(self, audio):
        async def gen():
            async for _ in audio:
                pass
            if False:
                yield
        return gen()


def smart_session(tmp_path, events, mic=None, mode="smart", **kw):
    kw.setdefault("timeout", 5)  # the no-answer timer must not fire between the cut and the customer's words
    session, bus, player, holder = make_session(tmp_path, events, **kw)
    session.barge_mode = mode
    if mic is not None:
        session.mic_factory = mic
    return session, bus, player, holder


def test_the_resume_point_is_the_quietest_moment_just_before_the_cut():
    from voice_agent.session import resume_point

    rate = 24000
    pcm = np.full(rate * 2, 3000, dtype=np.int16)  # two seconds of "speech"
    pcm[int(rate * 1.1):int(rate * 1.13)] = 0  # a small pause 1.1 s in
    cut = int(rate * 1.3)
    assert abs(resume_point(pcm, rate, cut) - int(rate * 1.1)) <= int(rate * 0.02)
    assert resume_point(pcm, rate, 100) == 0  # a cut at the very start restarts from the start
    assert resume_point(np.full(rate, 3000, dtype=np.int16), rate, rate // 2) <= rate // 2  # no pause: still before the cut, never after


def test_barge_mode_comes_from_the_settings():
    from voice_agent.session import _barge_mode

    assert _barge_mode(SimpleNamespace()) == "normal" and _barge_mode(SimpleNamespace(barge_in="smart")) == "smart"
    assert _barge_mode(SimpleNamespace(barge_in="weird")) == "normal"


async def test_loud_speech_over_the_bot_stops_it_within_about_200_ms(tmp_path):
    stopped = {}

    def events(player):
        yield player.started.wait()
        yield asyncio.sleep(5)  # no recogniser event at all: only the microphone level can tell

    session, bus, player, _ = smart_session(tmp_path, events, mic=lambda: LoudMic(after=0.3), player=FakePlayer(first=5))
    orig = player.stop
    player.stop = lambda: (stopped.setdefault("at", asyncio.get_running_loop().time()), orig())[1]
    session.barge_grace_s = 0.0
    session.stt_factory = DrainStt
    LoudMic.first_loud.clear()
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.9)
    session.stop()
    await asyncio.wait_for(task, 5)
    assert stopped["at"] - LoudMic.first_loud["at"] < 0.3  # loud from 0.3 s (+ up to one 100 ms chunk of detection); two loud chunks, not the 0.4 s of "sustained speech" plus the recogniser's delay


async def test_normal_mode_does_not_listen_to_the_microphone_level(tmp_path):
    def events(player):
        yield player.started.wait()
        yield asyncio.sleep(5)

    session, bus, player, _ = smart_session(tmp_path, events, mic=lambda: LoudMic(after=0.1), mode="normal", player=FakePlayer(first=0.6))
    session.barge_grace_s = 0.0
    session.stt_factory = DrainStt
    record = await run_for(session, 0.4)
    assert record.turns[0].interrupted is False  # the microphone level did not cut the line


def resume_events(text, wait=0.1):
    def events(player):
        yield player.started.wait()
        yield asyncio.sleep(0.05)
        yield SpeechStarted()
        yield Partial("haan")  # makes the bot stop
        yield SpeechEnded()
        yield asyncio.sleep(wait)
        yield Final(text)
        yield asyncio.sleep(0.5)
    return events


def two_sentence_reply():
    return Reply([utt("pitch_a", "पहली बात।"), utt("pitch_b", "दूसरी बात।")])


async def test_a_bare_haan_ji_after_a_barge_in_resumes_the_line_and_is_not_an_answer(tmp_path):
    session, bus, player, holder = smart_session(tmp_path, resume_events("हाँ जी"), start_reply=two_sentence_reply(), player=FakePlayer(first=5, duration=0.05),
                                                  tts=FakeTts(value=3000))
    session.barge_grace_s = 0.0
    record = await run_for(session, 1.2)
    assert holder["c"].heard == []  # the controller never saw it
    assert [t.text for t in record.turns if t.speaker == "customer"] == ["हाँ जी"]
    assert len(player.plays) == 3  # the cut sentence (rest of it), then the sentence that had not started: the opening's first play was the cut one
    first = next(t for t in record.turns if t.line_id == "pitch_a")
    assert first.interrupted is True


async def test_a_real_remark_after_a_barge_in_is_answered_not_resumed(tmp_path):
    session, bus, player, holder = smart_session(tmp_path, resume_events("पहले बताइए कितना खर्चा आएगा"), start_reply=two_sentence_reply(),
                                                  replies=[Reply([utt("rebuttal_price", "जवाब")])], player=FakePlayer(first=5, duration=0.05), tts=FakeTts(value=3000))
    session.barge_grace_s = 0.0
    record = await run_for(session, 1.2)
    assert holder["c"].heard == ["पहले बताइए कितना खर्चा आएगा"]
    assert [t.line_id for t in record.turns if t.speaker == "bot"] == ["pitch_a", "rebuttal_price"]  # pitch_b was dropped, not resumed later


async def test_the_old_behaviour_stays_in_normal_mode(tmp_path):
    session, bus, player, holder = smart_session(tmp_path, resume_events("हाँ जी"), mode="normal", start_reply=two_sentence_reply(),
                                                  replies=[Reply([utt("ask_meter", "meter?")], end_call=True)], player=FakePlayer(first=5, duration=0.05),
                                                  tts=FakeTts(value=3000))
    session.barge_grace_s = 0.0
    await run_for(session, 1.2)
    assert holder["c"].heard == ["हाँ जी"]


async def test_a_late_haan_does_not_resume_a_line_that_is_long_gone(tmp_path):
    session, bus, player, holder = smart_session(tmp_path, resume_events("हाँ जी", wait=0.4), start_reply=two_sentence_reply(),
                                                  replies=[Reply([utt("ask_meter", "meter?")], end_call=True)], player=FakePlayer(first=5, duration=0.05),
                                                  tts=FakeTts(value=3000))
    session.barge_grace_s, session.resume_window_s = 0.0, 0.2
    await run_for(session, 1.2)
    assert holder["c"].heard == ["हाँ जी"]


async def test_samvad_assist_turns_a_stage_valid_reading_into_an_interpretation_and_never_a_stop_or_a_language(tmp_path):
    from voice_agent.nlu.types import Intent

    def events(player):
        yield SpeechEnded()

    session, *_ = make_session(tmp_path, events)

    class Model:
        def __init__(self, label, confidence=0.9):
            self.label, self.confidence = label, confidence

        def timed_predict(self, text, context=None):
            return {"label": self.label, "confidence": self.confidence, "ms": 1.0, "model_version": "2.1.0"}

    from voice_agent.flow.record import CallRecord

    session.record = CallRecord("c", "Pankaj", 0.0)
    session.controller = session._default_controller(session.record)
    session.shadow = Model("price")
    out = session._samvad_assist("bahut mehenga hai", "bill")
    assert out.intent == Intent.OBJECTION and out.fields == {"objection_type": "price"}
    session.shadow = Model("annoyance")
    assert session._samvad_assist("phir wahi", "bill").intent == Intent.COMPLAINT
    for label in ("dnc", "wrong_person", "language", "question", "other"):
        session.shadow = Model(label)
        assert session._samvad_assist("kuch bhi", "identity") is None, label
    session.shadow = Model("price", 0.3)
    assert session._samvad_assist("bahut mehenga hai", "bill") is None  # under SAMVAD_INTENT_MIN
    session.shadow = None
    assert session._samvad_assist("bahut mehenga hai", "bill") is None  # no model, no reading


def test_utterances_of_one_turn_join_without_a_seam_but_the_pitch_is_untouched():
    pcm = np.concatenate([np.zeros(3000, np.int16), np.full(24000, 8000, np.int16), np.zeros(3000, np.int16)])
    s = CallSession.__new__(CallSession)
    s.player = SimpleNamespace(supports_lead_next=True)
    out, lead = s._joined(pcm, 24000, "price_1", first=True, more=True)
    assert len(out) < len(pcm) and lead == {"lead_next": 0.12}
    out, lead = s._joined(pcm, 24000, "price_2", first=False, more=False)
    assert len(out) < len(pcm) and lead == {}
    for kept in (pcm, ):
        assert s._joined(kept, 24000, "pitch_visit_2", first=False, more=True)[0] is kept
    assert s._joined(pcm, 24000, "price_1", first=True, more=False)[0] is pcm  # a lone line is left alone
    s.player = SimpleNamespace()  # a player without the option gets the audio as it is
    assert s._joined(pcm, 24000, "price_1", first=True, more=True) == (pcm, {})


async def test_a_customer_turn_records_which_listener_heard_it_and_the_time_from_speech_end_to_final(tmp_path):
    session, bus, player = natural_session(tmp_path, [unlocked("ack_1", "ask_meter", end_call=False)], FakeResponder())
    session.listener_info = {"requested": "suno", "used": "suno", "reason": None}
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.4)
    session.stop()
    rec = await asyncio.wait_for(task, 5)
    heard = [t for t in rec.turns if t.speaker == "customer"]
    assert heard and heard[0].listener == "suno" and isinstance(heard[0].stt_ms, int) and heard[0].stt_ms >= 0
    assert rec.listener == {"requested": "suno", "used": "suno", "reason": None}


async def test_first_sentence_audio_is_made_while_the_reply_is_still_written_and_reused(tmp_path):
    tts = FakeTts(value=1000)
    session, bus, player = natural_session(tmp_path, [unlocked("ack_1", "ask_meter", end_call=False)], FakeResponder(), tts=tts)
    sentence = "जी बिल्कुल, EMI के options उपलब्ध हैं।"

    class Writer:
        speed, on_first_sentence, last_meta = {"first_sentence"}, None, None

        async def write(self, moves, record, history=None, topic=None):
            if "first_sentence" in self.speed and self.on_first_sentence:
                self.on_first_sentence(sentence)  # the stream has its first sentence
            await asyncio.sleep(0.05)  # ... and the rest is still being written
            return sentence + " exact terms visit पर बताई जाएँगी।"

    session.writer = Writer()
    reply = unlocked("ack_1", "ask_meter")
    gen = await session._generate(reply)
    spoken = [c[0] for c in tts.calls]
    assert spoken.count(sentence) == 1 and gen["chunks"][0].strip() == sentence  # made once, early, and used as the first chunk
    assert session.writer.on_first_sentence is None
    tts.calls.clear()
    session.writer.speed = set()  # switch off: no early job, the first chunk is made after the text
    gen2 = await session._generate(reply)
    assert [c[0] for c in tts.calls][0].strip() == gen2["chunks"][0].strip()


async def test_a_low_confidence_suno_final_is_not_guessed_at_when_a_floor_is_set(tmp_path, monkeypatch):
    monkeypatch.setenv("SUNO_MIN_CONFIDENCE", "0.6")

    def events(player):
        yield SpeechEnded()
        yield Final("हाँ", {"mean": 0.41, "min": 0.1, "tokens": 2})

    session, bus, player, holder = make_session(tmp_path, events, replies=[unlocked("ack_1", "ask_meter", end_call=False)], controller_cls=NaturalController,
                                                lines=FakeLines(), tts=FakeTts(value=1000), player=FakePlayer(duration=0.02), timeout=5)
    session.listener_info = {"requested": "suno", "used": "suno", "reason": None}
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.4)
    session.stop()
    rec = await asyncio.wait_for(task, 5)
    heard = [t for t in rec.turns if t.speaker == "customer"]
    assert heard and heard[0].intent == "low_confidence" and heard[0].stt_confidence["mean"] == 0.41  # recorded, not handed to the controller
    assert not [t for t in rec.turns if t.speaker == "bot" and (t.line_id or "").startswith(("ack_", "gen:"))]  # no reply guessed from it


async def _suno_turn(tmp_path, monkeypatch, final, fallback=None, floor="0.6"):
    monkeypatch.setenv("SUNO_MIN_CONFIDENCE", floor)
    sent = []

    async def fake(settings, pcm, language="hi-IN", client=None):
        sent.append((len(pcm), language))
        if isinstance(fallback, Exception):
            raise fallback
        return fallback

    monkeypatch.setattr("voice_agent.speech.fallback.sarvam_turn_text", fake)

    def events(player):
        yield SpeechStarted()
        yield SpeechEnded()
        yield final

    session, bus, player, holder = make_session(tmp_path, events, replies=[unlocked("ack_1", "ask_meter", end_call=False)], controller_cls=NaturalController,
                                                lines=FakeLines(), tts=FakeTts(value=1000), player=FakePlayer(duration=0.02), timeout=5)
    session.listener_info = {"requested": "suno", "used": "suno", "reason": None}
    session._keep_audio, session._stt_billed = fallback is not None, False
    session._recent.append((time.perf_counter(), b"\0" * 6400))  # the audio of the turn (the real mic adds more)
    task = asyncio.create_task(session.run("Pankaj"))
    await asyncio.sleep(0.5)
    session.stop()
    rec = await asyncio.wait_for(task, 5)
    return rec, sent


async def test_a_distrusted_suno_turn_is_heard_by_sarvam_instead_of_asked_again(tmp_path, monkeypatch):
    rec, sent = await _suno_turn(tmp_path, monkeypatch, Final("हाँ", {"mean": 0.41, "min": 0.1, "tokens": 2}), fallback="बिल तीन हज़ार आता है")
    turn = next(t for t in rec.turns if t.speaker == "customer")
    assert turn.text == "बिल तीन हज़ार आता है" and turn.listener == "sarvam" and turn.intent != "low_confidence"
    assert turn.stt_fallback["reason"] == "low_confidence" and turn.stt_fallback["suno_text"] == "हाँ" and turn.stt_fallback["suno_confidence"]["mean"] == 0.41
    assert sent and sent[0][1] == "hi-IN" and sent[0][0] >= 6400


async def test_a_suno_answer_that_is_not_hindi_goes_to_sarvam_with_language_detection(tmp_path, monkeypatch):
    rec, sent = await _suno_turn(tmp_path, monkeypatch, Final("mi marathi bolto", {"mean": 0.95, "min": 0.9, "tokens": 12}), fallback="मी मराठी बोलतो")
    turn = next(t for t in rec.turns if t.speaker == "customer")
    assert turn.listener == "sarvam" and turn.stt_fallback["reason"] == "language" and sent[0][1] == "unknown"


async def test_when_the_sarvam_fallback_fails_a_low_confidence_turn_is_still_asked_again(tmp_path, monkeypatch):
    rec, sent = await _suno_turn(tmp_path, monkeypatch, Final("हाँ", {"mean": 0.41, "min": 0.1, "tokens": 2}), fallback=RuntimeError("sarvam down"))
    turn = next(t for t in rec.turns if t.speaker == "customer")
    assert sent and turn.intent == "low_confidence" and turn.listener == "suno" and turn.stt_fallback is None


async def test_a_confident_hindi_suno_turn_is_not_sent_to_sarvam_and_suno_calls_are_not_billed_for_listening(tmp_path, monkeypatch):
    rec, sent = await _suno_turn(tmp_path, monkeypatch, Final("बिल तीन हज़ार आता है", {"mean": 0.96, "min": 0.8, "tokens": 12}), fallback="should not be used")
    turn = next(t for t in rec.turns if t.speaker == "customer")
    assert sent == [] and turn.listener == "suno" and turn.stt_fallback is None
