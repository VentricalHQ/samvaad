"""Turn an answer someone wrote for the bot, in any language, into the bot's own way of speaking.

A person may propose what the bot should say in English, Marathi, Hinglish... The bot speaks Hindi in a Hindi voice (Pari, a woman), so the
text is rewritten once, when it is saved: spoken Hindi in Devanagari, English product words kept in Latin, 1-2 short sentences, nothing
added. The claims check runs on the rewritten text. Text that is already mostly Devanagari is left alone (no model call)."""
import asyncio
import re
from collections.abc import Callable

from voice_agent.nlu.interpreter import _extract_json

MAX_CHARS = 400
DEVANAGARI = re.compile(r"[ऀ-ॿ]")
LETTER = re.compile(r"[^\W\d_]", re.UNICODE)

SYSTEM = """You rewrite one reply for SolarSquare's phone agent. The agent is Pari, a woman, speaking Hindi on a phone call. The reply was
written by a colleague in some language (English, Marathi, Hinglish in Roman letters, or another). Translate it so Pari can say it:
- translate FAITHFULLY. Do not paraphrase, do not add sentiment or reassurance that is not there, do not drop anything that is;
- keep each sentence's SUBJECT. If the source says "our expert will explain", the Hindi says "हमारे expert समझाएँगे", not "I can explain";
- feminine first person (सकती हूँ, करती हूँ, बताती हूँ) ONLY where Pari herself is the subject (मैं / हम). When the subject is the
  expert, the team or the company, use that subject's own verb (expert ... देंगे, team ... करती है). The customer (आप) is ALWAYS the
  respectful plural, never feminine: आप ... कर सकते हैं, आप तय करेंगे, आप बताइए (the customer's gender is unknown);
- spoken Hindi in Devanagari, warm and polite, the way a friendly caller talks (not formal, not literary);
- keep ONLY these product and industry terms in Latin letters: solar, panel, EMI, free visit, visit, RCC, subsidy, expert, inverter, net metering,
  DISCOM. Translate every everyday English word into Hindi (obligation -> ज़बरदस्ती or बाध्यता, buy -> खरीदना, decide -> तय करना, commitment -> बाध्यता);
- one or two short sentences, at most about 25 words each. Add NO new facts, numbers, prices, savings, offers, guarantees or promises;
- if the reply is a question to the customer, keep it a question.
Never leave an everyday verb or noun in English (buy, purchase, take, decide, obligation, commitment, pressure...): translate it. Keep every
item of the source (for example "financing options" is not dropped).
Example (Marathi): "आमचे तज्ञ तुमच्या घरी येऊन पाहणी करतील." -> "हमारे expert आपके घर आकर जाँच करेंगे."
Example (English): "There is no pressure to purchase anything, and you can ask your questions." -> "कुछ खरीदने का कोई दबाव नहीं है, और आप अपने सवाल पूछ सकते हैं."
Reply ONLY with JSON: {"text": "<the rewritten reply>"}"""


# Marathi is written in Devanagari too, and is not the bot's Hindi: words that only Marathi uses
MARATHI = {"आहे", "आहेत", "आहोत", "नाही", "तुमची", "तुमचे", "तुमचा", "तुमच्या", "तुम्हाला", "तुम्ही", "आम्हाला", "आमचे", "आमची", "आमचा", "आमच्या", "मला", "होईल",
           "करू", "करतील", "देतील", "सांगा", "सांगतील", "काळजी", "मोफत", "भेटीत", "भेट", "मध्ये", "आणि", "सगळी", "सगळे", "सर्व", "म्हणून", "पण", "तज्ञ",
           "माहिती", "समजते", "द्या", "घ्या", "येईल", "असेल", "काय", "कसे", "कशी", "व्यवस्था", "सोलर"}


def mostly_devanagari(text: str) -> bool:
    """Is it already the bot's kind of Hindi? Counted in words, because the bot's own lines mix English product words in ("EMI और financing
    के options हैं"): at least 40% of the words carry Devanagari, and none of them is Marathi."""
    words = [w.strip(".,।?!;:\"'") for w in text.split()]
    words = [w for w in words if LETTER.search(w)]
    if not words or any(w in MARATHI for w in words):
        return False
    return sum(1 for w in words if DEVANAGARI.search(w)) / len(words) >= 0.4


# The only English words the bot's Hindi keeps (lower case). Anything else in Latin letters is an everyday word that should be Hindi.
KEEP_LATIN = {"solar", "solarsquare", "panel", "panels", "emi", "free", "visit", "visits", "rcc", "subsidy", "expert", "experts", "inverter", "net", "metering",
              "discom", "pari", "kw", "ac", "app", "portal", "loan", "bill", "design", "online"}
LATIN_WORD = re.compile(r"[A-Za-z]+")


def stray_english(text: str) -> list[str]:
    """Everyday English words left in the text (not one of the product terms the bot keeps in Latin)."""
    return sorted({w for w in LATIN_WORD.findall(text) if w.lower() not in KEEP_LATIN and not (w.isupper() and len(w) <= 5)})


# Terms an approver would want kept: if one is in the source but nowhere in the output (in Latin or in its usual Hindi spelling), the rewrite
# may have dropped something. (A flag only: it never retries or blocks.)
CHECK_TERMS = {"solar": ("solar", "सोलर"), "panel": ("panel", "पैनल"), "emi": ("emi", "ईएमआई"), "rcc": ("rcc", "आरसीसी"),
               "subsidy": ("subsidy", "सब्सिडी"), "inverter": ("inverter", "इन्वर्टर", "इनवर्टर"), "net metering": ("net metering", "नेट मीटरिंग"),
               "discom": ("discom", "डिस्कॉम"), "free visit": ("free visit", "फ्री विज़िट", "फ्री visit", "free विज़िट"), "expert": ("expert", "एक्सपर्ट", "विशेषज्ञ"),
               "financing": ("financ", "फाइनेंस", "फ़ाइनेंस", "फाइनैंस", "loan", "लोन", "ऋण", "emi", "ईएमआई"),
               "finance": ("financ", "फाइनेंस", "फ़ाइनेंस", "फाइनैंस", "loan", "लोन", "ऋण", "emi", "ईएमआई"),
               "loan": ("loan", "लोन", "ऋण", "financ", "फाइनेंस", "emi", "ईएमआई"), "warranty": ("warranty", "वारंटी", "गारंटी")}


def dropped_terms(source: str, output: str) -> list[str]:
    """Product and finance terms that are in the (Latin) source but nowhere in the output."""
    src, out = source.lower(), output.lower()
    missing = []
    for term, forms in CHECK_TERMS.items():
        if re.search(rf"\b{re.escape(term)}s?\b", src) and not any(f in out for f in forms):
            missing.append(term)
    return missing


def system_for(name: str = "Pari", gender: str = "female") -> str:
    """The rewrite instructions for this persona: the first person follows the persona's gender (the customer is always the respectful plural)."""
    if gender != "male" and name == "Pari":
        return SYSTEM
    out = SYSTEM.replace("The agent is Pari, a woman,", f"The agent is {name}, {'a man' if gender == 'male' else 'a woman'},").replace("so Pari can say it", f"so {name} can say it")
    if gender == "male":
        out = out.replace("feminine first person (सकती हूँ, करती हूँ, बताती हूँ) ONLY where Pari herself is the subject", f"masculine first person (सकता हूँ, करता हूँ, बताता हूँ) ONLY where {name} himself is the subject")
        out = out.replace("(expert ... देंगे, team ... करती है)", "(expert ... देंगे, team ... करती है)")
    else:
        out = out.replace("where Pari herself is the subject", f"where {name} herself is the subject")
    return out


async def rewrite_for_bot(text: str, chat: Callable[[list[dict]], str], name: str = "Pari", gender: str = "female") -> tuple[str, bool]:
    """(the text for the bot, whether it was changed). Raises if the model fails or gives nothing usable: the caller keeps the original.
    `name` and `gender` are the persona the answer is for (Pari, a woman, unless said)."""
    text = (text or "").strip()
    if not text or mostly_devanagari(text):
        return text, False
    messages = [{"role": "system", "content": system_for(name, gender)}, {"role": "user", "content": text}]
    raw = await asyncio.to_thread(chat, messages)
    data = _extract_json(raw or "")
    new = " ".join(str(data.get("text", "")).split()) if isinstance(data, dict) else ""
    if not new:
        raise ValueError("the model returned no text")
    if stray := stray_english(new):  # one more try, naming the words that must be Hindi
        again = await asyncio.to_thread(chat, [*messages, {"role": "assistant", "content": raw},
                                               {"role": "user", "content": f"Translate these English words into Hindi too: {', '.join(stray)}. Same JSON."}])
        retry = _extract_json(again or "")
        better = " ".join(str(retry.get("text", "")).split()) if isinstance(retry, dict) else ""
        if better and len(stray_english(better)) < len(stray):
            new = better
    if len(new) > MAX_CHARS:
        raise ValueError("the rewritten text is too long")
    new = re.sub(r"\b(commitment|obligation)\b", "बाध्यता", new, flags=re.I)  # nouns the model keeps leaving in English (they fit in place)
    new = re.sub(r"\bpressure\b", "दबाव", new, flags=re.I)
    if not mostly_devanagari(new):
        raise ValueError("the rewritten text is not Hindi")
    return new, new != text
