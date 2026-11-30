"""Which language a remark is in, by a cheap heuristic, and what the models say they support.

Codes: hi (Hindi in Devanagari), hi-Latn (Romanised Hindi / Hinglish), hi-en (Hindi and English mixed in one remark), en (English only),
mr (Marathi: Devanagari with Marathi words; Roman Marathi has too few reliable markers and shows up as hi-Latn), none (no letters: digits, noise).
This is a heuristic for counting training rows and slicing accuracy, not a classifier to rely on for a single remark.
"""
import re
from collections import Counter

DEV = re.compile(r"[ऀ-ॿ]")
LAT = re.compile(r"[A-Za-z]")
MARATHI_DEV = {"आहे", "आहेत", "नाही", "काय", "मला", "तुम्ही", "आम्ही", "झाले", "झालं", "होतं", "नको", "पाहिजे", "म्हणून", "किती", "करायचं", "तुमचं",
               "माझं", "आमच्या", "बघा", "सांगा", "तुला", "आपण", "कसं", "केलं", "होईल", "पाहिजेत", "त्यांना", "आम्हाला", "तुम्हाला"}
MARATHI_ROMAN = {"aahe", "ahe", "pahije", "tumhi", "amhi", "mala", "tumhala", "amhala"}
ENGLISH = {"the", "is", "are", "was", "i", "you", "we", "it", "and", "or", "to", "of", "in", "for", "with", "this", "that", "my", "your", "what", "how", "can",
           "do", "does", "will", "would", "not", "have", "has", "need", "want", "please", "yes", "no", "ok", "okay", "thanks", "thank", "me", "be", "on", "at"}
ROMAN_HINDI = {"hai", "hain", "hoon", "ho", "nahi", "nahin", "kya", "ji", "haan", "han", "aap", "main", "mera", "mere", "meri", "toh", "to", "ka", "ki", "ke",
               "se", "ko", "ne", "par", "pe", "bahut", "abhi", "kal", "kuch", "kaise", "kitna", "kitni", "theek", "thik", "accha", "achha", "bilkul", "bhi"}

LANGUAGES = {  # what every model says about its coverage (Ashwin: Marathi is deferred)
    "supported": ["hi", "hi-Latn", "hi-en"],
    "partial": ["en"],
    "unsupported": ["mr", "other"],
    "names": {"hi": "Hindi (Devanagari)", "hi-Latn": "Romanised Hindi / Hinglish", "hi-en": "Hindi-English code-mix", "en": "English phrases inside Hinglish",
              "mr": "Marathi"},
    "notes": "en is partial: English phrases inside Hinglish work; full English sentences are untested. mr and every other language are not supported.",
}


def detect(text: str) -> str:
    text = text or ""
    dev, lat = len(DEV.findall(text)), len(LAT.findall(text))
    if dev + lat == 0:
        return "none"
    tokens = [t for t in re.split(r"[^\wऀ-ॿ']+", text.lower()) if t]
    if dev and any(t in MARATHI_DEV for t in tokens):
        return "mr"
    share = dev / (dev + lat)
    if share >= 0.8:
        return "hi"
    if share <= 0.2:
        if any(t in MARATHI_ROMAN for t in tokens) and not dev:
            return "hi-Latn"  # Roman Marathi cannot be told apart reliably
        hindi = sum(t in ROMAN_HINDI for t in tokens)
        english = sum(t in ENGLISH for t in tokens)
        return "en" if tokens and english / len(tokens) >= 0.5 and hindi == 0 else "hi-Latn"
    return "hi-en"


def language_counts(texts) -> dict[str, int]:
    return dict(Counter(detect(t) for t in texts))


def languages_record(texts=None, note: str | None = None) -> dict:
    """The `languages` block of a model record: the support statement plus, when the training texts are known, rows per language."""
    record = {**LANGUAGES, "training_rows": language_counts(texts) if texts is not None else None}
    if note:
        record["training_note"] = note
    return record


def by_language(model, rows: list[dict], context_of=lambda r: None) -> dict[str, dict]:
    """Accuracy per language over rows {text, label}: {lang: {n, accuracy}}."""
    from collections import defaultdict

    hits: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    predicted = model.predict_many([r["text"] for r in rows], [context_of(r) for r in rows])
    for r, (label, _) in zip(rows, predicted):
        h = hits[detect(r["text"])]
        h[0] += str(label) == r["label"]
        h[1] += 1
    return {lang: {"n": n, "accuracy": round(ok / n, 4)} for lang, (ok, n) in sorted(hits.items())}
