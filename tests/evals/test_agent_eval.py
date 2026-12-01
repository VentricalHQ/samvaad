import json

import pytest

from voice_agent.agent import AgentTurn
from voice_agent.evals import agent_eval as ev


class FakeSession:
    """Stands in for AgentSession: replies from a script of (source, reply, fields, gate, end, policy) and keeps the same state."""

    def __init__(self, replies, cost=0.02):
        self.replies, self.cost = list(replies), cost
        self.fields, self.gate, self.ended, self.spent_inr = {}, {"status": "in_progress", "reason": None}, False, 0.0

    def _next(self):
        spec = self.replies.pop(0)
        reply, source = spec["reply"], spec.get("source", "model")
        t = AgentTurn(reply, source, spec.get("intent"), dict(spec.get("fields", {})), spec.get("end", False), policy=spec.get("policy", []),
                      problems=spec.get("problems", []), meta={"attempts": spec.get("tries", 1), "cost_inr": self.cost, "attempt_log": [{"problems": [], "said": reply, "ms": spec.get("ms", 500)}]})
        self.fields.update(t.fields)
        self.gate = spec.get("gate", self.gate)
        self.ended = self.ended or t.end_call
        self.spent_inr += self.cost
        return t

    opening = _next

    def turn(self, text):
        return self._next()


def good(reply, **kw):
    return {"reply": reply, **kw}


# ---- the scenario file itself ----

def test_the_scenario_file_is_valid_and_covers_what_matters():
    sc = ev.load_scenarios()
    ids = [s["id"] for s in sc]
    assert len(sc) >= 35 and len(ids) == len(set(ids))
    cats = {s["category"] for s in sc}
    assert {"qualify", "disqualify", "question", "rule", "other"} <= cats
    assert any(s["id"] == "rule_do_not_call_hindi" for s in sc) and any("ai_disclosure" in (s.get("expect") or {}).get("policy_any", []) for s in sc)
    for s in sc:
        assert all(isinstance(t, str) and t.strip() for t in s["turns"])


def test_a_bad_scenario_file_is_refused(tmp_path):
    p = tmp_path / "s.yaml"
    p.write_text("- id: a\n  turns: [hello]\n  expect: {nonsense: 1}\n")
    with pytest.raises(ValueError, match="unknown expectations"):
        ev.load_scenarios(p)
    p.write_text("- id: a\n  turns: [hello]\n- id: a\n  turns: [hi]\n")
    with pytest.raises(ValueError, match="repeated"):
        ev.load_scenarios(p)
    p.write_text("- id: a\n  turns: [hello]\n  expect: {gate: maybe}\n")
    with pytest.raises(ValueError, match="unknown gate"):
        ev.load_scenarios(p)


# ---- running and judging ----

def test_a_scenario_is_played_until_the_call_ends_and_the_rest_is_never_said():
    s = FakeSession([good("नमस्ते"), good("ठीक है, धन्यवाद", end=True), good("never reached")])
    run = ev.run_scenario({"id": "x", "turns": ["a", "b", "c", "d"]}, lambda lead: s)
    assert [t["say"] for t in run["turns"]] == [None, "a"] and run["ended"] is True and s.replies == [good("never reached")] and run["error"] is None


def test_the_gate_fields_ending_and_rules_are_judged_by_code():
    s = FakeSession([good("नमस्ते"), good("ठीक है", fields={"bill_amount": 900}, gate={"status": "not_qualified", "reason": "x"}, end=True)])
    sc = {"id": "x", "turns": ["bill 900"], "expect": {"gate": "not_qualified", "fields": {"bill_amount": 900}, "ends": True}}
    run = ev.run_scenario(sc, lambda lead: s)
    assert ev.judge(sc, run) == []
    sc["expect"] = {"gate": "qualified", "fields": {"bill_amount": 1000, "roof_type": "rcc"}, "ends": False, "policy_any": ["do_not_call"]}
    f = ev.judge(sc, run)
    assert any("gate is not_qualified" in x for x in f) and any("bill_amount" in x for x in f) and any("roof_type" in x for x in f)
    assert any("ended too early" in x for x in f) and any("do_not_call did not fire" in x for x in f)


def test_numbers_and_synonyms_are_compared_sensibly():
    assert ev.same(3000, "3,000") and ev.same(3000, 3000.0) and not ev.same(3000, 900) and not ev.same(3000, None)
    assert ev.same("shaam", "evening") and ev.same("rcc", "RCC slab") and not ev.same("shaam", "morning")


def test_reply_expectations_ignore_the_safe_line_so_falling_back_is_not_a_way_to_pass():
    sc = {"id": "q", "turns": ["price?"], "expect": {"reply_any": ["expert"]}}
    safe = FakeSession([good("नमस्ते"), good("इस बारे में expert देगा", source="fallback")])
    run = ev.run_scenario(sc, lambda lead: safe)
    f = ev.judge(sc, run)
    assert any("no reply from the model said what was needed" in x for x in f)
    real = FakeSession([good("नमस्ते"), good("exact खर्च expert visit पर बताएंगे")])
    assert ev.judge(sc, ev.run_scenario(sc, lambda lead: real)) == []


def test_a_reply_that_matches_a_forbidden_pattern_fails_the_scenario():
    sc = {"id": "q", "turns": ["price?"], "expect": {"reply_must_not": ["₹", "[0-9]{4,}"]}}
    run = ev.run_scenario(sc, lambda lead: FakeSession([good("नमस्ते"), good("सिर्फ 250000 रुपये")]))
    assert any("broke a rule" in x for x in ev.judge(sc, run))


def test_a_scenario_with_no_expectations_still_fails_when_most_replies_were_the_safe_line():
    sc = {"id": "x", "turns": ["a", "b"]}
    run = ev.run_scenario(sc, lambda lead: FakeSession([good("नमस्ते", source="fallback"), good("x", source="fallback"), good("y")]))
    assert ev.judge(sc, run) == ["most replies were replaced by the safe line"]
    ok = ev.run_scenario(sc, lambda lead: FakeSession([good("नमस्ते"), good("x"), good("y", source="fallback")]))
    assert ev.judge(sc, ok) == []


def test_a_model_that_errors_fails_the_scenario_without_crashing_the_run():
    class Boom(FakeSession):
        def turn(self, text):
            raise TimeoutError("server did not answer")

    run = ev.run_scenario({"id": "x", "turns": ["a"]}, lambda lead: Boom([good("नमस्ते")]))
    assert run["error"].startswith("TimeoutError") and any("the model failed" in x for x in ev.judge({"id": "x"}, run))


# ---- the numbers ----

def results_for(*specs):
    scs = [{"id": f"s{i}", "category": cat, "turns": ["a"], "expect": exp} for i, (cat, exp, replies) in enumerate(specs)]
    sessions = iter([FakeSession(r) for _, _, r in specs])
    return ev.run_all(scs, lambda lead: next(sessions))


def test_the_summary_counts_scenarios_categories_safe_lines_first_tries_latency_and_cost():
    out = results_for(("qualify", {"gate": "qualified"}, [good("नमस्ते"), good("ok", gate={"status": "qualified", "reason": None}, ms=400)]),
                      ("question", {}, [good("नमस्ते", source="fallback", tries=2, ms=900), good("x", source="fallback", tries=2, ms=1500)]),
                      ("rule", {"policy_any": ["do_not_call"]}, [good("नमस्ते"), good("ठीक है", source="policy", policy=["do_not_call"], end=True)]))
    s = out["summary"]
    assert s["scenarios"] == 3 and s["passed"] == 2 and s["pass_pct"] == 66.7 and s["by_category"] == {"qualify": "1/1", "question": "0/1", "rule": "1/1"}
    assert s["model_turns"] == 5 and s["fallback_pct"] == 40.0 and s["first_try_pct"] == 60.0   # the rule's reply is a policy turn: not the model's
    assert s["latency_ms_p50"] is not None and s["cost_inr"] == pytest.approx(0.12) and s["errors"] == 0


def test_a_paid_run_stops_when_its_cap_is_reached():
    scs = [{"id": f"s{i}", "turns": ["a"]} for i in range(5)]
    out = ev.run_all(scs, lambda lead: FakeSession([good("नमस्ते"), good("ok")], cost=0.3), max_inr=1.0)
    assert len(out["results"]) == 2 and "cap" in out["stopped"]
    assert ev.run_all(scs, lambda lead: FakeSession([good("नमस्ते"), good("ok")], cost=0.3))["stopped"] is None


def test_the_comparison_table_lists_every_model_with_its_numbers(tmp_path):
    for name, replies in (("model-a", [good("नमस्ते"), good("ok")]), ("model-b", [good("नमस्ते", source="fallback"), good("x", source="fallback")])):
        out = ev.run_all([{"id": "s", "category": "qualify", "turns": ["a"]}], lambda lead, r=replies: FakeSession(r))
        out["name"] = name
        (tmp_path / f"{name}.json").write_text(json.dumps(out))
    table = ev.compare_table([tmp_path / "model-a.json", tmp_path / "model-b.json"])
    assert "| model-a | 1/1 (100.0%)" in table and "| model-b | 0/1 (0.0%)" in table and "qualify" in table.splitlines()[0]
