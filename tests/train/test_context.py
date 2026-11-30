import random

from voice_agent.train.classifier import IntentClassifier

Q_METER, Q_BILL = "क्या आपका meter आपके नाम पर है?", "क्या आप अभी bill देख सकते हैं?"
# the same short reply means different things after different agent lines
ROWS = [("haan", "answer", Q_METER), ("haan ji", "answer", Q_METER), ("nahi", "answer", Q_METER),
        ("haan", "hold", Q_BILL), ("haan ji", "hold", Q_BILL), ("nahi", "hold", Q_BILL), ("bhej do", "answer", "क्या मैं WhatsApp पर भेज दूँ?")] * 4


def fitted(groups=("prev",), dropout=0.0, rows=ROWS, **extra):
    contexts = [{"prev": p, **extra_for(i, extra)} for i, (_, _, p) in enumerate(rows)]
    return IntentClassifier().fit([t for t, _, _ in rows], [y for _, y, _ in rows], contexts, groups=groups, dropout=dropout)


def extra_for(i, extra):
    return {k: v[i] for k, v in extra.items()}


def test_context_changes_the_prediction_for_the_same_words():
    model = fitted()
    assert model.groups == ("prev",) and model.meta["context"] is True
    assert model.predict("haan", {"prev": Q_METER})[0] == "answer"
    assert model.predict("haan", {"prev": Q_BILL})[0] == "hold"


def test_a_model_without_context_ignores_context():
    model = IntentClassifier().fit([t for t, _, _ in ROWS], [y for _, y, _ in ROWS])
    assert model.groups == () and model.meta["context"] is False
    assert model.predict("haan", {"prev": "anything"}) == model.predict("haan")


def test_the_customers_previous_turn_is_a_feature():
    follow = [("ye process", "question", "mujhe subsidy ke bare mein batao"), ("ye process", "answer", "mera bill 3000 hai")] * 12
    model = IntentClassifier().fit([t for t, _, _ in follow], [y for _, y, _ in follow],
                                   [{"prev_customer": c} for _, _, c in follow], groups=("prev_customer",))
    assert model.groups == ("prev_customer",)
    assert model.predict("ye process", {"prev_customer": "mujhe subsidy ke bare mein batao"})[0] == "question"
    assert model.predict("ye process", {"prev_customer": "mera bill 3000 hai"})[0] == "answer"


def test_stage_and_topic_are_features_and_missing_ones_still_work():
    rows = [("haan", "answer", None)] * 12 + [("haan", "hold", None)] * 12
    stages = ["meter"] * 12 + ["bill"] * 12
    topics = ["meter"] * 12 + ["bill"] * 12
    model = IntentClassifier().fit([t for t, _, _ in rows], [y for _, y, _ in rows],
                                   [{"stage": s, "topic": t} for s, t in zip(stages, topics)], groups=("stage", "topic"), dropout=0.3, seed=1)
    assert model.groups == ("stage", "topic")
    assert model.predict("haan", {"stage": "meter", "topic": "meter"})[0] == "answer"
    assert model.predict("haan", {"stage": "bill", "topic": "bill"})[0] == "hold"
    assert model.predict("haan")[0] in model.classes  # a live call that gives neither
    assert model.predict("haan", {"stage": "bill"})[0] in model.classes  # only one of them


def test_dropout_trains_for_missing_fields_without_changing_the_groups():
    model = fitted(dropout=0.5)
    assert model.groups == ("prev",)
    assert model.predict("haan", {"prev": Q_BILL})[0] in model.classes and model.predict("haan")[0] in model.classes


def test_roundtrip_and_old_flag_models(tmp_path):
    model = fitted()
    loaded = IntentClassifier.load(model.save(tmp_path / "m.joblib"))
    assert loaded.predict("haan", {"prev": Q_BILL})[0] == "hold"
    assert set(loaded.timed_predict("haan", {"prev": "x"})) == {"label", "confidence", "ms", "model_version"}
    model.meta.pop("groups")  # a model saved when "context" meant just the agent's previous line
    assert model.groups == ("prev",)


def test_the_summary_group_is_a_feature():
    rows = [("haan", "answer"), ("haan", "hold")] * 12
    ctx = [{"summary": "stage=meter need=roof_type turns=2"}, {"summary": "stage=bill objection=price turns=4"}] * 12
    model = IntentClassifier().fit([t for t, _ in rows], [y for _, y in rows], ctx, groups=("summary",))
    assert model.groups == ("summary",)
    assert model.predict("haan", {"summary": "stage=meter need=roof_type turns=2"})[0] == "answer"
    assert model.predict("haan", {"summary": "stage=bill objection=price turns=4"})[0] == "hold"


def test_groups_with_no_values_in_training_are_dropped():
    rows = [("haan", "answer"), ("haan", "hold")] * 6
    model = IntentClassifier().fit([t for t, _ in rows], [y for _, y in rows], [{"prev": None}] * len(rows), groups=("prev", "summary"))
    assert model.groups == () and model.meta["context"] is False
    assert model.predict("haan", {"prev": "x"})[0] in model.classes
