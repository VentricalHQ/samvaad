"""Extra masking for transcribed speech (Whisper writes numbers as words) and the check that nothing identifying is left before text is stored or sent.

- spoken numbers: five or more number tokens in a row (words in Hindi, English or romanised Hindi, digits, [number]) become [number]
- addresses: the number after "मकान नंबर" / "flat no" / "plot no" ..., what follows "गली" / "sector" / "block" ..., and the word before "colony" / "नगर" / "road" ... become [address]
- assert_masked(): raises MaskingError if a 5+ digit run, an email, a run of number words or a known name is still in the text
"""
import re

from voice_agent.ingest.names import STOP, NameMatcher

_W = r"[\wऀ-ॿ]"
_NUMBER_WORDS = ("शून्य जीरो ज़ीरो एक दो तीन चार पांच पाँच छह छः छे छै सात आठ नौ नो नव डबल ट्रिपल "
                 "zero one two three four five six seven eight nine oh double triple "
                 "shunya ek do teen char chaar paanch panch chhe chhah saat aath nau nav").split()
_NUM_TOKEN = rf"(?:{'|'.join(map(re.escape, _NUMBER_WORDS))}|\d+|\[number\])"
_RUN = re.compile(rf"(?<!{_W})(?:{_NUM_TOKEN}(?!{_W})[\s,.\-]*){{5,}}", re.I)

_FUNCTION = frozenset("में पे पर से है हैं का की के को ना और तो वाली वाला वाले mein me pe par se hai ka ki ke ko aur to wali wala wale".split()) | STOP
_TOK = r"[\w\u0900-\u097F\-/]+"
_NUMBERISH = r"(?:नंबर|नम्बर|नं\.?|no\.?|number)"
_HOUSE = re.compile(rf"(?P<k>(?<!{_W})(?:मकान|घर|फ्लैट|फ़्लैट|flat|house|plot|प्लॉट|ward|वार्ड|room|रूम)\s*{_NUMBERISH}\s*)(?P<v>" + _TOK + ")", re.I)
_STREET = re.compile(rf"(?P<k>(?<!{_W})(?:गली|gali|lane|सेक्टर|sector|ब्लॉक|block|street|स्ट्रीट)\s+(?:{_NUMBERISH}\s*)?)(?P<v>{_TOK}(?:\s+{_TOK})?)", re.I)
_PLACE = re.compile(rf"(?P<v>(?<!{_W}){_TOK})(?P<k>\s+(?:colony|कॉलोनी|nagar|नगर|vihar|विहार|mohalla|मोहल्ला|enclave|road|रोड|chowk|चौक)(?!{_W}))", re.I)

_DIGIT_RUN = re.compile(r"\d(?:[ -]?\d){4,}")
_EMAIL = re.compile(r"[\w.+-]*@[\w.-]+")


class MaskingError(ValueError):
    """Something identifying survived the masking."""


def mask_spoken_numbers(text: str) -> str:
    return " ".join(_RUN.sub("[number] ", text).split())


def mask_addresses(text: str) -> str:
    text = _HOUSE.sub(lambda m: m["k"] + "[address]", text)

    def street(m):
        words = m["v"].split()
        n = 0
        while n < len(words) and words[n].lower() not in _FUNCTION and words[n] != "[address]":
            n += 1
        if n == 0:
            return m["k"] + m["v"]
        return m["k"] + " ".join(["[address]"] + words[n:])
    text = _STREET.sub(street, text)
    return _PLACE.sub(lambda m: ("[address]" if (m["v"].lower() not in _FUNCTION and m["v"] != "address" and not m["v"].isdigit()) else m["v"]) + m["k"], text)


def counts(text: str) -> dict:
    """How many of each placeholder the text holds."""
    return {k: text.count(f"[{k}]") for k in ("number", "email", "name", "address")}


def assert_masked(text: str, names=()) -> None:
    """Raise MaskingError if the text still holds a 5+ digit run, an email, a run of number words, or one of `names` (Latin or Devanagari spelling)."""
    if _DIGIT_RUN.search(text):
        raise MaskingError("a run of digits is left")
    if _EMAIL.search(text):
        raise MaskingError("an email is left")
    if _RUN.search(text):
        raise MaskingError("a run of number words is left")
    names = [n for n in names if n and len(str(n).strip()) >= 2]
    if names:
        if NameMatcher(names).scrub(text) != text:
            raise MaskingError("a known name is left (by sound)")
        for term in {w for n in names for w in re.findall(_W + "+", str(n)) if len(w) >= 3}:
            if re.search(rf"(?<!{_W}){re.escape(term)}(?!{_W})", text, re.I):
                raise MaskingError("a known name is left")
