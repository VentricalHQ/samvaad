"""Text normalisation for the intent classifier, used identically in training and at predict time (it is the vectorizers' preprocessor).

`classifier_normalize` evens out spelling variants the speech model and the library disagree on (महंगा / महँगा, ज़ / ज, long and short vowels,
stretched words). `skeleton` is a consonant skeleton in Latin letters, the same for Devanagari and Roman Hindi ("महंगा", "mehenga" and "mehnga"
all give "mhng"), so the two scripts share features. Neither is used by the rule parsers, whose own `normalize` is unchanged.
"""
import re
import unicodedata

from voice_agent.nlu.parsers import normalize

_VOWEL_MAP = str.maketrans({"ँ": "ं", "ी": "ि", "ू": "ु", "ई": "इ", "ऊ": "उ", "ॉ": "ो", "ऑ": "ओ", "ऍ": "ए", "ॅ": "े", "‍": None, "‌": None})


def classifier_normalize(text: str) -> str:
    t = normalize(text or "").translate(_VOWEL_MAP)
    t = re.sub(r"([aeiou])\1+", r"\1", t)  # "haan" -> "han", "theek" -> "thek"
    t = re.sub(r"([^\W\d_])\1{2,}", r"\1\1", t)  # "kyaaaa" -> "kyaa" (letters only: 3000 stays 3000)
    return t


_CONSONANTS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n", "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "n", "ट": "t", "ठ": "th", "ड": "d",
    "ढ": "dh", "ण": "n", "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n", "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m", "य": "y",
    "र": "r", "ल": "l", "व": "v", "श": "sh", "ष": "sh", "स": "s", "ह": "h", "ळ": "l", "ं": "n", "ः": "h",
}
_LATIN_FOLD = str.maketrans({"w": "v", "z": "j", "q": "k", "f": "p"})
_DEVANAGARI = re.compile(r"[ऀ-ॿ]")


def skeleton(text: str) -> str:
    """Consonants only, Latin letters: vowels and virama dropped, ं ँ -> n, repeats collapsed. Digits and spaces kept."""
    out = []
    for ch in classifier_normalize(text):
        if ch in _CONSONANTS:
            out.append(_CONSONANTS[ch])
        elif _DEVANAGARI.match(ch):
            continue  # vowels, matras, virama, other marks
        elif ch in "aeiou":
            continue
        elif unicodedata.category(ch).startswith("M"):
            continue
        else:
            out.append(ch.translate(_LATIN_FOLD))
    return re.sub(r"([a-z])\1+", r"\1", " ".join("".join(out).split()))


def skeleton_words(text: str, min_len: int = 3) -> str:
    """The skeleton's words of at least `min_len` letters (digits kept): a one- or two-letter skeleton ("hn", "h") stands for too many different words."""
    return " ".join(w for w in skeleton(text).split() if len(w) >= min_len or w.isdigit()) or "_"  # "_": never an empty document or vocabulary
