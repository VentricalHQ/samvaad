"""Labelling every customer turn of the imported calls (a fake chat; Postgres is a throwaway schema)."""
import json

import pytest

from voice_agent.db import migrate
from voice_agent.ingest import label_calls as lc

TOPICS = ["net_metering", "price_total"]


@pytest.mark.parametrize("raw, expected", [
    ("answer", ("answer", "unspecified")), ("answer:bill", ("answer", "bill")), (" Answer:Roof ", ("answer", "roof")),
    ("answer:favourite_colour", ("answer", "unspecified")),
    ("objection:price", ("objection", "price")), ("objection:weather", None),
    ("question:net_metering", ("question", "net_metering")), ("question:made_up", None),
    ("intent:hurry", ("intent", "hurry")), ("intent:language", ("intent", "language")), ("intent:sad", None),
    ("other", ("other", "other")), ("", None), (None, None), (5, None), ("price", None)])
def test_parse_label(raw, expected):
    assert lc.parse_label(raw, TOPICS) == expected


def turns(n_customer, prev="aap ka bill kitna aata hai"):
    out = []
    for k in range(n_customer):
        out += [{"idx": 2 * k, "role": "agent", "text": f"{prev} {k}"}, {"idx": 2 * k + 1, "role": "customer", "text": f"jawab {k}"}]
    return out


def fake_chat(labels, tokens=(100, 20)):
    seen = []

    def chat(messages):
        seen.append(messages)
        chat.last_meta = {"prompt_tokens": tokens[0], "completion_tokens": tokens[1]}
        user = messages[-1]["content"]
        ids = [int(x) for x in __import__("re").findall(r"^\[(\d+)\]", user, __import__("re").M)]
        return json.dumps({str(i): labels(i) for i in ids})

    chat.seen, chat.model_name = seen, "fake-model"
    return chat


def test_label_turns_gives_each_customer_turn_its_label_with_the_agents_previous_line():
    chat = fake_chat(lambda i: "answer:bill" if i == 1 else "question:net_metering" if i == 3 else "bogus")
    labels, stats = lc.label_turns(chat, turns(3), TOPICS)
    assert labels == {1: ("answer", "bill"), 3: ("question", "net_metering")}      # the invalid one is left unlabelled
    assert stats["invalid"] == 1 and stats["chat_calls"] == 1
    user = chat.seen[0][-1]["content"]
    assert "[1]" in user and "aap ka bill kitna aata hai 0" in user and "jawab 0" in user   # context and the turn
    assert "[0]" not in user                                                                # agent turns are not numbered


def test_a_long_call_is_labelled_in_chunks():
    chat = fake_chat(lambda i: "other")
    labels, stats = lc.label_turns(chat, turns(lc.CHUNK + 5), TOPICS)
    assert len(labels) == lc.CHUNK + 5 and stats["chat_calls"] == 2


def test_the_model_cannot_label_an_agent_turn_or_a_turn_twice():
    chat = lambda m: json.dumps({"labels": [{"i": 0, "label": "other"}, {"i": 1, "label": "answer"}, {"i": 1, "label": "other"}, {"i": 99, "label": "other"}]})  # noqa: E731
    labels, _ = lc.label_turns(chat, turns(1), TOPICS)
    assert labels == {1: ("answer", "unspecified")}
    chat = lambda m: json.dumps({"0": "other", "1": "answer:roof", "99": "other"})  # noqa: E731    # the compact map form
    assert lc.label_turns(chat, turns(1), TOPICS)[0] == {1: ("answer", "roof")}


def test_a_failed_chat_call_is_retried_once_then_leaves_its_turns_unlabelled():
    calls = []

    def chat(m):
        calls.append(1)
        raise RuntimeError("down")
    labels, stats = lc.label_turns(chat, turns(2), TOPICS)
    assert labels == {} and stats["failed_chunks"] == 1 and len(calls) == 2


def test_a_garbled_first_answer_is_retried():
    answers = iter(["{\"1\": \"answer:bill\", \"3\": ", json.dumps({"1": "answer:bill", "3": "other"})])
    chat = lambda m: next(answers)  # noqa: E731
    labels, stats = lc.label_turns(chat, turns(2), TOPICS)
    assert labels == {1: ("answer", "bill"), 3: ("other", "other")} and stats["failed_chunks"] == 0 and stats["chat_calls"] == 2


def seed(pg, calls):
    """calls: {call_id: (lead_classification, pitch_sop_score, turns)}"""
    migrate.run(pg)
    for cid, (cls, sop, ts) in calls.items():
        pg.execute("insert into source_calls (call_id, source, lead_classification, pitch_sop_score) values (%s, 'x', %s, %s)", (cid, cls, sop))
        for t in ts:
            pg.execute("insert into call_turns (call_id, idx, role, speaker, text) values (%s, %s, %s, %s, %s)", (cid, t["idx"], t["role"], t["role"], t["text"]))


ANALYSIS = {"flow": [], "objections": [{"turn_index": 1, "type": "price", "outcome_after": "recovered"},
                                         {"turn_index": 3, "type": "trust", "outcome_after": "lost"}],
            "questions": [], "rapport_phrases": [], "outcome": "callback"}


def router(labels):
    """One chat for both kinds of request: labelling (JSON of labels) and the objection analysis."""
    inner = fake_chat(labels)

    def chat(messages):
        if "turn_index" in messages[0]["content"]:
            chat.last_meta = {"prompt_tokens": 50, "completion_tokens": 10}
            return json.dumps(ANALYSIS)
        return inner(messages)

    chat.model_name = "fake-model"
    return chat


def test_run_writes_labels_cost_and_candidate_replies_only_for_good_calls(pg, tmp_path):
    seed(pg, {"A": ("Hot", 40.0, turns(2)), "B": ("Cold", 30.0, turns(2)), "C": ("Cold", 75.0, turns(2))})
    out = lc.run(pg, router(lambda i: "objection:price"), TOPICS, data_dir=tmp_path)
    assert out["calls"] == 3 and out["labels"] == 6
    assert pg.execute("select count(*) from turn_labels where source='llm' and model='fake-model' and label_kind='objection'").fetchone()[0] == 6
    assert pg.execute("select count(*) from call_analyses").fetchone()[0] == 3
    # recovered replies only, and only from Hot calls or a pitch SOP score of 70+
    rows = pg.execute("select call_id, idx, kind, type, reply_idx, outcome_after from candidate_replies order by call_id").fetchall()
    assert rows == [("A", 1, "objection", "price", 2, "recovered"), ("C", 1, "objection", "price", 2, "recovered")]
    assert pg.execute("select reply_text from candidate_replies where call_id='A'").fetchone()[0] == "aap ka bill kitna aata hai 1"


def test_run_is_resumable_and_idempotent(pg, tmp_path):
    seed(pg, {"A": ("Cold", 10.0, turns(2)), "B": ("Cold", 10.0, turns(2))})
    chat = router(lambda i: "answer:bill")
    lc.run(pg, chat, TOPICS, data_dir=tmp_path, limit=1)
    assert pg.execute("select count(*) from call_analyses").fetchone()[0] == 1
    out = lc.run(pg, chat, TOPICS, data_dir=tmp_path)             # picks up where it stopped
    assert out["calls"] == 1 and pg.execute("select count(*) from call_analyses").fetchone()[0] == 2
    assert lc.run(pg, chat, TOPICS, data_dir=tmp_path)["calls"] == 0
    assert pg.execute("select count(*) from turn_labels").fetchone()[0] == 4


def test_the_budget_stops_the_run(pg, tmp_path):
    seed(pg, {c: ("Cold", 10.0, turns(2)) for c in "ABCD"})
    chat = fake_chat(lambda i: "other", tokens=(1_000_000, 0))        # one call costs lc.IN_INR_PER_M rupees
    out = lc.run(pg, chat, TOPICS, data_dir=tmp_path, budget_inr=lc.IN_INR_PER_M * 1.5)
    assert out["stopped"] == "budget" and out["calls"] == 2           # the second call crosses the cap; no third starts
    assert out["cost_inr"] == pytest.approx(lc.IN_INR_PER_M * 2)


def test_only_named_calls_and_only_calls_with_a_customer_turn(pg, tmp_path):
    seed(pg, {"A": ("Cold", 10.0, turns(1)), "B": ("Cold", 10.0, turns(1)), "Z": ("Cold", 10.0, [{"idx": 0, "role": "agent", "text": "hello"}])})
    out = lc.run(pg, fake_chat(lambda i: "other"), TOPICS, data_dir=tmp_path, call_ids=["B", "Z"])
    assert out["calls"] == 1 and pg.execute("select call_id from call_analyses").fetchall() == [("B",)]


def test_fill_labels_only_the_turns_still_missing_and_adds_to_the_cost(pg, tmp_path):
    seed(pg, {"A": ("Cold", 10.0, turns(3))})
    lc.run(pg, fake_chat(lambda i: "other"), TOPICS, data_dir=tmp_path)
    pg.execute("delete from turn_labels where idx in (3, 5)")              # the model had skipped these two
    chat = fake_chat(lambda i: "answer:bill", tokens=(1_000_000, 0))
    out = lc.fill(pg, chat, TOPICS)
    assert out["turns"] == 2 and out["labels"] == 2 and out["calls"] == 1
    assert sorted(pg.execute("select idx, label from turn_labels where call_id='A'").fetchall()) == [(1, "other"), (3, "bill"), (5, "bill")]
    user = chat.seen[0][-1]["content"]
    assert "[3]" in user and "[5]" in user and "[1]" not in user           # only the missing ones are asked about
    assert float(pg.execute("select cost_inr from call_analyses where call_id='A'").fetchone()[0]) >= lc.IN_INR_PER_M
    assert lc.fill(pg, fake_chat(lambda i: "other"), TOPICS)["turns"] == 0       # nothing left to fill


def test_fill_stops_at_its_budget(pg, tmp_path):
    seed(pg, {c: ("Cold", 10.0, turns(2)) for c in "AB"})
    lc.run(pg, fake_chat(lambda i: "other"), TOPICS, data_dir=tmp_path)
    pg.execute("delete from turn_labels")
    out = lc.fill(pg, fake_chat(lambda i: "other", tokens=(1_000_000, 0)), TOPICS, budget_inr=lc.IN_INR_PER_M * 0.5)
    assert out["calls"] == 1 and out["stopped"] == "budget"


# ---------------------------------------------------------------- agent acts

@pytest.mark.parametrize("raw, expected", [
    ("greet", "greet"), (" Pitch_Visit ", "pitch_visit"), ("ask_bill", "ask_bill"), ("ask:roof", "ask_roof"), ("ask_favourite_colour", None),
    ("answer_question:net_metering", "answer_question:net_metering"), ("answer_question:made_up", None), ("answer_question", "answer_question"),
    ("rebuttal:price", "rebuttal:price"), ("rebuttal:weather", None), ("rebuttal", "rebuttal"),
    ("return_to_thread", "return_to_thread"), ("close", "close"), ("other", "other"), ("shout", None), ("", None), (None, None)])
def test_parse_act(raw, expected):
    assert lc.parse_act(raw, TOPICS) == expected


def test_label_turns_on_the_agent_side_labels_agent_turns_with_the_customers_previous_line():
    chat = fake_chat(lambda i: "ask_bill" if i == 0 else "close")
    labels, stats = lc.label_turns(chat, turns(2), TOPICS, side="agent")
    assert labels == {0: ("agent_act", "ask_bill"), 2: ("agent_act", "close")}
    user = chat.seen[0][-1]["content"]
    assert "[0]" in user and "[2]" in user and "[1]" not in user and "jawab 0" in user      # the customer's reply before agent turn 2 is the context
    assert "greet" in chat.seen[0][0]["content"] and "rebuttal" in chat.seen[0][0]["content"]  # the act list is in the prompt


def test_the_agent_pass_uses_bigger_chunks():
    chat = fake_chat(lambda i: "other")
    _, stats = lc.label_turns(chat, turns(lc.CHUNK + 5), TOPICS, side="agent")                # CHUNK + 5 agent turns fit one agent chunk
    assert stats["chat_calls"] == 1 and lc.AGENT_CHUNK > lc.CHUNK


@pytest.mark.parametrize("kinds, expected", [
    (["answer"], True), (["question"], True), (["objection"], False), (["intent"], False),
    (["other", "answer"], True), (["other", "objection"], False), (["other", "other"], None), ([None, "answer"], True), ([], None),
    (["answer", "objection"], True)])                                                       # the first decisive turn wins
def test_worked_flag(kinds, expected):
    assert lc.worked_flag(kinds) is expected


def test_run_agent_labels_missing_agent_turns_resumably_and_sets_worked(pg):
    seed(pg, {"A": ("Cold", 10.0, turns(3))})
    pg.execute("insert into call_analyses (call_id) values ('A')")
    # customer labels exist: turn 1 answer, turn 3 objection, turn 5 other
    for idx, kind, label in ((1, "answer", "bill"), (3, "objection", "price"), (5, "other", "other")):
        pg.execute("insert into turn_labels (call_id, idx, label, label_kind, source) values ('A', %s, %s, %s, 'llm')", (idx, label, kind))
    acts = {0: "ask_bill", 2: "rebuttal:price", 4: "close"}
    chat = fake_chat(lambda i: acts[i], tokens=(1000, 100))
    out = lc.run_agent(pg, chat, TOPICS)
    assert out["calls"] == 1 and out["labels"] == 3 and out["cost_inr"] > 0
    rows = pg.execute("select idx, label, worked from turn_labels where label_kind='agent_act' order by idx").fetchall()
    assert rows == [(0, "ask_bill", True), (2, "rebuttal:price", False), (4, "close", None)]   # 0 -> customer answered, 2 -> objection, 4 -> nothing after
    assert lc.run_agent(pg, chat, TOPICS)["calls"] == 0                                        # nothing left to label


def test_run_agent_stops_at_its_budget(pg):
    seed(pg, {c: ("Cold", 10.0, turns(2)) for c in "AB"})
    pg.execute("insert into call_analyses (call_id) values ('A'), ('B')")
    out = lc.run_agent(pg, fake_chat(lambda i: "other", tokens=(1_000_000, 0)), TOPICS, budget_inr=lc.IN_INR_PER_M * 0.5)
    assert out["calls"] == 1 and out["stopped"] == "budget"


def test_act_report_counts_acts_and_worked_rates(pg):
    seed(pg, {"A": ("Cold", 10.0, turns(3))})
    for idx, label, worked in ((0, "ask_bill", True), (2, "ask_bill", False), (4, "close", None)):
        pg.execute("insert into turn_labels (call_id, idx, label, label_kind, source, worked) values ('A', %s, %s, 'agent_act', 'llm', %s)", (idx, label, worked))
    rows = lc.act_report(pg)
    assert rows[0] == {"act": "ask_bill", "n": 2, "judged": 2, "worked": 1, "rate": 0.5}
    assert {"act": "close", "n": 1, "judged": 0, "worked": 0, "rate": None} in rows


def test_a_cut_off_answer_keeps_the_labels_it_got_to():
    cut = '{"1": "answer:bill", "3": "other", "5": "objection:pri'                          # the model ran out of tokens mid-answer
    calls = []

    def chat(m):
        calls.append(1)
        return cut
    labels, stats = lc.label_turns(chat, turns(3), TOPICS)
    assert labels == {1: ("answer", "bill"), 3: ("other", "other")} and len(calls) == 1 and stats["failed_chunks"] == 0


def test_an_answer_with_almost_nothing_usable_is_still_retried():
    answers = iter(['{"1": "answ', json.dumps({"1": "answer:bill", "3": "other", "5": "other"})])
    labels, stats = lc.label_turns(lambda m: next(answers), turns(3), TOPICS)
    assert len(labels) == 3 and stats["chat_calls"] == 2


def test_run_agent_leaves_calls_the_customer_pass_has_not_analysed_alone_unless_named(pg):
    seed(pg, {"A": ("Cold", 10.0, turns(2)), "B": ("Cold", 10.0, turns(2))})
    pg.execute("insert into call_analyses (call_id) values ('A')")          # B was imported later and is not part of the labelled set
    chat = fake_chat(lambda i: "other")
    assert lc.run_agent(pg, chat, TOPICS)["calls"] == 1
    assert pg.execute("select count(distinct call_id) from turn_labels where label_kind='agent_act'").fetchone()[0] == 1
    assert lc.run_agent(pg, chat, TOPICS, call_ids=["B"])["calls"] == 1     # named explicitly: fine


class ConnectError(Exception):
    """Stands in for httpx.ConnectError (a DNS or network failure)."""


def test_a_network_error_waits_and_retries_instead_of_failing_at_once(monkeypatch):
    monkeypatch.setattr(lc, "RETRY_SLEEP_S", 0)
    answers = [ConnectError("nodename nor servname provided"), ConnectError("down"), ConnectError("still down"), json.dumps({"1": "answer:bill", "3": "other"})]

    def chat(m):
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a
    labels, stats = lc.label_turns(chat, turns(2), TOPICS)
    assert labels == {1: ("answer", "bill"), 3: ("other", "other")} and stats["failed_chunks"] == 0


def test_a_long_outage_still_gives_up_without_spending(monkeypatch):
    monkeypatch.setattr(lc, "RETRY_SLEEP_S", 0)
    calls = []

    def chat(m):
        calls.append(1)
        raise ConnectError("down")
    labels, stats = lc.label_turns(chat, turns(2), TOPICS)
    assert labels == {} and stats["failed_chunks"] == 1 and len(calls) == lc.NETWORK_ATTEMPTS


def test_a_chunk_that_still_holds_personal_data_is_never_sent():
    calls = []

    def chat(m):
        calls.append(m)
        return json.dumps({"1": "other"})
    leaky = [{"idx": 0, "role": "agent", "text": "आपका नंबर 9876543210 है"}, {"idx": 1, "role": "customer", "text": "हां"}]
    labels, stats = lc.label_turns(chat, leaky, TOPICS)
    assert labels == {} and calls == [] and stats["failed_chunks"] == 1 and stats["masking_blocked"] == 1       # nothing left the machine
    spoken = [{"idx": 0, "role": "agent", "text": "नौ आठ सात छह पांच चार"}, {"idx": 1, "role": "customer", "text": "हां"}]
    assert lc.label_turns(chat, spoken, TOPICS, side="agent")[1]["masking_blocked"] == 1 and calls == []
    clean = [{"idx": 0, "role": "agent", "text": "आपका नंबर [number] है"}, {"idx": 1, "role": "customer", "text": "हां"}]
    assert lc.label_turns(chat, clean, TOPICS)[0] == {1: ("other", "other")} and len(calls) == 1


def test_fill_can_be_limited_to_named_calls(pg):
    seed(pg, {"A": ("Cold", 10.0, turns(2)), "B": ("Cold", 10.0, turns(2))})
    pg.execute("insert into call_analyses (call_id) values ('A'), ('B')")
    out = lc.fill(pg, fake_chat(lambda i: "other"), TOPICS, call_ids=["B"])
    assert out["calls"] == 1 and pg.execute("select distinct call_id from turn_labels").fetchall() == [("B",)]
