import json
from pathlib import Path

import pytest

from voice_agent.evals.run import (
    Case, check_expectations, format_table, load_cases, run_eval, solve_offline, summarize, write_results,
)
from voice_agent.flow.controller import STAGES
from voice_agent.nlu.types import Intent, Interpretation, Sentiment

CASES_FILE = Path(__file__).resolve().parents[2] / "evals" / "utterances.jsonl"


def case(id="c", stage="bill", text="x", **expect):
    return Case(id=id, stage=stage, text=text, expect=expect, collected={})


def interp(intent=Intent.ANSWER, fields=None, faq_id=None, sentiment=Sentiment.NEUTRAL, source="llm"):
    return Interpretation(intent, fields or {}, sentiment, faq_id, None, source)


# ---------------------------------------------------------------- the seed file

def test_seed_file_is_well_formed():
    cases = load_cases(CASES_FILE)
    assert len(cases) >= 40
    assert len({c.id for c in cases}) == len(cases), "duplicate ids"
    allowed = {"intent", "fields", "no_fields", "forbid", "faq_id", "sentiment"}
    for c in cases:
        assert c.stage in STAGES + ["bill_over_1500", "confirm", "preferred_day"], c.id
        assert c.text.strip() and c.expect and set(c.expect) <= allowed, c.id


def test_every_case_the_parsers_solve_passes():
    """The offline parsers may leave a case for the LLM, but when they do answer, they must answer correctly."""
    wrong = []
    for c in load_cases(CASES_FILE):
        got = solve_offline(c)
        if got is not None:
            failures, _, _ = check_expectations(c.expect, got)
            if failures:
                wrong.append((c.id, failures))
    assert not wrong, wrong


def test_seed_file_has_both_parser_and_llm_cases_and_ashwins_first_call():
    cases = {c.id: c for c in load_cases(CASES_FILE)}
    solved = [i for i, c in cases.items() if solve_offline(c) is not None]
    assert 10 <= len(solved) < len(cases)
    assert cases["first_call_namaste_opening"].text == "नमस्ते"
    assert solve_offline(cases["first_call_namaste_opening"]).fields == {"consent": True}


# ---------------------------------------------------------------- checking one case

def test_intent_may_be_a_list_of_acceptable_answers():
    c = case(intent=["busy", "callback"])
    assert check_expectations(c.expect, interp(Intent.BUSY))[0] == []
    assert check_expectations(c.expect, interp(Intent.CALLBACK))[0] == []
    assert check_expectations(c.expect, interp(Intent.ANSWER))[0]


def test_fields_scalar_list_and_wildcard():
    exp = {"fields": {"bill_amount": 3000, "meter_status": ["self", "family"], "timeline": "*"}}
    ok = interp(fields={"bill_amount": 3000, "meter_status": "family", "timeline": "is mahine"})
    assert check_expectations(exp, ok) == ([], 3, 3)
    bad = interp(fields={"bill_amount": 3500, "meter_status": "none", "timeline": ""})
    failures, expected, correct = check_expectations(exp, bad)
    assert (expected, correct) == (3, 0) and len(failures) == 3
    assert check_expectations(exp, interp(fields={}))[2] == 0  # missing counts as wrong


def test_bool_fields_are_not_confused_with_ints():
    assert check_expectations({"fields": {"slot": 1}}, interp(fields={"slot": True}))[0]
    assert check_expectations({"fields": {"consent": True}}, interp(fields={"consent": 1}))[0]
    assert check_expectations({"fields": {"consent": True}}, interp(fields={"consent": True}))[0] == []


def test_no_fields_forbid_faq_and_sentiment():
    assert check_expectations({"no_fields": ["bill_amount"]}, interp(fields={"bill_amount": 1500}))[0]
    assert check_expectations({"no_fields": ["bill_amount"]}, interp(fields={"slot": 1}))[0] == []
    assert check_expectations({"forbid": {"meter_status": "will_apply"}}, interp(fields={"meter_status": "will_apply"}))[0]
    assert check_expectations({"forbid": {"meter_status": ["will_apply", "none"]}}, interp(fields={"meter_status": "self"}))[0] == []
    assert check_expectations({"faq_id": "visit_free"}, interp(Intent.QUESTION, faq_id="visit_free"))[0] == []
    assert check_expectations({"faq_id": "visit_free"}, interp(Intent.QUESTION, faq_id="emi_available"))[0]
    assert check_expectations({"faq_id": None}, interp(Intent.QUESTION, faq_id="are_you_ai"))[0]  # null = must not be set
    assert check_expectations({"sentiment": "irritated"}, interp(sentiment=Sentiment.IRRITATED))[0] == []
    assert check_expectations({"sentiment": "irritated"}, interp())[0]


# ---------------------------------------------------------------- offline coverage

async def test_offline_run_reports_what_the_parsers_solve_and_what_needs_the_llm():
    cases = [
        case("solved", "bill", "3000", intent="answer", fields={"bill_amount": 3000}),
        case("filler", "bill", "hmm", intent="other", no_fields=["bill_amount"]),
        case("needs_llm", "bill", "My bill is around three thousand rupees", fields={"bill_amount": 3000}),
        case("wrong_parse", "bill", "2000", fields={"bill_amount": 9999}),
    ]
    results = await run_eval(cases)  # no interpreter: offline
    by = {r.id: r for r in results}
    assert by["solved"].source == "parser" and by["solved"].passed is True
    assert by["filler"].source == "rule" and by["filler"].passed is True  # filler-only: no LLM needed
    assert by["needs_llm"].source == "needs_llm" and by["needs_llm"].passed is None
    assert by["wrong_parse"].source == "parser" and by["wrong_parse"].passed is False
    s = summarize(results)
    assert s["total"] == 4 and s["solved_offline"] == 3 and s["needs_llm"] == 1
    assert s["coverage_pct"] == 75.0
    assert s["parser"] == {"passed": 2, "failed": 1}
    assert s["live"] is None


# ---------------------------------------------------------------- live scoring with a fake interpreter

class FakeInterpreter:
    def __init__(self, answers, fail_on=()):
        self.answers, self.fail_on = answers, set(fail_on)
        self.errors, self.chars_in, self.chars_out, self.calls = 0, 0, 0, []

    async def __call__(self, text, record):
        self.calls.append((text, record.stage))
        self.chars_in += 600
        self.chars_out += 90
        if text in self.fail_on:
            self.errors += 1
            return Interpretation(Intent.OTHER, source="llm")
        return self.answers[text]


class Clock:
    """Each interpreter call takes the next listed duration (seconds)."""

    def __init__(self, durations):
        self.durations, self.t, self.starting = list(durations), 0.0, True

    def __call__(self):
        if self.starting:
            self.starting = False
            return self.t
        self.starting = True
        self.t += self.durations.pop(0)
        return self.t


async def test_live_run_scores_cases_field_accuracy_latency_and_cost():
    cases = [
        case("a", "bill", "three thousand", intent="answer", fields={"bill_amount": 3000}),
        case("b", "roof_type", "kuch alag hi tarah ki chhat hai", fields={"roof_type": "rcc", "meter_status": "family"}),
        case("c", "bill", "3000", fields={"bill_amount": 3000}),  # solved by the parser: no LLM call
    ]
    fake = FakeInterpreter({
        "three thousand": interp(fields={"bill_amount": 3000}),
        "kuch alag hi tarah ki chhat hai": interp(fields={"roof_type": "rcc", "meter_status": "none"}),  # 1 of 2 fields right
    })
    results = await run_eval(cases, fake, clock=Clock([0.2, 0.5]))
    assert [t for t, _ in fake.calls] == ["three thousand", "kuch alag hi tarah ki chhat hai"]
    by = {r.id: r for r in results}
    assert by["a"].source == "llm" and by["a"].passed is True and by["a"].latency_ms == pytest.approx(200)
    assert by["b"].passed is False and (by["b"].fields_expected, by["b"].fields_correct) == (2, 1)
    assert by["c"].source == "parser"
    s = summarize(results, fake)
    assert s["live"]["cases"] == 2 and s["live"]["passed"] == 1 and s["live"]["failed"] == 1
    assert s["live"]["calls"] == 2 and s["live"]["errors"] == 0
    assert s["live"]["latency_median_ms"] == pytest.approx(350) and s["live"]["latency_max_ms"] == pytest.approx(500)
    assert s["field_accuracy_pct"] == pytest.approx(75.0)  # a:1/1, b:1/2, c:1/1 = 3 of 4 expected fields
    assert s["live"]["approx_inr"] > 0
    assert s["solved_offline"] == 1 and s["needs_llm"] == 0


async def test_an_interpreter_error_fails_that_case_and_is_counted():
    cases = [case("a", "bill", "three thousand", fields={"bill_amount": 3000}),
             case("b", "bill", "four thousand", fields={"bill_amount": 4000})]
    fake = FakeInterpreter({"four thousand": interp(fields={"bill_amount": 4000})}, fail_on=["three thousand"])
    results = await run_eval(cases, fake, clock=Clock([0.1, 0.1]))
    assert results[0].passed is False and "interpreter error" in " ".join(results[0].failures)
    assert results[1].passed is True
    s = summarize(results, fake)
    assert s["live"]["errors"] == 1 and s["ok"] is False  # --live must exit non-zero


async def test_invented_numbers_are_dropped_like_the_controller_does():
    c = case("a", "bill", "garmi mein AC chalta hai toh kaafi aata hai", no_fields=["bill_amount"])
    fake = FakeInterpreter({c.text: interp(fields={"bill_amount": 1500})})  # the LLM invented the threshold
    results = await run_eval([c], fake, clock=Clock([0.1]))
    assert results[0].passed is True


async def test_only_filters_by_id():
    cases = [case("a", "bill", "3000", fields={"bill_amount": 3000}), case("b", "bill", "4000", fields={"bill_amount": 4000})]
    results = await run_eval(cases, only={"b"})
    assert [r.id for r in results] == ["b"]


# ---------------------------------------------------------------- output

async def test_results_are_written_as_json_and_a_table_is_printed(tmp_path):
    results = await run_eval([case("a", "bill", "3000", fields={"bill_amount": 3000}),
                              case("b", "bill", "My bill is three thousand", fields={"bill_amount": 3000})])
    s = summarize(results)
    path = write_results(s, results, tmp_path, now="20261126-153000")
    assert path == tmp_path / "20261126-153000.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["summary"]["total"] == 2 and [r["id"] for r in data["results"]] == ["a", "b"]
    table = format_table(s, results)
    assert "a" in table and "needs_llm" in table and "coverage" in table.lower()


class CrashingInterpreter(FakeInterpreter):
    """Raises (like Interpreter._coerce did on a list for an enum field) for the listed texts."""

    def __init__(self, answers, crash_on=()):
        super().__init__(answers)
        self.crash_on = set(crash_on)

    async def __call__(self, text, record):
        if text in self.crash_on:
            self.chars_in += 600
            raise TypeError("unhashable type: 'list'")
        return await super().__call__(text, record)


async def test_one_cases_exception_does_not_abort_the_run():
    cases = [case("a", "bill", "three thousand", fields={"bill_amount": 3000}),
             case("boom", "bill", "four thousand", intent="answer", fields={"bill_amount": 4000, "discom": "MSEDCL"}),
             case("c", "bill", "five thousand", fields={"bill_amount": 5000})]
    fake = CrashingInterpreter({"three thousand": interp(fields={"bill_amount": 3000}),
                                "five thousand": interp(fields={"bill_amount": 5000})}, crash_on=["four thousand"])
    results = await run_eval(cases, fake, clock=Clock([0.1, 0.1, 0.1]))
    assert [r.id for r in results] == ["a", "boom", "c"]  # the run carried on past the crash
    assert [r.passed for r in results] == [True, False, True]
    boom = results[1]
    assert boom.source == "llm" and boom.error_type == "TypeError"
    assert "interpreter error" in boom.failures[0] and "TypeError" in boom.failures[0]
    assert (boom.fields_expected, boom.fields_correct) == (2, 0)  # a crash counts as every field wrong
    s = summarize(results, fake)
    assert s["live"]["errors"] == 1 and s["live"]["failed"] == 1 and s["ok"] is False
    assert s["field_accuracy_pct"] == pytest.approx(100 * 2 / 4)
    table = format_table(s, results)
    assert "TypeError" in table


async def test_exceptions_and_interpreter_counted_errors_add_up():
    cases = [case("a", "bill", "three thousand", fields={"bill_amount": 3000}),
             case("b", "bill", "four thousand", fields={"bill_amount": 4000})]
    fake = CrashingInterpreter({}, crash_on=["four thousand"])
    fake.fail_on = {"three thousand"}  # this one is an error the interpreter itself counted (junk reply)
    fake.answers["three thousand"] = interp()
    results = await run_eval(cases, fake, clock=Clock([0.1, 0.1]))
    assert summarize(results, fake)["live"]["errors"] == 2


# ---------------------------------------------------------------- objection expectations and the per-type report

from voice_agent.evals.run import objection_report, predicted_objection  # noqa: E402


def obj_interp(kind=None, intent=Intent.OBJECTION):
    return Interpretation(intent, {"objection_type": kind} if kind else {}, source="llm")


def test_the_predicted_label_follows_the_controllers_mapping():
    assert predicted_objection(obj_interp("price")) == "price"
    assert predicted_objection(obj_interp("trust")) == "trust"
    assert predicted_objection(interp(Intent.ASK_FAMILY)) == "ask_family"  # the parsers' own intents are objections too
    assert predicted_objection(interp(Intent.COMPETITOR)) == "competitor"
    assert predicted_objection(interp(Intent.NOT_INTERESTED)) == "not_interested"
    assert predicted_objection(interp(Intent.DNC)) is None and predicted_objection(interp(Intent.ANSWER)) is None
    assert predicted_objection(Interpretation(Intent.OBJECTION, {"objection_type": "weather"})) is None  # not a valid type


def test_expecting_an_objection_type_and_expecting_none():
    assert check_expectations({"objection_type": "price"}, obj_interp("price"))[0] == []
    assert check_expectations({"objection_type": "price"}, obj_interp("trust"))[0]
    assert check_expectations({"objection_type": "ask_family"}, interp(Intent.ASK_FAMILY))[0] == []
    assert check_expectations({"no_objection": True}, interp(Intent.ANSWER))[0] == []
    assert check_expectations({"no_objection": True}, obj_interp("price"))[0]
    assert check_expectations({"no_objection": True, "intent": ["dnc"]}, interp(Intent.DNC))[0] == []


def result(id, expected_label, predicted_intent, kind=None):
    from voice_agent.evals.run import CaseResult

    return CaseResult(id, "interest", "x", "parser", True, [], 0, 0, None,
                      {"intent": predicted_intent, "fields": {"objection_type": kind} if kind else {}, "faq_id": None},
                      expected_objection=expected_label)


def test_the_report_gives_precision_recall_and_a_confusion_summary():
    results = [
        result("a", "price", "objection", "price"), result("b", "price", "objection", "price"),
        result("c", "price", "objection", "trust"),  # missed as the wrong type
        result("d", "price", "answer"),  # missed entirely
        result("e", "trust", "objection", "trust"),
        result("f", "none", "objection", "price"),  # a false alarm on a hard negative
        result("g", "none", "answer"),
    ]
    rep = objection_report(results)
    price = rep["types"]["price"]
    assert (price["tp"], price["fp"], price["fn"], price["support"]) == (2, 1, 2, 4)
    assert price["precision"] == pytest.approx(2 / 3) and price["recall"] == pytest.approx(2 / 4)
    trust = rep["types"]["trust"]
    assert (trust["tp"], trust["fp"], trust["fn"]) == (1, 1, 0) and trust["precision"] == pytest.approx(1 / 2) and trust["recall"] == 1.0
    assert rep["confusion"]["price"] == {"price": 2, "trust": 1, "none": 1}
    assert rep["confusion"]["none"] == {"price": 1, "none": 1}
    assert rep["negatives"] == {"total": 2, "false_alarms": 1}
    assert rep["unevaluated"] == {}


def test_the_report_counts_cases_that_still_need_the_llm_separately():
    from voice_agent.evals.run import CaseResult

    results = [result("a", "price", "objection", "price"),
               CaseResult("b", "interest", "x", "needs_llm", None, expected_objection="price"),
               CaseResult("c", "interest", "x", "needs_llm", None, expected_objection="none")]
    rep = objection_report(results)
    assert rep["types"]["price"]["support"] == 1  # only evaluated cases are scored
    assert rep["unevaluated"] == {"price": 1, "none": 1}


async def test_the_runner_labels_cases_and_includes_the_report_in_the_summary():
    cases = [case("o1", "interest", "solar toh bahut mehenga hota hai", objection_type="price"),
             case("o2", "bill", "bijli ka bill bahut mehenga aata hai", no_objection=True),
             case("o3", "interest", "kuch aur hi baat hai", objection_type="trust")]
    results = await run_eval(cases)
    by = {r.id: r for r in results}
    assert by["o1"].expected_objection == "price" and by["o1"].passed is True
    assert by["o2"].expected_objection == "none"
    s = summarize(results)
    assert s["objections"]["types"]["price"]["tp"] == 1
    assert "objection" in format_table(s, results).lower()


def test_shadow_report_is_off_without_a_model_and_counts_agreement_with_one():
    from voice_agent.evals.run import CaseResult, format_table, shadow_report, summarize

    results = [CaseResult("a", "bill", "bahut mehenga hai", "parser", True, actual={"intent": "objection", "fields": {"objection_type": "price"}}),
               CaseResult("b", "bill", "teen hazaar", "parser", True, actual={"intent": "answer", "fields": {}}),
               CaseResult("c", "bill", "needs llm", "needs_llm", None)]

    class Model:
        def predict(self, text):
            return ("price", 0.9)

    assert shadow_report(results, None) is None
    report = shadow_report(results, Model())
    assert report["n"] == 2 and report["agree"] == 1 and report["pct"] == 50.0
    summary = summarize(results)
    summary["shadow"] = report
    assert "Shadow classifier agrees with the live decision on 1/2 = 50.0%" in format_table(summary, results)
