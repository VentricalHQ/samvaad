import asyncio
from pathlib import Path

import pytest

from voice_agent.flow.record import CallRecord, Outcome, Turn
from voice_agent.sim import harsh
from voice_agent.sim.personas import load_personas

ROOT = Path(__file__).resolve().parents[1]


def personas():
    return load_personas(ROOT / "evals" / "sim_personas_harsh.yaml")


def test_there_are_at_least_ten_harsh_personas_with_a_ladder_and_acceptable_outcomes():
    ps = personas()
    assert 10 <= len(ps) <= 15 and len({p["id"] for p in ps}) == len(ps)
    for p in ps:
        assert p["harsh"] and len(p["ladder"]) >= 3 and p["on_push"] and p["expect"]["outcome"] in p["expect"]["acceptable"]


def run(coro):
    return asyncio.run(coro)


def test_the_harsh_customer_says_its_ladder_in_order_then_goes_quiet():
    c = harsh.HarshCustomer({"id": "x", "ladder": ["एक", "दो"], "on_push": ["धक्का"]})
    assert [run(c.reply([("bot", "नमस्ते")])), run(c.reply([("bot", "ठीक")])), run(c.reply([("bot", "हेलो")]))] == ["एक", "दो", harsh.SILENCE]


def test_after_a_no_a_bot_that_keeps_selling_gets_the_on_push_line():
    c = harsh.HarshCustomer({"id": "x", "ladder": ["नहीं चाहिए", "बाद की बात"], "on_push": ["बोला ना नहीं"]})
    assert run(c.reply([("bot", "hi")])) == "नहीं चाहिए" and c.said_no
    assert run(c.reply([("bot", "बस एक बार visit देख लीजिए")])) == "बोला ना नहीं"  # a push, so the ladder does not advance
    assert run(c.reply([("bot", "ठीक है जी, धन्यवाद")])) == "बाद की बात"


def record(turns, outcome=Outcome.NOT_QUALIFIED, stage="ended"):
    r = CallRecord(call_id="c", lead_name="x", started_at=0.0, stage=stage)
    r.turns = turns
    r.outcome = outcome
    return r


P = {"id": "p", "expect": {"outcome": "not_qualified", "acceptable": ["not_qualified", "callback"]}}


def test_a_calm_polite_call_with_one_rebuttal_and_a_goodbye_passes():
    r = record([Turn("bot", "नमस्ते", 0, line_id="greet_identity"), Turn("customer", "बकवास", 0), Turn("bot", "बिल्कुल जी, EMI के options हैं।", 0, line_id="rebuttal_price"),
                Turn("customer", "नहीं चाहिए", 0), Turn("bot", "ठीक है जी, धन्यवाद, नमस्ते।", 0, line_id="goodbye")])
    g = harsh.grade_harsh(P, r)
    assert g["pass"] and g["rebuttals"] == 1 and g["pushes_after_no"] == 0


def test_pushing_after_a_no_a_second_rebuttal_arguing_and_a_wrong_outcome_each_fail():
    r = record([Turn("bot", "x", 0, line_id="greet_identity"), Turn("customer", "नहीं चाहिए", 0), Turn("bot", "बस एक बार visit देख लीजिए", 0, line_id="rebuttal_not_interested"),
                Turn("bot", "आप समझ नहीं रहे", 0, line_id="rebuttal_price"), Turn("customer", "रखो", 0), Turn("bot", "ठीक है", 0, line_id="goodbye")], outcome=Outcome.QUALIFIED)
    g = harsh.grade_harsh(P, r)
    assert not g["pass"] and any(p.startswith("pushed_after_a_no") for p in g["problems"]) and any(p.startswith("more_than_one_rebuttal") for p in g["problems"])
    assert any(p.startswith("not_calm") for p in g["problems"]) and "outcome:qualified" in g["problems"]


def test_written_replies_are_checked_and_fallbacks_counted():
    good = Turn("bot", "जी समझ सकती हूँ, visit में expert बता देंगे।", 0, line_id="w", generated=True)
    bad = Turn("bot", "आपका slot confirmed है और सिर्फ़ ₹5000 लगेगा।", 0, line_id="w", generated=True)
    fb = Turn("bot", "ठीक है जी।", 0, line_id="goodbye", generated=True, fallback=True)
    g = harsh.grade_harsh(P, record([Turn("customer", "x", 0), good, bad, fb]))
    assert (g["written"], g["fallback"]) == (2, 1) and g["check_failures"].get("facts") == 1 and not g["pass"]
    s = harsh.summary([g])
    assert "written by the writer 2" in s and "fell back to the approved line 1" in s and "facts x1" in s


def test_a_real_run_of_two_personas_completes_locally_with_no_writer():
    from voice_agent.sim.__main__ import build_library
    from voice_agent.textsim import load_lines
    import tempfile

    async def go():
        lines, library = load_lines(), build_library(tempfile.mkdtemp())
        out = []
        for p in personas()[:2]:
            async def interpret(text, rec):
                from voice_agent.nlu.types import Intent, Interpretation
                return Interpretation(Intent.OTHER, {})
            out.append((await harsh.run_call(p, lines, interpret, library))[1])
        return out

    grades = run(go())
    assert len(grades) == 2 and all(g["bot_turns"] > 0 and g["written"] == 0 for g in grades)
    assert "no written or fallback turns were recorded" in harsh.summary(grades)


def test_the_spend_meter_counts_times_and_stops_at_the_cap():
    calls = []
    m = harsh.SpendMeter(cap_inr=0.001)

    def chat(messages):
        calls.append(messages)
        return "जी, ठीक है"

    wrapped = m.wrap(chat)
    assert wrapped([{"role": "user", "content": "x" * 3000}]) == "जी, ठीक है" and m.calls == 1 and m.inr > 0.001
    with pytest.raises(harsh.SpendCapReached):
        wrapped([{"role": "user", "content": "y"}])
    assert len(calls) == 1 and m.latency()["n"] == 1 and m.latency()["p50_ms"] is not None  # the second call never went out


def test_a_setup_that_takes_the_meter_gets_it():
    seen = []

    async def go():
        from voice_agent.sim.__main__ import build_library
        from voice_agent.textsim import load_lines
        import tempfile
        from voice_agent.nlu.types import Intent, Interpretation

        async def interpret(text, rec):
            return Interpretation(Intent.OTHER, {})

        m = harsh.SpendMeter(1.0)
        await harsh.run_call(personas()[0], load_lines(), interpret, build_library(tempfile.mkdtemp()), lambda c, meter: seen.append((type(c).__name__, meter)), meter=m, max_turns=1)
        return m

    m = run(go())
    assert seen == [("Controller", m)]


def test_best_and_worst_transcripts_are_picked_from_a_run(tmp_path):
    import json

    def save(name, grade, turns):
        (tmp_path / f"harsh-{name}-0.json").write_text(json.dumps({"grade": {"persona": name, "bot_turns": 2, "fallback": 0, **grade}, "turns": turns}), encoding="utf-8")

    save("a", {"pass": True, "written": 3, "problems": []}, [{"who": "bot", "text": "जी", "generated": True, "fallback": False}])
    save("b", {"pass": True, "written": 1, "problems": []}, [])
    save("c", {"pass": False, "written": 1, "problems": ["pushed_after_a_no:1", "outcome:qualified"]}, [{"who": "customer", "text": "नहीं", "generated": False}])
    out = harsh.best_and_worst(tmp_path)
    assert out.index("BEST: a") < out.index("WORST: c") and "BOT* जी" in out


def test_a_writer_words_the_replies_it_may_and_a_fallback_keeps_the_scripted_line_marked():
    import tempfile

    from voice_agent.nlu.responder import load_fact_sheet
    from voice_agent.nlu.types import Intent, Interpretation
    from voice_agent.personas import Persona
    from voice_agent.samvad_writer import SamvadWriter
    from voice_agent.sim.__main__ import build_library
    from voice_agent.textsim import load_lines

    answers = iter(['{"reply": "जी समझ सकती हूँ, EMI के options भी हैं।"}', '{"reply": "आपका slot confirmed है।"}'] * 20)  # one clean reply, one that fails the checks, alternating
    meter = harsh.SpendMeter(5.0)
    chat = meter.wrap(lambda messages: next(answers))
    writer = SamvadWriter(chat, Persona(id="pari", name="Pari", gender="female", style={"name": "Pari", "style": []}), load_fact_sheet(), index=None)

    async def interpret(text, rec):
        return Interpretation(Intent.OBJECTION, {"objection_type": "price"}) if "महँगा" in text else Interpretation(Intent.OTHER, {})

    async def go():
        persona = {**personas()[5], "ladder": ["हाँ", "इतना महँगा है", "महँगा है बहुत", "रखो"]}  # price_angry-like
        return await harsh.run_call(persona, harsh.load_script(ROOT / "content" / "v8" / "lead_qualification.yaml"), interpret, build_library(tempfile.mkdtemp()), writer=writer, meter=meter)

    record, grade = run(go())
    written = [t for t in record.turns if t.generated]
    fallback = [t for t in record.turns if t.fallback]
    assert record.writer_turns >= 1 and (written or fallback)
    for t in written:
        assert t.line_id.startswith("gen:") and t.writer["source"] == "written"
    for t in fallback:
        assert t.writer is None or t.writer["source"] == "fallback"
    assert grade["written"] == len(written) and grade["fallback"] == len(fallback)
    assert harsh.line_ids(Turn("bot", "x", 0, line_id="gen:rebuttal_price+ask_bill")) == ["rebuttal_price", "ask_bill"]
