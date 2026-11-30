"""Finding names in Devanagari text. The sheet gives names in Latin letters; the transcripts often write them in Devanagari ("Rajesh" -> "राजेश").

Both spellings are reduced to a consonant skeleton (vowels dropped, aspirates and the s/sh, t/ट, d/ड pairs merged), so "Shivesh" and "शिवेश"
meet at "svs". Separately, introductions ("मेरा नाम X है", "main X bol raha hoon", "my name is X") are caught by pattern whatever the name.
Places and other words are left alone. A name whose skeleton has only two letters (Ravi, Raj) is matched only before जी / सर / मैम.
"""
import re

_W = r"[\wऀ-ॿ]+"
_NOT_WORD = r"(?![\wऀ-ॿ])"

_DEV = {}
for letters, canon in (("कखक़ख़", "k"), ("गघग़", "g"), ("चछ", "c"), ("जझज़", "j"), ("टठतथ", "t"), ("डढदधड़ढ़", "d"), ("पफफ़", "p"), ("बभ", "b"),
                       ("मङ", "m"), ("नणञऩ", "n"), ("य", "y"), ("रऱ", "r"), ("लळ", "l"), ("व", "v"), ("सशष", "s"), ("ह", "h")):
    _DEV.update({ch: canon for ch in letters})
_DEV["ङ"] = "n"

_LATIN_DIGRAPHS = (("chh", "C"), ("ch", "C"), ("sh", "s"), ("kh", "k"), ("gh", "g"), ("jh", "j"), ("th", "t"), ("dh", "d"), ("ph", "p"), ("bh", "b"))
_LATIN_SINGLE = {"c": "k", "q": "k", "f": "p", "w": "v", "z": "j", "x": "ks", "C": "c"}

STOP = frozenset({"सर", "मैम", "जी", "साहब", "मैं", "मै", "मेरा", "नाम", "से", "और", "हां", "हाँ", "हम", "सोलर", "स्क्वायर", "सोलरस्क्वायर", "कंपनी",
                  "आप", "आपसे", "आपका", "आपकी", "main", "mai", "mera", "naam", "name", "ji", "sir", "madam", "mam", "maam", "se", "aur", "solar", "square",
                  "solarsquare", "company", "my", "is", "pe", "पे", "par", "पर", "me", "में", "registered", "रजिस्टर्ड", "nahi", "नहीं", "hai", "है",
                  "aap", "aapse", "hum", "ham", "wo", "vo", "woh", "usse", "unse", "kisi", "koi", "customer", "client", "hello", "hi", "namaste",
                  "namaskar", "ok", "okay", "haan", "han", "ha", "yes", "no", "thank", "thanks", "dhanyawad", "mr", "mrs", "ms", "miss", "dr",
                  "बोल", "बात", "कर", "रहा", "रही", "रहे", "हूँ", "हूं", "हैं", "था", "थी", "थे", "को", "का", "की", "के", "ने", "ना", "भी", "ही", "तो", "bol", "baat", "kar", "raha", "rahi", "rahe", "hoon", "tha", "thi", "the", "ko", "ka", "ki", "ke", "ne",
                  "नमस्ते", "नमस्कार", "हेलो", "ओके", "अच्छा", "वो", "वह", "उनसे", "उससे", "किसी", "कोई", "ग्राहक", "श्री", "श्रीमती", "मिस्टर", "मिसेज"})
HONORIFICS = frozenset({"जी", "सर", "मैम", "साहब", "भैया", "ji", "sir"})


def _collapse(letters: list[str]) -> str:
    out = []
    for ch in letters:
        if not out or out[-1] != ch:
            out.append(ch)
    return "".join(out)


def skeleton_devanagari(word: str) -> str:
    return _collapse([_DEV[c] for c in word if c in _DEV])


def skeleton_latin(word: str) -> str:
    s = re.sub(r"[^a-z]", "", word.lower())
    for pat, rep in _LATIN_DIGRAPHS:
        s = s.replace(pat, rep)
    s = "".join(_LATIN_SINGLE.get(c, c) for c in s)
    return _collapse([c for c in s if c not in "aeiou"])


class NameMatcher:
    """The skeletons of the given names (Latin or Devanagari words)."""

    def __init__(self, terms):
        long, short = set(), set()
        for term in terms:
            for word in re.findall(_W, str(term)):
                sk = skeleton_devanagari(word) if re.search(r"[ऀ-ॿ]", word) else skeleton_latin(word)
                if len(sk) >= 3:
                    long.add(sk)
                elif len(sk) == 2:
                    short.add(sk)
        self.long, self.short = long, short

    def scrub(self, text: str) -> str:
        if not (self.long or self.short):
            return text

        def replace(m: re.Match) -> str:
            word = m.group()
            if word in STOP:
                return word
            sk = skeleton_devanagari(word)
            if sk in self.long:
                return "[name]"
            if sk in self.short:
                nxt = re.match(rf"\s+({_W})", text[m.end():])
                if nxt and nxt.group(1) in HONORIFICS:
                    return "[name]"
            return word

        return re.sub(r"[ऀ-ॿ]+", replace, text)


def _trim(span: str, common=frozenset()) -> tuple[list[str], bool]:
    """(the words to keep before the name, whether a name is left): the name is what follows the last stop word (or word common across calls)."""
    words = span.split()
    last = max((i for i, w in enumerate(words) if w.lower() in STOP or w.lower() in common), default=-1)
    return words[:last + 1], last + 1 < len(words)


def _intro(common):
    def replace(m: re.Match) -> str:
        keep, has_name = _trim(m.group("span"), common)
        if not has_name:
            return m.group()
        return m.group("lead") + " ".join(keep + ["[name]"]) + m.group("tail")
    return replace


_LEAD = r"(?P<lead>(?:मेरा\s+नाम|मेरा\s+नेम|mera\s+naam|mera\s+name|my\s+name\s+is)\s+)"
_INTRO_PATTERNS = (
    # "मेरा नाम X है", "my name is X"
    re.compile(_LEAD + rf"(?P<span>{_W}(?:\s+{_W}){{0,2}}?)(?P<tail>(?=\s+(?:है|हैं|hai|hain|ji|जी){_NOT_WORD}|[,.?!]|$))", re.I),
    # "मैं X बोल रही हूँ", "X bol raha hoon"
    re.compile(rf"(?P<lead>)(?P<span>{_W}(?:\s+{_W}){{0,2}})(?P<tail>\s+(?:बोल|बात\s+कर|bol|baat\s+kar)\s*(?:रहा|रही|रहे|raha|rahi|rahe)\s*(?:हूँ|हूं|हु|था|थी|थे|hoon|hun|hu|tha|thi|the){_NOT_WORD})", re.I),
    # "मैं X सोलर स्क्वायर से ...", "main X SolarSquare se ..."
    re.compile(rf"(?P<lead>(?:मैं|मै|main|mai)\s+)(?P<span>{_W}(?:\s+{_W})??)(?P<tail>(?=\s+(?:सोलर|solar)))", re.I),
)


def scrub_introductions(text: str, common=frozenset()) -> str:
    for pattern in _INTRO_PATTERNS:
        text = pattern.sub(_intro(common), text)
    return text


def _maskable(word: str, common) -> bool:
    """Could this word be a name? Not a stop word, not common across calls; in Latin letters it must also be capitalised."""
    lw = word.lower()
    if len(word) < 2 or lw in STOP or lw in common or word == "name" or any(c.isdigit() for c in word):
        return False
    return bool(re.search(r"[\u0900-\u097F]", word)) or word[0].isupper()


_TITLE = re.compile(rf"(?P<title>(?<![\w\u0900-\u097F])(?:Mr|Mrs|Ms|Miss|Dr|Shri|Smt|श्री|श्रीमती|मिस्टर|मिसेज)\.?\s+)(?P<word>{_W})")


def scrub_titles(text: str, common=frozenset()) -> str:
    """"Mr. X", "श्री X" -> the name after the title."""
    return _TITLE.sub(lambda m: m["title"] + ("[name]" if _maskable(m["word"], common) else m["word"]), text)


def mask_adjacent(text: str, common=frozenset()) -> str:
    """A possible name right before or after a [name] (a surname, a first name) is masked too."""
    for _ in range(2):
        text = re.sub(rf"({_W})(\s+)(\[name\])", lambda m: ("[name]" if _maskable(m[1], common) else m[1]) + m[2] + m[3], text)
        text = re.sub(rf"(\[name\])(\s+)({_W})", lambda m: m[1] + m[2] + ("[name]" if _maskable(m[3], common) else m[3]), text)
    return text


def introduced(text: str) -> list[str]:
    """The name words of the introductions in `text` (so the rest of the call can be scrubbed of the same names)."""
    found: list[str] = []
    for pattern in _INTRO_PATTERNS:
        for m in pattern.finditer(text):
            keep, has_name = _trim(m.group("span"))
            if has_name:
                found += m.group("span").split()[len(keep):]
    return found
