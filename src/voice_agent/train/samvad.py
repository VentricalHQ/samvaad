"""Samvaad in the decision path (Track B): the two things the call flow may ask of the models while a call is going on, both synchronous and fast.

choose(chooser, candidates, context, threshold, script_version) -> (id, score, guess)
    The reply chooser's pick among the candidate line ids the controller offers (the controller's own pick first). When it is not sure (the customer's label
    has too few training turns, or the best score is under `threshold`) it hands back the controller's own first candidate with guess=True, so the caller can
    simply use the id. decide() is the same with the ranked list and the reason, for logging.
assist(model, text, context, stage, min_conf) -> {intent, detected, label, confidence, ms} | None
    A reading of a remark the rules and the language model did not understand, in the controller's own vocabulary, only when the label makes sense at this
    stage and the model is at least `min_conf` sure. Never "other", never a label that cannot be said at that stage.
Neither writes anything or calls out; both are read-only on loaded models.
"""
from voice_agent.train.chooser import prev_act_of

# classifier label -> (the controller's Intent value, the detected type). Objection types are intent "objection" with the type as `detected`.
DECISIONS: dict[str, tuple[str, str | None]] = {
    "answer": ("answer", None), "question": ("question", None), "callback": ("callback", None), "ask_family": ("ask_family", None),
    "not_interested": ("not_interested", None), "wrong_person": ("wrong_number", None), "dnc": ("dnc", None), "dont_know": ("dont_know", None),
    "hold": ("hold", None), "hurry": ("hurry", None), "feedback": ("feedback", None), "repeat": ("repeat", None), "issue": ("issue", None),
    "language": ("language", None), "annoyance": ("complaint", None), "already_installed": ("already_installed", None),
    **{t: ("objection", t) for t in ("price", "monsoon", "maintenance", "roof_safety", "think_later", "trust", "competitor")},
}
ASKING_STAGES = ("bill", "meter", "roof_type", "roof_pipe", "roof_area", "property", "noc", "location", "name_match", "discom", "timeline", "finance")
STAGE_ONLY = {  # labels that make sense only at some stages; any other label is fine at any stage but "ended"
    "dont_know": ASKING_STAGES,
    "wrong_person": ("identity", "opening", "interest"),
}
DEFAULT_THRESHOLD = 0.7  # of the NORMALISED score: the candidate's share of the chooser's probability over the candidates on offer (see decide)
DEFAULT_MARGIN = 0.2  # the best candidate's normalised score must beat the next different one by this much
DEFAULT_MIN_CONF = 0.6


def normalise(ranked: list[dict]) -> list[dict]:
    """The chooser's scores are probabilities over ALL its acts (24+), so the best of a few candidates is often 0.05-0.25. What matters is how the
    candidates compare with each other: each gets its share of the total over the candidates on offer (they sum to 1). `raw` keeps the original."""
    total = sum(r["score"] for r in ranked)
    return [{"id": r["id"], "score": round(r["score"] / total, 4) if total > 0 else 0.0, "raw": r["score"]} for r in ranked]


def decide(chooser, candidates: list[str], context: dict, threshold: float = DEFAULT_THRESHOLD, script_version: int | None = None,
           margin: float = DEFAULT_MARGIN) -> dict:
    """{id, score, guess, reason, ranked (all candidates, best first, scores normalised over the candidates), label_support, chooser_version}.
    `context`: label (the customer's label), summary (call summary tokens), prev_line (the bot's previous line id). reason is None when the pick is the
    chooser's own, else why the controller's first candidate was kept: no_candidates, no_label, label_unseen (under MIN_SUPPORT training turns),
    below_threshold (best normalised score under `threshold`) or low_margin (the best does not beat the next different score by `margin`)."""
    label = context.get("label")
    if not candidates:
        return {"id": None, "score": 0.0, "guess": True, "reason": "no_candidates", "ranked": [], "label_support": 0, "chooser_version": None}
    version = chooser.meta.get("version")
    if not label:
        return {"id": candidates[0], "score": 0.0, "guess": True, "reason": "no_label", "ranked": [], "label_support": 0, "chooser_version": version}
    info = chooser.rank_with_info(candidates, label, context.get("summary") or "", prev_act_of(context.get("prev_line"), script_version or chooser.script_version),
                                  script_version)
    ranked = normalise(info["ranked"])
    scores = {r["id"]: r["score"] for r in ranked}
    out = {"ranked": ranked, "label_support": info["label_support"], "chooser_version": version}
    keep = {"id": candidates[0], "score": scores.get(candidates[0], 0.0), "guess": True}
    if info["guess"]:
        return {**keep, "reason": "label_unseen", **out}
    best = ranked[0]
    if best["score"] < threshold:
        return {**keep, "reason": "below_threshold", **out}
    lower = next((r["score"] for r in ranked if r["score"] < best["score"]), 0.0)  # candidates of the same act tie: they are the same move
    if best["score"] - lower < margin and len(ranked) > 1:
        return {**keep, "reason": "low_margin", **out}
    return {"id": best["id"], "score": best["score"], "guess": False, "reason": None, **out}


def choose(chooser, candidates: list[str], context: dict, threshold: float = DEFAULT_THRESHOLD, script_version: int | None = None,
           margin: float = DEFAULT_MARGIN) -> tuple[str | None, float, bool]:
    d = decide(chooser, candidates, context, threshold, script_version, margin)
    return d["id"], d["score"], d["guess"]


def allowed_at(label: str, stage: str | None) -> bool:
    if label not in DECISIONS or stage == "ended":
        return False
    only = STAGE_ONLY.get(label)
    return only is None or stage in only


# What each label is about, in words a customer would recognise, for the clarifying question when Samvaad is unsure ("माफ़ कीजिए, आप price के बारे में कह रहे हैं?")
CLARIFY_TOPIC = {"price": "price", "think_later": "थोड़ा समय लेकर सोचने", "trust": "company के भरोसे", "roof_safety": "छत की safety", "monsoon": "बारिश", "maintenance": "maintenance",
                 "competitor": "दूसरी कंपनी", "not_interested": "अभी interest न होने", "callback": "बाद में call करने", "question": "कुछ पूछने", "hurry": "जल्दी में होने",
                 "annoyance": "बार-बार call आने", "repeat": "बात दोबारा सुनने", "hold": "कुछ देर रुकने", "dnc": "call बंद करने", "wrong_person": "गलत नंबर"}


def clarify_question(candidates: list[dict]) -> str | None:
    """One short question that names what the top candidate says the customer is about (None when there is nothing to name): the controller asks it instead of answering
    the wrong thing, and the customer's yes or no settles it. A second candidate, when there is one, is the alternative to try if the answer is no."""
    topic = next((CLARIFY_TOPIC[c["label"]] for c in candidates if c.get("label") in CLARIFY_TOPIC), None)
    return f"माफ़ कीजिए, आप {topic} के बारे में कह रहे हैं?" if topic else None


def assist(model, text: str, context: dict, stage: str | None, min_conf: float = DEFAULT_MIN_CONF, thresholds: dict | None = None) -> dict | None:
    """`context`: prev, prev_customer, stage, topic, summary (what the model was trained to use; missing keys are fine).

    With `thresholds` (precision.py: {label: {threshold}}, a label without a threshold is never acted on) the reading is PRECISION-FIRST: below its label's threshold Samvaad does
    not guess. It returns {"unsure": True, "intent": None, "label": "unsure", "candidates": [top two {label, intent, detected, confidence}], "clarify": <the question>, ...} and
    the controller asks that one short question instead of answering. "other" and "answer" never need a clarification. None when the model has nothing to say at all."""
    if model is None or not (text or "").strip():
        return None
    try:
        ctx = {**context, "stage": context.get("stage") or stage}
        reading = model.timed_predict(text, ctx)
        probs = model.predict_proba([text], [ctx])[0] if thresholds is not None else None
    except Exception:
        return None
    label, confidence = str(reading["label"]), float(reading["confidence"])
    if thresholds is not None:
        t = (thresholds.get(label) or {}).get("threshold")
        if t is None or confidence < t:
            if label in ("other", "answer") or not allowed_at(label, stage):
                return None  # nothing to clarify: the controller carries on as it would
            order = sorted(range(len(probs)), key=lambda i: -probs[i])[:2]
            candidates = [{"label": str(model.classes[i]), "intent": DECISIONS[str(model.classes[i])][0] if str(model.classes[i]) in DECISIONS else None,
                           "detected": DECISIONS[str(model.classes[i])][1] if str(model.classes[i]) in DECISIONS else None, "confidence": round(float(probs[i]), 4)} for i in order]
            return {"unsure": True, "intent": None, "detected": None, "label": "unsure", "confidence": round(confidence, 4), "candidates": candidates,
                    "clarify": clarify_question(candidates), "ms": reading.get("ms"), "model_version": reading.get("model_version")}
    if confidence < min_conf or not allowed_at(label, stage):
        return None
    intent, detected = DECISIONS[label]
    return {"intent": intent, "detected": detected, "label": label, "confidence": round(confidence, 4), "ms": reading.get("ms"),
            "model_version": reading.get("model_version")}


def warm(chooser=None, intent=None) -> None:
    """Run each model once before the call starts: the first prediction of a loaded scikit-learn model costs ~100 ms (lazy set-up), which must not land on a
    customer's turn."""
    try:
        if chooser is not None and chooser.acts:
            decide(chooser, ["ask_bill", "ask_meter"], {"label": "answer", "summary": "turns=1", "prev_line": "ask_bill"})
        if intent is not None:
            assist(intent, "haan ji", {}, "bill", 1.1)
    except Exception:  # a failed warm-up changes nothing: the models are still usable
        pass


def load_thresholds(directory, version: str) -> dict | None:
    """The per-label thresholds calibrated for an intent model (train.precision writes DATA_DIR/models/intent-thresholds-<version>.json), or None when there are none:
    then assist() behaves as before (a fixed minimum confidence, no "unsure")."""
    import json
    from pathlib import Path

    path = Path(directory) / f"intent-thresholds-{version}.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))["thresholds"] if path.is_file() else None
    except Exception:
        return None
