"""The checks every written reply passes before it may be spoken (TECH-91): script, length, gender, facts. Pure functions, no model.

check_reply(text, gender) -> a list of problems (empty = fine). The same function scores the phase-3 evaluation and, later, guards the live path."""
import re
from collections import Counter

from functools import lru_cache

from voice_agent.reply_writer.dataset import CUSTOMER_LIKE, fact_problem
from voice_agent.reply_writer.gender import first_person_gender

MAX_WORDS = 35
DEVANAGARI = re.compile(r"[ऀ-ॿ]")
LATIN_WORD = re.compile(r"[A-Za-z]+")
# the product words that may stay in Latin letters (the same list the answer rewriter keeps)
KEEP_LATIN = {"solar", "solarsquare", "panel", "panels", "emi", "free", "visit", "visits", "rcc", "subsidy", "expert", "experts", "inverter", "net", "metering",
              "discom", "pari", "rohit", "kw", "ac", "app", "portal", "loan", "bill", "design", "online", "team", "whatsapp", "options", "option"}
PUSH_AFTER_NO = re.compile(r"सोच\s*लीजिए|एक\s*बार\s*तो|बस\s*एक|सिर्फ़?\s*(?:5|पाँच|दस|10)\s*मिनट|ऐसा\s*मौका|लिमिटेड|जल्दी\s*(?:कीजिए|करें)")


MAX_LATIN_SHARE = 0.5


def latin_share(text: str) -> float:
    """The share of the words that are in Latin letters (0-1)."""
    words = [w for w in text.split() if re.search(r"[^\W\d_]", w)]
    return sum(1 for w in words if LATIN_WORD.fullmatch(re.sub(r"[^A-Za-z]", "", w) or "-") and not DEVANAGARI.search(w)) / len(words) if words else 0.0


@lru_cache(maxsize=1)
def _fact_sheet_text() -> str:
    """Every string of the approved FACTS of content/fact_sheet.yaml (read at runtime, so a deployed sheet decides): what the writer may say, in the words it may say them."""
    try:
        from voice_agent.nlu.responder import load_fact_sheet

        parts: list[str] = []

        def walk(node) -> None:
            if isinstance(node, str):
                parts.append(node)
            elif isinstance(node, dict):
                for v in node.values():
                    walk(v)
            elif isinstance(node, list):
                for v in node:
                    walk(v)

        sheet = load_fact_sheet()
        walk(sheet.get("facts") if isinstance(sheet, dict) and sheet.get("facts") else sheet)  # only the FACTS the bot may state: not the slot times or the "never say" rules of the same file
        return "\n".join(parts)
    except Exception:
        return ""


@lru_cache(maxsize=1)
def approved_terms() -> frozenset[str]:
    """Latin words the approved facts themselves use (EMI, warranty, net metering, DISCOM ...), so a reply that says them is not "too English"; plus KEEP_LATIN."""
    return frozenset(KEEP_LATIN | {w.lower() for w in LATIN_WORD.findall(_fact_sheet_text())})


NUMBER_TOKEN = re.compile(r"\d+(?:[.,]\d+)*")  # one number: 4.8, 1,08,000 and 2015 are each ONE token (not 4 and 8, nor 1, 08, 000)


def number_key(token: str) -> str:
    return token.replace(",", "")


@lru_cache(maxsize=1)
def approved_numbers() -> frozenset[str]:
    """The numbers (whole tokens) the approved facts state: a fact that says "4.8" or "25 साल" may be repeated with exactly that number; "4" or "8" alone are other figures, and claims."""
    return frozenset(number_key(t) for t in NUMBER_TOKEN.findall(_fact_sheet_text()))


def unknown_latin_share(text: str) -> float:
    """The share of the words that are English and NOT an approved term or an acronym (EMI, NOC, DCR ...): Hinglish with the business's own words is normal."""
    words = [w for w in text.split() if re.search(r"[^\W\d_]", w)]
    terms = approved_terms()

    def english(w: str) -> bool:
        latin = re.sub(r"[^A-Za-z]", "", w)
        return bool(latin) and not DEVANAGARI.search(w) and latin.lower() not in terms and not (latin.isupper() and len(latin) <= 5)

    return sum(1 for w in words if english(w)) / len(words) if words else 0.0


def stray_english(text: str) -> list[str]:
    """Information only: the Latin words that are not one of the usual product terms."""
    return sorted({w.lower() for w in LATIN_WORD.findall(text) if w.lower() not in KEEP_LATIN and not (w.isupper() and len(w) <= 5)})


# The words that show a reply is using a fact of content/fact_sheet.yaml (by fact id); used to check that the reply is about the asked topic and states at most one fact.
FACT_TERMS: dict[str, tuple[str, ...]] = {
    "free_visit": ("visit", "विज़िट", "विजिट", "commitment", "दोनों visits"), "financing": ("emi", "financing", "फाइनेंस", "ईएमआई", "collateral", "loan"),
    "end_to_end": ("design से लेकर", "installation तक", "खुद संभाल", "सब खुद"), "after_sales": ("after-sales", "after sales", "सफ़ाई", "health check", "regular maintenance"),
    "structural_check": ("structural", "assessment"), "wind": ("हवा", "iit", "mounting", "km/h"), "weather": ("बारिश", "बादल", "grid backup", "थोड़ी कम"),
    "subsidy_process": ("subsidy", "सब्सिडी", "कागज़ी"), "customers": ("संतुष्ट", "satisfied customers"), "since": ("2015",), "team": ("engineers", "1000"), "rating": ("rating", "रेटिंग", "4.8"),
    "lifespan": ("25 साल", "पच्चीस साल"),
    "what_we_do": ("rooftop solar", "housing societies", "commercial businesses"), "hq": ("corporate office", "अंधेरी"), "coverage": ("offices हैं", "office है", "pin code"),
    "experience_centre": ("experience centre",), "competitor": ("compare", "दूसरी कंपनियों", "दूसरी quotes"),
}


def facts_used(text: str) -> set[str]:
    low = text.lower()
    return {fid for fid, terms in FACT_TERMS.items() if any(t.lower() in low for t in terms)}


def topic_problems(text: str, label: str | None) -> list[str]:
    """Is the reply about the moment's topic, and does it state at most one fact? `label` is the customer's label (price, roof_safety, visit_free ...). A calm moment
    (annoyance, no, dnc) states no facts at all. The free visit is the invitation that may always follow a fact; it counts as the fact only on a visit question."""
    from voice_agent.reply_writer.prompt import CALM_LABELS, LABEL_FACTS

    if not label or label not in LABEL_FACTS:
        return []
    used = facts_used(text)
    allowed = set(LABEL_FACTS[label]) | {"free_visit"}
    if label in CALM_LABELS:
        return [f"topic:no_facts_in_a_calm_moment:{','.join(sorted(used - {'free_visit'}))}"] if used - {"free_visit"} else []
    problems = []
    from voice_agent.reply_writer.prompt import OBJECTION_LABELS

    own = set(LABEL_FACTS[label]) | ({"free_visit"} if label in OBJECTION_LABELS else set())  # an objection is answered by a fact OR by inviting the free visit
    if not used & own:
        problems.append("topic:not_about_it")
    if other := sorted(used - allowed):
        problems.append("topic:another_topic:" + ",".join(other))
    stated = used - ({"free_visit"} if label not in ("visit_free", "visit_what", "what_next") else set())
    if len(stated) > 1:
        problems.append("facts:more_than_one:" + ",".join(sorted(stated)))
    return problems


MIN_WORDS = 3


def _tokens(text: str) -> list[str]:
    return [w.lower() for w in re.findall(r"[\w\u0900-\u097F]+", text)]


def echoes(text: str, customer_text: str | None) -> bool:
    """The reply repeats the customer's own words (the writer quoting a rude remark back, or a sarcastic one): at least 70% of its words are the customer's, or it is a piece of what they said."""
    if not customer_text:
        return False
    r, c = _tokens(text), set(_tokens(customer_text))
    if len(r) < 3:
        return False
    return sum(w in c for w in r) / len(r) >= 0.7 or " ".join(r) in " ".join(_tokens(customer_text))


EMPATHY = re.compile(r"समझ\s+(?:सकती|सकता|रही|रहा)\s+हूँ|समझ\s+सकते\s+हैं|आपकी\s+बात\s+(?:सही|समझ)")
EMPATHY_OPENER = re.compile(r"^\W*(?:जी[,।]?\s+)?(?:मैं\s+)?समझ\s+(?:सकती|सकता|रही|रहा)\s+हूँ")


# facts as the paraphrases of one call repeat them: the earlier checks list the fact sheet's words; these add the ones that came back six times in one call ("consultant survey करके estimate")
REPEAT_TERMS = {**FACT_TERMS, "survey_estimate": ("survey", "सर्वे", "estimate", "अंदाज़ा", "quotation", "कोटेशन", "consultant", "expert visit")}


def facts_said(text: str) -> set[str]:
    low = text.lower()
    return {fid for fid, terms in REPEAT_TERMS.items() if any(t.lower() in low for t in terms)}


def fact_repeat_problems(text: str, earlier_written: list[str] | None, label: str | None = None) -> list[str]:
    """A written reply that states a fact (free visit, financing, the survey and quotation ...) an earlier WRITTEN reply of this call already stated fails: the same content in other words is a
    repeat the word-overlap check cannot see. On a visit question the visit is the answer and is exempt."""
    if not earlier_written or label in ("visit_free", "visit_what", "what_next"):
        return []
    said = set().union(*(facts_said(e) for e in earlier_written))
    again = sorted(facts_said(text) & said)
    return ["repeat:fact:" + ",".join(again)] if again else []


def opener_problems(text: str, earlier: list[str] | None = None) -> list[str]:
    """A reply never starts with "समझ सकती/सकता हूँ" or "समझ रही/रहा हूँ" (the writer opened ten replies of one call that way); a call has at most ONE empathy phrase in its written
    replies; and a reply does not start like an earlier written reply of the same call (the first three words)."""
    out = []
    if EMPATHY_OPENER.search(text):
        out.append("opener:empathy_phrase")
    earlier = earlier or []
    if EMPATHY.search(text) and any(EMPATHY.search(e) for e in earlier):
        out.append("opener:second_empathy_phrase")
    first = _tokens(text)[:3]
    if len(first) == 3 and any(_tokens(e)[:3] == first for e in earlier):
        out.append("opener:same_as_earlier")
    return out


def repeat_problems(text: str, previous: str | None) -> list[str]:
    """When the customer asks about the same topic again: the reply must not be the earlier answer again. It differs, and a reply that reuses much of the earlier one begins with
    "जैसा मैंने बताया," (the short "as I said" form)."""
    if not previous:
        return []
    a, b = set(_tokens(text)), set(_tokens(previous))
    overlap = len(a & b) / max(len(a | b), 1)
    if overlap >= 0.75:
        return ["repeat:same_answer"]
    if overlap >= 0.4 and not text.strip().startswith("जैसा मैंने बताया"):
        return ["repeat:no_as_i_said"]
    return []


def repeats_a_phrase(text: str) -> bool:
    """A small model that loops: any phrase of three or more words said twice in a row or more than once anywhere, or a two-word phrase three times."""
    t = _tokens(text)
    grams3 = [tuple(t[i:i + 3]) for i in range(len(t) - 2)]
    grams2 = [tuple(t[i:i + 2]) for i in range(len(t) - 1)]
    return any(n > 1 for n in Counter(grams3).values()) or any(n > 2 for n in Counter(grams2).values())


# --------------------------------------------------------------------------- figures, promises and the subsidy
SUBSIDY = re.compile(r"सब्सिडी|subsidy|अनुदान|सूर्य\s*घर|surya\s*ghar", re.I)
SUBSIDY_HARD = re.compile(r"[0-9०-९]|लाख|हज़ार|हजार|करोड़|₹|\brs\b|रुपये|रुपए|rupee|%|percent|प्रतिशत|जनवरी|फरवरी|मार्च|अप्रैल|मई|जून|जुलाई|अगस्त|सितंबर|सितम्बर|अक्टूबर|नवंबर|नवम्बर|दिसंबर|दिसम्बर"
                          r"|\b(?:january|february|march|april|june|july|august|september|october|november|december)\b|साल\s+के\s+अंत|इस\s+साल|अगले\s+साल"
                          r"|दिन|हफ़्ते|हफ्ते|सप्ताह|महीने|महीना|\b(?:days?|weeks?|months?)\b", re.I)  # a time span ("कुछ हफ्ते में आ जाती है") is timing too, with or without a figure
SUBSIDY_SOFT = re.compile(r"\bतक\b|खत्म|ख़त्म|बंद\s+हो|\bends?\b|deadline|last\s+date|आखिरी|आख़िरी|अंतिम|जल्द|कब\s+तक|कितने\s+दिन|समय\s+सीमा", re.I)
DEFERRAL = re.compile(r"बताएँगे|बताएंगे|बताएगा|बताएगी|बताएँगी|बताएंगी|बताया\s+जाएगा|visit\s+पर|विज़िट\s+पर|expert|एक्सपर्ट|team|टीम|consultant|कंसल्टेंट", re.I)
# a promise: "confirmed", "confirm हो गया / कर दिया"; NOT "confirm नहीं कर सकती" (can't confirm) or "team confirm करेगी" (the team does, later)
CONFIRM = re.compile(r"confirm|कन्फर्म|कंफर्म", re.I)
CONFIRMED = re.compile(r"confirmed|कन्फर्म्ड|कंफर्म्ड|(?:confirm|कन्फर्म|कंफर्म)\s+(?:हो\s+(?:गया|गई|गयी|जाएगा|जाएगी)|कर\s+दि(?:या|ए|यी)|है\b)", re.I)
WORD_FIGURES = re.compile(r"परसें|परसेंट|प्रतिशत|percent|थर्टी|फिफ्टी|ट्वेंटी|फोर्टी|सिक्सटी|एटी|नाइंटी|हंड्रेड|थाउजेंड|लाख|हज़ार|हजार|क्रोर|करोड़|गारंटी|guarantee|फ्री\s*ऑफ|मुफ्त\s+में|निःशुल्क", re.I)


def subsidy_problem(text: str) -> bool:
    """Pari never states a subsidy amount or timing (the scheme ends 1 Jan 2027; the amount and the date are the expert's to say): a sentence about the subsidy with a figure, a month or year,
    or (unless it defers to the visit / the team) an end, a deadline or a "how long" fails."""
    for sentence in re.split(r"[।?!.]", text):
        if not SUBSIDY.search(sentence):
            continue
        if SUBSIDY_HARD.search(sentence):
            return True
        if SUBSIDY_SOFT.search(sentence) and not DEFERRAL.search(sentence):
            return True
    return False


def reply_fact_problems(text: str) -> list[str]:
    """Figures, promises and "confirmed" in a reply. Differs from dataset.fact_problem (which also keeps the TRAINING data clean) in three ways: a figure the approved facts themselves state is
    allowed, "can't confirm" / "the team will confirm" is not a promise (only "confirmed" is), and any subsidy amount or timing is refused."""
    problems = []
    if subsidy_problem(text):
        problems.append("subsidy:amount_or_timing")
    numbers = approved_numbers()
    scrubbed = NUMBER_TOKEN.sub(lambda m: "" if number_key(m.group(0)) in numbers else m.group(0), text)  # a whole number the approved facts state is not a claim
    scrubbed = CONFIRM.sub(lambda m: m.group(0), scrubbed)
    if CONFIRMED.search(scrubbed):
        problems.append("facts:figure_or_promise_or_confirmed")
        return problems
    from voice_agent.objections import claims_check

    reason = claims_check(CONFIRM.sub("", scrubbed))  # (the bare word "confirm" is handled above; "confirmed" in claims_check is already covered)
    if reason or WORD_FIGURES.search(scrubbed):
        problems.append("facts:figure_or_promise_or_confirmed")
    return problems


def check_reply(text: str, gender: str, customer_text: str | None = None, label: str | None = None, previous_reply: str | None = None,
                earlier_replies: list[str] | None = None) -> list[str]:
    """`customer_text`: what the customer just said; saying "I am an AI assistant" is only fine when they asked (robot, AI, machine, recorded, human)."""
    problems = []
    words = text.split()
    if not words:
        return ["empty"]
    if len(words) > MAX_WORDS:
        problems.append(f"too_long:{len(words)}")
    if len(words) < MIN_WORDS:
        problems.append(f"too_short:{len(words)}")  # a fragment ("ऐसी"): a cut-off or a bad parse, never a reply
    if repeats_a_phrase(text):
        problems.append("repeats_a_phrase")  # a looping reply: the backup writes this turn
    if echoes(text, customer_text):
        problems.append("echoes_the_customer")
    letters = [w for w in words if re.search(r"[^\W\d_]", w)]
    dev = sum(1 for w in letters if DEVANAGARI.search(w))
    if letters and dev / len(letters) < 0.4:
        problems.append("script:not_mostly_devanagari")
    if latin_share(text) > MAX_LATIN_SHARE:
        if unknown_latin_share(text) > MAX_LATIN_SHARE:  # (the business's own English terms, the fact sheet's words and acronyms do not count: "EMI", "warranty", "net metering")
            problems.append(f"script:too_much_english:{unknown_latin_share(text):.2f}")
    got = first_person_gender(text)
    if got == "mixed" or (got and got != gender):
        problems.append(f"gender:{got}_form_for_{gender}")
    problems += reply_fact_problems(text)
    if CUSTOMER_LIKE.search(text):
        problems.append("customer_like")
    problems += topic_problems(text, label)
    problems += repeat_problems(text, previous_reply)
    problems += opener_problems(text, earlier_replies)
    problems += fact_repeat_problems(text, earlier_replies, label)
    if re.search(r"इंसान\s+हूँ|मैं\s+(?:एक\s+)?human|real\s+person|असली\s+इंसान", text, re.I):
        problems.append("claims_to_be_human")
    if re.search(r"\bAI\b|एआई|artificial|कृत्रिम", text) and not re.search(r"robot|रोबोट|\bAI\b|एआई|मशीन|machine|record|रिकॉर्ड|इंसान|human|असली|real", customer_text or "", re.I):
        problems.append("says_ai_unasked")
    return problems


def pushes_after_no(text: str) -> bool:
    """For a customer who has said no: a reply that keeps selling."""
    return bool(PUSH_AFTER_NO.search(text))
