"""Keyterm correction for Samvaad Suno: IndicConformer spells names the way it hears them, so a DISCOM, the company's name or a city can come out as a near miss of the spelling the
parsers and keyword nets know. After Suno's own text clean-up, a word (or two or three) that is a CLOSE match to a known term is replaced by it. Conservative on purpose: the same number of words,
at least 5 letters, the same first letter, a similarity of 0.84 or more; every change is returned so the turn can log it (turn.stt_corrections). Sarvam gets the vocabulary as `keyterms` at
recognition time; this is what a CTC model without hot-words can do afterwards.
"""
import re
from difflib import SequenceMatcher

# the term the parsers / vocabulary know -> Devanagari spellings of it (exact ones are mapped, near ones are fuzzy-matched)
BRAND_VARIANTS: dict[str, list[str]] = {
    "MSEDCL": ["एमएसईडीसीएल", "एम एस ई डी सी एल"], "BESCOM": ["बेस्कॉम", "बेसकॉम", "बैस्कॉम"], "TPDDL": ["टीपीडीडीएल", "टी पी डी डी एल"], "BSES": ["बीएसईएस", "बी एस ई एस"],
    "MPEB": ["एमपीईबी", "एम पी ई बी"], "UPPCL": ["यूपीपीसीएल", "यू पी पी सी एल"], "PSPCL": ["पीएसपीसीएल", "पी एस पी सी एल"], "JVVNL": ["जेवीवीएनएल", "जे वी वी एन एल"],
    "TSSPDCL": ["टीएसएसपीडीसीएल"], "Adani Electricity": ["अडानी इलेक्ट्रिसिटी", "अदानी इलेक्ट्रिसिटी"],
    "SolarSquare": ["सोलर स्क्वायर", "सोलरस्क्वायर", "सोलर स्क्वेयर", "सोलर स्क्वॉयर", "सोलर स्क्वेर"], "PM Surya Ghar": ["पीएम सूर्य घर", "पी एम सूर्य घर", "प्रधानमंत्री सूर्य घर"],
}
MIN_LETTERS = 5
MIN_RATIO = 0.84
MAX_WORDS = 3
PUNCT = "।,?!."


def _city_spellings() -> dict[str, str]:
    """{Devanagari spelling: the first Devanagari spelling of that city} from the city list the controller uses (flow/cities.py)."""
    try:
        from voice_agent.flow.cities import _ALIASES
    except Exception:
        return {}
    out: dict[str, str] = {}
    for _, names in _ALIASES.items():
        dev = [n for n in names if re.search(r"[ऀ-ॿ]", n)]
        for n in dev:
            out[n] = dev[0]
    return out


def _table() -> list[tuple[str, str, str]]:
    """[(spelling, replacement, kind)]"""
    rows = [(v, canonical, "term") for canonical, variants in BRAND_VARIANTS.items() for v in variants]
    rows += [(spelling, canonical, "city") for spelling, canonical in _city_spellings().items()]
    return rows


def correct_keyterms(text: str) -> tuple[str, list[dict]]:
    """(the text with close misses replaced, [{from, to, score, kind}]). Words that are already a known spelling of a city are left as they are."""
    words = text.split()
    rows = _table()
    known = {s for s, _, k in rows if k == "city"}
    out: list[str] = []
    changes: list[dict] = []
    i = 0
    while i < len(words):
        done = False
        for n in range(min(MAX_WORDS, len(words) - i), 0, -1):
            gram = " ".join(words[i:i + n])
            core = gram.strip(PUNCT)
            tail = gram[len(gram.rstrip(PUNCT)):]
            if len(core.replace(" ", "")) < MIN_LETTERS or core in known:
                continue
            best = None
            for spelling, replacement, kind in rows:
                if spelling.count(" ") != core.count(" ") or spelling[0] != core[0]:
                    continue
                score = 1.0 if spelling == core else SequenceMatcher(None, core, spelling).ratio()
                if score >= MIN_RATIO and (best is None or score > best[0]):
                    best = (score, replacement, kind, spelling)
            if best is not None and (best[2] != "city" or best[3] != core):
                if best[1] != core:
                    changes.append({"from": core, "to": best[1], "score": round(best[0], 2), "kind": best[2]})
                out.append(best[1] + tail)
                i += n
                done = True
                break
        if not done:
            out.append(words[i])
            i += 1
    return " ".join(out), changes
