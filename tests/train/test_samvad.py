import pytest

from voice_agent.train import chooser as ch
from voice_agent.train import samvad
from voice_agent.train.classifier import IntentClassifier


def chooser_rows():
    r = []
    for i in range(40):
        r.append({"call_id": f"a{i}", "turn_index": 1, "label": "price", "summary": "turns=1", "prev_act": "pitch_other", "act": "rebuttal:price", "worked": True})
        r.append({"call_id": f"b{i}", "turn_index": 1, "label": "answer", "summary": "turns=2", "prev_act": "ask_bill", "act": "echo_ack", "worked": True})
        r.append({"call_id": f"c{i}", "turn_index": 1, "label": "question", "summary": "turns=1", "prev_act": "echo_ack", "act": "answer_question:visit_free", "worked": None})
        r.append({"call_id": f"d{i}", "turn_index": 1, "label": "answer", "summary": "turns=3", "prev_act": "echo_ack", "act": "ask_meter", "worked": False})
    return r


@pytest.fixture(scope="module")
def chooser():
    return ch.ReplyChooser().fit(chooser_rows())


def test_choose_returns_the_best_candidate_when_it_is_confident(chooser):
    pick, score, guess = samvad.choose(chooser, ["ack_1", "rebuttal_price", "ask_meter"], {"label": "price", "summary": "turns=1", "prev_line": "pitch_short"}, threshold=0.3)
    assert (pick, guess) == ("rebuttal_price", False) and score >= 0.3


def test_choose_falls_back_to_the_controllers_own_first_candidate_below_the_threshold_or_when_guessing(chooser):
    context = {"label": "price", "summary": "turns=1", "prev_line": "pitch_short"}
    pick, score, guess = samvad.choose(chooser, ["ask_meter", "rebuttal_price"], context, threshold=1.01)  # nothing is that sure
    assert pick == "ask_meter" and guess is True  # the controller's own pick (first), flagged
    pick, _, guess = samvad.choose(chooser, ["ask_meter", "rebuttal_price"], {"label": "hurry", "summary": ""})  # a label it has no training turns for
    assert pick == "ask_meter" and guess is True


def test_choose_never_returns_an_id_it_was_not_given_and_handles_nothing(chooser):
    pick, _, _ = samvad.choose(chooser, ["rebuttal_price", "not_a_line"], {"label": "price", "summary": "turns=1"}, threshold=0.0)
    assert pick in ("rebuttal_price", "not_a_line")
    assert samvad.choose(chooser, [], {"label": "price"}) == (None, 0.0, True)
    assert samvad.choose(chooser, ["ask_meter"], {"label": None}) == ("ask_meter", 0.0, True)  # no customer label: nothing to rank by


def test_ties_keep_the_controllers_order(chooser):
    pick, _, _ = samvad.choose(chooser, ["pitch_short", "not_a_line"], {"label": "price", "summary": "turns=1"}, threshold=0.0)
    assert pick == "pitch_short"  # both score 0: the controller's first stays first


def test_choose_is_fast_enough_to_sit_in_the_decision_path(chooser):
    import time

    context = {"label": "price", "summary": "turns=3 objection=price stage=bill", "prev_line": "ask_bill"}
    times = []
    for _ in range(300):
        start = time.perf_counter()
        samvad.choose(chooser, ["ask_bill", "ask_meter", "ask_roof_type", "rebuttal_price", "ack_1", "pitch_short"], context)
        times.append((time.perf_counter() - start) * 1000)
    times.sort()
    assert times[int(0.95 * len(times))] < 20  # ms, p95


# ---- Samvaad Intent assist ---------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def intent():
    texts, labels = [], []
    for t, l in (("bahut mehenga hai", "price"), ("haan theek hai", "answer"), ("mujhe interest nahi hai", "not_interested"), ("kitna paisa lagega", "question"),
                 ("gharwalon se puchna padega", "ask_family"), ("ek minute ruko", "hold"), ("kuch nahi pata", "dont_know"), ("galat number hai", "wrong_person")):
        texts += [t] * 6
        labels += [l] * 6
    return IntentClassifier().fit(texts, labels)


def test_assist_returns_the_live_decision_for_a_stage_appropriate_confident_label(intent):
    out = samvad.assist(intent, "bahut mehenga hai", {}, "pitch", min_conf=0.3)
    assert out["label"] == "price" and out["intent"] == "objection" and out["detected"] == "price" and out["confidence"] >= 0.3 and "ms" in out
    out = samvad.assist(intent, "mujhe interest nahi hai", {}, "bill", min_conf=0.3)
    assert (out["intent"], out["detected"]) == ("not_interested", None)


def test_assist_stays_quiet_below_the_threshold_for_other_and_for_the_wrong_stage(intent):
    assert samvad.assist(intent, "bahut mehenga hai", {}, "pitch", min_conf=0.999) is None  # not sure enough
    assert samvad.assist(intent, "galat number hai", {}, "identity", min_conf=0.3)["intent"] == "wrong_number"
    assert samvad.assist(intent, "galat number hai", {}, "roof_area", min_conf=0.3) is None  # a wrong-number claim at the roof question is not credible
    assert samvad.assist(intent, "kuch nahi pata", {}, "bill", min_conf=0.3)["intent"] == "dont_know"
    assert samvad.assist(intent, "kuch nahi pata", {}, "pitch", min_conf=0.3) is None  # "I don't know" answers a question that was not asked
    assert samvad.assist(intent, "   ", {}, "bill") is None and samvad.assist(None, "haan", {}, "bill") is None


def test_every_label_the_classifier_can_return_has_a_decision_or_is_deliberately_left_out():
    from voice_agent.nlu.types import Intent

    known = {i.value for i in Intent}
    for label, (intent, detected) in samvad.DECISIONS.items():
        assert intent in known, label
    assert "other" not in samvad.DECISIONS and samvad.DECISIONS["annoyance"] == ("complaint", None) and samvad.DECISIONS["wrong_person"] == ("wrong_number", None)
    assert samvad.DECISIONS["trust"] == ("objection", "trust") and samvad.DECISIONS["competitor"] == ("objection", "competitor")


def test_choose_with_info_also_gives_the_ranked_list_and_the_reason_for_a_fallback(chooser):
    info = samvad.decide(chooser, ["ask_meter", "rebuttal_price"], {"label": "price", "summary": "turns=1", "prev_line": "pitch_short"}, threshold=1.01)
    assert info["id"] == "ask_meter" and info["guess"] is True and info["reason"] == "below_threshold"
    assert [r["id"] for r in info["ranked"]][0] == "rebuttal_price" and info["label_support"] == 40 and info["chooser_version"] is None
    ok = samvad.decide(chooser, ["ask_meter", "rebuttal_price"], {"label": "price", "summary": "turns=1", "prev_line": "pitch_short"}, threshold=0.3)
    assert ok["id"] == "rebuttal_price" and ok["reason"] is None and ok["guess"] is False
    assert samvad.decide(chooser, ["ask_meter"], {"label": "hurry"})["reason"] == "label_unseen"
    assert samvad.decide(chooser, ["ask_meter"], {"label": None})["reason"] == "no_label" and samvad.decide(chooser, [], {"label": "price"})["reason"] == "no_candidates"


def test_warm_runs_both_models_once_and_never_raises(chooser, intent):
    samvad.warm(chooser, intent)
    samvad.warm(None, None)
    samvad.warm(object(), object())  # broken models: swallowed


def test_scores_are_normalised_over_the_candidates_on_offer(chooser):
    d = samvad.decide(chooser, ["ask_meter", "rebuttal_price", "ask_bill"], {"label": "price", "summary": "turns=1", "prev_line": "pitch_short"}, threshold=0.3)
    assert abs(sum(r["score"] for r in d["ranked"]) - 1.0) < 0.01  # shares of the candidates' total, not 24-way probabilities
    assert all(0 <= r["raw"] <= 1 for r in d["ranked"]) and d["ranked"][0]["id"] == "rebuttal_price" and d["ranked"][0]["score"] > d["ranked"][0]["raw"]


def test_a_thin_margin_keeps_the_controllers_pick(chooser):
    context = {"label": "price", "summary": "turns=1", "prev_line": "pitch_short"}
    sure = samvad.decide(chooser, ["ask_meter", "rebuttal_price"], context, threshold=0.5, margin=0.1)
    assert sure["id"] == "rebuttal_price" and sure["reason"] is None
    thin = samvad.decide(chooser, ["ask_meter", "rebuttal_price"], context, threshold=0.5, margin=1.01)  # no margin is that wide
    assert thin["id"] == "ask_meter" and thin["guess"] is True and thin["reason"] == "low_margin"


def test_candidates_of_the_same_act_do_not_count_as_a_thin_margin(chooser):
    d = samvad.decide(chooser, ["ask_meter", "ack_1", "ack_2"], {"label": "answer", "summary": "turns=2", "prev_line": "ask_bill"}, threshold=0.3, margin=0.1)
    assert d["reason"] != "low_margin"  # ack_1 and ack_2 are one move: the second best is the next DIFFERENT score


def test_below_its_labels_threshold_samvad_does_not_guess_it_says_unsure_with_two_candidates_and_a_question(intent):
    th = {"price": {"threshold": 0.99}, "answer": {"threshold": 0.5}}  # price is only acted on when almost certain
    out = samvad.assist(intent, "bahut mehenga hai", {}, "pitch", min_conf=0.3, thresholds=th)
    assert out["unsure"] is True and out["label"] == "unsure" and out["intent"] is None
    assert out["candidates"][0]["label"] == "price" and len(out["candidates"]) == 2 and out["candidates"][0]["confidence"] >= out["candidates"][1]["confidence"]
    assert out["clarify"] == "माफ़ कीजिए, आप price के बारे में कह रहे हैं?"
    sure = samvad.assist(intent, "bahut mehenga hai", {}, "pitch", min_conf=0.3, thresholds={"price": {"threshold": 0.2}})
    assert sure["label"] == "price" and "unsure" not in sure  # at or above its threshold: the normal decision


def test_a_label_with_no_threshold_is_never_acted_on_and_answer_or_other_need_no_clarification(intent):
    out = samvad.assist(intent, "bahut mehenga hai", {}, "pitch", min_conf=0.3, thresholds={})  # no threshold anywhere
    assert out["unsure"] is True
    assert samvad.assist(intent, "haan theek hai", {}, "pitch", min_conf=0.3, thresholds={}) is None  # an unsure "answer": the controller carries on
    assert samvad.assist(intent, "bahut mehenga hai", {}, "pitch", min_conf=0.3) ["label"] == "price"  # without thresholds, as before
    assert samvad.clarify_question([{"label": "answer"}]) is None and "सोचने" in samvad.clarify_question([{"label": "think_later"}])
