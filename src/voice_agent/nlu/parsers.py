"""Deterministic fast-path parsers: confident answers skip the LLM; anything unsure returns None."""
import re
import unicodedata
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta

from voice_agent.nlu.types import Intent, Interpretation, Sentiment

_DEV_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def normalize(text: str) -> str:
    """Lowercase, strip nukta (ज़→ज), ASCII digits, drop punctuation except decimal points, collapse spaces."""
    t = unicodedata.normalize("NFD", text).replace("़", "")
    t = unicodedata.normalize("NFC", t).lower().translate(_DEV_DIGITS)
    t = re.sub(r"(?<=\d),(?=\d)", "", t)  # 2,500 -> 2500
    t = re.sub(r"['’`]", "", t)  # don't -> dont
    t = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", t)  # keep only 2.5-style dots
    t = "".join(
        ch if ch.isalnum() or ch == "." or ch.isspace() or unicodedata.category(ch).startswith("M") else " "
        for ch in t
    )
    return " ".join(t.split())


# ---------------------------------------------------------------- numbers

_WORDS: dict[str, float] = {}
for _val, _names in {
    1: "एक ek", 2: "दो do", 3: "तीन teen", 4: "चार char chaar", 5: "पांच पाँच panch paanch",
    6: "छह छः छे chhe chah", 7: "सात saat", 8: "आठ aath", 9: "नौ nau", 10: "दस das",
    20: "बीस bees", 25: "पच्चीस pachees pachchis", 30: "तीस tees", 35: "पैंतीस paintees",
    40: "चालीस chalis", 45: "पैंतालीस paintalis", 50: "पचास pachas pachaas",
    60: "साठ saath", 70: "सत्तर sattar", 75: "पचहत्तर pachhattar", 80: "अस्सी assi", 90: "नब्बे nabbe",
    1.5: "डेढ dedh", 2.5: "ढाई dhai dhaai",
}.items():
    for _n in _names.split():
        _WORDS[_n] = _val

_MULTS = {"सौ": 100, "sau": 100, "हजार": 1000, "hazaar": 1000, "hajar": 1000, "hazar": 1000,
          "लाख": 100000, "lakh": 100000, "lac": 100000}
_ENGLISH_MULTS = {"thousand": 1000, "thousands": 1000}  # only after a digit ("4 thousand"): "one thousand" stays with the LLM
_MODIFIERS = {"साढे": 0.5, "saadhe": 0.5, "sadhe": 0.5, "saade": 0.5, "पौने": -0.25, "paune": -0.25}
_DIGITS = re.compile(r"^\d+(\.\d+)?$")
_UNIT_TOKENS = {"gaj", "गज", "sqft", "sq", "square", "फीट", "feet", "ft", "by", "बाय", "x"}


def _groups(text: str) -> list[tuple[float, bool, str | None]]:
    """Number groups in text: (value, used_multiplier, token_after)."""
    toks = normalize(text).split()
    out: list[tuple[float, bool, str | None]] = []
    total = cur = pending = 0.0
    started = mult = False
    last_unit = False  # previous token was a bare 1-10 number word

    def flush(next_tok: str | None) -> None:
        nonlocal total, cur, pending, started, mult
        if started and (total or cur):
            out.append((total + cur, mult, next_tok))
        total = cur = pending = 0.0
        started = mult = False

    for i, tok in enumerate(toks):
        if tok in _WORDS and 1 <= _WORDS[tok] <= 10 and last_unit:
            continue  # "do teen hazaar" is a range (2-3 thousand): keep the lower bound
        last_unit = tok in _WORDS and 1 <= _WORDS[tok] <= 10
        if tok in _MODIFIERS:
            pending = _MODIFIERS[tok]
            started = True
        elif _DIGITS.match(tok) or tok in _WORDS:
            if _DIGITS.match(tok) and cur:
                flush(tok)
            cur += (float(tok) if _DIGITS.match(tok) else _WORDS[tok]) + pending
            pending = 0.0
            started = True
        elif tok in _ENGLISH_MULTS and cur:
            total += cur * _ENGLISH_MULTS[tok]
            cur = 0.0
            mult = True
        elif tok in _MULTS:
            m = _MULTS[tok]
            if m == 100:
                cur = (cur or 1) * 100
            else:
                total += (cur or 1) * m
                cur = 0.0
                mult = True
            started = True
        else:
            flush(tok)
    flush(None)
    return _merge_ranges(out)


# Words that say "I'm here / pardon?" but answer nothing. Matched on normalize()d tokens.
_PICKUP = {"namaste", "namaskar", "pranam", "hello", "hallo", "hi", "hey", "boliye", "boliyega", "bolo",
           "bataiye", "batao", "नमस्ते", "नमस्कार", "प्रणाम", "हेलो", "हैलो", "हलो", "हाय", "बोलिए", "बोलिये",
           "बोलो", "बताइए", "बताओ"}
_FILLER = _PICKUP | {
    "ji", "jee", "haan", "han", "haa", "ha", "hmm", "hm", "hmmm", "mm", "umm", "um", "uh", "ah", "oh", "sorry",
    "kya", "ok", "okay", "achha", "accha", "theek", "thik", "sahi", "bilkul", "yes", "yeah", "sir", "madam", "mam",
    "जी", "हाँ", "हां", "हा", "हम्म", "हम्मम", "हूँ", "हूं", "सॉरी", "क्या", "ओके", "ठीक", "अच्छा", "सही", "बिल्कुल",
    "सर", "मैडम",
}


def substantive_words(text: str) -> list[str]:
    """The words of `text` left after removing greetings and fillers."""
    return [t for t in normalize(text).split() if t not in _FILLER]


def is_pickup(text: str) -> bool:
    """Only greeting/filler words, at least one of them a greeting ("namaste", "hello", "boliye"): the customer
    has picked up and is listening."""
    toks = normalize(text).split()
    return bool(toks) and all(t in _FILLER for t in toks) and any(t in _PICKUP for t in toks)


_ENGLISH_NUMBER_WORDS = set(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand lakh lakhs "
    "lac million half couple".split()
)


def has_number(text: str) -> bool:
    """Did the customer say any number at all (digits, Hindi or English words)? Used to distrust numbers the LLM
    claims they said."""
    t = normalize(text)
    if re.search(r"\d", t):
        return True
    return any(tok in _WORDS or tok in _MULTS or tok in _MODIFIERS or tok in _ENGLISH_NUMBER_WORDS for tok in t.split())


_RANGE_SEPS = {"se", "से", "to", "tak"}


def _merge_ranges(groups: list[tuple[float, bool, str | None]]) -> list[tuple[float, bool, str | None]]:
    """"3 se 4000" / "2 se 3 hazaar" / "3 to 4 thousand" is a range: keep the lower bound, with the thousand (or lakh)
    that only the upper bound spells out ("approximately 3 से 4000" is 3000, not 4000)."""
    out, i = [], 0
    while i < len(groups):
        value, used_mult, nxt = groups[i]
        if i + 1 < len(groups) and nxt is not None and (nxt in _RANGE_SEPS or (_DIGITS.match(nxt) and value < 100)):
            upper, upper_mult, after = groups[i + 1]
            scale = 1
            if value < 100 and not used_mult:
                scale = 100000 if upper >= 100000 and upper % 100000 == 0 else 1000 if upper >= 1000 else 1
                if value * scale > upper:
                    scale = 1
            if nxt in _RANGE_SEPS or scale > 1:
                out.append((value * scale, used_mult or scale > 1, after))
                i += 2
                continue
        out.append(groups[i])
        i += 1
    return out


def parse_number(text: str) -> float | None:
    groups = _groups(text)
    return groups[0][0] if groups else None


_ELECTRICITY_UNITS = {"unit", "units", "यूनिट", "यूनिट्स", "kwh", "kw", "kilowatt", "watt", "वाट"}  # "300 unit": electricity used, not rupees


def _parse_bill(text: str) -> int | None:
    for value, used_mult, nxt in _groups(text):
        if nxt in _UNIT_TOKENS or nxt in _ELECTRICITY_UNITS:
            continue
        if used_mult or value >= 100:
            return int(round(value))
    return None


# ---------------------------------------------------------------- global intents

def _rx(*patterns: str) -> re.Pattern:
    return re.compile("|".join(patterns))


_DNC = _rx(
    r"\b(call|phone|fone)\s+(mat|na|nahi|nhi)\s+kar",
    r"(कॉल|काल|फोन|call|phone)\s+(मत|ना|नहीं|नही)\s+कर",
    r"\b(number|nambar)\s+(hata|nikal|delete|remove)|(नंबर|नम्बर)\s+(हटा|निकाल)|\blist\s+se\s+(hata|nikal)",
    r"(dobara|dubara|दोबारा|दुबारा)\s+(call|कॉल|फोन|phone)",
    r"\b(dont|do not|don't)\s+call",
    r"\bstop\s+(calling|call|phoning)\b",
    r"\b(मुझे|mujhe)\s+(दोबारा|dobara)?\s*(call|कॉल)\s+(मत|mat)",
    r"बंद\s+करो|\bband\s+karo|\bbandh\s+karo",
)
_WRONG = _rx(r"\bnumber\s+(kisi\s+)?aur\s+ka\b", r"(ye|yeh|यह|ये)\s+(number|नंबर)\s+\S*\s*(kisi\s+aur|किसी\s+और)", r"नंबर\s+किसी\s+और",
             r"\bkoi\s+\S+\s+(nahi|nhi)\s+(jaanta|jante|jaanti|rehta|rehte|rahta|yahan)\b", r"कोई\s+\S+\s+नहीं\s+(जानता|जानते|रहता|रहते|यहाँ|यहां)",
             r"wrong\s+number", r"galat\s+(number|nambar)", r"गलत\s+(नंबर|नम्बर)",
             r"maine\s+enquiry\s+nahi", r"मैंने\s+(इन्क्वायरी|इंक्वायरी|एन्क्वायरी)\s+नहीं")
_BUSY = _rx(r"\bbusy\b", r"abhi\s+(time|samay)\s+nahi", r"अभी\s+(टाइम|समय)\s+नहीं",
            r"abhi\s+baat\s+nahi\s+kar", r"अभी\s+बात\s+नहीं\s+कर", r"(?<!mat\s)(?<!मत\s)(?<!no\s)\bcall\s*back\b(?!\s+(?:नहीं|नही|मत|nahi\b|nhi\b|mat\b|no\b|not\b))",  # ("callback नहीं चाहिए" declines one)
            r"\b(phir|fir)\s+se\s+(call|phone)\b", r"फिर\s+से\s+(कॉल|फोन)")
# "baad mein" alone is not a callback request ("baad mein discuss karte hain jab agent aaye" = at the visit). It needs
# a call word near a when-word, or "baad mein baat karte hain" without a visit around it.
_CALL_WORDS = {"call", "phone", "fone", "callback", "कॉल", "फोन"}
_WHEN_WORDS = {"baad", "later", "thodi", "kal", "parso", "narso", "shaam", "sham", "subah", "dopahar", "raat", "evening",
               "morning", "tomorrow", "afternoon", "night", "बाद", "थोडी", "कल", "परसों", "परसो", "शाम", "सुबह", "दोपहर", "रात"}
_TALK_LATER = re.compile(r"(baad\s+(mein|me)|thodi\s+der\s+(baad|mein)|बाद\s+में|थोडी\s+देर\s+(बाद|में))\s+(baat|बात)")
_VISIT_CONTEXT = re.compile(r"\b(discuss|visit|agent|expert|installation|jab)\b|विज़िट|विजिट|एजेंट|एक्सपर्ट|जब\b|घर\s+(पे|पर)|ghar\s+(pe|par)")


def _asks_callback(t: str) -> bool:
    if _BUSY.search(t):
        return True
    toks = t.split()
    if not _THINKING.search(t):
        for i, word in enumerate(toks):
            if word in _CALL_WORDS and any(w in _WHEN_WORDS for w in toks[max(0, i - 4):i + 5]):
                return True
    if _THINKING.search(t):  # "sochkar call karunga" is thinking it over, not a callback request
        return False
    return bool(_TALK_LATER.search(t)) and not _VISIT_CONTEXT.search(t)
_FAMILY = re.compile(r"\b(beta|bete|papa|husband|wife|mummy|bhai|pati|patni|family|parivar|ghar\s*(walon|wale|walo))\b"
                     r"|बेटा|बेटे|पापा|पति|पत्नी|मम्मी|भाई|परिवार|फैमिली|घर\s*वालों|घर\s*वाले")
_ASK = re.compile(r"puch|pooch|पूछ|baat\s+kar|बात\s+कर|discuss")
_ALREADY = _rx(r"already\s+(laga|lag|install)", r"पहले\s+से\s+(ही\s+)?(लगा|लग)",
               r"pehle\s+se\s+(hi\s+)?(laga|lag)", r"lag\s+chuka", r"लग\s+चुका",
               r"lagwa\s+liya", r"लगवा\s+लिया")
_COMPETITOR = _rx(r"tata\s+power", r"टाटा\s+पावर", r"adani", r"अडानी", r"waaree", r"वारी\s+एनर्जी",
                  r"(dusri|doosri)\s+company", r"दूसरी\s+(कंपनी|कम्पनी)", r"\balready\s+quote\b|\bquote\s+(mil|aa)",
                  r"\b(another|other)\s+company\b", r"\b(dusre|doosre)\s+(vendor|company)\b", r"कोटेशन")
# A refusal is about solar, the visit or the call. The strong forms still count inside a sentence of up to eight words; "no need" alone is
# weak (it is about anything: "इसकी जरूरत नहीं है" of the bot's "अच्छा जी") and only counts in a very short reply. Longer, the LLM decides.
_NOT_INTERESTED_STRONG = _rx(r"interest(ed)?\s+(nahi|nhi)", r"इंटरेस्ट(ेड)?\s+नहीं", r"not\s+interested",
                             r"dilchaspi\s+(nahi|nhi)", r"दिलचस्पी\s+नहीं",
                             r"(नहीं|नही)\s+चाहिए", r"\b(nahi|nhi)\s+chahiye", r"रुचि\s+नहीं",
                             r"\bnahi\s+(lena|karwana|lagwana)\b", r"नहीं\s+(लेना|करवाना|लगवाना)",
                             r"\bno\s+thank(s|\s+you)\b", r"\bnot\s+for\s+me\b")
_NOT_INTERESTED_WEAK = _rx(r"(jarurat|zaroorat)\s+nahi", r"जरूरत\s+नहीं")
_NOT_INTERESTED = _rx(_NOT_INTERESTED_STRONG.pattern, _NOT_INTERESTED_WEAK.pattern)
MAX_REFUSAL_WORDS, MAX_WEAK_REFUSAL_WORDS = 8, 5


def _refuses(t: str) -> bool:
    """A refusal in `t` (normalised): strong forms in a short sentence, the weak "no need" only in a very short one."""
    words = len(t.split())
    return bool(_NOT_INTERESTED_STRONG.search(t) and words <= MAX_REFUSAL_WORDS) or bool(_NOT_INTERESTED_WEAK.search(t) and words <= MAX_WEAK_REFUSAL_WORDS)
# "nahi karna hai" refuses solar unless it is about something else ("loan ke baare mein discuss nahi karna hai")
_REFUSES_TO_DO = re.compile(r"\bnahi\s+karna\b|नहीं\s+करना")
_OTHER_TOPIC = re.compile(r"discuss|loan|\bemi\b|subsidy|baat|decide|batana|dekhna|\bbataye|डिस्कस|लोन|बात|बताना|सब्सिडी|decision")


# "I don't know" is an answer, not noise: the question is rephrased once, then marked for the visit.
_DONT_KNOW = _rx(
    r"\bnahi\s+pata\b|\bnhi\s+pata\b|\bpata\s+(nahi|nhi)\b|\b(maloom|malum|maaloom)\s+(nahi|nhi)\b|\bnahi\s+(maloom|malum)\b",
    r"\b(don\s?t|do\s+not)\s+know\b|\bno\s+idea\b|\bidea\s+(nahi|nhi)\b|\bnahi\s+(jaanta|jaanti|jante)\b|\bjaankari\s+(nahi|nhi)\b",
    r"नहीं\s+पता|नही\s+पता|पता\s+(नहीं|नही)|मालूम\s+(नहीं|नही)|नहीं\s+मालूम|आइडिया\s+नहीं|जानकारी\s+नहीं",
    r"याद\s+(नहीं|नही)|(अंदाज़ा|अंदाजा|अनुमान)\s+(नहीं|नही)|\byaad\s+(nahi|nhi)\b|\b(andaza|andaja|anumaan)\s+(nahi|nhi)\b",
)
# At the open question "कुछ नहीं" means "no particular thoughts", not a refusal (a refusal says no to solar, the visit or the call).
_NOTHING_SPECIFIC = _rx(r"\b(kuch|kuchh)\s+(khas\s+|special\s+)?(nahi|nhi)\b", r"कुछ\s+(खास\s+|ख़ास\s+)?(नहीं|नही)", r"\bnothing(\s+(specific|particular|much))?\b")
# "you ask too many questions", "you are bothering me": annoyed, but not refusing and not asking to be left alone.
# "I already told you": annoyed at being asked the same thing again
_REPEATED = _rx(r"\balready\s+(bata|bataya|bol|told|said|बता|बोल|कह)", r"(बता|बोल|कह)\s+तो\s+दिया", r"(बता|बोल)\s+दिया\s+(ना|न)\b", r"\bbata\s+(to\s+)?diya\b", r"\bmaine\s+(bataya|bola|kaha)\s+(to|toh|na)\b",
                r"मैंने\s+(बताया|बोला|कहा)\s+(तो|ना)", r"अरे\s+फिर\s+से", r"\barre\s+phir\s+se\b", r"फिर\s+से\s+पूछ\s+रहे", r"\bphir\s+se\s+(puch|pooch)\w*\s+(rahe|rahi)")


def is_repetition_annoyance(text: str) -> bool:
    return bool(_REPEATED.search(normalize(text)))


_COMPLAINT = _rx(
    _REPEATED.pattern, r"\barre\s+phir\s+se\b", r"फिर\s+से\s+पूछ\s+रहे", r"\bphir\s+se\s+(puch|pooch)\w*\s+(rahe|rahi)",  # "again?": annoyed at being asked twice
    r"\b(bahut|bohot|itne|itna|kitne|zyada)\s+(zyada\s+)?sawal\b", r"\bsawal\s+(hi\s+)?(puch|pooch)\s*(rahe|rahi|te|ti)\b",
    r"बहुत\s+(ज्यादा\s+)?सवाल|इतने\s+सवाल|कितने\s+सवाल|सवाल\s+पूछ\s+रहे", r"\bpareshan\s+kar|परेशान\s+कर", r"\bbore\s+kar",
    r"\btang\s+kar|तंग\s+कर",
)
_THINKING = re.compile(r"\bsoch|सोच")
# "Go ahead, but be quick": a hurry is not a refusal and not a question. ("jaldi lagwana hai" is about when they want it, not a hurry.)
_HURRY = _rx(
    r"\bjaldi\s+(se\s+)?(baat|bat|bol|bata|puch|pooch|kijiye|kijiyega|karo|kar\s+lo|khatam|nipta|kahiye)", r"\b(baat|bol\w*|bata\w*|puch\w*|kijiye|karo)\s+jaldi\b",
    r"\btime\s+(nahi|nhi)\s+(hai\s+)?(zyada|jyada|jyaada|zyaada)\b", r"\b(quick|quickly|briefly|short\s+mein)\b",
    r"जल्दी\s+(से\s+)?(बात|बोल|बता|पूछ|कीजिए|करो|कर\s+लो|खत्म|निपटा|कहिए)", r"(बात|बोल\w*|बता\w*|पूछ\w*|कीजिए|करो)\s+जल्दी",
    r"(टाइम|समय)\s+नहीं\s+है\s+(ज्यादा|ज़्यादा)",
)
# Comments on how the bot talks: not about the offer, so never a refusal or an objection. (Acknowledged, then the call goes on.)
_FEEDBACK = _rx(
    r"\bpronunciation\b|उच्चारण|\btalaffuz\b", r"\bpause\b", r"\b(dheere|dhire|slowly|slow)\s+(bol|speak|baat|boliye)|धीरे\s+बोल|धीमे\s+बोल",
    r"\b(tez|tej|fast|jaldi\s+jaldi)\s+(bol|speak)|तेज़?\s+बोल", r"\brobot\s+(jaisa|jaisi|jaise|like|ki\s+tarah)\b|रोबोट\s+(जैसा|जैसी|जैसे)|robot\s+(जैसा|जैसी|जैसे)",
    r"\bsound\w*\s+like\s+a\s+(robot|machine)\b|\bspeak\s+slowly\b|\btoo\s+fast\b", r"आवाज़?.{0,15}\brobot\b|मशीन\s+जैसी",
    r"(अच्छा\s+जी|कोई\s+बात\s+नहीं\s+जी|achha\s+ji|accha\s+ji).{0,80}(use|उपयोग|इस्तेमाल|ज्यादा|ज़्यादा|बहुत)",
    r"(बहुत|ज्यादा|ज़्यादा|काफी)\s+(ज्यादा\s+|ज़्यादा\s+)?(use|उपयोग|इस्तेमाल)\s+(कर|kar)", r"\b(bahut|zyada|kaafi)\s+(zyada\s+)?(use|istemal)\s+kar",
)


def is_feedback(text: str) -> bool:
    """A comment on how the bot speaks (pronunciation, pace, pauses, sounding like a robot, an overused "अच्छा जी")."""
    return bool(_FEEDBACK.search(normalize(text)))


_SIDE_STARTERS = {"अरे", "arre", "are", "arey", "अबे", "abe", "ओह", "oh", "ओए", "oye", "हे", "hey", "अरे यार", "उफ़", "उफ", "uff"}


def is_side_remark(text: str) -> bool:
    """An exclamation or something said to someone else ("अरे माँ कसम", "अरे देख", "अबे चुप"): short, no number, no question, nothing the bot
    asked: not an answer and not a request, so the question is simply asked again."""
    toks = normalize(text).split()
    return bool(toks) and toks[0] in _SIDE_STARTERS and len(toks) <= 6 and not has_number(text) and not looks_like_question(text)


_STOP_WORDS = re.compile(r"\b(mat|na|nahi|nhi|band|hata|hatao|hatana|stop|dont|don't|remove|delete|unsubscribe)\b|मत|बंद|हटा|ना\s+कर|नहीं\s+कर")
_CALLING = re.compile(r"\b(call|calling|phone|fone|number|nambar|disturb|msg|message|sms)\b|कॉल|फोन|नंबर|परेशान|\bpareshan\b|तंग")


def looks_like_stop_request(text: str) -> bool:
    """An explicit request that the company stop calling or disturbing ("call mat karo", "number hata do"): a stop word aimed at the call.
    ("Call cut कर दिया भाई" is chatter about the call, not a request.)"""
    t = normalize(text)
    return bool(_STOP_WORDS.search(t) and _CALLING.search(t)) or bool(_DNC.search(t))


# Someone else answers and is willing to talk ("mere se baat ho sakti hai", "main unka bhai hoon"): not a wrong number
_OTHER_OK = _rx(
    r"\b(mere|mujhse|mujh\s+se)\s+(se\s+)?baat\s+(ho\s+sakti|kar\s+sakte|kijiye|karo)", r"मेरे\s+से\s+बात|मुझसे\s+बात|मुझ\s+से\s+बात",
    r"\bmain\s+(unka|unki|unke)\s+(bhai|beta|bete|beti|patni|wife|husband|pati|papa|mummy|maa|bhabhi|dost|bahu|damad)\b", r"मैं\s+(उनका|उनकी|उनके)\s+\S+",
    r"\b(ghar|home)\s+se\s+(bol|baat)|घर\s+से\s+(बोल|बात)",
)
# Clearly not that person
_NOT_THAT_PERSON = _rx(r"\b(wo|woh|vo|ve|unka)\s+(ghar\s+)?(pe|par|mein)?\s*(nahi|nhi)\s+(hain|hai|hein)\b", r"(वो|वह|वे|उनका)\s+(घर\s+)?(पर|पे|में)?\s*नहीं\s+(हैं|है)",
                       r"\bgalat\s+(aadmi|aadmee|insaan|banda|person)\b", r"गलत\s+(आदमी|इंसान|बंदा|व्यक्ति)",r"\bkoi\s+\S+\s+(nahi|nhi)\b", r"कोई\s+\S+\s+नहीं", r"(nahi|nhi|नहीं)\s+(pata|पता)\s+(kaun|कौन)", r"\bmera\s+naam\s+\S+\s+(nahi|nhi)\b",
                       r"मेरा\s+नाम\s+\S+\s+नहीं")

_NOT_A_NAME = {"main", "mai", "mein", "मैं", "मै", "unka", "unki", "unke", "uska", "uski", "ghar", "yahan", "yaha", "haan", "han", "ji", "जी", "हाँ", "हां", "nahi",
               "नहीं", "boliye", "bolo", "बोलिए", "बोलो", "bol", "raha", "rahi", "hoon", "hun", "हूँ", "हूं", "bhai", "papa", "beta", "wife", "kaun", "कौन", "kya", "क्या",
               "naam", "नाम", "mera", "मेरा", "ok", "okay", "theek", "ठीक", "sir", "madam", "bataiye", "बताइए", "bataye", "से", "ka", "ki", "ke", "का", "की", "के"}
_NAME_AFTER_MAIN = re.compile(r"(?:\bmain|\bmai|\bmein|मैं|मै)\s+([^\s,।.?!]+)\s+(?:bol|hoon|hun|hu\b|ka\s|ki\s|का\s|की\s|हूँ|हूं|बोल)", re.I)
_NAME_AFTER_NAAM = re.compile(r"(?:mera\s+naam|my\s+name\s+is|naam|मेरा\s+नाम|नाम)\s+(?:hai\s+|है\s+)?([^\s,।.?!]+)", re.I)


def parse_contact_name(text: str) -> str | None:
    """The name of the person on the line, from "main Suresh bol raha hoon", "mera naam Suresh hai" or a bare "Suresh"; None if not given."""
    for rx in (_NAME_AFTER_NAAM, _NAME_AFTER_MAIN):
        if m := rx.search(text):
            name = m.group(1).strip("'\"")
            if name.lower() not in _NOT_A_NAME and name not in _NOT_A_NAME and not any(ch.isdigit() for ch in name):
                return name[:1].upper() + name[1:] if name.isascii() else name
    toks = [t.strip(",।.?!'\"") for t in text.split()]
    if 1 <= len(toks) <= 2 and all(t and t.lower() not in _NOT_A_NAME and t not in _NOT_A_NAME and not any(ch.isdigit() for ch in t) for t in toks):
        return " ".join(t[:1].upper() + t[1:] if t.isascii() else t for t in toks)
    return None


# "let me talk to a person"
_HUMAN = _rx(r"\b(insaan|insan|human|real\s+person|manager|senior|kisi\s+aur)\b.{0,25}\b(baat|bol|talk|connect|milao|karao|chahiye)", r"\b(baat|talk|connect|milao|karao)\b.{0,25}\b(insaan|insan|human|manager|senior)\b",
             r"इंसान|इन्सान|किसी\s+(इंसान|आदमी|व्यक्ति)|मैनेजर|सीनियर|human\s+से",
             r"\bbaat\s+kar(a|wa)\s*(do|dijiye|dijie|dijiyega|dena)\b", r"बात\s+करा\s*(दो|दीजिए|दीजिये|दीजिएगा|देना)")  # "baat kara dijiye": put me through to someone


def asks_for_human(text: str) -> bool:
    return bool(_HUMAN.search(normalize(text)))


# A customer who needs another language: not a repeat request, not a refusal
_LANGUAGES = {"english": r"english|अंग्रेज़ी|अंग्रेजी|इंग्लिश", "marathi": r"marathi|मराठी", "tamil": r"tamil|तमिल", "telugu": r"telugu|तेलुगु", "kannada": r"kannada|कन्नड़",
              "bengali": r"bengali|bangla|बंगाली", "gujarati": r"gujarati|गुजराती", "punjabi": r"punjabi|पंजाबी", "malayalam": r"malayalam|मलयालम"}
_LANGUAGE = re.compile(
    r"\b(?:speak|talk|bol\w*|baat\w*|baat\s+kar\w*)\b.{0,25}\b(" + "|".join(v for v in _LANGUAGES.values() if v.isascii() or True) + r")|"
    r"(" + "|".join(_LANGUAGES.values()) + r")\s+(please|me|mein|main|में|madhe|bolo|boliye|baat|बोलो|बोलिए|बात)|"
    r"(don'?t|do\s+not)\s+(understand|know|speak)\s+(hindi|marathi)|hindi\s+(nahi|nhi)\s+(aati|aata|samajh)|(हिंदी|हिन्दी)\s+(नहीं|नही)\s+(आती|आता|समझ)", re.I)


def parse_language(text: str) -> str | None:
    """The language a customer asks for ("english" for "Hindi nahi aati" and "English please"), or None."""
    t = normalize(text)
    if not _LANGUAGE.search(t):
        return None
    for name, rx in _LANGUAGES.items():
        if re.search(rx, t) and not re.search(r"(?:don'?t|do\s+not)\s+(?:understand|know|speak)\s+" + rx, t):
            return name
    return "english"  # "I don't understand Hindi", "Hindi nahi aati": the usual next step is English


# An existing customer's problem ("visit hui thi, koi nahi aaya", "panel kharab"): for the support team, not for this call.
_ISSUE = _rx(
    r"\b(koi|kisi)\s+(nahi|nhi)\s+aaya\b", r"\bkoi\s+aaya\s+(hi\s+)?(nahi|nhi)\b", r"\b(pehle|pehli)\s+(bhi\s+)?(visit|baar)\s+hui\b",
    r"\b(shikayat|shikaayat|complaint)\b", r"\b(panels?|inverter)\s+(kharab|band)\s+(ho\s+(gay|chuk)|hai|hain)", r"\b(panels?|inverter)\s+.{0,20}kaam\s+(nahi|nhi)\s+kar\s+(raha|rahe|rahi)", r"\bservice\s+(nahi|nhi)\s+mili\b", r"\b(engineer|technician)\s+ne\b.{0,25}(nahi|nhi)",
    r"\bticket\b.{0,30}(jawab|response|reply)", r"\b(koi\s+)?(response|jawab)\s+(nahi|nhi)\s+(mila|aaya)\b",
    r"कोई\s+नहीं\s+आया", r"कोई\s+आया\s+(ही\s+)?नहीं", r"शिकायत", r"(पैनल|इन्वर्टर)\s+(खराब|बंद)\s+(हो\s+(गए|गया|गई|चुके)|है|हैं)", r"(पैनल|इन्वर्टर)\s+.{0,20}काम\s+नहीं\s+कर\s+(रहा|रहे|रही)",
    r"पहले\s+(भी\s+)?(visit|विज़िट|विजिट)\s+हुई",
)
# "give me a moment, I'll look": the answer is coming. The call waits (it is not noise, not a callback request).
_HOLD = _rx(
    r"\b(ek|1)\s+(minute|min|second|sec|pal|minit)\b", r"\b(ruko|rukiye|rukiyega|rukie|ruk\s+(jao|jaiye|jaye|jana)|ruk\s+zara|ruko\s+zara)\b",
    r"\b(dekh|check|pata\s+kar)\s*(ke|kar|karke)\s+(bata|batau|batat|bataun|bol)", r"\bcheck\s+(kar|karke|kar\s+ke)\b",
    r"\b(bill|papers?|kagaz|document)\s+(nikal|dhoond|dhund|dekh)", r"\bhold\s+(kijiye|kariye|karo|kar|on)\b", r"\bhold\s+on\b",
    r"\babhi\s+(dekhta|dekhti|dekhte)\b", r"\bwait\b", r"\b(just\s+)?a\s+(moment|minute|second)\b", r"\bone\s+(moment|minute|second)\b",
    r"एक\s+(मिनट|सेकंड|सेकण्ड|पल)", r"रुक(िए|ो|िये|\s+जाइए|\s+जाओ)", r"(देख|चेक)\s*(के|कर|करके)\s+बता", r"चेक\s+कर",
    r"(बिल|कागज़|कागज|डॉक्यूमेंट)\s+निकाल", r"होल्ड\s+(कीजिए|करिए|करो)", r"अभी\s+(देखता|देखती|देखते)\s+(हूँ|हूं|हैं)",
)

# Concerns to answer, not refusals. (Refusals, "ask my family" and "another company" keep their own intents.)
_OBJECTIONS = (  # first match wins
    ("trust", _rx(r"\b(fraud|fake|scam|dhokha|dhoka|genuine|legit|bharosa|vishwas)\b", r"धोखा|भरोसा|विश्वास|फ्रॉड|जेन्युइन",
                  r"\bkaise\s+(maanu|manu|maane|maanein|mane)\b", r"कैसे\s+(मानें|मानूँ|मानूं|माने|मान\s+लें)",
                  r"\baap\s+(log\s+)?(real|asli)\s+(ho|hain)\b", r"\bguarantee\s+hai\s+ki\s+aap\b",
                  r"\bare\s+you\s+(real|genuine|legit|a\s+scam)\b", r"असली\s+(हो|हैं)")),
    ("price", _rx(r"\b(mehenga|mehengi|mahenga|mahengi|costly|expensive)\b", r"महंगा|महंगी|मंहगा",
                  r"\bbudget\s+(nahi|nhi|kam|tight)\b", r"बजट\s+(नहीं|कम)", r"\b(paise|paisa|paisey)\s+(nahi|nhi)\b",
                  r"पैसे\s+नहीं", r"\bafford\s+(nahi|nhi|not)", r"\bitna\s+paisa\b", r"too\s+much\s+money")),
    ("monsoon", _rx(r"\b(baarish|barish|monsoon|cloudy|badlon)\b", r"बारिश|बरसात|मानसून|बादल")),
    ("maintenance", _rx(r"\b(maintenance|maintainance|maintenence|safai|rakhrakhav)\b", r"\bsaaf\s+(kaun|kar|karna|karni|karega|karwana)\b",
                        r"मेंटेनेंस|सफाई|देखभाल|रखरखाव|साफ\s+(कौन|कर)")),
    ("roof_safety", _rx(r"\bchhat\s+(kharab|kamzor|purani|puraani|tapakti|toot)", r"\b(leak|leakage|seepage|tapakti|tapakna)\b",
                        r"छत\s+(खराब|कमजोर|पुरानी|टपक)|लीक|रिसाव|टपक")),
    ("think_later", _rx(r"\bsoch\s+(ke|kar|lunga|lenge)\b", r"\bsoch(kar|ke|ne|na)\b", r"सोच(कर|के|ने|ना)", r"\bsochna\s+padega\b",
                        r"\bsochunga\b|\bsochenge\b",
                        r"\b(will|let\s+me)\s+think\b|\bthink\s+about\s+it\b",
                        r"सोच\s+(के|कर|लूँगा|लेंगे)|सोचना\s+पड़ेगा|सोचेंगे|सोचूंगा")),
)
_ELECTRICITY = re.compile(r"\b(bill|bijli|electricity|light)\b|बिल|बिजली")  # an expensive BILL is why they are interested


_LIB_EXAMPLES: list[tuple[str, str]] = []  # (type, normalised phrase): approved examples from the objections library
_LIB_NEGATIVES: list[tuple[str, str]] = []  # look-alikes that must NOT count as that type


_LIB_INTENTS: list[tuple[str, str]] = []  # approved examples of the intent types (annoyance, hurry, hold...)
_LIB_INTENT_NEGATIVES: list[tuple[str, str]] = []
# the intent types of the library and the Intent each one is read as
INTENT_OF_TYPE = {"annoyance": Intent.COMPLAINT, "feedback": Intent.FEEDBACK, "hurry": Intent.HURRY, "hold": Intent.HOLD, "callback": Intent.CALLBACK,
                  "dont_know": Intent.DONT_KNOW, "dnc": Intent.DNC, "wrong_person": Intent.WRONG_NUMBER, "repeat": Intent.REPEAT}


def set_library_examples(examples: list[tuple[str, str]], negatives: list[tuple[str, str]], intents: list[tuple[str, str]] | None = None,
                         intent_negatives: list[tuple[str, str]] | None = None) -> None:
    """Called by the objections library whenever it changes: its approved phrases add to the built-in keywords (and its look-alikes veto)."""
    _LIB_EXAMPLES[:] = [(k, normalize(p)) for k, p in examples if normalize(p)]
    _LIB_NEGATIVES[:] = [(k, normalize(p)) for k, p in negatives if normalize(p)]
    _LIB_INTENTS[:] = [(k, normalize(p)) for k, p in (intents or []) if normalize(p)]
    _LIB_INTENT_NEGATIVES[:] = [(k, normalize(p)) for k, p in (intent_negatives or []) if normalize(p)]


def parse_objection(text: str) -> str | None:
    """The kind of concern in `text` (price, monsoon, maintenance, roof_safety, think_later, trust), or None."""
    t = normalize(text)
    found = next((kind for kind, rx in _OBJECTIONS if rx.search(t) and not (kind == "price" and _ELECTRICITY.search(t))), None)
    if found is None:
        found = next((kind for kind, phrase in _LIB_EXAMPLES if phrase in t), None)
    if found and any(kind == found and phrase in t for kind, phrase in _LIB_NEGATIVES):
        return None
    return found


# "What did you say?" / "say that again" / "I can't hear you": the customer wants the last question repeated.
_REPEAT = _rx(
    r"\bkya\s+(bola|kaha|boli)\b", r"क्या\s+(बोला|कहा|बोली)",
    r"\b(phir|fir|dobara|dubara)\s+(se\s+)?(boliye|bolo|bataiye|kahiye|batao|bolna)\b",
    r"(फिर|दोबारा|दुबारा)\s+(से\s+)?(बोलिए|बोलिये|बोलो|बताइए|बताओ|कहिए)",
    r"\bek\s+(baar|bar)\s+(phir|fir|dobara)\b",
    r"\b(samjha|samjhi|samajh|samjh)\s+(nahi|nhi)\b", r"समझ\s+नहीं\s+आया|समझा\s+नहीं|समझी\s+नहीं",
    r"\b(suna|suni|sunai)\s+(nahi|nhi)\b", r"सुना\s+नहीं|सुनाई\s+नहीं",
    r"\bawaaz\s+(nahi|nhi|clear|kat)", r"आवाज\s+(नहीं|साफ|कट)",
    r"\b(pardon|repeat|come\s+again|say\s+that\s+again)\b",
)
_CANT_HEAR = _rx(r"\b(awaaz|aawaz|avaaz)\s+(nahi|nhi|saaf|clear)", r"(आवाज़|आवाज)\s+(नहीं|नही|साफ़|साफ)", r"\b(suna|suni|sunai)\s+(nahi|nhi)\s+(de|diya|aa)",
                 r"सुनाई\s+नहीं\s+(दे|दिया)")
_BARE_REPEAT = {"kya", "क्या", "sorry", "सॉरी", "huh", "what", "hain", "हैं"}  # the whole reply is just this


def _asks_to_repeat(t: str) -> bool:
    return t in _BARE_REPEAT or bool(_REPEAT.search(t))


# "Are you a robot / AI / a real person / recorded?" -> answered honestly from the FAQ (faq_id "are_you_ai").
# Deliberately narrow: an AI-ish word alone ("computer engineer hoon", "human resources") must not make the bot
# announce itself. It needs the word PLUS an address to the bot or a question.
_AI_TERM = _rx(
    r"\b(ai|a\s*i|artificial|robot|bot|machine|computer|human|insaan|insan|aadmi)\b",
    r"एआई|ए\s*आई|रोबोट|बॉट|मशीन|कंप्यूटर|कम्प्यूटर|ह्यूमन|इंसान|इन्सान",
)
_AI_ADDRESS = re.compile(r"\b(aap|aapka|tum|tu|you|your)\b|आप|तुम")  # second person
_AI_QUESTION = re.compile(r"\b(kya|are\s+you|is\s+this|is\s+it)\b|क्या")
_AI_YOU_ARE = re.compile(  # "AI ho", "insaan hain" (second-person verb right after the word; "hoon" is first person)
    r"\b(ai|robot|bot|machine|computer|human|insaan|insan|aadmi)\s+(ho|hain)\b|(एआई|रोबोट|बॉट|मशीन|कंप्यूटर|इंसान)\s+(हो|हैं)")
_AI_FIXED = _rx(  # unambiguous on their own
    r"recorded\s+(hai|hain|voice|awaaz|message)|रिकॉर्डेड",
    r"real\s+(person|insaan|human)|\basli\s+(insaan|aadmi|vyakti)|असली\s+(इंसान|आदमी)",
)


def _asks_if_ai(text: str, t: str) -> bool:
    if _AI_FIXED.search(t):
        return True
    if not _AI_TERM.search(t):
        return False
    return bool(_AI_ADDRESS.search(t) or _AI_QUESTION.search(t) or _AI_YOU_ARE.search(t) or "?" in text or "？" in text)


_ASKING_WORDS = re.compile(
    r"^(is|are|do|does|did|can|will|could|should|would|may)\b"  # an English auxiliary starts a question; in the middle it is "my bill is..."
    r"|\b(kya|kaise|kaisa|kaisi|kitna|kitni|kitne|kab|kyun|kyon|kaun|kahan|kahaan|kidhar|how|what|why|when|where|which|who|"
    r"milega|milegi|hoga|hogi|padega|padegi|sakta|sakti|sakte)\b|क्या|कैसे|कैसा|कैसी|कितना|कितनी|कितने|कब|क्यों|कौन|कहाँ|कहां|किसने|मिलेगा|मिलेगी|"
    r"होगा|होगी|पड़ेगा|पड़ेगी|सकता|सकती|सकते")


def looks_like_question(text: str) -> bool:
    """A "?" or a question word: a remark that asks something (as opposed to a statement of fact like "3000 आता है")."""
    return "?" in text or "？" in text or bool(_ASKING_WORDS.search(normalize(text)))


def parse_global(text: str) -> Intent | None:
    """The intent of a remark at any stage: the built-in keywords, then the library's approved intent examples; a look-alike of an intent
    (an approved negative) vetoes that intent."""
    t = normalize(text)
    found = _parse_global_builtin(text)
    if found is None:
        found = next((INTENT_OF_TYPE[k] for k, phrase in _LIB_INTENTS if phrase in t), None)
    if found is not None and _LIB_INTENT_NEGATIVES:
        if any(INTENT_OF_TYPE.get(k) == found and phrase in t for k, phrase in _LIB_INTENT_NEGATIVES):
            return None
    return found


def _parse_global_builtin(text: str) -> Intent | None:
    t = normalize(text)
    if _DNC.search(t):
        return Intent.DNC
    if _WRONG.search(t):
        return Intent.WRONG_NUMBER
    if parse_language(text):
        return Intent.LANGUAGE
    if _asks_callback(t):
        return Intent.BUSY
    if _HURRY.search(t):
        return Intent.HURRY
    if _FEEDBACK.search(t):
        return Intent.FEEDBACK
    if _ISSUE.search(t):
        return Intent.ISSUE
    if _FAMILY.search(t) and _ASK.search(t):
        return Intent.ASK_FAMILY
    if _ALREADY.search(t):
        return Intent.ALREADY_INSTALLED
    if _COMPETITOR.search(t):
        return Intent.COMPETITOR
    if _refuses(t) or (_REFUSES_TO_DO.search(t) and not _OTHER_TOPIC.search(t) and len(t.split()) <= MAX_REFUSAL_WORDS):
        return Intent.NOT_INTERESTED
    if _CANT_HEAR.search(t):
        return Intent.REPEAT  # "ek second, awaaz nahi aa rahi, boliye": a bad line, not a request to wait
    if _HOLD.search(t):
        return Intent.HOLD
    if parse_objection(text):
        return Intent.OBJECTION
    if _COMPLAINT.search(t):
        return Intent.COMPLAINT
    if _DONT_KNOW.search(t):
        return Intent.DONT_KNOW
    if _asks_to_repeat(t):
        return Intent.REPEAT
    if _asks_if_ai(text, t):
        return Intent.QUESTION
    return None


# ---------------------------------------------------------------- stage parsers

_YES = {"हाँ", "हां", "हा", "haan", "han", "haa", "ha", "ji", "जी", "sahi", "सही", "bilkul", "बिल्कुल",
        "ok", "okay", "ओके", "theek", "thik", "ठीक", "yes", "yeah", "zaroor", "जरूर",
        "sure", "alright", "absolutely", "definitely", "ahead", "fine"}
_NO = {"नहीं", "नही", "nahi", "nahin", "nhi", "na", "mat", "no", "ना"}

# stage -> field for yes/no questions. Controller stage names are aliased to the parser's.
_YES_NO_FIELD = {"confirm": "confirm", "consent": "consent", "interest": "interested", "permission": "permission", "identity_ok": "identity_ok", "noc": "noc_ok",
                 "loan": "loan_interest", "bill_over_1500": "bill_over_1500"}
_STAGE_ALIAS = {"opening": "consent", "identity": "identity_ok", "pitch": "permission", "finance": "loan", "location": "pincode"}


def has_yes_word(text: str) -> bool:
    """Is there a "haan / ji / theek hai" in `text`, even if the rest of the sentence carries a "nahi" about something else?"""
    return bool(set(normalize(text).split()) & _YES)


MAX_PLAIN_NO_WORDS = 8  # a "no" in more words than this is not a plain no (the model reads it)


def yes_no(text: str) -> bool | None:
    """A plain yes or no in `text` ("haan theek hai", "nahi, ruko"); None when it has neither or both."""
    words = normalize(text).split()
    toks = set(words)
    yes, no = bool(toks & _YES), bool(toks & _NO)
    if no and not yes and len(words) > MAX_PLAIN_NO_WORDS:
        return None  # "नहीं, average तो ये होता है ना कि अब तो ज़्यादा आएगा...": a "no" at the start of a long answer is how people talk, not the answer no
    return None if yes == no else yes


def strip_yes_no(text: str) -> str:
    """`text` without its yes/no words ("nahi, 3000 aata hai" -> "3000 aata hai"), to see what else it says."""
    return " ".join(tok for tok in normalize(text).split() if tok not in _YES and tok not in _NO)


_DEFER_LOAN = _rx(r"baad\s+(mein|me)", r"बाद\s+में", r"visit\s+(pe|par|ke)", r"विज़िट|विजिट", r"dekhenge|देखेंगे",
                  r"abhi\s+(tak\s+)?(nahi|nhi)", r"अभी\s+(तो\s+)?नहीं", r"\bdiscuss\b", r"agent\s+ke\s+aane|एजेंट\s+के\s+आने",
                  r"\bexpert\s+(se|ke)\b")


_RHETORICAL = re.compile(r"अगर|agar|\bif\b|वरना|warna|कैसे\s+(?:आता|होता|चलता)")
_TENTATIVE_YES = re.compile(r"शायद|shayad|हो\s*सकता|ho\s*sakta|हो\s*सकती|ho\s*sakti")


def _yes_no(stage: str, t: str) -> Interpretation | None:
    toks = set(t.split())
    yes, no = bool(toks & _YES), bool(toks & _NO)
    if not no and _TENTATIVE_YES.search(t):
        yes = True  # "shayad", "हो सकता है", "हाँ शायद": a tentative yes
    if yes and no and t.split()[:1] and t.split()[0] in _YES and _RHETORICAL.search(t):
        no = False  # "हाँ, अगर नहीं लगा होता तो bill कैसे आता?": a yes with a rhetorical "no" in it
    if yes == no or (no and len(t.split()) > MAX_PLAIN_NO_WORDS):  # neither, mixed, or a "nahi," that starts a long answer
        return None
    return Interpretation(Intent.ANSWER, {_YES_NO_FIELD[stage]: yes})


_PIPE_SQUARE = {"square", "squre", "sqaure", "चौकोर", "चौकोन", "chaukor", "chaukon", "chowkor", "chokor", "choukor"}
_PIPE_ROUND = {"round", "गोल", "gol", "गोलाकार", "golakar", "golaakar"}


def _pipe(toks: set[str]) -> str | None:
    sq, rd = bool(toks & _PIPE_SQUARE), bool(toks & _PIPE_ROUND)
    if sq == rd:
        return None
    return "tin_square" if sq else "tin_round"


# "chhat dhalwayi thi" = a cast slab, i.e. RCC
_CAST_ROOF_WORDS = ("dhalai", "dhalwayi", "dhalwai", "dhala hua", "dhali hui", "casting", "ढलाई", "ढलवाई", "ढला हुआ", "ढली हुई")


# girder-and-plate roof, as the speech model hears it: "गार्डर पट्टी", "गट्टर पट्टी", "पट्टी वाली छत"
_GATTARPATTI_WORDS = ("गाटर", "गार्डर", "गाडर", "पट्टी", "गट्टरपट्टी", "गट्टर पट्टी", "गार्डर पट्टी", "गार्डरपट्टी", "पट्टी वाली", "gattarpatti", "gattar patti", "garder patti",
                      "gaarder patti", "girder patti", "patti wali", "girder", "garder", "gaatar", "gater", "patti")


_BRICK_WORDS = ("ईंट",)
_PAKKI_TOKENS = {"pakki", "pakka", "pucca", "पक्की", "पक्का", "पक्के"}


def _roof_type(t: str, pipe_only: bool = False) -> str | None:
    """rcc (लेंटर/ढलाई/सीमेंट/सरिया), rbc / gattarpatti (ईंट, गाटर, पट्टी: not suitable), tin_*, or "pakki" when only the bare word "पक्की" was said (which kind is not known)."""
    toks = set(t.split())
    pipe = _pipe(toks)
    if pipe_only:
        return pipe
    found: set[str] = set()
    if any(k in t for k in _GATTARPATTI_WORDS):
        found.add("gattarpatti")
    if toks & {"rbc", "eit", "brick", "eent"} or any(k in t for k in _BRICK_WORDS):
        found.add("rbc")
    if toks & {"rcc", "lanter", "lenter", "lintel", "concrete", "slab", "आरसीसी", "लेंटर", "लिंटर", "लेंटी", "linter", "lenti", "कंक्रीट", "cement", "सीमेंट",
               "sariya", "saria", "सरिया"} or any(k in t for k in _CAST_ROOF_WORDS):
        found.add("rcc")
    if toks & {"tin", "टीन", "patra", "shed", "शेड"} or "पतरा" in t or "पतरे" in t:
        found.add(pipe or "tin_unknown")
    if "rbc" in found:  # "brick slab" is RBC, not RCC; a brick-and-girder roof is one thing
        found.discard("rcc")
        found.discard("gattarpatti")
    if toks & _PAKKI_TOKENS:
        if found:
            return found.pop() if len(found) == 1 and not found & {"tin_unknown", "tin_square", "tin_round"} else None  # "pakki ya tin": not a clear answer
        return "pakki"
    return found.pop() if len(found) == 1 else None


_OWNER = {
    "self": re.compile(r"mere\s+((hi|bhi)\s+)?naam|apne\s+((hi|bhi)\s+)?naam|my\s+name|\bself\b|खुद"
                       r"|मेरे\s+((ही|भी)\s+)?नाम|अपने\s+((ही|भी)\s+)?नाम"),
    "family": re.compile(r"\b(papa|mummy|pita|mata|bhai|pati|patni|husband|wife|family|parivar|father|mother|brother|beta|bete)\b"
                         r"|पापा|मम्मी|पिता|माता|भाई|पति|पत्नी|परिवार|बेटे|बेटा"),
    "other": re.compile(r"kiraye|kirayedar|\brent\b|\bowner\b|landlord|किराये|किरायेदार|मालिक|kisi\s+aur|किसी\s+और|someone\s+else"),
}


def _owner(t: str) -> str | None:
    hits = [k for k, rx in _OWNER.items() if rx.search(t)]
    return hits[0] if len(hits) == 1 else None


_NOT_SURE = re.compile(r"(pata|pta)\s+(nahi|nhi)|पता\s+नहीं|not\s+sure|पक्का\s+नहीं")
_METER_STATES = (
    ("temporary", re.compile(r"temporary|asthayi|asthai|अस्थायी|अस्थाई")),
    ("will_apply", re.compile(r"apply\s+(karunga|karenge|karna|karwaunga)|will\s+apply|अप्लाई\s+करूंगा|lagwaunga|lagwayenge")),
    ("applied", re.compile(r"apply\s+(kiya|kar\s+diya|kar\s+rakha)|applied|application|अप्लाई\s+किया|आवेदन|एप्लीकेशन")),
)


# "meter chalu hai", "laga hua hai": a working meter is there. Only counts without a no-word ("nahi laga" = none).
_METER_PRESENT = re.compile(
    r"\b(chalu|chal\s+(raha|rha)|laga\s+hua|laga|working)\s+(hai|hain)\b|\bmeter\s+(hai|hain)\b"
    r"|चालू\s+है|चल\s+रहा\s+है|लगा\s+(हुआ\s+)?है|मीटर\s+है")


def _meter(t: str) -> str | None:
    if _NOT_SURE.search(t):
        return "not_sure"
    for status, rx in _METER_STATES:
        if rx.search(t):
            return status
    owner = _owner(t)
    if owner:
        return {"self": "self", "family": "family", "other": "other_name"}[owner]
    if _METER_PRESENT.search(t) and not set(t.split()) & _NO:
        return "self"
    yn = _yes_no("consent", t)
    if yn:
        if not yn.fields["consent"] and _RENT_WORD.search(t):
            return None  # "kiraaye mein thodi na lagwa diya jaayega": a tenant talking, the "na" is not "there is no meter" (the tenant flow takes it)
        return "self" if yn.fields["consent"] else "none"
    return None


_RENT_WORD = re.compile(r"\bkiraa?y\w*|\brent(ed)?\b|किराए|किराये|किरायेदार|किराया")
_PROPERTY = {
    "apartment": re.compile(r"apartment|flat|अपार्टमेंट|फ्लैट"),
    "society": re.compile(r"society|सोसाइटी|सोसायटी"),
    "commercial": re.compile(r"commercial|dukaan|dukan|shop|office|factory|godown|दुकान|कमर्शियल|ऑफिस|फैक्ट्री"),
    "independent": re.compile(r"independent|\bhouse\b|makaan|bungalow|kothi|मकान|बंगला|कोठी|इंडिपेंडेंट|हाउस"),
}


def _property(t: str) -> str | None:
    hits = [k for k, rx in _PROPERTY.items() if rx.search(t)]
    if "society" in hits and set(hits) <= {"society", "apartment"}:
        return "society"  # "society mein flat hai": a flat in a society is a society
    return hits[0] if len(hits) == 1 else None


_HOUSE_WORDS = re.compile(r"\b(ghar|makaan|makan|house|property|dono|both)\b|घर|मकान|दोनों|प्रॉपर्टी")


def house_and_meter_owner(text: str) -> str | None:
    """"ghar aur meter dono mere naam par hai": one answer covering house AND meter, owned by the customer ("self") or
    family. None unless it names a house (or "dono") and a self/family owner."""
    t = normalize(text)
    owner = _owner(t)
    return owner if owner in ("self", "family") and _HOUSE_WORDS.search(t) else None


def _name_match(t: str) -> str | None:
    owner = _owner(t)
    if owner:
        return owner
    yn = _yes_no("consent", t)
    if yn:
        return "self" if yn.fields["consent"] else "other"
    return None


_DISCOMS = re.compile(r"\b(msedcl|mseb|mahavitaran|bses|bescom|torrent|uppcl|pspcl|tneb|tangedco|kseb|wbsedcl|cesc|"
                      r"dgvcl|ugvcl|mgvcl|pgvcl|tpddl|adani|tata\s+power|kesco|jvvnl|tsspdcl|tgspdcl|mpeb|mppkvvcl|best|tnpdcl|npcl|dhbvn)\b|महावितरण")
_DISCOM_CANON = {"mseb": "MSEDCL", "mahavitaran": "MSEDCL", "महावितरण": "MSEDCL"}


def _discom(t: str) -> str | None:
    m = _DISCOMS.search(t)
    if not m:
        return None
    name = " ".join(m[0].split())
    return _DISCOM_CANON.get(name, name.upper() if " " not in name else name.title())


_BY = re.compile(r"(\d+(?:\.\d+)?)\s*(?:by|बाय|bai|x|×|\*)\s*(\d+(?:\.\d+)?)")
_GAJ = re.compile(r"\b(gaj|gazz?)\b|गज")
_SQFT = re.compile(r"\bsq\s*ft\b|\bsqft\b|square\s+(feet|foot|ft)\b|(स्क्वायर|स्क्वेयर|वर्ग)\s+फीट")


def _roof_area(t: str) -> int | None:
    m = _BY.search(t)
    if m:
        return int(round(float(m[1]) * float(m[2])))
    for rx, factor in ((_GAJ, 9), (_SQFT, 1)):
        m = rx.search(t)
        if m:
            before = " ".join(t[: m.start()].split()[-4:])
            n = parse_number(before)
            if n is not None:
                return int(round(n * factor))
    return None


_SLOT_WORDS = {
    1: {"pehla", "pahla", "पहला", "pehle", "first", "1", "subah", "सुबह", "morning"},
    2: {"doosra", "dusra", "दूसरा", "doosre", "second", "2", "dopahar", "दोपहर", "afternoon"},
    3: {"teesra", "tisra", "तीसरा", "third", "3", "shaam", "शाम", "evening"},
}


_SLOT_TIMES = ((1, re.compile(r"साढ़े\s*नौ|साढे\s*नौ|sade\s*nau|saade\s*nau|9[:.]30")),
               (2, re.compile(r"साढ़े\s*बारह|साढे\s*बारह|sade\s*barah|saade\s*barah|12[:.]30")),
               (3, re.compile(r"चार\s*बजे|\bchaar\s*baje|\bchar\s*baje|\b4\s*baje|\b4\s*pm|शाम\s*चार")))  # the times the offer names: 9:30, 12:30, 4


def _slot(t: str) -> int | None:
    named = [n for n, rx in _SLOT_TIMES if rx.search(t)]
    if len(named) == 1:
        return named[0]
    toks = set(t.split())
    hits = [n for n, words in _SLOT_WORDS.items() if toks & words]
    return hits[0] if len(hits) == 1 else None


_PIN = re.compile(r"(?<!\d)([1-9]\d{2})\s?(\d{3})(?!\d)")


def parse_for_stage(stage: str, text: str) -> Interpretation | None:
    """Confident parse of `text` as an answer to `stage`, or None to fall back to the LLM."""
    g = parse_global(text)
    stage = _STAGE_ALIAS.get(stage, stage)
    t = normalize(text)
    if stage == "interest" and _NOTHING_SPECIFIC.search(t) and len(t.split()) <= 4 and not _refuses(t):
        return Interpretation(Intent.DONT_KNOW, {})  # no specific thoughts: on to the short pitch, never a refusal
    if g == Intent.OBJECTION and stage == "timeline" and parse_objection(text) == "think_later":
        g = None  # "agle saal tak sochenge" is the answer to "when?", not a wish to think it over
    if g == Intent.OBJECTION:
        inner = _parse_stage(stage, strip_yes_no(text))  # real information only: a bare "nahi" is not an answer here
        if inner is not None and inner.intent == Intent.ANSWER and inner.fields:
            return inner  # an answer to the question beats an objection keyword ("3000 aata hai, solar mehenga lagta hai")
        return Interpretation(Intent.OBJECTION, {"objection_type": parse_objection(text)})
    if g in (Intent.HURRY, Intent.COMPLAINT, Intent.FEEDBACK):  # "bill 3000 hai, jaldi bataiye": the answers win, the mood is kept
        mood = {Intent.HURRY: Sentiment.BUSY, Intent.COMPLAINT: Sentiment.IRRITATED}.get(g, Sentiment.NEUTRAL)
        inner = _parse_stage(stage, strip_yes_no(text))
        if inner is not None and inner.intent == Intent.ANSWER and inner.fields:
            return replace(inner, sentiment=mood)
        return Interpretation(g, {}, sentiment=mood)
    if stage == "identity_ok":  # who answered: the lead, someone willing to talk for them, or clearly not the lead
        if _OTHER_OK.search(t):
            return Interpretation(Intent.ANSWER, {"identity_ok": True, "spoke_with": "other"})
        if _NOT_THAT_PERSON.search(t) and g != Intent.WRONG_NUMBER:  # (an explicit "galat number" stays a wrong number)
            return Interpretation(Intent.ANSWER, {"identity_ok": False})
    if g == Intent.NOT_INTERESTED and len(t.split()) > 4:  # "…bill 3000 hai, ab zaroorat nahi": the answer wins over the refusal words
        inner = _parse_stage(stage, strip_yes_no(text))
        if inner is not None and inner.intent == Intent.ANSWER and inner.fields:
            return inner
    if g == Intent.HOLD:  # "ek minute, 411038 hai": an answer given with it wins
        inner = _parse_stage(stage, strip_yes_no(text))
        if inner is not None and inner.intent == Intent.ANSWER and inner.fields:
            return inner
        return Interpretation(Intent.HOLD, {})
    if g == Intent.DONT_KNOW:  # "pata nahi, shayad 3000": the answer wins; a bare "nahi pata" is its own intent
        if stage == "meter":
            return Interpretation(Intent.ANSWER, {"meter_status": "not_sure"})
        inner = _parse_stage(stage, strip_yes_no(text))
        if inner is not None and inner.intent == Intent.ANSWER and inner.fields:
            return inner
        if len(substantive_words(_DONT_KNOW.sub(" ", normalize(text)))) > 3:  # "pakki hai ya tin ki, pata nahi": more than a shrug, ask the LLM
            return None
        return Interpretation(Intent.DONT_KNOW, {})
    if g == Intent.QUESTION:  # "robot ho kya, bill 3000 hai": answer the question, keep the answer
        inner = _parse_stage(stage, text)
        return Interpretation(Intent.QUESTION, inner.fields if inner and inner.intent == Intent.ANSWER else {},
                              faq_id="are_you_ai")
    skip = (g == Intent.NOT_INTERESTED and stage in ("loan", "noc", "close")) or (g == Intent.COMPETITOR and stage in ("discom", "pincode"))
    if g is not None and not skip:
        sentiment = Sentiment.BUSY if g == Intent.BUSY else Sentiment.IRRITATED if g in (Intent.DNC, Intent.COMPLAINT) \
            else Sentiment.NEUTRAL
        return Interpretation(g, {}, sentiment)
    return _parse_stage(stage, text)


_TIMELINE_EXPR = re.compile(
    r"\b(\d{1,2}|ek|do|teen|char|chaar|paanch|panch|chhe|saat|aath|nau|das|kuch|thode|kai)\s+(saal|sal|mahine|mahina|hafte|din|month|months|year|years|week|weeks)\b"
    r"|\b(agle|agla|is|iss|next|this|pichle)\s+(saal|sal|mahine|mahina|hafte|year|month|week)\b|\b(diwali|dussehra|dushehra|holi|navratri|dhanteras|shaadi|"
    r"garmi|sardi|monsoon)\b|दिवाली|दशहरा|होली|अगले\s+(साल|महीने|हफ्ते)|इस\s+(साल|महीने)|(एक|दो|तीन|चार|पाँच|\d+)\s+(महीने|साल|हफ्ते)"
    r"|\b(jaldi|soon|turant)\b|\bwithin\s+a\s+few\b")
_NO_QUESTIONS = {"nahi", "नहीं", "nhi", "no", "nope", "bas", "बस", "na", "theek", "thik", "ठीक", "ok", "okay", "nothing",
                 "all", "thats"}
_NO_QUESTION_RX = re.compile(r"(sawal|सवाल|question)\s+(nahi|nhi|नहीं)")
_QUESTION_WORDS = {"sawal", "सवाल", "question", "puchna", "poochna", "पूछना", "puchhna"}


# "सोसाइटी से NOC लेना होगा": the answer to the NOC question (they will get it), not a question about societies
_NOC_WILL = _rx(r"\bnoc\s+(lena|lene|le\s+(lunga|lungi|lenge|sakta|sakte|lete)|mil\s+(jayega|jaayega|jayegi|sakta|sakti|sakte)|ho\s+jayega|dilwa)",
                r"\bnoc\b.*\b(lena|lene)\s+(hoga|padega|padegi|hai)", r"(एनओसी|NOC|noc)\s+(लेना|लेने|ले\s+(लूंगा|लूँगा|लेंगे|सकता|सकते)|मिल\s+(जाएगा|जायेगा|सकता|सकती|सकते))",
                r"(एनओसी|noc).*(लेना|लेने)\s+(होगा|पड़ेगा|पड़ेगी|है)")
_NOC_NO = re.compile(r"\b(nahi|nhi|not|no)\b|नहीं|नही|मना")


def _parse_stage(stage: str, text: str) -> Interpretation | None:
    """The answer to `stage` in `text`, ignoring global intents."""
    t = normalize(text)
    if stage == "noc" and _NOC_WILL.search(t) and not _NOC_NO.search(t):
        return Interpretation(Intent.ANSWER, {"noc_ok": True})
    if stage == "timeline" and _TIMELINE_EXPR.search(t):  # "agle saal tak sochenge": the answer to "when?", whatever else it says
        return Interpretation(Intent.ANSWER, {"timeline": text.strip(" \t\n।॥.,!?;:-")})
    if stage == "close":  # "any questions?": a short "no / bas / that's all" ends it without asking the LLM
        toks = set(t.split())
        if _NO_QUESTION_RX.search(t) or (len(t.split()) <= 6 and toks & _NO_QUESTIONS and not toks & _QUESTION_WORDS):
            return Interpretation(Intent.ANSWER, {})
        return None
    fields: dict | None = None
    if stage == "loan":  # "not now", "we'll discuss it at the visit" is the answer: no loan interest (yet)
        if (yn := _yes_no(stage, t)) is not None:
            return yn
        return Interpretation(Intent.ANSWER, {"loan_interest": False}) if _DEFER_LOAN.search(t) else None
    if stage == "consent" and (yn := _yes_no(stage, t)) is None and is_pickup(text):
        return Interpretation(Intent.ANSWER, {"consent": True})  # "namaste" / "hello" / "boliye": picked up, listening
    if stage in _YES_NO_FIELD:
        return _yes_no(stage, t)
    if stage == "bill":
        n = _parse_bill(text)
        fields = {"bill_amount": n} if n is not None else None
    elif stage == "roof_type":
        r = _roof_type(t)
        fields = {"roof_type": r} if r else None
    elif stage == "roof_pipe":
        r = _roof_type(t, pipe_only=True) or _roof_type(t)
        fields = {"roof_type": r} if r else None
    elif stage == "roof_area":
        a = _roof_area(t)
        fields = {"roof_area_sqft": a} if a is not None else None
    elif stage == "meter_present":
        v = _meter(t)
        if v in ("none", "temporary", "applied", "will_apply"):
            fields = {"meter_status": v}
        elif v in ("self", "family", "other_name"):
            fields = {"meter_status": v} if _owner(t) else {"meter_present": True}  # "haan laga hai": there is one; whose name it is is the next question
    elif stage == "roof_area_help":  # "छत 250 sq ft से बड़ी है?": a yes is at least 250 (not measured), a no is below it
        yn = _yes_no("consent", t)
        if yn is not None:
            fields = {"roof_area_sqft": 250 if yn.fields["consent"] else 100}
        elif (a := _roof_area(t)) is not None:
            fields = {"roof_area_sqft": a}
    elif stage in ("meter", "property", "name_match", "discom"):
        fn, key = {"meter": (_meter, "meter_status"), "property": (_property, "property_type"),
                   "name_match": (_name_match, "name_match"), "discom": (_discom, "discom")}[stage]
        v = fn(t)
        fields = {key: v} if v else None
    elif stage == "slot":
        # "koi time nahi chalega, shaam ko office hota hoon" names a slot but rejects the offer: let the LLM decide
        s = None if set(t.split()) & _NO else _slot(t)
        fields = {"slot": s} if s else None
    elif stage == "pincode":
        m = _PIN.search(t)
        fields = {"pincode": m[1] + m[2]} if m else None
        if not m and (company := _discom(t)):  # "MSEDCL" at the city question: they named their electricity company
            fields = {"discom": company}
    return Interpretation(Intent.ANSWER, fields) if fields else None


# ---------------------------------------------------------------- days: "when can the visit be?"

_DAY_NEG = {"nahi", "nhi", "नहीं", "नही", "not", "cant", "cannot", "unavailable", "mat"}
_TOMORROW = {"kal", "कल", "tomorrow"}
_TODAY = {"aaj", "आज", "today"}
_PARSO = {"parso", "parson", "parsoon", "परसों", "परसो"}
_NARSO = {"narso", "narson", "नरसों", "नरसो"}
_DAY_UNITS = {"din", "दिन", "day", "days"}
_AFTER = {"baad", "बाद", "later", "mein", "me", "में", "ke"}  # "3 din baad", "3 din ke baad", "in 3 days"
_WEEK_UNITS = {"hafte", "hafta", "हफ्ते", "हफ्ता", "week", "weeks"}
_NEXT = {"agle", "अगले", "next", "agla", "अगला"}
_THAT_ONE = {"uske", "उसके", "usse", "उससे", "uske", "us"}
_SECOND = {"dusre", "doosre", "दूसरे", "dusra", "दूसरा"}
_LINK = {"ka", "ke", "ki", "का", "के", "की", "ko", "को", "wala", "wali", "वाला", "वाली", "wale", "वाले", "of"}


def _weekday_after(toks: list[str], i: int) -> tuple[int, int] | None:
    """(index, weekday 0-6) of a weekday named right at `toks[i:]`, skipping a link word ("ka", "ke", "ko")."""
    for j in range(i, min(len(toks), i + 2)):
        if toks[j] in _WEEKDAYS:
            return j, _WEEKDAYS[toks[j]]
        if toks[j] not in _LINK:
            return None
    return None


_WEEKEND = {"weekend", "वीकेंड", "वीकएंड"}
_TARIKH = {"tarikh", "tareekh", "तारीख", "date"}
_WEEKDAYS = {
    "somvar": 0, "somwar": 0, "monday": 0, "सोमवार": 0,
    "mangalvar": 1, "mangalwar": 1, "tuesday": 1, "मंगलवार": 1,
    "budhvar": 2, "budhwar": 2, "wednesday": 2, "बुधवार": 2,
    "guruvar": 3, "guruwar": 3, "veervar": 3, "virvar": 3, "brihaspativar": 3, "thursday": 3, "गुरुवार": 3,
    "बृहस्पतिवार": 3, "वीरवार": 3,
    "shukravar": 4, "shukrawar": 4, "friday": 4, "शुक्रवार": 4,
    "shanivar": 5, "shaniwar": 5, "shanichar": 5, "saturday": 5, "शनिवार": 5, "शनिचर": 5,
    "ravivar": 6, "raviwar": 6, "itwar": 6, "itvar": 6, "sunday": 6, "रविवार": 6, "इतवार": 6,
}
_MONTHS = {
    "january": 1, "jan": 1, "janvari": 1, "जनवरी": 1, "february": 2, "feb": 2, "farvari": 2, "फरवरी": 2,
    "march": 3, "marc": 3, "मार्च": 3, "april": 4, "apr": 4, "aprail": 4, "अप्रैल": 4, "may": 5, "mai": 5, "मई": 5,
    "june": 6, "jun": 6, "joon": 6, "जून": 6, "july": 7, "jul": 7, "julai": 7, "जुलाई": 7,
    "august": 8, "aug": 8, "agast": 8, "अगस्त": 8, "september": 9, "sep": 9, "sept": 9, "sitambar": 9,
    "सितंबर": 9, "सितम्बर": 9, "october": 10, "oct": 10, "aktubar": 10, "अक्टूबर": 10, "अक्तूबर": 10,
    "november": 11, "nov": 11, "navambar": 11, "नवंबर": 11, "नवम्बर": 11,
    "december": 12, "dec": 12, "disambar": 12, "दिसंबर": 12, "दिसम्बर": 12,
}
_ORDINAL = re.compile(r"^(\d{1,2})(st|nd|rd|th)?$")
_DD_MM = re.compile(r"(?<![\d.])(\d{1,2})[/-](\d{1,2})(?![\d.])")


def _valid_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _next_day_of_month(day: int, today: date) -> date | None:
    """The next date after `today` that falls on this day of the month (months without it are skipped)."""
    if not 1 <= day <= 31:
        return None
    year, month = today.year, today.month
    for _ in range(14):
        candidate = _valid_date(year, month, day)
        if candidate and candidate > today:
            return candidate
        month += 1
        if month > 12:
            year, month = year + 1, 1
    return None


def _next_date(month: int, day: int, today: date) -> date | None:
    for year in (today.year, today.year + 1):
        candidate = _valid_date(year, month, day)
        if candidate and candidate > today:
            return candidate
    return None


def _next_weekday(weekday: int, today: date) -> date:
    return today + timedelta(days=(weekday - today.weekday()) % 7 or 7)


def _day_expressions(text: str, today: date) -> tuple[list[str], list[tuple[int, int, date]]]:
    """(tokens, [(start, end, date)]) for every day expression in `text`, in order."""
    toks = normalize(text).split()
    n, found = len(toks), []

    def number_before(i: int) -> int | None:
        value = parse_number(" ".join(toks[max(0, i - 3):i]))
        return int(value) if value is not None and float(value).is_integer() else None

    for m in _DD_MM.finditer(text):
        found.append((0, 0, _next_date(int(m[2]), int(m[1]), today)))
    i = 0
    while i < n:
        t = toks[i]
        if t == "day" and toks[i + 1:i + 3] == ["after", "tomorrow"]:
            found.append((i, i + 3, today + timedelta(days=2)))
            i += 3
            continue
        if t in _TODAY:
            found.append((i, i + 1, today))
        elif t in _TOMORROW:
            found.append((i, i + 1, today + timedelta(days=1)))
        elif t in _PARSO:
            found.append((i, i + 1, today + timedelta(days=2)))
        elif t in _NARSO:
            found.append((i, i + 1, today + timedelta(days=3)))
        elif t in _DAY_UNITS and i + 1 < n and toks[i + 1] in _AFTER:
            days = number_before(i)
            if days and 1 <= days <= 60:
                end = i + 3 if toks[i + 1] == "ke" and toks[i + 2:i + 3] in (["baad"], ["बाद"]) else i + 2
                found.append((max(0, i - 1), end, today + timedelta(days=days)))
        elif t in _DAY_UNITS and i > 0 and toks[i - 1].isdigit() and toks[i - 2:i - 1] in (["in"], ["within"]):
            found.append((i - 2, i + 1, today + timedelta(days=int(toks[i - 1]))))
        elif t in _WEEK_UNITS and i > 0 and toks[i - 1] in _NEXT and (wd := _weekday_after(toks, i + 1)) is not None:
            found.append((i - 1, wd[0] + 1, _next_weekday(0, today) + timedelta(days=wd[1])))  # "agle hafte ka Sunday": that weekday of next week (Monday to Sunday)
            i = wd[0] + 1
            continue
        elif t in _WEEK_UNITS and i > 0 and toks[i - 1] in _NEXT:
            found.append((i - 1, i + 1, _next_weekday(0, today)))  # "agle hafte" = next Monday
        elif t in _WEEK_UNITS and i + 1 < n and toks[i + 1] in {"baad", "बाद", "later"}:
            weeks = number_before(i)
            if weeks and 1 <= weeks <= 8:
                found.append((max(0, i - 1), i + 2, today + timedelta(days=7 * weeks)))
        elif t in _WEEKDAYS and any((_ORDINAL.match(toks[j]) and j + 1 < n and (toks[j + 1] in _MONTHS or toks[j + 1] in _TARIKH))
                                    or (toks[j] in _MONTHS and j + 1 < n and _ORDINAL.match(toks[j + 1])) for j in range(i + 1, min(n, i + 3))):
            pass  # "Thursday 10 December": the date is what was said, the weekday only describes it
        elif t in _WEEKDAYS:
            ahead = sum(w in _NEXT for w in toks[max(0, i - 4):i]) >= 2 or bool(set(toks[max(0, i - 4):i]) & _THAT_ONE and set(toks[max(0, i - 4):i]) & _NEXT) \
                or bool(set(toks[max(0, i - 3):i]) & _SECOND)  # "next to next Sunday", "उसके अगले रविवार", "दूसरे रविवार": the one after the coming one
            found.append((max(0, i - 3) if ahead else i, i + 1, _next_weekday(_WEEKDAYS[t], today) + timedelta(days=7 if ahead else 0)))
        elif t in _WEEKEND:
            found.append((i, i + 1, _next_weekday(5, today)))
        elif t in _MONTHS and i + 1 < n and _ORDINAL.match(toks[i + 1]):  # "december 5"
            found.append((i, i + 2, _next_date(_MONTHS[t], int(_ORDINAL.match(toks[i + 1])[1]), today)))
            i += 2
            continue
        elif t in _MONTHS and (number_before(i) or 0) and 1 <= number_before(i) <= 31 and not (i > 0 and _ORDINAL.match(toks[i - 1])):  # "दस दिसंबर"
            found.append((max(0, i - 1), i + 1, _next_date(_MONTHS[t], number_before(i), today)))
        elif _ORDINAL.match(t):
            day = int(_ORDINAL.match(t)[1])
            has_suffix = _ORDINAL.match(t)[2] is not None
            if i + 1 < n and toks[i + 1] in _MONTHS:  # "28 november"
                found.append((i, i + 2, _next_date(_MONTHS[toks[i + 1]], day, today)))
                i += 2
                continue
            if i + 1 < n and toks[i + 1] in _TARIKH:  # "5 tarikh"
                found.append((i, i + 2, _next_day_of_month(day, today)))
                i += 2
                continue
            if has_suffix:  # "5th"
                found.append((i, i + 1, _next_day_of_month(day, today)))
        elif t in _TARIKH and i > 0 and not toks[i - 1].isdigit():  # "paanch tarikh"
            day = number_before(i)
            if day:
                found.append((max(0, i - 1), i + 1, _next_day_of_month(day, today)))
        i += 1
    return toks, sorted((f for f in found if f[2] is not None), key=lambda f: f[0])


def _negated(toks: list[str], start: int, end: int) -> bool:
    return any(w in _DAY_NEG for w in toks[end:end + 3]) or (start > 0 and toks[start - 1] in {"not", "no"})


_UNAVAILABLE_DAYS = re.compile(r"(?:agle|अगले|next)\s+(\d+)\s+(?:din|दिन|days?)\b")  # (with a "not available" in the sentence: see parse_day_slot)


def parse_day_slot(text: str, today: date) -> tuple[date | None, int | None]:
    """The day the customer names (the first one not negated: "kal nahi, parso" -> parso) and, if they gave one with
    it, the time-of-day slot (1 morning, 2 noon, 3 evening): "parso shaam ko" -> (today+2, 3)."""
    if (m := _UNAVAILABLE_DAYS.search(normalize(text))) and (_DAY_NEG | {"busy"}) & set(normalize(text).split()) and 1 <= int(m[1]) <= 30:
        return today + timedelta(days=int(m[1]) + 1), None  # "अगले 3 दिन available नहीं हूँ, उसके बाद": the day after those days
    toks, found = _day_expressions(text, today)
    for start, end, day in found:
        if _negated(toks, start, end):
            continue
        lo = max(0, start - 3)
        for j in range(lo, start):  # a no-word before the day ends the window: "kal nahi, parso shaam"
            if toks[j] in _DAY_NEG:
                lo = j + 1
        hi = min(len(toks), end + 3)
        for j in range(end, hi):
            if toks[j] in _DAY_NEG:
                hi = j
                break
        return day, _slot(" ".join(toks[lo:start] + toks[end:hi]))
    return None, None


def parse_day(text: str, today: date) -> date | None:
    """When does the customer want the visit? Relative to `today`; None if no (un-negated) day was named."""
    return parse_day_slot(text, today)[0]


def cant_do_tomorrow(text: str) -> bool:
    """"kal nahi", "kal available nahi hoon", "not tomorrow": tomorrow is out."""
    toks = normalize(text).split()
    for i, t in enumerate(toks):
        if t in _TOMORROW and (any(w in _DAY_NEG for w in toks[i + 1:i + 4]) or (i > 0 and toks[i - 1] in {"not"})):
            return True
    return False


_DAY_WORDS = _TOMORROW | _TODAY | _PARSO | _NARSO | _DAY_UNITS | _WEEK_UNITS | _WEEKEND | _TARIKH | set(_WEEKDAYS)


def mentions_day(text: str) -> bool:
    """Does the reply talk about days at all ("din mein office rehta hai", "weekend")? A reason about the day, as opposed
    to the time of day."""
    return bool(set(normalize(text).split()) & _DAY_WORDS)


_TIME_WORDS = {"kal", "parso", "narso", "aaj", "subah", "savere", "shaam", "sham", "dopahar", "raat", "baje", "bje", "ghante",
               "ghanta", "ghantey", "minute", "minutes", "min", "hour", "hours", "morning", "evening", "afternoon", "night",
               "tomorrow", "today", "tonight", "कल", "परसों", "परसो", "नरसों", "आज", "सुबह", "शाम", "दोपहर", "रात", "बजे", "घंटे",
               "घंटा", "मिनट"}


def looks_like_time(text: str) -> bool:
    """Does the reply name a time ("kal shaam 5 baje", "2 ghante baad", "thodi der baad")? Used to tell a callback time
    from a correction or an unrelated sentence."""
    t = normalize(text)
    small_number = any(float(tok) <= 59 for tok in re.findall(r"\d+(?:\.\d+)?", t))  # 5 baje, 4:30, 2 ghante: not 3000
    return (small_number or bool(set(t.split()) & _TIME_WORDS) or mentions_day(text)
            or any(p in t for p in ("thodi der", "थोडी देर", "kuch der", "कुछ देर")))


# ---------------------------------------------------------------- "when should I call you back?"

@dataclass
class CallbackTime:
    at: datetime | None  # India time; None when the answer is vague ("kabhi bhi")
    label: str = ""  # spoken Devanagari: "कल शाम पाँच बजे"
    vague: bool = False
    relative: bool = False  # "2 ghante baad": counted from now


_HOUR_WORDS = {"ek": 1, "एक": 1, "do": 2, "दो": 2, "teen": 3, "तीन": 3, "char": 4, "chaar": 4, "चार": 4, "paanch": 5, "panch": 5,
               "पांच": 5, "पाँच": 5, "chhe": 6, "chah": 6, "chhah": 6, "छह": 6, "छः": 6, "saat": 7, "सात": 7, "aath": 8, "आठ": 8,
               "nau": 9, "नौ": 9, "das": 10, "दस": 10, "gyarah": 11, "ग्यारह": 11, "barah": 12, "baarah": 12, "बारह": 12}
_BAJE = {"baje", "bje", "baj", "बजे"}
_PERIODS = {"subah": "am", "savere": "am", "morning": "am", "सुबह": "am", "dopahar": "noon", "afternoon": "noon", "दोपहर": "noon",
            "shaam": "pm", "sham": "pm", "evening": "pm", "शाम": "pm", "raat": "night", "night": "night", "रात": "night"}
_PERIOD_DEFAULT = {"am": (10, 0), "noon": (13, 0), "pm": (17, 0), "night": (19, 30)}
_HOUR_UNITS = {"ghante", "ghanta", "ghantey", "घंटे", "घंटा", "hour", "hours"}
_MINUTE_UNITS = {"minute", "minutes", "min", "मिनट"}
_HALF = {"aadhe", "aadha", "आधे", "आधा", "half"}
_VAGUE = re.compile(r"\bbaad\s+(mein|me)\b|बाद\s+में|\bkabhi\s+bhi\b|कभी\s+भी|\bfree\s+(hoke|hokar|hoon|hone|ho)\b|\bjab\s+(time|free|samay|fursat)\b"
                    r"|\bwhenever\b|\bany\s*time\b|\b(koi|kisi)\s+bhi\s+(time|din|samay)\b|फुर्सत|\bfursat\b|\blater\b")


def _hour_value(tok: str | None) -> int | None:
    if tok is None:
        return None
    if tok.isdigit() and 1 <= int(tok) <= 12:
        return int(tok)
    return _HOUR_WORDS.get(tok)


def _to_24(hour: int, period: str | None) -> int:
    """5 with no am/pm is 17:00 (1-7 is the afternoon/evening), 8-11 is the morning, 12 is noon."""
    if period == "am":
        return hour % 12 if hour != 12 else 12
    if period == "pm":
        return hour + 12 if hour < 12 else 12
    if period == "noon":
        return 12 if hour == 12 else hour + 12 if hour <= 6 else hour
    if period == "night":
        return hour + 12 if 6 <= hour <= 11 else hour
    return hour + 12 if 1 <= hour <= 7 else hour


def _relative(toks: list[str], t: str) -> tuple[int, str] | None:
    """(minutes from now, spoken label) for "2 ghante baad", "aadhe ghante baad", "30 minute baad", "thodi der baad"."""
    for i, tok in enumerate(toks):
        if tok in _HOUR_UNITS and i > 0:
            if toks[i - 1] in _HALF:
                return 30, "आधे घंटे बाद"
            if toks[i - 1] in {"dedh", "डेढ"}:
                return 90, "डेढ़ घंटे बाद"
            if toks[i - 1] in {"dhai", "ढाई"}:
                return 150, "ढाई घंटे बाद"
            n = parse_number(" ".join(toks[max(0, i - 2):i]))
            if n and 1 <= n <= 12 and float(n).is_integer():
                from voice_agent.flow.days import HOUR_WORDS_HI

                return int(n) * 60, f"{HOUR_WORDS_HI[int(n)]} घंटे बाद"
        if tok in _MINUTE_UNITS and i > 0:
            n = parse_number(" ".join(toks[max(0, i - 2):i]))
            if n and 1 <= n <= 180 and float(n).is_integer():
                return int(n), f"{int(n)} मिनट बाद"
    if any(p in t for p in ("thodi der", "थोडी देर", "kuch der", "कुछ देर")):
        return 30, "आधे घंटे बाद"
    return None


def _clock(text: str, toks: list[str]) -> tuple[int, int] | None:
    """(hour24, minute) the customer names: "5 baje", "5:30", "5 pm", "shaam 7", "saadhe paanch baje"."""
    m = re.search(r"(?<!\d)(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\b", text, re.I)
    if m and 1 <= int(m[1]) <= 12:
        return _to_24(int(m[1]), "pm" if m[3].lower() == "p" else "am"), int(m[2] or 0)
    period = next((_PERIODS[w] for w in toks if w in _PERIODS), None)
    m = re.search(r"(?<![\d:])(\d{1,2}):(\d{2})(?!\d)", text)
    if m and 1 <= int(m[1]) <= 12 and int(m[2]) < 60:
        return _to_24(int(m[1]), period), int(m[2])
    for i, tok in enumerate(toks):
        if tok in _BAJE and i > 0 and (hour := _hour_value(toks[i - 1])):
            minute, shift = 0, 0
            before = toks[i - 2] if i > 1 else ""
            if before in {"saadhe", "sadhe", "saade", "साढे"}:
                minute = 30
            elif before in {"sawa", "सवा"}:
                minute = 15
            elif before in {"paune", "पौने"}:
                minute, shift = 45, -1
            return _to_24(hour, period) + shift, minute
    if toks[:2] and toks[0] in {"dedh", "डेढ"} and any(w in _BAJE for w in toks):
        return _to_24(1, period), 30
    for i, tok in enumerate(toks):  # "shaam 7", "7 shaam"
        if tok in _PERIODS:
            for j in (i + 1, i - 1):
                if 0 <= j < len(toks) and (hour := _hour_value(toks[j])):
                    return _to_24(hour, _PERIODS[tok]), 0
    return None


def parse_callback(text: str, now: datetime) -> CallbackTime | None:
    """When does the customer want the call? Day (kal, parso, weekday, date), time (5 baje, shaam, 2 ghante baad, lunch ke
    baad), or a vague answer (kabhi bhi); None if the reply is not about a time at all. `now` is India time."""
    from voice_agent.flow.days import IST, callback_label

    t = normalize(text)
    toks = t.split()
    if (rel := _relative(toks, t)) is not None:
        return CallbackTime(now + timedelta(minutes=rel[0]), rel[1], relative=True)
    day = parse_day(text, now.date())
    hm = _clock(text, toks)
    if hm is None and "lunch" in toks and "baad" in toks:
        hm = (14, 0)
    elif hm is None and "office" in toks and "baad" in toks:
        hm = (19, 0)
    if hm is None:
        period = next((_PERIODS[w] for w in toks if w in _PERIODS), None)
        hm = _PERIOD_DEFAULT[period] if period else None
    if hm is None and day is None:
        return CallbackTime(None, vague=True) if _VAGUE.search(t) else None
    hour, minute = hm or (11, 0)  # a day and no time: 11:00
    if not 0 <= hour <= 23:
        return None
    target_day = day or now.date()
    at = datetime.combine(target_day, time(hour, minute), tzinfo=IST)
    if target_day == now.date() and at < now + timedelta(minutes=30):
        at += timedelta(days=1)  # today's time is gone (or too close): tomorrow
    return CallbackTime(at, callback_label(at, now))


# ---------------------------------------------------------------- look-ahead: explicit answers to LATER questions

_DISCOMS_NO_BEST = re.compile(_DISCOMS.pattern.replace("|best|", "|"))  # "best" is an English word: only "BEST" counts


def find_discom(text: str) -> str | None:
    """A known electricity company named anywhere in `text`, or None."""
    t = normalize(text)
    if m := _DISCOMS_NO_BEST.search(t):
        name = " ".join(m[0].split())
        return _DISCOM_CANON.get(name, name.upper() if " " not in name else name.title())
    return "BEST" if re.search(r"\bBEST\b", text) else None


_EXPLICIT_PROPERTY = {
    "apartment": re.compile(r"\b(apartment|flat|flats)\b|अपार्टमेंट|फ्लैट"),
    "society": re.compile(r"\b(society|societies)\b|सोसाइटी|सोसायटी"),
    "independent": re.compile(r"\b(independent|bungalow|bunglow|kothi)\b|इंडिपेंडेंट|बंगला|कोठी"),
}


def explicit_property(text: str) -> str | None:
    """"independent house", "apartment", "society", "flat", "bungalow" said outright, and only one kind of them."""
    t = normalize(text)
    kinds = [k for k, rx in _EXPLICIT_PROPERTY.items() if rx.search(t)]
    return kinds[0] if len(kinds) == 1 else None


def explicit_meter_present(text: str) -> dict | None:
    """"सरकारी meter लगा है" / "meter नहीं है" / "temporary meter": the government meter question answered inside another answer. Needs the word meter; None when unclear."""
    t = normalize(text)
    if not re.search(r"\b(meter|metar)\b|मीटर", t):
        return None
    for status, rx in _METER_STATES:
        if rx.search(t):
            return {"meter_status": status}
    if _owner(t):
        return None  # whose name it is: explicit_meter_owner
    words = set(t.split())
    if re.search(r"नहीं\s+(?:है|लगा)|nahi\s+(?:hai|laga)|\bno\s+meter\b|meter\s+nahi", t) or ({"nahi", "नहीं", "nhi"} & words and _METER_PRESENT.search(t)):
        return {"meter_status": "none"}
    if _METER_PRESENT.search(t):
        return {"meter_present": True}
    return None


def explicit_meter_owner(text: str) -> str | None:
    """"meter mere naam pe hai": the word meter AND one clear self/family owner. Nothing looser."""
    t = normalize(text)
    owner = _owner(t)
    return owner if owner in ("self", "family") and re.search(r"\b(meter|metar)\b|मीटर", t) else None


_TIME_PHRASE = re.compile(r"\b(\d{1,2}|ek|do|teen|char|chaar|paanch|panch|chhe|saat|aath|nau|das)\s+(mahine|mahina|month|months)\s+"
                          r"(mein|me|tak|ke\s+andar|baad)\b|\bis\s+mahine\b|इस\s+महीने|\bagle\s+mahine\b|अगले\s+महीने|\bnext\s+month\b")
_INTENT_WORDS = re.compile(r"lagwa|lagwan|lagan|laga\s|install|karwa|karna|karenge|shuru|chahte|chahta|chahti|plan|\blena\b|\bleni\b|\blenge\b"
                           r"|लगवा|लगाना|लगाने|करवा|करना|शुरू|चाहते|चाहता|चाहती")
_BILL_TALK = re.compile(r"\b(bill|bijli|electricity)\b|बिल|बिजली")


def explicit_timeline(text: str) -> str | None:
    """"is mahine solar lagwana chahte hain", "2 mahine mein install karwana hai": a time AND an intention, and no talk of
    the bill ("is mahine ka bill 3000 aaya" is not a plan). Returns the customer's time phrase."""
    t = normalize(text)
    m = _TIME_PHRASE.search(t)
    if not m or not _INTENT_WORDS.search(t):
        return None
    nearby = t[max(0, m.start() - 12):m.end() + 14]  # "is mahine ka bill": bill talk right next to the phrase
    return None if _BILL_TALK.search(nearby) else " ".join(m[0].split())


# ---------------------------------------------------------------- a phone number said aloud
_DIGIT_WORDS = {
    "0": ("zero", "shunya", "shoonya", "jeero", "शून्य", "जीरो", "ज़ीरो", "सुन्ना"),
    "1": ("one", "ek", "एक", "वन"), "2": ("two", "do", "दो", "टू"), "3": ("three", "teen", "tin", "तीन", "थ्री"),
    "4": ("four", "char", "chaar", "चार", "फोर"), "5": ("five", "paanch", "panch", "पांच", "पाँच", "फाइव"),
    "6": ("six", "chhe", "chhah", "chhe", "che", "छह", "छः", "छे", "छ", "सिक्स"), "7": ("seven", "saat", "सात", "सेवन"),
    "8": ("eight", "aath", "आठ", "एट"), "9": ("nine", "nau", "नौ", "नाइन"),
}
_DIGIT_OF = {word: digit for digit, words in _DIGIT_WORDS.items() for word in words}
_SPOKEN_DIGIT = {"0": "शून्य", "1": "एक", "2": "दो", "3": "तीन", "4": "चार", "5": "पाँच", "6": "छह", "7": "सात", "8": "आठ", "9": "नौ"}
_REPEAT_WORDS = {"double": 2, "डबल": 2, "triple": 3, "ट्रिपल": 3}
_PLUS = {"plus", "प्लस"}


def parse_phone(text: str) -> str | None:
    """The ten-digit mobile number in a spoken answer ("98765 43210", "nau aath saat…", "double nine…", "+91…"), else None. Starts with 6 to 9; a
    leading 91 or 0 is dropped. Never a guess: nine or eleven digits, or a number that does not start 6-9, is nothing."""
    digits = ""
    repeat = 1
    for tok in normalize(text).split():
        if tok in _REPEAT_WORDS:
            repeat = _REPEAT_WORDS[tok]
        elif tok.isdigit():
            digits += tok * 1
            repeat = 1
        elif tok in _DIGIT_OF:
            digits += _DIGIT_OF[tok] * repeat
            repeat = 1
        elif tok in _PLUS:
            continue
        elif digits and len(digits) < 10:
            continue  # a filler between the digits ("98765, haan, 43210"): the number goes on
        else:
            repeat = 1
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    elif len(digits) == 13 and digits.startswith("091"):
        digits = digits[3:]
    return digits if re.fullmatch(r"[6-9]\d{9}", digits) else None


def spoken_digits(number: str) -> str:
    """"9876543210" -> "नौ आठ सात छह पाँच चार तीन दो एक शून्य", for reading a number back."""
    return " ".join(_SPOKEN_DIGIT[d] for d in number if d in _SPOKEN_DIGIT)
