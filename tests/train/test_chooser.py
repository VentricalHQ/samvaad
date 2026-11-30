
from voice_agent.train import chooser as ch


def rows():
    r = []
    for i in range(40):
        r.append({"call_id": f"a{i}", "turn_index": 1, "label": "price", "summary": "turns=1", "prev_act": "pitch_other", "act": "rebuttal:price", "worked": True})
        r.append({"call_id": f"b{i}", "turn_index": 1, "label": "answer", "summary": "turns=2", "prev_act": "ask_bill", "act": "echo_ack", "worked": True})
        r.append({"call_id": f"c{i}", "turn_index": 1, "label": "question", "summary": "turns=1", "prev_act": "echo_ack", "act": "answer_question:visit_free", "worked": None})
        r.append({"call_id": f"d{i}", "turn_index": 1, "label": "answer", "summary": "turns=3", "prev_act": "echo_ack", "act": "ask_meter", "worked": False})
        r.append({"call_id": f"e{i}", "turn_index": 1, "label": "answer", "summary": "turns=1", "prev_act": "x", "act": "small_talk", "worked": True})  # unmapped act
    return r


def fitted():
    return ch.ReplyChooser().fit(rows())


def test_only_acts_that_map_to_approved_lines_are_learned():
    assert set(fitted().acts) == {"rebuttal:price", "echo_ack", "answer_question:visit_free", "ask_meter"}


def test_rank_reorders_the_candidates_and_never_adds_one():
    chooser = fitted()
    candidates = ["ack_1", "rebuttal_price", "ask_meter", "pitch_short", "not_a_real_line"]
    ranked = chooser.rank(candidates, "price", "turns=1", "pitch_other")
    assert ranked[0][0] == "rebuttal_price" and sorted(i for i, _ in ranked) == sorted(candidates)  # same ids, only reordered
    assert ranked[-1][1] == 0.0 and {"pitch_short", "not_a_real_line"} == {i for i, s in ranked if s == 0.0}  # lines in no learned act go last
    assert chooser.rank([], "price") == []
    assert chooser.rank(["faq:visit_free", "ack_2"], "question", "turns=1", "echo_ack")[0][0] == "faq:visit_free"


def test_features_include_the_label_the_previous_act_and_crossings():
    f = ch.features("price", "objection=price turns=2", "echo_ack").split()
    assert {"cust=price", "prev=echo_ack", "cust+prev=price|echo_ack", "s:turns=2", "cust+s:objection=price=price|objection=price"} <= set(f)


def test_offline_evaluation_beats_the_baseline_on_this_clean_toy_data():
    chooser = fitted()
    result = ch.evaluate_against_humans(chooser, rows())
    assert result["top1"] > result["baseline_most_common"] and result["top3"] >= result["top1"] and result["n"] < result["of"]  # unmapped acts left out


def test_save_and_load(tmp_path):
    chooser = fitted()
    chooser.save(tmp_path / "c.joblib")
    loaded = ch.ReplyChooser.load(tmp_path / "c.joblib")
    assert loaded.rank(["rebuttal_price", "ack_1"], "price")[0][0] == "rebuttal_price"


def test_rank_with_info_says_when_it_is_guessing():
    chooser = fitted()
    info = chooser.rank_with_info(["rebuttal_price", "ack_1"], "price", "turns=1", "pitch_other")
    assert info["ranked"][0]["id"] == "rebuttal_price" and info["label_support"] == 40 and info["guess"] is False  # 40 training turns for "price"
    rare = chooser.rank_with_info(["ack_1"], "hurry")
    assert rare["label_support"] == 0 and rare["guess"] is True


def test_script_two_ranks_return_moods_as_the_act_return_to_thread():
    rows_ = [{"call_id": f"r{i}", "turn_index": 1, "label": "question", "summary": "turns=2", "prev_act": "echo_ack", "act": "return_to_thread", "worked": True}
             for i in range(20)] + rows()
    chooser = ch.ReplyChooser(script_version=2).fit(rows_)
    assert "return_to_thread" in chooser.acts
    ranked = chooser.rank(["ask_meter@return", "ask_meter", "close_offer"], "question", "turns=2", "echo_ack")
    assert ranked[0][0] == "ask_meter@return"
    assert ch.ReplyChooser(script_version=1).fit(rows_).rank(["ask_meter@return"], "question")[0][1] == 0.0  # script 1 has no moods


def test_moves_skip_echoes_when_building_pairs():
    class Cur:
        def __init__(self, rows):
            self.rows = rows

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql):
            pass

        def fetchall(self):
            return self.rows

    class Conn:
        def __init__(self, customer_rows, agent_rows):
            self.customer_rows, self.agent_rows, self.calls = customer_rows, agent_rows, 0

        def cursor(self):
            self.calls += 1
            return Cur(self.customer_rows if self.calls == 1 else self.agent_rows)

    # one customer turn (idx 2, labelled price); the agent then says an echo (3), a move (4) and later another (9)
    customer = [("c1", 2, "bahut mehenga", "price", "objection", "llm", 0.9, "pitch?", None, True)]
    agents = [("c1", 1, "pitch_other", True), ("c1", 3, "echo_ack", True), ("c1", 4, "rebuttal:price", False), ("c1", 9, "close", True)]
    rows_, stats = ch.pairs_from_corpus(Conn(customer, agents))
    assert [(r["label"], r["prev_act"], r["act"], r["worked"]) for r in rows_] == [("price", "pitch_other", "rebuttal:price", False)]
    only_echo = [("c1", 1, "pitch_other", True), ("c1", 3, "echo_ack", True), ("c1", 4, "echo_ack", True), ("c1", 9, "close", True)]
    assert ch.pairs_from_corpus(Conn(customer, only_echo))[0] == []  # the next two agent turns hold no move


def reading(agree, branch="ask", label="answer", pick="ask_meter", top="ask_roof_combo", guess=False, version="1.0.0"):
    return {"agree": agree, "branch": branch, "label": label, "controller_pick": pick, "ranked": [{"id": top, "score": 0.5}], "guess": guess,
            "chooser_version": version}


def test_report_counts_agreement_overall_by_branch_and_label_and_the_top_disagreements():
    turns = [{"chooser": reading(True)}, {"chooser": reading(False)}, {"chooser": reading(False, "rebuttal", "price", "rebuttal_price", "ack_1", True)},
             {"chooser": reading(False)}, {"text": "no reading"}]
    report = ch.chooser_report(turns)
    assert report["n"] == 4 and report["agree"] == 1 and report["pct"] == 25.0 and report["guessing"] == 1
    assert report["by_branch"] == {"ask": {"n": 3, "agree": 1}, "rebuttal": {"n": 1, "agree": 0}} and report["by_label"]["price"] == {"n": 1, "agree": 0}
    assert report["top_disagreements"][0] == {"controller": "ask_meter", "chooser": "ask_roof_combo", "label": "answer", "branch": "ask", "count": 2}
    assert ch.chooser_report([{"text": "x"}]) is None


def test_reports_of_many_calls_merge():
    a, b = ch.chooser_report([{"chooser": reading(True)}, {"chooser": reading(False)}]), ch.chooser_report([{"chooser": reading(False)}])
    merged = ch.merge_chooser_reports([a, None, b])
    assert merged["n"] == 3 and merged["agree"] == 1 and merged["pct"] == 33.3 and merged["by_branch"]["ask"] == {"n": 3, "agree": 1, "pct": 33.3}
    assert merged["top_disagreements"][0]["count"] == 2 and merged["versions"] == {"1.0.0": 3}
    assert ch.merge_chooser_reports([None, {}]) is None


def test_reading_compares_the_controllers_move_with_the_top_ranked_candidate():
    chooser = fitted()
    r = ch.reading(chooser, candidates=["rebuttal_price", "ask_meter"], utterance_ids=["ack_1", "rebuttal_price"], label="price", summary="turns=1",
                   prev_line="pitch_short", branch="rebuttal")
    assert r["controller_pick"] == "rebuttal_price" and r["agree"] is True and r["ranked"][0]["id"] == "rebuttal_price" and r["label_support"] == 40
    assert ch.reading(chooser, candidates=["ask_meter"], utterance_ids=["ack_1"], label="price") is None  # only an echo: nothing to compare
    assert ch.reading(chooser, candidates=["ask_meter"], utterance_ids=["ask_meter"], label=None) is None
    assert ch.controller_pick(["filler_1", "bridge", "ask_bill"]) == "ask_bill" and ch.prev_act_of("rebuttal_price") == "rebuttal:price"
    assert ch.prev_act_of("ack_1") is None and ch.prev_act_of(None) is None


# ---- satisfaction weighting (concern -> reply -> satisfied?) ------------------------------------------------------------------------------

def sat_rows():
    r = []
    for i in range(30):  # for a price objection the satisfying reply is the rebuttal, the unsatisfying one is a plain ack; both are common
        r.append({"call_id": f"s{i}", "turn_index": 1, "label": "price", "summary": "", "prev_act": "pitch_other", "act": "rebuttal:price", "worked": True, "satisfied": True})
        r.append({"call_id": f"u{i}", "turn_index": 1, "label": "price", "summary": "", "prev_act": "pitch_other", "act": "echo_ack", "worked": True, "satisfied": False})
        r.append({"call_id": f"u{i}b", "turn_index": 1, "label": "price", "summary": "", "prev_act": "pitch_other", "act": "echo_ack", "worked": True, "satisfied": False})
    return r


def test_the_satisfaction_flag_replaces_the_worked_weight_where_there_is_one():
    assert ch.sample_weight({"worked": True, "satisfied": False}) == ch.SATISFIED_WEIGHT[False]
    assert ch.sample_weight({"worked": False, "satisfied": True}) == ch.SATISFIED_WEIGHT[True]
    assert ch.sample_weight({"worked": True}) == ch.WORKED_WEIGHT[True] and ch.sample_weight({"worked": None, "satisfied": None}) == ch.WORKED_WEIGHT[None]
    assert ch.SATISFIED_WEIGHT[True] > ch.WORKED_WEIGHT[True] > ch.SATISFIED_WEIGHT[False]


def test_weighting_by_satisfaction_moves_the_top_act_to_the_satisfying_reply():
    rows = sat_rows()
    plain = ch.ReplyChooser().fit([{k: v for k, v in r.items() if k != "satisfied"} for r in rows])
    weighted = ch.ReplyChooser().fit(rows)
    top = lambda m: max((p, a) for a, p in m.act_probabilities("price", "", "pitch_other").items())[1]  # noqa: E731
    assert top(plain) == "echo_ack"  # twice as common
    assert top(weighted) == "rebuttal:price"  # the satisfying one wins once the unsatisfying ones count for little


def test_satisfaction_agreement_scores_the_chooser_on_satisfied_and_unsatisfied_moves():
    chooser = ch.ReplyChooser().fit(sat_rows())
    out = ch.satisfaction_agreement(chooser, sat_rows())
    assert out["satisfied"]["n"] == 30 and out["satisfied"]["top1"] == 1.0  # it ranks the satisfying move first
    assert out["unsatisfied"]["n"] == 60 and out["unsatisfied"]["top1"] == 0.0  # and never picks the one that left the customer unsatisfied
    assert ch.satisfaction_agreement(chooser, [{"act": "echo_ack", "label": "price", "worked": True}]) == {"satisfied": {"n": 0}, "unsatisfied": {"n": 0}}


def test_load_concerns_keys_by_call_and_turn(tmp_path):
    p = tmp_path / "c.jsonl"
    p.write_text('{"call_id": "a", "turn_idx": "12", "satisfied": true}\n{"call_id": "b", "turn_idx": 3, "satisfied": false}\nnot json\n')
    assert ch.load_concerns(p) == {("a", 12): True, ("b", 3): False}


def test_a_corrections_weight_replaces_every_other_weight():
    assert ch.sample_weight({"worked": False, "satisfied": False, "weight": 3.0}) == 3.0


def test_quality_weight_counts_hot_calls_and_top_agents_more():
    assert ch.quality_weight({"lead_class": "Hot"}) == 3.0 and ch.quality_weight({"lead_class": "Cold"}) == 0.3
    assert ch.quality_weight({"lead_class": "Moderate", "agent_tier": "top"}) == 2.0
    assert ch.quality_weight({}) == 1.0  # production calls have no lead class
    assert ch.sample_weight({"worked": True, "qw": 3.0}) == 3.0 * ch.sample_weight({"worked": True})
