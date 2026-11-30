"""From Ashwin's call 20261126-162201-8ed1: ask_open was asked again after "कुछ नहीं।" and the call closed as Not Interested at 35 s.
The open question is asked exactly once per call; "कुछ नहीं" is no specific thoughts, never a refusal; no recording note."""
import random
from pathlib import Path

import pytest
import yaml

from voice_agent.flow.controller import Controller, Utterance
from voice_agent.flow.record import CallRecord
from voice_agent.nlu.types import Intent, Interpretation
from voice_agent.textsim import load_lines, offline_interpret, run_script

PERSONAS = sorted((Path(__file__).parent.parent / "personas").glob("*.yaml"))
TO_OPEN = ["haan", "haan"]


class Lines:
    def __init__(self):
        self.moods = {}

    def line(self, line_id, mood="normal", **values):
        if line_id in ("ack_bill", "ack_city", "summary_before_slots"):
            raise KeyError(line_id)
        self.moods.setdefault(line_id, []).append(mood)
        return Utterance(line_id, line_id, "warm", None)


def make():
    async def interpret(text, record):
        return Interpretation(Intent.OTHER, {}, source="llm")

    rec = CallRecord(call_id="c1", lead_name="Pankaj", started_at=0.0)
    lines = Lines()
    return Controller(rec, lines, interpret, rng=random.Random(1), ack_rate=0.0), rec, lines


async def at(*texts):
    c, rec, lines = make()
    c.start()
    r = None
    for t in texts:
        r = await c.on_customer(t)
    return c, rec, lines, r


def ids(r):
    return [u.line_id for u in r.utterances]


@pytest.mark.parametrize("text", ["कुछ नहीं।", "kuch nahi", "nothing specific", "पता नहीं", "कुछ खास नहीं"])
async def test_nothing_specific_at_the_open_question_goes_on_to_the_pitch(text):
    c, rec, lines, r = await at(*TO_OPEN, text)
    assert ids(r) == ["open_nothing_bridge", "pitch_short", "ask_permission"]
    assert rec.outcome is None and "ask_open" in lines.moods and len(lines.moods["ask_open"]) == 1


@pytest.mark.parametrize("text", ["नहीं चाहिए", "interested नहीं हूँ", "not interested"])
async def test_an_explicit_refusal_at_the_open_question_is_still_a_refusal(text):
    c, rec, lines, r = await at(*TO_OPEN, text)
    assert ids(r)[0] == "rebuttal_not_interested" and "open_nothing_bridge" not in ids(r) and "ask_open" not in ids(r)
    r = await c.on_customer(text)  # said again: not rebutted again, the callback is offered once
    assert ids(r) == ["ask_callback_time"] and not r.end_call
    r = await c.on_customer("नहीं, रखो")  # refused again: the decision is accepted
    assert r.end_call and rec.sub_outcome == "Not Interested"


async def test_an_objection_rebuttal_at_the_open_question_moves_to_the_pitch_never_asks_it_again():
    c, rec, lines, r = await at(*TO_OPEN, "solar bahut mehenga hota hai")
    assert "ask_open" not in ids(r) and ids(r)[-2:] == ["pitch_short", "ask_permission"]
    assert len(lines.moods["ask_open"]) == 1


async def test_silence_at_the_open_question_does_not_ask_it_again():
    c, rec, lines, r = await at(*TO_OPEN)
    r = c._on_silence()
    assert "ask_open" not in ids(r) and len(lines.moods["ask_open"]) == 1


async def test_junk_never_makes_the_open_question_come_back():
    junk = ["blah blah blah", "hmm", "पता नहीं", "कुछ नहीं।", "kya?", "ek aur baat", "haan", "solar mehenga hai", "3000", "ruko"]
    for seed in range(20):
        rnd = random.Random(seed)
        c, rec, lines, r = await at(*TO_OPEN)
        for _ in range(14):
            if r.end_call:
                break
            r = c._on_silence() if rnd.random() < 0.15 else await c.on_customer(rnd.choice(junk))
        assert len(lines.moods.get("ask_open", [])) <= 1, seed


async def test_the_recording_note_is_never_said():
    c, rec, lines, r = await at(*TO_OPEN, "haan", "haan", "3000")
    assert "recording_note" not in lines.moods


@pytest.mark.parametrize("path", PERSONAS, ids=lambda p: p.stem)
async def test_ask_open_is_said_at_most_once_in_every_persona_and_there_is_no_recording_note(path):
    persona = yaml.safe_load(path.read_text(encoding="utf-8"))
    record, _ = await run_script(persona["name"], persona["lines"], load_lines(), offline_interpret)
    said = [t.line_id for t in record.turns if t.speaker == "bot"]
    assert said.count("ask_open") <= 1 and "recording_note" not in said
