"""Per-call topic flow from the turn labels, and the cross-call report."""
import json

import pytest

from voice_agent.db import migrate
from voice_agent.ingest import call_flows as cf


def L(*pairs):
    return [(i, kind, label) for i, (kind, label) in zip(range(1, 100, 2), pairs)]


def test_the_flow_is_the_slots_in_order_with_detours_marked_and_returns_found():
    flow = cf.build_flow(L(("other", "other"), ("answer", "bill"), ("answer", "bill"), ("question", "net_metering"), ("objection", "price"),
                           ("answer", "roof"), ("answer", "unspecified"), ("intent", "hurry"), ("answer", "location"), ("intent", "callback")))
    assert [(f["t"], f["k"]) for f in flow] == [
        ("slot:bill", "main"), ("question:net_metering", "branch"), ("objection:price", "branch"), ("slot:roof", "main"),
        ("intent:hurry", "branch"), ("slot:location", "main"), ("intent:callback", "branch")]      # 'other', plain answers and repeats are dropped
    assert [f.get("returned") for f in flow if f["k"] == "branch"] == [True, True, True, False]     # the last detour ended the call
    assert flow[0]["idx"] == 3                                                                      # idx = the customer turn it came from (the first bill answer)


def test_an_empty_or_unlabelled_call_has_an_empty_flow():
    assert cf.build_flow([]) == [] and cf.build_flow(L(("other", "other"))) == []


def test_summary_counts_branches_and_returns():
    flow = cf.build_flow(L(("answer", "bill"), ("question", "x_y"), ("answer", "roof"), ("objection", "price")))
    assert cf.summarize(flow) == (2, [True, False])


def seed(pg):
    migrate.run(pg)
    calls = {"A": ("Hot", "Meeting Confirmed", [("answer", "bill"), ("answer", "roof"), ("question", "net_metering"), ("answer", "location")]),
             "B": ("Cold", "Call Later", [("answer", "bill"), ("objection", "price"), ("answer", "roof")]),
             "C": ("Cold", "Call Later", [("answer", "bill"), ("answer", "roof"), ("intent", "callback")]),
             "D": ("Cold", "Call Later", [("other", "other")])}
    for cid, (cls, stage, labels) in calls.items():
        pg.execute("insert into source_calls (call_id, source, lead_classification, stage) values (%s, 'x', %s, %s)", (cid, cls, stage))
        for k, (kind, label) in enumerate(labels):
            pg.execute("insert into call_turns (call_id, idx, role, text) values (%s, %s, 'customer', 't')", (cid, 2 * k + 1))
            pg.execute("insert into turn_labels (call_id, idx, label, label_kind, source) values (%s, %s, %s, %s, 'llm')", (cid, 2 * k + 1, label, kind))
        pg.execute("insert into call_analyses (call_id) values (%s)", (cid,))


def test_build_stores_a_flow_per_labelled_call_and_is_idempotent(pg):
    seed(pg)
    assert cf.build(pg) == {"calls": 4, "with_flow": 3}
    assert cf.build(pg)["calls"] == 4
    assert pg.execute("select count(*) from call_flows").fetchone()[0] == 4
    row = pg.execute("select flow, n_branches, returned, outcome, lead_classification from call_flows where call_id='B'").fetchone()
    assert [f["t"] for f in row[0]] == ["slot:bill", "objection:price", "slot:roof"] and row[1:] == (1, [True], "Call Later", "Cold")


def test_report_aggregates_orderings_detours_returns_and_hot_vs_cold(pg):
    seed(pg)
    cf.build(pg)
    r = cf.report(pg)
    assert r["calls"] == 4 and r["calls_with_flow"] == 3
    assert r["orderings"][0] == (["slot:bill", "slot:roof"], 2)                       # B and C share bill -> roof; A has location too
    assert ("after slot:roof", "question:net_metering") in [(d["where"], d["detour"]) for d in r["detours"]]
    by_kind = {k["kind"]: k for k in r["returns"]}
    assert by_kind["question"]["branches"] == 1 and by_kind["question"]["returned"] == 1
    assert by_kind["intent"]["returned"] == 0 and by_kind["objection"]["returned"] == 1
    assert r["return_rate"] == pytest.approx(2 / 3)
    classes = {c["lead_classification"]: c for c in r["by_class"]}
    assert classes["Hot"]["calls"] == 1 and classes["Cold"]["calls"] == 2
    assert classes["Hot"]["slots"]["location"] == 1.0 and classes["Cold"]["slots"].get("location", 0) == 0


def test_the_report_prints(pg, capsys):
    seed(pg)
    cf.build(pg)
    cf.print_report(cf.report(pg))
    out = capsys.readouterr().out
    assert "slot:bill > slot:roof" in out and "Hot" in out and "Cold" in out
    json.dumps(cf.report(pg))   # plain data


def test_agent_acts_join_the_flow_as_stages_and_responses():
    labels = [(0, "agent_act", "greet"), (1, "other", "other"), (2, "agent_act", "self_intro"), (4, "agent_act", "ask_bill"), (5, "answer", "bill"),
              (6, "agent_act", "pitch_visit"), (7, "objection", "price"), (8, "agent_act", "rebuttal:price"), (9, "agent_act", "return_to_thread"),
              (11, "answer", "roof"), (12, "agent_act", "echo_ack"), (14, "agent_act", "close")]
    flow = cf.build_flow(labels)
    assert [(f["t"], f["k"]) for f in flow] == [
        ("act:greet", "main"), ("act:self_intro", "main"), ("slot:bill", "main"), ("act:pitch_visit", "main"),
        ("objection:price", "branch"), ("rebuttal:price", "response"), ("act:return_to_thread", "main"), ("slot:roof", "main"), ("act:close", "main")]
    assert [f["returned"] for f in flow if f["k"] == "branch"] == [True]                         # return_to_thread / a later slot brings it back
    assert cf.summarize(flow) == (1, [True])


def test_a_response_alone_does_not_count_as_returning_to_the_thread():
    flow = cf.build_flow([(1, "objection", "price"), (2, "agent_act", "rebuttal:price"), (3, "agent_act", "answer_question:price_total")])
    assert [(f["t"], f["k"]) for f in flow] == [("objection:price", "branch"), ("rebuttal:price", "response"), ("answer_question:price_total", "response")]
    assert flow[0]["returned"] is False


def test_agent_acts_that_are_not_stages_stay_out_of_the_flow():
    flow = cf.build_flow([(0, "agent_act", "echo_ack"), (2, "agent_act", "small_talk"), (4, "agent_act", "other"), (6, "agent_act", "ask_roof")])
    assert flow == []


def test_report_shows_how_agents_answered_detours_and_whether_the_call_came_back(pg):
    seed(pg)
    pg.execute("insert into call_turns (call_id, idx, role, text) values ('B', 4, 'agent', 'a'), ('B', 6, 'agent', 'b')")
    pg.execute("insert into turn_labels (call_id, idx, label, label_kind, source) values ('B', 4, 'rebuttal:price', 'agent_act', 'llm'), ('B', 6, 'return_to_thread', 'agent_act', 'llm')")
    cf.build(pg)
    r = cf.report(pg)
    assert {"detour": "objection:price", "response": "rebuttal:price", "n": 1, "returned": 1} in r["responses"]
    cf.print_report(r)
