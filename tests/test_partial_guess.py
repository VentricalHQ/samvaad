"""TECH-91: the next line is guessed on the STT partials (experimental speed), prepared, and never spoken unless the controller says it too."""
import asyncio
import time
from types import SimpleNamespace

import pytest

from voice_agent.partial_guess import Guess, PartialGuesser


def make(guess_fn, prewarm=None, debounce=0.02):
    prepared = []

    async def default_prewarm(g):
        await asyncio.sleep(0.01)
        prepared.append(g.line_id)

    return PartialGuesser(guess_fn, prewarm or default_prewarm, debounce_s=debounce), prepared


def guess_of(label="price", line="ask_bill", kind="live"):
    return lambda text: Guess(label=label, line_id=line, kind=kind, partial=text)


async def settle(seconds=0.15):
    await asyncio.sleep(seconds)


async def test_a_guess_is_made_on_a_partial_after_the_debounce_and_prepared():
    g, prepared = make(guess_of())
    g.on_partial("ye kitne ka")
    assert g.current is None  # not before the debounce
    await settle()
    assert g.current.line_id == "ask_bill" and prepared == ["ask_bill"] and g.current.prewarm_ms is not None


async def test_a_burst_of_partials_makes_one_guess_from_the_latest_one():
    seen = []

    def fn(text):
        seen.append(text)
        return Guess("price", "ask_bill", "live", text)

    g, _ = make(fn, debounce=0.05)
    for text in ("ye", "ye kitne", "ye kitne ka hoga", "ye kitne ka hoga ji"):
        g.on_partial(text)
        await asyncio.sleep(0.01)
    await settle(0.3)
    assert seen == ["ye kitne ka hoga ji"] and g.partials == 3  # ("ye" is too short to count)


async def test_a_right_guess_is_a_hit_and_reports_the_work_it_saved():
    g, _ = make(guess_of())
    g.on_partial("ye kitne ka hoga")
    await settle()
    out = g.settle("price", "ask_bill")
    assert out["guess_hit"] is True
    assert out["ms_saved"] >= 0 and out["kind"] == "live" and out["actual_line_id"] == "ask_bill"
    assert g.current is None  # reset for the next turn


async def test_a_wrong_line_or_label_is_a_miss_and_saves_nothing():
    for label, line in (("trust", "ask_bill"), ("price", "ask_roof")):
        g, _ = make(guess_of())
        g.on_partial("ye kitne ka hoga")
        await settle()
        out = g.settle(label, line)
        assert out["guess_hit"] is False and out["ms_saved"] == 0 and out["label"] == "price" and out["actual_label"] == label


async def test_no_guess_means_nothing_is_recorded():
    g, _ = make(lambda t: None)
    g.on_partial("ye kitne ka hoga")
    await settle()
    assert g.settle("price", "ask_bill") is None


async def test_a_changed_guess_replaces_the_old_one_and_stops_preparing_it():
    started, finished = [], []
    answers = iter([("price", "ask_bill"), ("trust", "ask_roof")])

    async def slow(g):
        started.append(g.line_id)
        await asyncio.sleep(0.2)
        finished.append(g.line_id)

    g, _ = make(lambda t: Guess(*next(answers), "live", t), prewarm=slow)
    g.on_partial("pehla partial")
    await settle(0.1)
    g.on_partial("pehla partial aur bhi")
    await settle(0.4)
    assert started == ["ask_bill", "ask_roof"] and finished == ["ask_roof"] and g.current.line_id == "ask_roof"


async def test_a_guess_that_finishes_after_a_newer_partial_is_dropped():
    def fn(text):
        time.sleep(0.1)  # a slow guess
        return Guess("price", "ask_bill", "live", text)

    g, prepared = make(fn, debounce=0.01)
    g.on_partial("pehla partial")
    await asyncio.sleep(0.05)
    g.on_partial("doosra partial hai")
    await settle(0.5)
    assert g.current.partial == "doosra partial hai" and prepared == ["ask_bill"]


async def test_a_new_turn_forgets_the_old_guess():
    g, _ = make(guess_of())
    g.on_partial("ye kitne ka hoga")
    await settle()
    g.start_turn()
    assert g.current is None and g.settle("price", "ask_bill") is None


async def test_a_failing_guess_or_prewarm_never_raises():
    def boom(text):
        raise RuntimeError("model fell over")

    g, _ = make(boom)
    g.on_partial("ye kitne ka hoga")
    await settle()
    assert g.current is None

    async def bad_prewarm(guess):
        raise RuntimeError("tts down")

    g2, _ = make(guess_of(), prewarm=bad_prewarm)
    g2.on_partial("ye kitne ka hoga")
    await settle()
    out = g2.settle("price", "ask_bill")
    assert out["guess_hit"] is True and out["prewarm_ms"] is None  # (the guess stands; there is just no preparation to credit)


# ---- in the session ----------------------------------------------------------------------------------------------------

def fake_session(lines, tts_calls, candidates=("ask_bill", "ask_roof_combo")):
    from voice_agent.session import CallSession

    s = SimpleNamespace()
    s.record = SimpleNamespace(turns=[SimpleNamespace(speaker="bot", line_id="ask_permission", candidates=list(candidates)), ], lead_name="Pankaj", fields={})
    s.settings = SimpleNamespace(agent_name="Pari")
    s.lines, s.controller = lines, SimpleNamespace(decide_threshold=0.7)
    s.shadow, s.chooser, s._speculative_chars, s._preloaded, s._guess_chars = object(), object(), 0, {}, 0
    s.writer = None
    s._shadow_context = lambda: {"summary": ""}
    s._OBJECTION_LABELS = CallSession._OBJECTION_LABELS

    async def synth(text, tone):
        tts_calls.append(text)

    s.tts = SimpleNamespace(synth_async=synth)
    return s


class FakeLines:
    def __init__(self, recorded=()):
        self.recorded = set(recorded)

    def peek(self, line_id, mood="normal", **values):
        return SimpleNamespace(line_id=line_id, text=f"text of {line_id}", tone="warm", audio_path=(f"/x/{line_id}.wav" if line_id in self.recorded else None))


def run_guess(monkeypatch, s, label="price", pick="ask_bill"):
    from voice_agent import session as session_mod
    from voice_agent.train import samvad

    monkeypatch.setattr(session_mod, "shadow_predict", lambda model, text, ctx: {"label": label})
    monkeypatch.setattr(session_mod, "chooser_script_table", lambda controller: 9)
    seen = {}

    def decide(chooser, candidates, info, threshold, table, margin):
        seen["candidates"], seen["prev"] = list(candidates), info["prev_line"]
        return {"id": pick}

    monkeypatch.setattr(samvad, "decide", decide)
    return session_mod.CallSession._make_guess(s, "ye kitne ka hoga"), seen


def test_the_guess_ranks_the_pending_lines_not_the_one_just_said(monkeypatch):
    s = fake_session(FakeLines(), [])
    guess, seen = run_guess(monkeypatch, s)
    assert seen["candidates"] == ["ask_bill", "ask_roof_combo"] and seen["prev"] == "ask_permission" and guess.label == "price" and guess.line_id == "ask_bill"
    assert guess.kind == "live"
    assert run_guess(monkeypatch, fake_session(FakeLines(recorded=["ask_bill"]), []))[0].kind == "recorded"


def test_no_label_or_no_pending_lines_means_no_guess(monkeypatch):
    assert run_guess(monkeypatch, fake_session(FakeLines(), []), label=None)[0] is None
    assert run_guess(monkeypatch, fake_session(FakeLines(), [], candidates=("ask_permission",)))[0] is None


async def test_a_live_line_is_synthesised_ahead_and_a_recorded_one_is_read_ahead(monkeypatch, tmp_path):
    import wave

    from voice_agent import session as session_mod

    calls = []
    s = fake_session(FakeLines(), calls)
    guess, _ = run_guess(monkeypatch, s)
    await session_mod.CallSession._prewarm_guess(s, guess)
    assert calls == ["text of ask_bill"] and s._speculative_chars == len("text of ask_bill")  # (the synthesis lands in the TTS cache the real turn reads)

    wav = tmp_path / "line.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000), w.writeframes(b"\x01\x00" * 40)
    guess.utt, guess.kind = SimpleNamespace(audio_path=wav, text="t", tone="warm"), "recorded"
    await session_mod.CallSession._prewarm_guess(s, guess)
    assert str(wav) in s._preloaded and len(s._preloaded[str(wav)][0]) == 40


async def test_the_session_writes_the_outcome_on_the_customer_turn_and_the_flag_is_off_by_default(monkeypatch):
    from voice_agent import session as session_mod

    g = PartialGuesser(lambda t: Guess("price", "ask_bill", "live", t), lambda guess: asyncio.sleep(0), debounce_s=0.01)
    g.on_partial("ye kitne ka hoga")
    await settle(0.1)
    turn = SimpleNamespace(intent="objection", detected="price", guess=None)
    s = SimpleNamespace(partial_guesser=g, record=SimpleNamespace(turns=[turn]), _publish_turn=lambda i: None)
    monkeypatch.setattr("voice_agent.train.shadow.live_label", lambda intent, detected: "price")
    reply = SimpleNamespace(utterances=[SimpleNamespace(line_id="ack_ok"), SimpleNamespace(line_id="ask_bill")])
    session_mod.CallSession._settle_guess(s, 0, reply)
    assert turn.guess["guess_hit"] is True and turn.guess["line_id"] == "ask_bill"
    assert session_mod.CallSession.partial_guesser is None  # off unless enable_partial_guess() is called
    no_models = SimpleNamespace(shadow=None, chooser=None, partial_guesser=None)
    session_mod.CallSession.enable_partial_guess(no_models)
    assert no_models.partial_guesser is None  # without the intent model and the chooser it stays off


def test_the_turn_record_keeps_the_guess():
    from voice_agent.flow.record import CallRecord, Turn

    rec = CallRecord(call_id="c", lead_name="x", started_at=1.0)
    rec.turns.append(Turn("customer", "ye kitne ka", 1.0))
    rec.turns[0].guess = {"guess_hit": True, "ms_saved": 310}
    assert CallRecord.from_dict(rec.to_dict()).turns[0].guess == {"guess_hit": True, "ms_saved": 310}


async def test_the_cost_of_missed_guesses_is_counted_apart_and_a_hit_is_not_paid_twice():
    from voice_agent import session as session_mod

    s = SimpleNamespace(partial_guesser=None, record=SimpleNamespace(turns=[SimpleNamespace(intent="objection", detected="price", guess=None)]), _publish_turn=lambda i: None,
                        _guess_chars=0, _guess_hit_chars=0, _live_tts_chars=0, _speculative_chars=0, _preloaded={}, writer=None, tts=None)

    async def synth(text, tone):
        pass

    s.tts = SimpleNamespace(synth_async=synth)
    s._OBJECTION_LABELS = session_mod.CallSession._OBJECTION_LABELS
    for line, chars in (("ask_bill", 20), ("ask_roof", 30)):  # two guesses are synthesised; the second is the one that comes true
        guess = Guess("price", line, "live", "x")
        guess.utt = SimpleNamespace(audio_path=None, text="a" * chars, tone="warm")
        await session_mod.CallSession._prewarm_guess(s, guess)
    assert s._guess_chars == 50 and s._speculative_chars == 50
    g = PartialGuesser(lambda t: None, lambda x: asyncio.sleep(0))
    g.current, g.partials = guess, 3
    s.partial_guesser = g
    s._live_tts_chars = 30  # (the real turn then counted the line it spoke)
    monkey = SimpleNamespace(live_label=lambda i, d: "price")
    import voice_agent.train.shadow as shadow_mod

    original, shadow_mod.live_label = shadow_mod.live_label, monkey.live_label
    try:
        session_mod.CallSession._settle_guess(s, 0, SimpleNamespace(utterances=[SimpleNamespace(line_id="ask_roof")]))
    finally:
        shadow_mod.live_label = original
    assert s._guess_hit_chars == 30 and s._live_tts_chars == 0  # paid once, as speculative characters
    assert s._guess_chars - s._guess_hit_chars == 20  # the missed guess's characters: the money spent for nothing


def test_the_record_carries_the_speculative_cost():
    from voice_agent.flow.record import CallRecord

    rec = CallRecord(call_id="c", lead_name="x", started_at=1.0)
    rec.speculative = {"chars": 50, "cost_inr": 0.1, "guess_chars": 50, "guess_cost_inr": 0.1, "wasted_guess_chars": 20, "wasted_guess_cost_inr": 0.04}
    assert CallRecord.from_dict(rec.to_dict()).speculative["wasted_guess_cost_inr"] == 0.04
