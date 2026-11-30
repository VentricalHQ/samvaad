"""Gender of the speaker's own first-person verbs in Hindi ("बता सकती हूँ" / "बता सकता हूँ"), and conversion either way.

Human callers use both forms, but a persona speaks in one (Pari feminine, Rohit masculine), so every training example is conditioned on a persona gender and its
text normalised to it. Only forms where the speaker is the subject are touched: a verb ending -ती/-ता/-ती थी followed by हूँ/हूं (first person), रही/रहा + हूँ/हूं/थी/था,
and the future -ूँगी/-ूँगा. The expert, the team, the product and the customer (आप) keep their own verbs: "आप तय करती हैं", "बचत होती है" are never changed.
"""
import re

_W = r"[\u0900-\u0963\u0966-\u097F]"  # Devanagari letters and signs, not the danda (।, ॥)
_BOUND = r"(?![\u0900-\u0963\u0966-\u097F\w])"
_HOON = r"(?:हूँ|हूं)"

# (feminine regex, masculine form of the match) pairs are built from one table: stem endings before a first-person auxiliary
_F_ING = re.compile(rf"(?P<stem>{_W}*?)ती(?P<aux>\s+{_HOON}){_BOUND}")  # करती हूँ, सकती हूँ, देती हूँ
_M_ING = re.compile(rf"(?P<stem>{_W}*?)ता(?P<aux>\s+{_HOON}){_BOUND}")
_F_RAHI = re.compile(rf"(?<!{_W})रही(?P<aux>\s+(?:{_HOON}|थी)){_BOUND}")
_M_RAHA = re.compile(rf"(?<!{_W})रहा(?P<aux>\s+(?:{_HOON}|था)){_BOUND}")
_F_FUT = re.compile(rf"(?P<stem>{_W}*?)(?P<u>ूँ|ूं)गी{_BOUND}")  # करूँगी, दूँगी
_M_FUT = re.compile(rf"(?P<stem>{_W}*?)(?P<u>ूँ|ूं)गा{_BOUND}")


def first_person_gender(text: str) -> str | None:
    """"female", "male", "mixed" (both forms in the text) or None (no first-person form)."""
    fem = bool(_F_ING.search(text) or _F_RAHI.search(text) or _F_FUT.search(text))
    masc = bool(_M_ING.search(text) or _M_RAHA.search(text) or _M_FUT.search(text))
    return "mixed" if fem and masc else "female" if fem else "male" if masc else None


def to_gender(text: str, gender: str) -> str:
    """The text with the speaker's own first-person forms in `gender` ("female" or "male")."""
    if gender not in ("female", "male"):
        raise ValueError(gender)
    if gender == "male":
        text = _F_ING.sub(lambda m: f"{m['stem']}ता{m['aux']}", text)
        text = _F_RAHI.sub(lambda m: f"रहा{m['aux'].replace('थी', 'था')}", text)
        return _F_FUT.sub(lambda m: f"{m['stem']}{m['u']}गा", text)
    text = _M_ING.sub(lambda m: f"{m['stem']}ती{m['aux']}", text)
    text = _M_RAHA.sub(lambda m: f"रही{m['aux'].replace('था', 'थी')}", text)
    return _M_FUT.sub(lambda m: f"{m['stem']}{m['u']}गी", text)
