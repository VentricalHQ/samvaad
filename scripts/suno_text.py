"""Text clean-up for Samvaad Suno's transcripts (IndicConformer writes Hindi the way it hears it): drop a stray leading "अः", and turn digit words into digits where Samvaad's parsers expect
numbers (a phone number, a bill, gaj / sq ft, a time). Hindi number words the parsers already read ("तीन हज़ार", "दो सौ", "डेढ़ हजार") are left as words on purpose: voice_agent.nlu.parsers
understands them and the text stays readable. What is converted:
  - English digit words written in Devanagari ("नीन आइट सिक्स" -> 986, "डबल सिक्स" -> 66, "ट्रिपल ज़ीरो" -> 000), also tens ("ट्वेंटी फाइव" -> 25), and "<n> हंड्रेड" -> n*100, "<n> थाउजेंड" -> "n thousand";
  - a run of Hindi digit words that adds up to six or more digits ("नौ आठ छह नौ ..." = a phone number; "चार सौ एक शून्य शून्य शून्य" = 401000, a pincode said in hundreds) -> digits; shorter runs
    ("दो तीन दिन", "दो सौ गज", "तीन सौ यूनिट") stay words, the parsers read them.
No dependencies: the Suno server (its own venv) imports this file by its path.
"""
import re

ENG = {"ज़ीरो": 0, "जीरो": 0, "ज़ेरो": 0, "ज़ीरो।": 0, "वन": 1, "ओन": 1, "वान": 1, "टू": 2, "टु": 2, "थ्री": 3, "थरी": 3, "थ्रि": 3, "फोर": 4, "फॉर": 4, "फ़ोर": 4, "फाइव": 5, "फाईव": 5, "फाइफ": 5,
       "सिक्स": 6, "सेवन": 7, "सैवन": 7, "एट": 8, "आइट": 8, "एइट": 8, "ऐट": 8, "आईट": 8, "नाइन": 9, "नीन": 9, "नाईन": 9, "नाइंन": 9}
HI = {"शून्य": 0, "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "छह": 6, "छः": 6, "छे": 6, "छ": 6, "सात": 7, "आठ": 8, "नौ": 9}
TENS = {"ट्वेंटी": 20, "ट्वैंटी": 20, "थर्टी": 30, "फोर्टी": 40, "फॉर्टी": 40, "फिफ्टी": 50, "सिक्स्टी": 60, "सेवेंटी": 70, "सेवंटी": 70, "एटी": 80, "एइटी": 80, "नाइंटी": 90, "नाईंटी": 90}
REPEAT = {"डबल": 2, "डब्बल": 2, "ट्रिपल": 3, "ट्रिप्पल": 3}
HUNDRED = {"हंड्रेड", "हन्ड्रेड", "हण्ड्रेड"}
THOUSAND = {"थाउजेंड", "थाउज़ेंड", "थौजेंड", "थाउजैंड"}
FILLER_LEAD = re.compile(r"^(?:अः|अ:|अह|अहः)\s*")
PUNCT = "।,?!."


def strip_filler(text: str) -> str:
    """A leading "अः" (a hesitation the model writes) is dropped; a transcript that is only that becomes empty."""
    t = text.strip()
    stripped = FILLER_LEAD.sub("", t)
    return stripped.strip() if stripped != t else t


def _word(tok: str) -> str:
    return tok.strip(PUNCT)


def _digit_of(tok: str):
    w = _word(tok)
    if w in ENG:
        return ENG[w], "eng"
    if w in HI:
        return HI[w], "hi"
    return None, None


def normalize_numbers(text: str) -> str:
    toks = text.split()
    out: list[str] = []
    i = 0
    while i < len(toks):
        # a run of digit words (with double/triple)
        j, digits, kinds, n_words = i, [], set(), 0
        while j < len(toks):
            w = _word(toks[j])
            if w in REPEAT and j + 1 < len(toks) and _digit_of(toks[j + 1])[0] is not None:
                d, k = _digit_of(toks[j + 1])
                digits.append(str(d) * REPEAT[w]); kinds.add(k); n_words += 2; j += 2
                continue
            d, k = _digit_of(toks[j])
            if d is None:
                break
            if k == "hi" and j + 1 < len(toks) and _word(toks[j + 1]) == "सौ":  # "चार सौ एक" = 4 0 1 (a pincode is said in hundreds): d00 or d0e
                e, ek = _digit_of(toks[j + 2]) if j + 2 < len(toks) else (None, None)
                if e is not None and ek == "hi":
                    digits.append(f"{d}0{e}"); n_words += 3; j += 3
                else:
                    digits.append(f"{d}00"); n_words += 2; j += 2
                kinds.add("hi")
                continue
            digits.append(str(d)); kinds.add(k); n_words += 1; j += 1
        if digits:
            run_is_english = "eng" in kinds
            hindi_only_long = kinds == {"hi"} and sum(len(x) for x in digits) >= 6  # (a phone number or a pincode, by digits, however they were grouped)
            lone_to = n_words == 1 and _word(toks[i]) == "टू" and not (j < len(toks) and _word(toks[j]) in HUNDRED | THOUSAND)  # "टू" alone is "to"
            if (run_is_english and not lone_to) or hindi_only_long:
                number = "".join(digits)
                # "<n> हंड्रेड / थाउजेंड"
                if j < len(toks) and _word(toks[j]) in HUNDRED and len(number) <= 2:
                    number, j = str(int(number) * 100), j + 1
                elif j < len(toks) and _word(toks[j]) in THOUSAND and len(number) <= 2:
                    number, j = number + " thousand", j + 1
                tail = toks[j - 1][-1] if toks[j - 1][-1] in PUNCT else ""
                out.append(number + (tail if not number.endswith("thousand") else ""))
                i = j
                continue
            out.extend(toks[i:j])
            i = j
            continue
        w = _word(toks[i])
        if w in TENS:
            value, j = TENS[w], i + 1
            if j < len(toks) and (d := ENG.get(_word(toks[j]))) is not None and 1 <= d <= 9:
                value, j = value + d, j + 1
            out.append(str(value))
            i = j
            continue
        out.append(toks[i])
        i += 1
    return " ".join(out)


# Hinglish: Devanagari spellings the parsers do NOT read, as the Latin spelling they do (found by running voice_agent.nlu.parsers.parse_for_stage on both spellings; the Devanagari spellings
# the parsers already read, such as इंडिपेंडेंट, फ्लैट, मीटर, आरसीसी, सोसाइटी, एनओसी, टीन शेड, are left alone).
LOANWORDS = {"लैंडलॉर्ड": "landlord", "लैंडलोर्ड": "landlord", "लैंडलार्ड": "landlord", "लैंडलोड": "landlord", "लैन्डलॉर्ड": "landlord", "लैंड्लॉर्ड": "landlord", "लैंडलॉर्ड्स": "landlord"}
PHRASES = [(re.compile(r"नेक्स्ट\s+मंथ"), "next month"), (re.compile(r"एन\s+ओ\s+सी"), "noc"), (re.compile(r"आर\s+सी\s+सी"), "rcc"), (re.compile(r"ई\s+एम\s+आई"), "emi"),
           (re.compile(r"के\s+डब्ल्यू"), "kw")]


LANDLORD = re.compile(r"^लैं?ड्?ल[ॉोा]र?्?ड्?स?$")  # लैंडलॉर्ड, लैंडलॉड, लैंडलोर्ड, लैंडलार्ड ...


def normalize_loanwords(text: str) -> str:
    for rx, repl in PHRASES:
        text = rx.sub(repl, text)
    out = []
    for tok in text.split():
        w = tok.strip(PUNCT)
        out.append("landlord" if w in LOANWORDS or LANDLORD.match(w) else tok)
    return " ".join(out)


def clean(text: str) -> str:
    return normalize_loanwords(normalize_numbers(strip_filler(text)))
