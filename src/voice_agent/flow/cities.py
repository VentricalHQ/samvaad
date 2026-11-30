"""Cities: find the place in "मैं Bangalore में रहता हूँ और PIN 560093", and suggest the electricity companies (DISCOMs)
people there actually have, so the bot does not offer a Bangalore customer a Maharashtra example."""
import re

from voice_agent.nlu.parsers import normalize

# canonical name -> spellings a customer might use (Latin and Devanagari; matched after normalize())
_ALIASES: dict[str, list[str]] = {
    "Bangalore": ["bangalore", "bengaluru", "bengalooru", "bangaluru", "banglore", "बेंगलुरु", "बैंगलोर", "बंगलौर", "बंगलोर", "बेंगलूरु"],
    "Mumbai": ["mumbai", "bombay", "मुंबई", "बॉम्बे"],
    "Navi Mumbai": ["navi mumbai", "नवी मुंबई"],
    "Thane": ["thane", "ठाणे"],
    "Pune": ["pune", "poona", "पुणे"],
    "Nagpur": ["nagpur", "नागपुर"],
    "Nashik": ["nashik", "nasik", "नाशिक"],
    "Delhi": ["delhi", "new delhi", "दिल्ली"],
    "Noida": ["noida", "नोएडा"],
    "Gurgaon": ["gurgaon", "gurugram", "गुड़गांव", "गुरुग्राम"],
    "Hyderabad": ["hyderabad", "हैदराबाद"],
    "Chennai": ["chennai", "madras", "चेन्नई"],
    "Kolkata": ["kolkata", "calcutta", "कोलकाता"],
    "Ahmedabad": ["ahmedabad", "अहमदाबाद"],
    "Jaipur": ["jaipur", "जयपुर"],
    "Lucknow": ["lucknow", "लखनऊ"],
    "Kanpur": ["kanpur", "कानपुर"],
    "Bhopal": ["bhopal", "भोपाल"],
    "Indore": ["indore", "इंदौर"],
}

# what to suggest when asking "which electricity company?" (spoken to the customer)
_DISCOMS: dict[str, str] = {
    "Bangalore": "BESCOM",
    "Mumbai": "Adani, Tata Power, BEST या MSEDCL",
    "Navi Mumbai": "MSEDCL", "Thane": "MSEDCL", "Pune": "MSEDCL", "Nagpur": "MSEDCL", "Nashik": "MSEDCL",
    "Delhi": "BSES या Tata Power",
    "Noida": "NPCL", "Gurgaon": "DHBVN",
    "Hyderabad": "TSSPDCL", "Chennai": "TNEB", "Kolkata": "CESC", "Ahmedabad": "Torrent Power",
    "Jaipur": "JVVNL", "Lucknow": "UPPCL", "Kanpur": "UPPCL या KESCO",
    "Bhopal": "MPEB", "Indore": "MPEB",
}

_LOOKUP = {normalize(alias): city for city, aliases in _ALIASES.items() for alias in aliases}
_MAX_WORDS = max(len(a.split()) for a in _LOOKUP)
_WORD = re.compile(r"[\wऀ-ॿ]+")

# words around the place in a sentence: pronouns, verbs, particles, "pin code"...
# electricity companies a customer may name instead of a city: never a place
_DISCOM_WORDS = """tata power electricity adani bses bescom msedcl mseb mahavitaran uppcl kesco jvvnl tsspdcl tgspdcl mpeb best tneb
tangedco tnpdcl cesc torrent pspcl wbsedcl dgvcl ugvcl mgvcl pgvcl tpddl npcl dhbvn mppkvvcl महावितरण वाले wale""".split()
_FILLER = {normalize(w) for w in _DISCOM_WORDS} | {normalize(w) for w in """
main mai mein me mera meri mere hum hamara hamari hamare rehta rehti rehte rahta rahti rahte rehna hoon hun hu hai hain ho
tha thi aur and pin pincode code city shehar sheher shahar ka ki ke se from in at near live living lives i am my is the
number no ghar address location area ilaka jagah wala wali yahin yahan yaha ji haan ok okay bas sirf
मैं मै में मेरा मेरी मेरे हम हमारा हमारी हमारे रहता रहती रहते रहना हूँ हूं हैं है हो था थी और पिन पिनकोड कोड शहर का की के से घर पता
एरिया जगह जी हाँ हां ठीक यहीं यहाँ यहां वाला वाली
""".split()}


def find_city(text: str) -> tuple[str, str] | None:
    """(canonical city, the words as the customer spelled them) for the first known city in `text`, else None."""
    words = _WORD.findall(text or "")
    for i in range(len(words)):
        for n in range(min(_MAX_WORDS, len(words) - i), 0, -1):  # longest first: "navi mumbai" before "mumbai"
            surface = words[i:i + n]
            canonical = _LOOKUP.get(normalize(" ".join(surface)))
            if canonical:
                return canonical, " ".join(surface)
    return None


def extract_city(text: str) -> str:
    """The place the customer named, without the sentence around it. A known city wins; otherwise the words left once
    pronouns, verbs, "pin code" and numbers are dropped, preferring a Latin proper noun ("Whitefield")."""
    found = find_city(text)
    if found:
        return found[1]
    left = [w for w in _WORD.findall(text or "") if not w.isdigit() and normalize(w) not in _FILLER]
    proper = [w for w in left if w[:1].isascii() and w[:1].isupper()]
    return " ".join(proper or left)


def discom_example(city: str | None) -> str | None:
    """The DISCOMs to suggest to someone in `city` (as they said it), or None when we do not know the city."""
    found = find_city(city or "")
    return _DISCOMS.get(found[0]) if found else None
