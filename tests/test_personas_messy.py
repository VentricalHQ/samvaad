"""Messy-Hinglish battery. Live only: these answers are written so the parsers cannot solve them,
so the run proves the real interpreter is reached and working (errors == 0, enough LLM calls)."""
from pathlib import Path

import pytest
import yaml

from voice_agent.textsim import load_lines, run_script

SCRIPTS = sorted((Path(__file__).parent / "personas_messy").glob("*.yaml"))


def load(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


class Counting:
    """Counts how many times the interpreter was actually consulted."""

    def __init__(self, inner):
        self.inner, self.calls = inner, 0

    async def __call__(self, text, record):
        self.calls += 1
        return await self.inner(text, record)


def test_messy_scripts_are_well_formed():
    assert len(SCRIPTS) >= 8
    for path in SCRIPTS:
        s = load(path)
        assert s["name"] and s["lines"] and s["min_llm_calls"] >= 1, path.name
        assert s["expect"]["outcome"], path.name


@pytest.mark.live
@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: p.stem)
async def test_messy_persona_live(path):
    from voice_agent.config import load_settings
    from voice_agent.nlu.interpreter import Interpreter, sarvam_chat

    script = load(path)
    lines = load_lines()
    interpreter = Interpreter(sarvam_chat(load_settings()), lines.faq_index())
    counted = Counting(interpreter)
    record, used = await run_script(script["name"], script["lines"], lines, counted)

    transcript = "\n".join(f"  {t.speaker}: {t.line_id or ''} {t.text[:70]}" for t in record.turns)
    ctx = f"\nstage={record.stage} outcome={record.outcome} sub={record.sub_outcome} fields={record.fields}\n{transcript}"
    assert interpreter.errors == 0, "interpreter failed silently (API error, timeout or invalid reply)" + ctx
    assert counted.calls >= script["min_llm_calls"], f"only {counted.calls} LLM calls: parsers solved it" + ctx
    expect = script["expect"]
    assert record.stage == "ended", "call did not end" + ctx
    assert record.outcome.value == expect["outcome"], ctx
    if "sub_outcome" in expect:
        assert record.sub_outcome == expect["sub_outcome"], ctx
    for key, value in expect.get("fields", {}).items():
        assert record.fields.get(key) == value, f"{key}: {record.fields.get(key)!r} != {value!r}" + ctx
    spoken = {t.line_id for t in record.turns if t.speaker == "bot"}
    for line_id in expect.get("bot_lines", []):
        assert line_id in spoken, f"bot never said {line_id}" + ctx
