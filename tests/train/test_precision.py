from voice_agent.train import precision as pr


def test_a_threshold_is_the_lowest_confidence_that_still_meets_the_target():
    true = ["price"] * 12 + ["trust"] * 3 + ["price"] * 2
    pred = ["price"] * 17
    conf = [0.95, 0.94, 0.93, 0.92, 0.91, 0.9, 0.89, 0.88, 0.87, 0.86, 0.85, 0.84, 0.5, 0.4, 0.3, 0.2, 0.1]
    # the last 5 (conf <= 0.5) are 3 wrong + 2 right; the top 12 are all right
    t = pr.pick_thresholds(true, pred, conf, target=0.9, min_support=8)
    assert t["price"]["threshold"] == 0.5 and t["price"]["val_precision"] == 0.923 and t["price"]["val_n"] == 13  # one wrong answer at 0.5 still leaves 12 of 13 >= 0.9; the next one down does not


def test_a_label_that_never_reaches_the_target_or_has_too_little_support_is_never_accepted():
    true = ["trust", "price", "trust", "price", "trust", "price", "trust", "price", "trust", "price"]
    pred = ["trust"] * 10
    t = pr.pick_thresholds(true, pred, [0.9 - i * 0.01 for i in range(10)], target=0.9, min_support=8)
    assert t["trust"]["threshold"] is None and t["trust"]["val_precision"] == 0.5  # half right: always unsure
    few = pr.pick_thresholds(["a"] * 4, ["a"] * 4, [0.9] * 4, target=0.9, min_support=8)
    assert few["a"]["threshold"] is None  # 4 predictions are not evidence


def test_evaluation_reports_precision_and_recall_with_and_without_the_threshold_and_the_unsure_share():
    th = {"price": {"threshold": 0.8}, "trust": {"threshold": None}}
    true = ["price", "price", "price", "trust", "trust", "other"]
    pred = ["price", "price", "trust", "trust", "price", "price"]
    conf = [0.9, 0.85, 0.95, 0.99, 0.7, 0.6]
    ev = pr.evaluate(true, pred, conf, th)
    p = ev["per_label"]["price"]
    assert p["support"] == 3 and p["argmax"]["precision"] == 0.5 and p["accepted"] == {"n": 2, "precision": 1.0, "recall": 0.667}
    assert ev["unsure_share"] == round(1 - 2 / 6, 3) and ev["accepted_precision"] == 1.0  # trust is never accepted
    assert ev["confusions"][0]["n"] == 1 and {"true": "price", "predicted": "trust", "n": 1} in ev["confusions"]
    assert ev["confusions_still_accepted"] == []
    assert pr.apply(th, "price", 0.8) and not pr.apply(th, "price", 0.79) and not pr.apply(th, "trust", 1.0) and not pr.apply(th, "unknown", 1.0)


def test_the_informative_moments_are_the_close_calls_and_disagreements_spread_across_labels():
    import numpy as np

    class Model:
        classes = ["answer", "price", "trust"]

        def predict_proba(self, texts, contexts):
            table = {"sure price": [0.02, 0.96, 0.02], "price or trust": [0.05, 0.48, 0.47], "sure answer": [0.9, 0.05, 0.05], "answer but corpus says trust": [0.6, 0.1, 0.3]}
            return np.array([table[t] for t in texts])

    rows = [{"text": t, "label": lab} for t, lab in (("sure price", "price"), ("price or trust", "price"), ("sure answer", "answer"), ("answer but corpus says trust", "trust"), ("hi", "answer"))]
    got = pr.informative(Model(), rows, n=2, per_label=5)
    assert [r["text"] for r in got] == ["answer but corpus says trust", "price or trust"]  # a disagreement on a label that matters first, then the close call; "hi" is too short, the sure ones are not asked
