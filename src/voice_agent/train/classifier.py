"""A small, fast, CPU-only intent classifier that runs in shadow next to the live decision.

Character n-grams (2-5) of the normalised text plus word unigrams, TF-IDF weighted, into a balanced logistic
regression. No GPU, no network, about a millisecond per prediction. It never decides anything: its prediction is
stored on the turn and compared with the live decision afterwards.
"""
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import joblib
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, Pipeline
from sklearn.preprocessing import FunctionTransformer

from voice_agent.train.textnorm import classifier_normalize as normalize, skeleton_words


# Words and marks that make a remark a question (Hinglish and Devanagari). n-grams alone confuse short questions with answers.
QUESTION_WORDS = re.compile(r"\?|\b(kya|kitn[aei]|kaise|kab|kahan|kyun|kyon|kaun|kaunsa|konsa|kis|batao|bataiye|samjhao|hai kya|hota hai|milta)\b"
                            r"|क्या|कितन[ाीे]|कैसे|कब|कहाँ|कहां|क्यों|कौन|कौनसा|बताइए|बताओ|समझाइए|मिलता|होता है")


def question_features(texts):
    """[has a question word, has a question mark] per text."""
    return [[1.0 if QUESTION_WORDS.search(t.lower()) else 0.0, 1.0 if "?" in t else 0.0] for t in texts]


# Context a call can give next to the remark itself. A model uses the groups it was trained with; anything not given is blank.
#   prev           the agent's previous line (the question being answered)
#   prev_customer  the customer's previous turn ("ये process" only makes sense after the last one)
#   stage          the controller's current stage (live calls only)
#   topic          the last answered topic (live calls only)
#   summary        tokens of the call so far (train.summary): stage, fields collected and pending, objections, topics
GROUPS = ("prev", "prev_customer", "stage", "topic", "summary")
SEP = "\x1f"  # a context model takes "<remark><SEP>prev<SEP>prev_customer<SEP>stage<SEP>topic<SEP>summary" as its text


class _Field:
    """Picks one part out of a context document (a class, so the pipeline pickles)."""

    def __init__(self, index: int):
        self.index = index

    def __call__(self, docs):
        out = []
        for d in docs:
            parts = d.split(SEP)
            out.append(parts[self.index] if self.index < len(parts) else "")
        return out


class _Cross:
    """Tokens pairing a short reply with the last words of a context field ("haan|नाम"): a linear model cannot learn that from separate parts."""

    def __init__(self, index: int):
        self.index = index

    def __call__(self, doc: str) -> list[str]:
        parts = doc.split(SEP)
        mine = normalize(parts[0]).split()
        theirs = normalize(parts[self.index] if self.index < len(parts) else "").split()[-6:]
        return [f"{a}|{b}" for a in mine for b in theirs] if len(mine) <= 4 else []


def _words():
    return TfidfVectorizer(analyzer="word", ngram_range=(1, 2), token_pattern=r"\S+", preprocessor=normalize, sublinear_tf=True)


SKELETON_WEIGHT = 0.5


def build_pipeline(groups: tuple[str, ...] = ()) -> Pipeline:
    context = bool(groups)

    def on_text(vectorizer):
        return Pipeline([("part", FunctionTransformer(_Field(0))), ("vec", vectorizer)]) if context else vectorizer

    parts = [
        ("char", on_text(TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), preprocessor=normalize, sublinear_tf=True))),
        # whitespace words: Python's \w drops the combining marks of Devanagari, so the default token pattern would split them
        ("word", on_text(TfidfVectorizer(analyzer="word", ngram_range=(1, 1), token_pattern=r"\S+", preprocessor=normalize,
                                         sublinear_tf=True))),
        # consonant skeleton words: Devanagari and Roman Hindi share features ("महंगा" and "mehenga" are both "mhng"); down-weighted, because
        # skeletons are lossy and at full weight they cost accuracy on short Roman answers
        ("skeleton", on_text(TfidfVectorizer(analyzer="word", token_pattern=r"\S+", preprocessor=skeleton_words, sublinear_tf=True))),
        ("question", Pipeline([("part", FunctionTransformer(_Field(0))), ("f", FunctionTransformer(question_features))])
         if context else FunctionTransformer(question_features)),
    ]
    for group in groups:
        index = GROUPS.index(group) + 1
        parts.append((group, Pipeline([("part", FunctionTransformer(_Field(index))), ("vec", _words())])))
        parts.append((f"{group}_cross", TfidfVectorizer(analyzer=_Cross(index), sublinear_tf=True)))
    return Pipeline([("features", FeatureUnion(parts, transformer_weights={"skeleton": SKELETON_WEIGHT})),
                     ("clf", LogisticRegression(class_weight="balanced", max_iter=2000, C=10.0))])


class IntentClassifier:
    def __init__(self, pipeline: Pipeline | None = None, meta: dict | None = None):
        self.pipeline = pipeline
        self.meta = meta or {}

    @property
    def classes(self) -> list[str]:
        return list(self.pipeline.classes_) if self.pipeline is not None else []

    @property
    def version(self) -> str | None:
        """The registry version stamped by train.run ("v3"), or None for a model that was not made by it. It lives in meta["version"]."""
        return self.meta.get("version")

    @property
    def groups(self) -> tuple[str, ...]:
        """The context groups this model was trained with (older models: "context" meant just the previous agent line)."""
        return tuple(self.meta.get("groups") or (("prev",) if self.meta.get("context") else ()))

    def _docs(self, texts: list[str], contexts: list[dict | None] | None = None) -> list[str]:
        if not self.groups:
            return texts
        contexts = contexts or [None] * len(texts)
        return [SEP.join([t] + [str((c or {}).get(g) or "") for g in GROUPS]) for t, c in zip(texts, contexts)]

    def fit(self, texts: list[str], labels: list[str], contexts: list[dict | None] | None = None, groups: tuple[str, ...] | None = None,
            dropout: float = 0.0, seed: int = 0) -> "IntentClassifier":
        """`contexts`: a dict of context (see GROUPS) per text. `groups`: which of them the model uses (default: those given).
        `dropout`: chance of blanking each context field of a training row, so the model also works when a field is missing."""
        if len(set(labels)) < 2:
            raise ValueError("need at least two classes to train")
        if groups is None:
            groups = tuple(g for g in GROUPS if contexts and any((c or {}).get(g) for c in contexts))
        if contexts is not None:  # a group no training row has a value for cannot be learned (and its vectorizer would be empty)
            groups = tuple(g for g in groups if any((c or {}).get(g) for c in contexts))
        self.meta["groups"], self.meta["context"] = list(groups), bool(groups)
        if dropout and contexts:
            import random

            rng = random.Random(seed)
            contexts = [{g: (None if rng.random() < dropout else (c or {}).get(g)) for g in groups} for c in contexts]
        self.pipeline = build_pipeline(tuple(groups)).fit(self._docs(texts, contexts), labels)
        from voice_agent.train.lang import LANGUAGES

        self.meta["languages"] = {k: LANGUAGES[k] for k in ("supported", "partial", "unsupported", "notes")}  # what this model says it covers
        self.meta.update({"trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "n_samples": len(texts),
                          "classes": self.classes})
        return self

    def predict_proba(self, texts: list[str], contexts: list[dict | None] | None = None):
        return self.pipeline.predict_proba(self._docs(texts, contexts))

    def predict_many(self, texts: list[str], contexts: list[dict | None] | None = None) -> list[tuple[str, float]]:
        probabilities = self.predict_proba(texts, contexts)
        classes = self.classes
        return [(classes[row.argmax()], float(row.max())) for row in probabilities]

    def predict(self, text: str, context: dict | None = None) -> tuple[str, float]:
        """(label, confidence) for one remark. `context` (see GROUPS) is used only by the groups the model was trained with."""
        return self.predict_many([text], [context])[0]

    def timed_predict(self, text: str, context: dict | None = None) -> dict:
        start = time.perf_counter()
        label, confidence = self.predict(text, context)
        return {"label": label, "confidence": round(confidence, 4), "ms": round(1000 * (time.perf_counter() - start), 2),
                "model_version": self.meta.get("version")}  # None for a model that was not made by train.run

    def params(self) -> dict:
        """What defines this model besides its data, for the registry."""
        return {"features": "char_wb 2-5 + word 1 tf-idf + consonant-skeleton words (x0.5) + question words", "text_normaliser": "textnorm.classifier_normalize", "classifier": "LogisticRegression", "C": 10.0,
                "class_weight": "balanced", "groups": list(self.groups)}

    # ---- storage (models live under DATA_DIR/models, never in git) ----------------------------------
    def save(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump({"pipeline": self.pipeline, "meta": self.meta}, path)
        return path

    @classmethod
    def load(cls, path: str | Path) -> "IntentClassifier":
        blob = joblib.load(path)
        return cls(blob["pipeline"], blob.get("meta", {}))
