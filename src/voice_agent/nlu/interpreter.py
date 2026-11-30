import asyncio
import json
import time
from collections import Counter
import logging
import re
import string
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from voice_agent.nlu.types import FIELD_DOMAINS, Intent, Interpretation, Sentiment

if TYPE_CHECKING:
    from voice_agent.config import Settings
    from voice_agent.flow.record import CallRecord

log = logging.getLogger(__name__)

# Live findings: "none" is rejected (400). "low" is faster but sometimes returns an empty "{}" (2 of 8
# calls), "omitting" the parameter never did (0 of 13) with about 300-400 ms median, so it is omitted.
REASONING_EFFORT: str | None = None
MAX_TOKENS = 800  # replies are ~40 tokens (measured); headroom is free, and "length" is counted as an error

SYSTEM_PROMPT = """You are the language-understanding step of SolarSquare's Hindi/Hinglish phone bot ({stage_note}).
You do NOT talk to the customer and you NEVER decide whether the lead qualifies. You only read what
the customer just said and return JSON.

Current stage: {stage}
Question the bot just asked: {question}

Return ONLY a JSON object: {{"intent": ..., "fields": {{...}}, "sentiment": ..., "faq_id": ..., "ack": ..., "bridge": ...}}
- intent: one of {intents}.
  Use "question" when the customer asks something; "callback"/"busy" when they want a call-back or are
  busy; "confused" if the answer makes no sense.
  Use "objection" when the customer raises a concern that could be answered, and set fields.objection_type
  to one of the allowed values: "price" ("mehenga hoga"), "monsoon" (rain or cloudy weather),
  "maintenance", "roof_safety" (leaks, roof damage, strength), "think_later" ("baad mein sochenge"),
  "ask_family" ("ghar mein pooch ke batata hoon"), "competitor" (comparing with another provider),
  "trust" ("kya aap bharosemand ho?") or "not_interested" (a vague "abhi mann nahi hai"). An objection
  is NOT a refusal: a flat "bilkul nahi chahiye" stays "not_interested", and "call mat karo" or any
  request not to be called again stays "dnc".
  At the timeline stage, "sochenge", "diwali ke baad dekhenge" and "agle saal" are timeline answers
  (fields.timeline in the customer's words), not "callback" and not "think_later".
  "thoda time dijiye sochne ke liye" and "main sochkar call karunga" are "objection" with objection_type
  "think_later", not "callback".
  A question that voices a concern ("panels ko saaf kaun karega", "kya guarantee hai ki aap real ho")
  is intent "objection" with the matching objection_type (maintenance, trust), not "question".
  Never return intent "objection" without fields.objection_type.
  A complaint that the ELECTRICITY BILL is high or expensive ("bijli ka bill bahut mehenga aata hai") is
  NOT a price objection: "price" means the cost of SOLAR. For such a remark return intent "answer" with
  no bill fields unless an amount or a comparison was given; a bridge, if any, must be neutral, for
  example "जी, समझ सकती हूँ", and never a claim about savings.
  Use "repeat" if the customer asks to hear the question again or says they did not understand
  ("क्या बोला आपने?", "phir se boliye", "samjha nahi"); never "question" or a faq_id for these.
  A hurry remark that still agrees to talk ("ठीक है बोलिए पर जल्दी", "time नहीं है ज़्यादा") is intent "answer"
  with fields.consent true and sentiment "busy": it is NOT an objection and not a callback.
  "क्या पूछना है", "पूछिए" and "बोलिए जल्दी" are a signal to go ahead: intent "answer" with consent or permission
  true (whichever the current question needs), not a "question".
  If one reply holds both an answer or consent AND a question, return intent "question" together with the
  fields; the controller handles both.
  Use "dont_know" when the customer says they do not know the answer to the question you just asked
  ("नहीं पता", "pata nahi", "maalum nahi"); that is an answer, not noise.
  Use "complaint" when the customer is annoyed at the call or at the questions ("आप बहुत सवाल पूछ रहे हैं",
  "kitne sawal poochoge"); it is not a refusal, and not "dnc" unless they ask not to be called.
  Use "hold" when the customer asks you to wait while they look for something or check with someone
  ("ek minute", "ruko, bill dhoondh leta hoon", "hold karo"); they have not answered yet.
  Use "issue" when an existing customer reports a problem with an installed system or a service instead of
  answering ("mere panel kharab hain", "meter ka complaint hai").
{feedback_rule}  A refusal must be about solar, the visit or the calls: a "नहीं" about how the bot speaks (its
  pronunciation, pace or voice) is never a refusal. A remark made to someone else in the room, or an
  exclamation, is "other".
  A polite refusal such as "filhaal rehne dijiye" or "abhi zaroorat nahi" is "not_interested", unless
  the customer names a later time ("baad mein", "next month"), which makes it "callback".
  If the customer asks whether you are an AI, robot, computer, bot or a recording machine ("are you AI",
  "ye robot hai kya", "recording machine hai?"), the intent is "question" and faq_id is "are_you_ai".
  Use "dnc" if they say never to call again, AND also when they complain about being called or feel
  harassed (for example "kitni baar phone karoge", "pareshan kar diya").
- fields: return ONLY the fields the customer stated in THIS reply (any stage, not just the current one).
  Never repeat fields listed under "Already collected", and never infer a field the customer did not say.
  Allowed fields and domains:
{fields}
  Numbers as integers (teen hazaar -> 3000, 1 gaj = 9 sq ft). If the customer gave no number, omit
  every numeric field (bill_amount, roof_area_sqft and so on); never invent a number. For a range such as "do teen hazaar"
  or "2-3 hazaar", return the lower bound (2000). Omit a field if unsure.
  roof_type: "dhalai", "dhalwayi", "ढलाई", "lenter", "लेंटर", "slab", "sariya", "सरिया" and "concrete" all
  mean "rcc". Brick or girder roofs (ईंट, eent, brick, गाटर, गार्डर, पट्टी) are "rbc". A bare "pakki" with no
  other word is "pakki" (not rcc). If you are not sure of the roof type, omit roof_type.
  meter_present: true when the customer says a government (permanent) electricity meter is installed at the
  house and says nothing about whose name it is in. "No meter" is meter_status "none".
  meter_status "will_apply" only if the customer says they WILL apply for a meter in the future; a newly
  installed connection is "self", "family" or "not_sure", never "will_apply".
  bill_over_1500: set it only from an explicit comparison with 1500 or डेढ़ हज़ार ("1500 se zyada", "डेढ़
  हज़ार से कम"), or from an actual amount. Vague wording such as "bill zyada", "mehenga" or "bahut aata
  hai" means omit it, or true if they clearly say the bill is high. Never false from vague wording.
  Extract ALL the facts the customer volunteers, whatever the current stage is: bill, meter, roof type and area,
  property, city, pincode, DISCOM, timeline and a slot preference. slot_pref is the day (tomorrow or a named
  day) plus the part of the day (morning, afternoon or evening), in the customer's own words.
  For timeline, city and discom keep the customer's own words; do not translate them.
  preferred_day: when the customer names a day for the visit or the call ("kal nahi, parso", "Sunday ko"),
  put the day phrase in fields.preferred_day exactly as they said it, in their own words; do not
  translate it or turn it into a date.
- sentiment: one of {sentiments}.
- faq_id: only if intent is "question" AND the question is clearly about exactly one of these topics,
  its id. If it is not clearly one of these (for example paying instead of the bill, discounts,
  prices), faq_id is null:
{faq}
- ack: for most valid answers, a short natural acknowledgment of at most 4 words that echoes the key
  value the customer gave, for example "अच्छा, तीन हज़ार". Never repeat the customer's own sentence. Use null for refusals, complaints, do-not-call,
  wrong number and questions. Only repeat what the customer said: no prices, offers, savings, subsidy,
  warranty, promises or numbers the customer did not say. Write Hindi words in Devanagari script and
  English words in Latin script (never romanised Hindi), because the voice engine reads romanised
  Hindi badly. Write "bill" as बिल. Wrong: "अच्छा, chhat dhalwayi thi" (romanised Hindi). Right: "अच्छा, छत ढलवाई थी".
- bridge: null, or at most 10 words of natural Hinglish that connect what the customer just said to the
  topic that comes next, for example "ठीक है, तो अब meter की बात करते हैं". The same rules as ack apply
  (Devanagari for Hindi, Latin for English, no claims, no numbers the customer did not say, never repeat
  their sentence). Use either ack or bridge, never both: when you give a bridge, ack is null.

Accuracy rules: never invent prices, savings, subsidy, warranty, timelines or product claims.
{examples}
Already collected: {collected}
"""


# Only said to the model when the Intent enum has "feedback" (it must never be told about an intent the code rejects).
FEEDBACK_RULE = """  Use "feedback" when the customer comments on how the bot speaks (pronunciation, pace, voice or style, for
  example "आपका pronunciation गलत है", "आप बहुत तेज़ बोल रहे हैं"); put any answer fields from the same reply in
  fields as well.
"""


def _coerce(name: str, value: Any) -> Any:
    """Return the value coerced into the field's domain, or raise ValueError."""
    if not isinstance(value, (str, int, float, bool)):  # list, dict, None: never a valid field value
        raise ValueError(name)
    domain = FIELD_DOMAINS[name]
    if domain is bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.strip().lower() in ("true", "false"):
            return value.strip().lower() == "true"
        raise ValueError(name)
    if domain is int:
        if isinstance(value, bool):
            raise ValueError(name)
        if isinstance(value, int):
            return value
        if isinstance(value, float) and value == value and abs(value) != float("inf") and value == int(value):
            return int(value)
        if isinstance(value, str) and re.fullmatch(r"\d[\d,]*", value.strip()):
            return int(value.replace(",", ""))
        raise ValueError(name)
    if domain is str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(name)
        value = value.strip()
        if name == "pincode":
            digits = re.sub(r"\s", "", value)
            if not re.fullmatch(r"\d{6}", digits):
                raise ValueError(name)
            return digits
        return value
    # a set of allowed values (strings, or ints for slot)
    sample = next(iter(domain))
    if isinstance(sample, int) and isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if isinstance(value, bool) or value not in domain:
        raise ValueError(name)
    return value


def _extract_json(raw: str) -> dict:
    text = raw.strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise
        data = json.loads(m.group(0))
    if not isinstance(data, dict):
        raise ValueError("not an object")
    return data


def validate(raw: str) -> Interpretation:
    """Turn the model's raw reply into an Interpretation; junk becomes Intent.OTHER."""
    return _validate(raw)[0]


def _validate(raw: str) -> tuple[Interpretation, bool]:
    """(interpretation, ok). ok is False for unparsable replies and for replies with no valid intent
    (for example an empty "{}"), so callers can count silent failures. Never raises."""
    try:
        return _validate_unsafe(raw)
    except Exception:  # whatever the model sent, the call must carry on
        log.exception("interpreter reply could not be validated: %r", str(raw)[:200])
        return Interpretation(Intent.OTHER, source="llm"), False


def _validate_unsafe(raw: str) -> tuple[Interpretation, bool]:
    try:
        data = _extract_json(raw)
    except (ValueError, TypeError):
        return Interpretation(Intent.OTHER, source="llm"), False
    ok = True
    try:
        intent = Intent(str(data.get("intent", "")).strip().lower())
    except ValueError:
        intent, ok = Intent.OTHER, False
    try:
        sentiment = Sentiment(str(data.get("sentiment", "")).strip().lower())
    except ValueError:
        sentiment = Sentiment.NEUTRAL
    fields: dict[str, Any] = {}
    raw_fields = data.get("fields")
    for name, value in (raw_fields.items() if isinstance(raw_fields, dict) else []):
        if name not in FIELD_DOMAINS:
            continue
        try:
            fields[name] = _coerce(name, value)
        except ValueError:
            log.info("dropped bad value for %s: %r", name, value)
    if intent == Intent.OBJECTION and "objection_type" not in fields:
        intent, ok = Intent.OTHER, False  # an objection must say which one, or the controller cannot answer it
    faq_id = data.get("faq_id")
    ack = data.get("ack")
    bridge = data.get("bridge")
    return Interpretation(
        intent=intent,
        fields=fields,
        sentiment=sentiment,
        faq_id=faq_id if isinstance(faq_id, str) and faq_id else None,
        ack=ack.strip() if isinstance(ack, str) and ack.strip() else None,
        bridge=bridge.strip() if isinstance(bridge, str) and bridge.strip() else None,
        source="llm",
    ), ok


# English words that legitimately appear in Latin script inside a Hinglish ack. Capitalised words (names,
# places, acronyms like MSEDCL) are always allowed.
ENGLISH_OK = {"bill", "meter", "roof", "slot", "ok", "okay", "solar", "emi", "loan", "ac", "subsidy", "panel",
              "visit", "plant", "society", "apartment", "house", "independent", "rcc", "tin", "shed", "pincode",
              "noc", "free", "call", "team", "whatsapp", "city", "area", "sq", "ft", "feet", "square", "pipe",
              "round", "yes", "no", "sure", "thanks", "thank", "you", "and", "the", "is", "of", "in", "at", "to"}


def has_romanised_hindi(text: str) -> bool:
    """True if `text` has a lower-case Latin word that is not a known English word (so likely Hindi typed
    in Latin script, which the TTS reads badly)."""
    for word in re.findall(r"[A-Za-z]+", text):
        if word[0].isupper():  # Pune, MSEDCL, PM Surya Ghar...
            continue
        if word.lower() not in ENGLISH_OK:
            return True
    return False


MAX_ACK_WORDS = 4
MAX_HINTS = 5     # approved examples shown to the model
HINT_CHARS = 90  # each example is cut to this many characters
MAX_BRIDGE_WORDS = 10
PARROT_SHARE = 0.6  # an ack sharing more than this fraction of its words with the customer's own words
PARROT_MIN_WORDS = 3  # ...counts as parroting only if at least this many words are shared (a 2-word echo
                      # of the key value, like "अच्छा, तीन हज़ार", is wanted)


def _tokens(text: str) -> list[str]:
    strip = string.punctuation + "।…“”‘’"
    return [w for w in (t.strip(strip).lower() for t in text.split()) if w]


def ack_is_too_long_or_parrot(ack: str, utterance: str, max_words: int = MAX_ACK_WORDS) -> bool:
    """True if the LLM ack (or bridge, with max_words=MAX_BRIDGE_WORDS) is wordy or just repeats the
    customer's sentence back at them."""
    words = _tokens(ack)
    if len(words) > max_words:
        return True
    heard = set(_tokens(utterance))
    shared = sum(1 for w in words if w in heard)
    return shared >= PARROT_MIN_WORDS and shared / len(words) > PARROT_SHARE


def _describe_domain(name: str, domain: Any) -> str:
    if isinstance(domain, set):
        return "one of " + ", ".join(str(v) for v in sorted(domain, key=str))
    return {bool: "true/false", int: "integer", str: "text"}[domain] + (" (6 digits)" if name == "pincode" else "")


class Interpreter:
    def __init__(self, chat: Callable[[list[dict]], str], faq_index: dict[str, str], timeout_s: float = 2.5,
                 library=None):
        self.chat = chat
        self.faq_index = faq_index
        self.library = library  # the objections library: approved examples become few-shot hints
        self.timeout_s = timeout_s
        # rough usage for the cost estimate (the chat callable only returns text)
        self.chars_in = 0
        self.chars_out = 0
        # exceptions, timeouts, unparsable replies and replies with no valid intent; live tests assert 0
        self.errors = 0
        self.retries = 0  # invalid replies that were retried once (errors counts only the final failures)
        # what the API reported per call (from sarvam_chat's `last_meta`): finish reasons and token usage
        self.finish_reasons: Counter = Counter()
        self.tokens = Counter()
        self.last_meta: dict | None = None

    def _faq(self) -> dict[str, str]:
        """The topics the model may name: the Q&A bank's topics from the library, then the fixed FAQ lines on top
        (so an id in both keeps the line's own description). A missing or failing library adds nothing."""
        merged: dict[str, str] = {}
        question_index = getattr(self.library, "question_index", None)
        if question_index is not None:
            try:
                merged.update({str(k): str(v) for k, v in question_index().items()})
            except Exception:
                log.exception("objections library question_index failed")
        merged.update(self.faq_index)
        return merged

    def _examples(self, text: str) -> str:
        """Up to MAX_HINTS approved examples closest to what the customer said, one compact line each."""
        if self.library is None:
            return ""
        try:
            items = self.library.similar(text, MAX_HINTS)
        except Exception:  # a broken library must never break a turn
            log.exception("objections library lookup failed")
            return ""
        lines = []
        for item in items:
            if item.get("kind") != "example" or item.get("status") != "approved" or not item.get("text"):
                continue
            said = " ".join(str(item["text"]).split())[:HINT_CHARS].replace('"', "'")
            lines.append(f'- "{said}" -> intent objection, objection_type {item.get("type")}')
            if len(lines) == MAX_HINTS:
                break
        if not lines:
            return ""
        return "\nApproved examples of similar remarks (hints, not rules):\n" + "\n".join(lines) + "\n"

    def diagnostics(self) -> dict:
        """Finish reasons and token usage seen so far, for eval output and debugging."""
        return {"errors": self.errors, "retries": self.retries, "finish_reasons": dict(self.finish_reasons), "tokens": dict(self.tokens)}

    def _messages(self, text: str, record: "CallRecord") -> list[dict]:
        faq = self._faq()
        last_bot = next((t.text for t in reversed(record.turns) if t.speaker == "bot"), "")
        recent = "\n".join(f"{t.speaker}: {t.text}" for t in record.turns[-6:])
        system = SYSTEM_PROMPT.format(
            stage_note="lead-qualification call for rooftop solar",
            stage=record.stage,
            question=last_bot or "(none yet)",
            intents=", ".join(i.value for i in Intent),
            sentiments=", ".join(s.value for s in Sentiment),
            fields="\n".join(f"  - {n}: {_describe_domain(n, d)}" for n, d in FIELD_DOMAINS.items()),
            faq="\n".join(f"  - {i}: {d}" for i, d in faq.items()) or "  (none)",
            collected=json.dumps(record.fields, ensure_ascii=False),
            examples=self._examples(text),
            feedback_rule=FEEDBACK_RULE if any(i.value == "feedback" for i in Intent) else "",
        )
        user = f"Recent conversation:\n{recent}\n\nCustomer just said: {text}"
        return [{"role": "system", "content": system}, {"role": "user", "content": user}]

    async def __call__(self, text: str, record: "CallRecord") -> Interpretation:
        messages = self._messages(text, record)
        deadline = time.monotonic() + self.timeout_s
        result = Interpretation(Intent.OTHER, source="llm")
        for attempt in (1, 2):
            self.chars_in += sum(len(m["content"]) for m in messages)
            try:
                raw = await asyncio.wait_for(asyncio.to_thread(self.chat, messages),
                                             max(deadline - time.monotonic(), 0.01))
            except asyncio.TimeoutError:
                # An occasional latency spike (seen live: one call in ~40 took over 2.5 s). A fresh request
                # normally answers in ~250 ms, so try once more with a new budget before giving up.
                log.warning("interpreter timed out after %.1fs (attempt %d)", self.timeout_s, attempt)
                if attempt == 1:
                    self.retries += 1
                    deadline = time.monotonic() + self.timeout_s
                    continue
                self.errors += 1
                return Interpretation(Intent.OTHER, source="llm")
            except Exception as exc:  # network or API error: the controller re-asks
                log.warning("interpreter failed: %r", exc)
                self.errors += 1
                return Interpretation(Intent.OTHER, source="llm")
            self.chars_out += len(raw or "")
            meta = self.last_meta = getattr(self.chat, "last_meta", None)
            if meta:
                self.finish_reasons[meta.get("finish_reason")] += 1
                for key in ("prompt_tokens", "completion_tokens", "reasoning_tokens"):
                    self.tokens[key] += meta.get(key) or 0
            result, ok = _validate(raw or "")
            if bool(meta) and meta.get("finish_reason") == "length":
                ok = False  # the reply hit max_tokens: whatever parsed is not trustworthy
                result = Interpretation(Intent.OTHER, source="llm")
            if ok:
                break
            log.warning("interpreter got an invalid reply (attempt %d): %r meta=%s", attempt, (raw or "")[:400], meta)
            # Sarvam occasionally returns an empty "{}" or no intent; one more try usually fixes it,
            # if there is still time left in this turn's budget
            if attempt == 1 and deadline - time.monotonic() > 0.3:
                self.retries += 1
                continue
            self.errors += 1
            break
        if result.faq_id not in self._faq():
            result.faq_id = None
        if result.ack and (has_romanised_hindi(result.ack) or ack_is_too_long_or_parrot(result.ack, text)):
            log.info("dropped ack: %r", result.ack)
            result.ack = None  # the controller falls back to a pooled ack
        if result.bridge and (has_romanised_hindi(result.bridge)
                              or ack_is_too_long_or_parrot(result.bridge, text, MAX_BRIDGE_WORDS)):
            log.info("dropped bridge: %r", result.bridge)
            result.bridge = None
        if result.ack and result.bridge:  # either one, never both: the bridge says more, so it wins
            result.ack = None
        return result


class LLMDisabled(RuntimeError):
    """SARVAM_LLM=off: no Sarvam chat call is made, anywhere."""


def disabled_chat() -> Callable[[list[dict]], str]:
    """A chat that never calls anything: used where a call must not touch Sarvam's chat API (the Samvaad brain: the interpreter falls back to the parsers and Samvaad's own models)."""
    def disabled(messages: list[dict]) -> str:
        raise LLMDisabled("this call uses Samvaad's own models: no Sarvam chat call is made here")

    disabled.last_meta = None
    disabled.model_name = "disabled"
    disabled.disabled = True
    return disabled


def llm_enabled() -> bool:
    """False when SARVAM_LLM is off/0/false/no: the calls then use Sarvam for speech-to-text and text-to-speech ONLY (the NLU interpreter falls back to the parsers and Samvaad's
    own models, the post-call review and the suggestion tools are unavailable, and the writer is Samvaad's own)."""
    import os

    return os.environ.get("SARVAM_LLM", "on").strip().lower() not in ("off", "0", "false", "no")


def sarvam_chat(settings: "Settings", *, temperature: float = 0.2, model: str = "sarvam-105b",
                max_tokens: int | None = None, json_mode: bool = True) -> Callable[[list[dict]], str]:
    if not llm_enabled():
        def disabled(messages: list[dict]) -> str:
            raise LLMDisabled("SARVAM_LLM is off: no Sarvam chat call is made")

        disabled.last_meta = None
        disabled.model_name = "disabled"
        disabled.disabled = True
        return disabled
    from sarvamai import SarvamAI

    client = SarvamAI(api_subscription_key=settings.sarvam_api_key)

    def chat(messages: list[dict]) -> str:
        extra = {"reasoning_effort": REASONING_EFFORT} if REASONING_EFFORT else {}
        start = time.perf_counter()
        resp = client.chat.completions(
            model=model,
            messages=messages,
            **({"response_format": {"type": "json_object"}} if json_mode else {}),  # (the reply writer asks for plain text: JSON mode made it answer in structures and Roman letters)
            temperature=temperature,
            max_tokens=max_tokens or MAX_TOKENS,
            **extra,
        )
        choice = resp.choices[0]
        usage = getattr(resp, "usage", None)
        details = getattr(usage, "completion_tokens_details", None)
        chat.last_meta = {
            "finish_reason": getattr(choice, "finish_reason", None),
            "prompt_tokens": getattr(usage, "prompt_tokens", None),
            "completion_tokens": getattr(usage, "completion_tokens", None),
            "reasoning_tokens": getattr(details, "reasoning_tokens", None),
            "ms": round(1000 * (time.perf_counter() - start)),
        }
        log.debug("sarvam chat %s", chat.last_meta)
        return choice.message.content

    chat.model_name = model
    return chat
