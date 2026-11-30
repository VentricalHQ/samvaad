"""The simulated-customer harness: personas, the customer, the runner, the grading and the report."""
import json
from pathlib import Path

import pytest

from voice_agent.flow.record import CallRecord, Outcome, Turn
from voice_agent.sim import grade as G
from voice_agent.sim.customer import SILENCE, LLMCustomer, ScriptedCustomer, split_reply
from voice_agent.sim.personas import load_personas, required_fields
from voice_agent.sim.report import summary_md, write_run
from voice_agent.sim.runner import CallResult, Meter, cost_inr, run_persona

PERSONAS = Path(__file__).resolve().parents[1] / "evals" / "sim_personas.yaml"


# ---- personas

def test_the_shipped_personas_load_and_cover_the_planned_situations():
    ps = load_personas(PERSONAS)
    assert len(ps) == 16 and len({p["id"] for p in ps}) == 16
    assert {"talkative_happy", "terse_yes_no", "dont_know_roof", "hold_for_bill", "price_then_soften", "net_metering_and_subsidy_questions",
            "busy_callback_saturday_evening", "english_heavy", "irritated_by_questions", "society_flat", "wrong_person", "ask_family",
            "competitor", "monsoon_worry", "multi_answer", "noisy_confused"} == {p["id"] for p in ps}
    assert all(p["script"] and p["expect"]["outcome"] and p["name"] for p in ps)


def test_only_filters_by_id_and_a_bad_file_is_refused(tmp_path):
    assert [p["id"] for p in load_personas(PERSONAS, "competitor,ask_family")] == ["ask_family", "competitor"]
    with pytest.raises(ValueError, match="no persona"):
        load_personas(PERSONAS, "nope")
    bad = tmp_path / "p.yaml"
    bad.write_text("- {id: x, name: X}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing"):
        load_personas(bad)
    bad.write_text("- {id: x, name: X, expect: {outcome: qualified}}\n- {id: x, name: Y, expect: {outcome: qualified}}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        load_personas(bad)


def test_the_required_facts_default_to_the_profile_for_a_booking_and_to_nothing_otherwise():
    booking = {"expect": {"outcome": "qualified"}, "profile": {"bill_amount": 3000, "roof_type": "rcc", "secret": 1}}
    assert required_fields(booking) == {"bill_amount": 3000, "roof_type": "rcc"}
    assert required_fields({"expect": {"outcome": "callback"}, "profile": {"bill_amount": 3000}}) == {}
    assert required_fields({"expect": {"outcome": "qualified", "required": ["bill_amount"]}, "profile": {"bill_amount": 1, "roof_type": "rcc"}}) \
        == {"bill_amount": 1}


# ---- the customer

@pytest.mark.parametrize("text,expected", [("haan ji", ("say", "haan ji", 0)), ("<silence>", ("silence", "", 0)), ("", ("silence", "", 0)),
                                           ("<hold 30s> ek minute", ("hold", "ek minute", 30)), ("<hold 90s>", ("hold", "", 90))])
def test_replies_are_split_into_say_silence_and_hold(text, expected):
    assert split_reply(text) == expected


async def test_the_scripted_customer_says_its_lines_then_keeps_quiet():
    c = ScriptedCustomer(["a", "b"])
    assert [await c.reply([]), await c.reply([]), await c.reply([])] == ["a", "b", SILENCE]


async def test_the_llm_customer_sees_the_persona_and_only_the_spoken_lines_and_a_failure_is_a_silence():
    seen = []

    def chat(messages):
        seen.append(messages)
        return json.dumps({"reply": "haan boliye"})

    persona = {"name": "Meena", "city": "Nagpur", "goal": "wants solar", "profile": {"bill_amount": 2500}, "behaviours": ["says she does not know"]}
    c = LLMCustomer(chat, persona)
    assert await c.reply([("bot", "नमस्ते Meena जी"), ("customer", "haan")], note="30 seconds passed") == "haan boliye"
    system, user = seen[0][0]["content"], seen[0][1]["content"]
    assert "Meena" in system and "2500" in system and "does not know" in system and "Agent: नमस्ते Meena जी" in user and "You: haan" in user
    assert "30 seconds passed" in user and "expect" not in system
    assert await LLMCustomer(lambda m: "not json", persona).reply([]) == SILENCE

    def boom(m):
        raise RuntimeError("down")

    assert await LLMCustomer(boom, persona).reply([]) == SILENCE


# ---- the runner

class Lines:
    def line(self, line_id, mood="normal", **values):
        from voice_agent.flow.controller import Utterance

        if line_id in ("ack_bill", "ack_city", "summary_before_slots"):
            raise KeyError(line_id)
        return Utterance(line_id, line_id, "warm", None)


async def offline(text, record):
    from voice_agent.nlu.types import Intent, Interpretation

    return Interpretation(Intent.OTHER, {})


def persona(script, **kw):
    return {"id": "t", "name": "Pankaj", "expect": {"outcome": "qualified"}, "profile": {}, "script": script, **kw}


async def test_a_scripted_persona_runs_to_the_end_of_the_call():
    p = persona(["haan", "haan", "haan", "haan", "3000", "haan hai", "lanter 400 sqft", "independent house", "411038", "dopahar", "nahi"])
    r = await run_persona(p, ScriptedCustomer(p["script"]), Lines(), offline)
    assert r.ended and r.error is None and r.record.outcome == Outcome.QUALIFIED and r.customer_turns == 11 and r.llm_calls == 0
    assert r.stages[-1] == "ended" and r.record.call_id == "sim-t" and r.cost_inr == 0


async def test_a_silent_customer_is_reprompted_and_the_call_ends():
    r = await run_persona(persona([]), ScriptedCustomer([]), Lines(), offline)
    assert r.ended and r.record.sub_outcome == "No response" and [t.text for t in r.record.turns if t.speaker == "customer"][0] == "<silence>"


async def test_a_hold_is_simulated_with_the_ticks_of_its_length():
    script = ["haan"] * 4 + ["<hold 60s> ek minute bill nikalta hoon", "3000"]
    r = await run_persona(persona(script), ScriptedCustomer(script), Lines(), offline, max_turns=6)
    ids = [t.line_id for t in r.record.turns if t.speaker == "bot"]
    assert ids.count("hold_ok") == 1 and ids.count("hold_checkin") == 1 and ids.count("hold_continue_offer") == 1  # 25 s and 50 s, not 90 s
    assert r.record.hold is None and r.record.fields["bill_amount"] == 3000


async def test_a_long_hold_ends_in_a_callback_offer():
    script = ["haan"] * 4 + ["<hold 120s> ek minute"]
    r = await run_persona(persona(script), ScriptedCustomer(script), Lines(), offline, max_turns=5)
    assert "ask_callback_time" in [t.line_id for t in r.record.turns]


async def test_the_turn_limit_stops_a_call_that_does_not_end():
    r = await run_persona(persona([]), ScriptedCustomer(["hmm"] * 50), Lines(), offline, max_turns=7)
    assert r.customer_turns <= 7


async def test_a_crash_is_the_finding_not_the_end_of_the_run():
    async def boom(text, record):
        raise ValueError("interpreter exploded")

    class Scripted(ScriptedCustomer):
        async def reply(self, history, note=None):
            raise RuntimeError("customer exploded")

    r = await run_persona(persona([]), Scripted([]), Lines(), boom)
    assert r.error and "customer exploded" in r.error


async def test_llm_use_is_counted_and_priced_from_the_characters():
    class Counting:
        chars_in, chars_out = 0, 0

        async def __call__(self, text, record):
            from voice_agent.nlu.types import Intent, Interpretation

            Counting.chars_in += 3000
            Counting.chars_out += 100
            return Interpretation(Intent.OTHER, {})

    meter = Meter(lambda m: '{"reply": "haan"}')
    customer = LLMCustomer(meter, {"name": "A", "profile": {}})
    r = await run_persona(persona([]), customer, Lines(), Counting(), max_turns=3, customer_meter=meter)
    assert meter.calls == 3 and r.llm_calls >= 3 and r.cost_inr == pytest.approx(cost_inr(meter.chars_in + Counting.chars_in, meter.chars_out + Counting.chars_out))


# ---- the grading

def bot(line_id):
    return Turn("bot", line_id, 0.0, line_id=line_id)


def cust(text, intent="answer", detected=None):
    return Turn("customer", text, 0.0, intent=intent, detected=detected)


def result(turns, outcome=Outcome.QUALIFIED, fields=None, stages=None, sub="Meeting Scheduled"):
    rec = CallRecord("c", "P", 0.0, outcome=outcome, sub_outcome=sub, fields=fields or {}, turns=turns)
    return CallResult("t", rec, stages=stages or [], customer_turns=sum(1 for t in turns if t.speaker == "customer"), ended=True)


def test_an_ask_played_again_without_a_reason_is_a_repeat_and_with_a_reason_is_not():
    bad = result([bot("ask_bill"), cust("hmm", "other"), bot("ask_bill")]).record
    assert G.repeated_asks(bad) == ["ask_bill"]
    for intent in ("repeat", "question", "objection", "dont_know", "hold"):
        assert G.repeated_asks(result([bot("ask_bill"), cust("x", intent), bot("faq_x"), bot("ask_bill")]).record) == []


def test_a_stage_the_call_sits_in_for_more_than_three_turns_is_a_loop():
    assert G.loops(["bill", "bill", "bill", "meter"]) == [] and G.loops(["bill"] * 4 + ["meter"]) == ["bill"]
    assert G.loops(["close"] * 6 + ["ended"]) == []


def test_the_questionnaire_score_is_the_share_of_bare_asks_following_bare_asks():
    interview = result([bot("greet_identity"), cust("a"), bot("ask_bill"), cust("b"), bot("ask_meter"), cust("c"), bot("ask_roof_combo")]).record
    chatty = result([bot("greet_identity"), cust("a"), bot("ack_1"), bot("ask_bill"), cust("b"), bot("rebuttal_price"), bot("ask_meter"),
                     cust("c"), bot("ack_2"), bot("ask_roof_combo")]).record
    assert G.questionnaire_score(interview) == 1.0 and G.questionnaire_score(chatty) == 0.0
    assert G.questionnaire_score(result([bot("greet_identity")]).record) == 0.0


def test_objections_and_questions_are_handled_when_the_bot_played_a_rebuttal_or_an_answer():
    turns = [cust("mehenga", "objection", "price"), bot("rebuttal_price"), bot("ask_bill"), cust("net metering?", "question", "qa:net"),
             bot("qa_net_metering"), cust("warranty?", "question", "x"), bot("ask_meter"), cust("baarish", "objection", "monsoon"), bot("ask_bill")]
    h = G.handled(result(turns).record)
    assert (h["objections_raised"], h["objections_handled"], h["questions_raised"], h["questions_handled"]) == (2, 1, 2, 1)
    assert len(h["unhandled"]) == 2 and any("monsoon" in u for u in h["unhandled"])


def test_a_call_is_graded_on_outcome_required_fields_and_everything_above():
    p = {"id": "t", "name": "P", "expect": {"outcome": "qualified"}, "profile": {"bill_amount": 3000, "roof_type": "rcc", "pincode": "411038"}}
    good = G.grade_call(p, result([bot("ask_bill"), cust("3000")], fields={"bill_amount": 3000, "roof_type": "rcc", "pincode": "411038"}))
    assert good["outcome_ok"] and good["fields_missing"] == [] and good["fields_wrong"] == {} and good["turns_to_booking"] == 1
    bad = G.grade_call(p, result([bot("ask_bill"), cust("hmm", "other"), bot("ask_bill")], outcome=Outcome.CALLBACK, sub="x",
                                 fields={"bill_amount": 300}))
    assert not bad["outcome_ok"] and bad["fields_missing"] == ["roof_type", "pincode"] and bad["fields_wrong"] == {"bill_amount": {"expected": 3000, "got": 300}}
    assert bad["repeated_asks"] == ["ask_bill"] and bad["turns_to_booking"] is None and bad["severity"] > good["severity"] > -1


def test_a_sub_outcome_is_checked_when_the_persona_names_one():
    p = {"id": "t", "name": "P", "expect": {"outcome": "callback", "sub_outcome": "Call Back - Interested"}}
    assert G.grade_call(p, result([], outcome=Outcome.CALLBACK, sub="Call Back - Interested"))["outcome_ok"]
    assert not G.grade_call(p, result([], outcome=Outcome.CALLBACK, sub="No response"))["outcome_ok"]


# ---- the report

def grades():
    p = {"id": "a", "name": "A", "expect": {"outcome": "qualified"}}
    ok = G.grade_call({**p, "id": "fine"}, result([bot("ask_bill"), cust("3000")]))
    bad = G.grade_call({**p, "id": "broken"}, result([bot("ask_bill"), cust("x", "other"), bot("ask_bill")], outcome=Outcome.CALLBACK, sub="x"))
    return [ok, bad]


def test_the_summary_lists_the_worst_call_first_and_totals_the_run():
    out = summary_md(grades())
    assert out.index("broken") < out.index("fine") and "1/2 calls ended as expected" in out


def test_a_run_writes_a_transcript_per_call_the_grades_and_the_summary(tmp_path):
    gs = grades()
    ps = [{"id": "fine", "name": "A", "expect": {}}, {"id": "broken", "name": "B", "expect": {}}]
    rs = [result([bot("ask_bill"), cust("3000", "answer")]), result([bot("ask_bill"), cust("x", "other"), bot("ask_bill")])]
    out = write_run(tmp_path / "run", ps, rs, gs)
    assert json.loads((out / "grades.json").read_text(encoding="utf-8"))[1]["persona"] == "broken"
    md = (out / "transcripts" / "broken.md").read_text(encoding="utf-8")
    assert "**bot** `ask_bill`" in md and "repeated asks" in md and "MISMATCH" in md
    assert "broken" in (out / "summary.md").read_text(encoding="utf-8")


# ---- the whole thing, offline, on the shipped personas

async def test_every_shipped_persona_runs_offline_and_ends_as_expected(tmp_path):
    from voice_agent.sim.__main__ import run_all

    out = tmp_path / "out"
    gs = await run_all(load_personas(PERSONAS), live=False, out_dir=out)
    bad = [(g["persona"], g["outcome"], g["sub_outcome"], g["fields_missing"], g["fields_wrong"]) for g in gs if not g["outcome_ok"]]
    assert bad == [] and len(list((out / "transcripts").glob("*.md"))) == 16
    assert all(g["error"] is None and g["ended"] for g in gs) and all(g["llm_calls"] == 0 and g["cost_inr"] == 0 for g in gs)


def test_the_live_estimate_is_modest_and_grows_with_the_personas(capsys):
    from voice_agent.sim.__main__ import estimate_inr, main

    assert 1 < estimate_inr(16) < 10 and estimate_inr(32) == pytest.approx(2 * estimate_inr(16), abs=0.02)
    assert main(["--personas", str(PERSONAS), "--estimate"]) == 0 and "16 personas" in capsys.readouterr().out


def test_every_persona_also_gets_what_it_wants_from_script_v2_offline(tmp_path, capsys):
    from voice_agent.lines import content_file

    from voice_agent.sim.__main__ import main

    assert main(["--personas", str(PERSONAS), "--script", str(content_file("v2/lead_qualification.yaml")), "--out", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "16/16 calls ended as expected" in out
    turns = float(out.split("turns to booking: ")[1].split(" ")[0].rstrip(","))
    assert turns <= 11  # the target for a cooperative customer: 9-11 bot turns


def test_the_v2_script_for_a_1x_persona_drops_the_open_question_and_the_permission_and_answers_the_timeline_turn():
    from voice_agent.sim.__main__ import v2_script

    assert v2_script(["haan", "haan", "haan", "haan", "3000", "haan hai", "lanter", "400", "independent house", "411038", "dopahar", "nahi"]) == \
        ["haan", "haan", "3000", "haan hai", "lanter", "400", "independent house", "411038", "dekhte hain", "dopahar", "nahi"]


async def test_a_saved_call_is_replayed_against_a_script_with_the_customers_own_answers(tmp_path):
    from voice_agent.lines import LineLibrary, content_file, content_path
    from voice_agent.objections import ObjectionLibrary
    from voice_agent.sim import realcalls

    def turn(speaker, text, line_id=None):
        return {"speaker": speaker, "text": text, "line_id": line_id}

    record = {"call_id": "c", "lead_name": "Pankaj", "turns": [
        turn("bot", "x", "greet_identity"), turn("customer", "haan"), turn("bot", "x", "intro"), turn("customer", "haan"),
        turn("bot", "x", "ask_open"), turn("customer", "bill bahut aata hai isliye"), turn("bot", "x", "pitch_short"), turn("bot", "x", "ask_permission"),
        turn("customer", "haan"), turn("bot", "x", "ask_bill"), turn("customer", "3000")]}
    assert [f for f, _, _ in realcalls.original_answers(record)] == ["identity", "opening", "open", "permission", "bill"]
    bank = ObjectionLibrary(tmp_path / "bank")
    v1 = await realcalls.replay(record, LineLibrary.load(content_path(), "t", tmp_path), bank)
    v2 = await realcalls.replay(record, LineLibrary.load(content_file("v2/lead_qualification.yaml"), "t", tmp_path), bank)
    said = lambda r: [i for i, _ in r["bot"] if not i.startswith("ack_")]  # noqa: E731 (an acknowledgement turns up at random)
    assert said(v1)[:6] == ["greet_identity", "intro", "ask_open", "pitch_short", "ask_permission", "ask_bill"]
    assert said(v2)[:4] == ["greet_identity", "intro", "pitch_visit", "ask_bill"]  # the hook answer is the motive
    assert v2["fields"]["bill_amount"] == 3000 and v2["stopped"] is True  # the customer had nothing more to say
