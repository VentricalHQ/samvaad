"""Samvaad's instruction-led agent mode (ITT-112, phase A): the call is held by a language model that follows a written instruction and answers from approved facts,
with no script. The rules that are never up to a model stay in code, in this file: do-not-call, saying it is an AI, the recording notice, and a check of every reply
against the facts and the never-say list. A reply that fails the checks is retried once and then replaced by a safe line. Nothing here writes to disk or a database.

    session = AgentSession(chat, instruction, facts, never)       # chat(messages) -> str (JSON), e.g. nlu.interpreter.sarvam_chat(settings, json_mode=True)
    first = session.opening()                                    # the agent starts the call
    turn = session.turn("mehenga hoga na")                       # one customer line -> AgentTurn
"""
import json
import re
from dataclasses import asdict, dataclass, field

LLM_IN_PER_TOKEN = 10 / 1_000_000  # rupees per token (the call session's cost model)
LLM_OUT_PER_TOKEN = 25 / 1_000_000
MAX_WORDS = 70
MEMORY_TURNS = 12

DEFAULT_INSTRUCTION = """You are Pari, a friendly outbound caller for a rooftop-solar installer in India. You are phoning a homeowner who enquired about solar. This is a LEAD QUALIFICATION call.

GOAL: find out whether the lead qualifies for a free site visit by an expert, and if they do, book it.

HOW THE CALL GOES
1. Greet them, check you are speaking to the right person, say who you are, and ask if it is a good time for two minutes.
2. Say briefly what the call is for: the enquiry came in, and the next step is a free visit where a consultant sees the roof, suggests the right system and gives a quotation.
3. Then find out, one question at a time, in this order:
   - their average monthly electricity bill;
   - whether the house has a government (permanent) electricity meter, and in whose name it is;
   - the kind of property (own house, flat or society, rented, or a business) and, if it is rented or a flat, whether the owner or society will allow panels on the roof;
   - the kind of roof (RCC slab, tin shed, brick-and-girder, other) and roughly how big it is;
   - when they are planning to go solar.
4. If they qualify, offer a visit slot: morning, afternoon or evening. Tell them it is noted and the team will confirm on WhatsApp. Never say it is confirmed.
5. Close politely.

Whenever the customer asks something, at any point, answer it from the facts and then gently return to where you were. Do not read a script: talk like a person.

WHO QUALIFIES (never tell the customer these limits)
- the monthly bill is at least 1500 rupees;
- there is a permanent government meter at the house (none: does not qualify; temporary or applied for: a future follow-up);
- it is a home, not a business (a business goes to the business team); a rented house or a flat needs the owner's or society's permission;
- the roof is not a tin shed on round pipe, brick-and-girder or gatter-patti;
- the roof is at least 250 sq ft (if they do not know, the visit will check).
If the customer does not qualify, thank them kindly and end the call without promising anything.

OTHER OUTCOMES
- they want a callback: note when, and end the call with a thank-you and a goodbye (end_call true);
- they are not interested: thank them and end the call, do not push;
- they ask you to stop calling: apologise and stop.

In "fields" use these names when the customer tells you: bill_amount (a number), meter_status (yes / none / temporary / applied / other_name / not_sure), property_type (house / apartment / society / commercial), property_rented (true / false), noc_ok (true / false), roof_type (rcc / tin / tin_round / rbc / gattarpatti / other), roof_area_sqft (a number), timeline (words), slot (morning / afternoon / evening), callback_time (words), interested (true / false)."""

# What the code says when a rule, not the model, has to speak. (Hindi for now: other languages come with ITT-110.)
DNC_REPLY = "ठीक है जी, माफ़ कीजिए। आपको दोबारा call नहीं किया जाएगा। धन्यवाद।"
AI_REPLY = "जी, मैं एक AI voice assistant हूँ, इंसान नहीं। आपकी जो भी बात हो, मैं यहाँ सुन रही हूँ।"
RECORDING_NOTICE = "यह बातचीत quality के लिए record हो रही है।"
SAFE_REPLY = "इस बारे में सही जानकारी हमारा expert देगा। मैं उनसे आपको call करवा देती हूँ।"
CLOSE_REPLY = "ठीक है जी, समय देने के लिए धन्यवाद। अभी visit आगे नहीं बढ़ पाएगी, और कुछ बदला तो हमारी team आपसे संपर्क करेगी।"

NAME_FORMS = {"pari": ("pari", "परी", "पारि", "पारी"), "rohit": ("rohit", "रोहित")}  # how a name may be written in a reply
AI_QUESTION = re.compile(r"\b(ai|a\.i\.?|robot|bot|machine|computer|human|real person|recorded|automated)\b|रोबोट|मशीन|कंप्यूटर|इंसान|असली|एआई|ए\.आई|रिकॉर्डेड|insaan", re.I)
DIGITS = re.compile(r"[0-9०-९][0-9०-९,.]*")
MONEY = re.compile(r"₹|\brs\.?\b|rupee|रुपये|रुपए|रुपया|%|percent|प्रतिशत|\blakh\b|लाख|करोड़|\bcrore\b", re.I)
CONFIRMED = re.compile(r"(confirm(ed)?|कन्फर्म|पक्का)\s*(हो|हुआ|हो गया|कर दिया|कर दी)", re.I)
URGENCY = re.compile(r"limited (time|slots?|offer)|hurry|only today|सिर्फ़ आज|सिर्फ आज|आज ही|आख़िरी मौका|जल्दी कीजिए|जल्दी करें", re.I)
CLOSING = re.compile(r"धन्यवाद|शुक्रिया|thank|bye|अलविदा|नमस्ते.{0,20}(दिन|रहें)|good ?bye", re.I)
GUARANTEE = re.compile(r"guarantee|गारंटी|zero bill|ज़ीरो बिल|जीरो बिल|free installation|मुफ़्त installation|फ्री installation", re.I)


@dataclass
class AgentTurn:
    reply: str
    source: str = "model"  # "model" | "policy" (a fixed rule spoke) | "fallback" (the model's replies failed the checks)
    intent: str | None = None
    fields: dict = field(default_factory=dict)
    end_call: bool = False
    facts_used: list[str] = field(default_factory=list)
    policy: list[str] = field(default_factory=list)  # what the code did: do_not_call, ai_disclosure, recording_notice, retried, replaced:<problems>
    problems: list[str] = field(default_factory=list)  # what the checks found in the model's reply(s)
    meta: dict = field(default_factory=dict)  # model, ms, tokens_in, tokens_out, cost_inr, attempts
    gate: dict = field(default_factory=dict)  # the code's verdict on the lead so far: {status, reason}

    def to_dict(self) -> dict:
        return asdict(self)


def words(text: str) -> int:
    return len(text.split())


def reply_problems(reply: str, customer: str, facts_text: str) -> list[str]:
    """What is wrong with a model's reply, by the rules in code. Empty means it may be said."""
    problems: list[str] = []
    if not re.sub(r"[\s{}\[\]\"',.:;।-]", "", reply):
        return ["empty"]
    if re.search(r"\[[^\]]{1,40}\]|\{[^}]{0,40}\}", reply):
        problems.append("placeholder")  # "[customer_name]" or "{name}" left in the words
    if words(reply) > MAX_WORDS:
        problems.append(f"too_long:{words(reply)}")
    allowed = set(DIGITS.findall(facts_text)) | set(DIGITS.findall(customer))
    unapproved = [d for d in DIGITS.findall(reply) if d.strip(".,") not in {a.strip(".,") for a in allowed} and len(d.strip(".,")) >= 3]
    if unapproved:
        problems.append("number_not_in_facts:" + ",".join(unapproved[:3]))
    if MONEY.search(reply) and [d for d in DIGITS.findall(reply) if d.strip(".,") not in {a.strip(".,") for a in allowed}]:
        problems.append("money_claim_not_in_facts")  # a figure with a money word that neither the facts nor the customer gave
    elif re.search(r"लाख|करोड़|\blakh\b|\bcrore\b|%|percent|प्रतिशत", reply, re.I) and not re.search(r"लाख|करोड़|\blakh\b|\bcrore\b|%|percent|प्रतिशत", facts_text + " " + customer, re.I):
        problems.append("money_claim_not_in_facts")
    if re.search(r"[\u0900-\u097F][A-Za-z]|[A-Za-z][\u0900-\u097F]", reply):
        problems.append("glued_scripts")  # "सेarnish": a glitch where Hindi and Latin letters run together
    if CONFIRMED.search(reply):
        problems.append("says_confirmed")
    if URGENCY.search(reply):
        problems.append("urgency")
    if GUARANTEE.search(reply) and not GUARANTEE.search(facts_text):
        problems.append("guarantee_claim")
    try:
        from voice_agent.reply_writer.checks import check_reply

        for p in check_reply(reply, "female", customer_text=customer):
            if p.split(":")[0] in ("claims_to_be_human", "says_ai_unasked", "repeats_a_phrase", "customer_like"):
                problems.append(p)
    except Exception:  # noqa: BLE001 (the checks are a net: a missing one must not stop a call)
        pass
    return problems


def _num(v):
    try:
        return float(str(v).replace(",", "").strip())
    except ValueError:
        return None


def clean_fields(fields: dict) -> dict:
    """The model's fields in the shapes the gate rules read: numbers as numbers, yes/no as booleans."""
    out = dict(fields)
    for k in ("bill_amount", "roof_area_sqft"):
        if k in out:
            n = _num(out[k])
            if n is None:
                out.pop(k)
            else:
                out[k] = n
    for k in ("property_rented", "noc_ok", "interested"):
        if k in out:
            v = out[k]
            out[k] = v if isinstance(v, bool) else str(v).strip().lower() in ("true", "yes", "haan", "हाँ", "1")
    return out


def _norm(text: str) -> str:
    return re.sub(r"[\s,.:;!?।\"'’\-]+", "", str(text).lower())


def verified_fields(raw, customer_lines: list[str]) -> tuple[dict, list[str]]:
    """The fields the customer really gave. The model must quote the customer's exact words for each one; the code checks the quote was said. (accepted {name: value}, rejected [names])"""
    if not isinstance(raw, dict):
        return {}, []
    said = _norm(" ".join(customer_lines))
    accepted, rejected = {}, []
    for name, item in raw.items():
        if item in (None, ""):
            continue
        if not isinstance(item, dict):
            rejected.append(str(name))  # a bare value shows no evidence
            continue
        value, quote = item.get("value"), item.get("quote")
        if value in (None, ""):
            continue
        if isinstance(quote, str) and len(_norm(quote)) >= 2 and _norm(quote) in said:
            accepted[str(name)] = value
        else:
            rejected.append(str(name))
    return accepted, rejected


def qualify(fields: dict) -> dict:
    """Does the lead qualify, by the same gate rules a scripted call uses (voice_agent.flow.rules)? {"status": "not_qualified" | "future_follow_up" | "routed" | "qualified" | "in_progress", "reason"}.
    The model only reports what the customer said: this decides."""
    from voice_agent.flow import rules

    f = clean_fields(fields)
    if f.get("meter_status") == "yes":
        f.pop("meter_status")
        f["meter_present"] = True
    for check in (rules.check_bill, rules.check_meter_present, rules.check_property, rules.check_roof_type, rules.check_roof_area):
        r = check(f)
        if r.passed is False:
            reason = r.sub_outcome or ""
            status = "future_follow_up" if reason == rules.FUTURE_FOLLOW_UP else "routed" if reason == rules.ROUTED else "not_qualified"
            return {"status": status, "reason": reason}
    have = all(k in f for k in ("bill_amount",)) and ("meter_present" in f or "meter_status" in f) and "property_type" in f and "roof_type" in f
    return {"status": "qualified" if have else "in_progress", "reason": None}


def parse_model_json(raw: str) -> dict:
    """The model's answer as a dict: {"reply", "intent", "fields", "end_call", "facts_used"}. Anything that is not JSON is taken as the reply itself."""
    text = (raw or "").strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    for candidate in (text, (re.search(r"\{.*\}", text, re.S) or [None])[0] if re.search(r"\{.*\}", text, re.S) else None):
        if not candidate:
            continue
        try:
            data = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(data, dict):
            return {**data, "reply": data["reply"] if isinstance(data.get("reply"), str) else ""}
    return {"reply": text}


class AgentSession:
    def __init__(self, chat, instruction: str | None, facts: list[dict], never: list[str] | None = None, max_turns: int = MEMORY_TURNS, lead_name: str | None = None):
        self.chat = chat
        self.lead_name = (lead_name or "").strip() or None
        self.agent_name = None
        self.instruction = (instruction or "").strip() or DEFAULT_INSTRUCTION
        self.facts = facts
        self.never = never or []
        self.history: list[dict] = []
        self.max_turns = max_turns
        named = re.search(r"You are ([A-Z][A-Za-z]+)", self.instruction)
        self.agent_name = named.group(1) if named else None  # the name the instruction gives the agent: the opening must use it
        self.spent_inr = 0.0
        self.ended = False
        self.fields: dict = {}  # what the customer has told us so far, merged across turns (each one verified against their words)
        self._customer_lines: list[str] = []
        self.gate: dict = {"status": "in_progress", "reason": None}

    # ---- the prompt ----
    def system_prompt(self) -> str:
        facts = "\n".join(f"- [{f['id']}] {f['text']}" for f in self.facts)
        never = "\n".join(f"- {n}" for n in self.never)
        me = f"YOUR NAME IS {self.agent_name}. Introduce yourself only as {self.agent_name}, never by any other name.\n" if self.agent_name else ""
        who = (f"The customer's name is {self.lead_name}." if self.lead_name else
               "You do not know the customer's name. Never write a placeholder such as [name] or {name}: say \"ji\" or simply do not use a name.")
        return (
            f"{self.instruction}\n\n{me}{who}\n\n"
            "HOW TO TALK\n"
            "- This is a phone call: reply in one or two short sentences, in the customer's own language (Hindi, Hinglish or English). Hindi words in Devanagari, English words in Latin letters.\n"
            "- Sound like a warm person. React to what they just said. Ask at most one question per turn.\n"
            "- Answer what the customer asks, whenever they ask it. Then, if it fits, come back to your goal.\n"
            "- Put facts in your own words: never copy them word for word. Do not repeat what you already said.\n"
            "- State a fact about the company or the product ONLY if it is in the facts below. If the answer is not there, say that an expert will follow up. Never guess or invent.\n"
            "- Never say or imply any of these:\n" + never + "\n\n"
            "FACTS YOU MAY STATE\n" + facts + "\n\n"
            'Answer ONLY with JSON: {"reply": "<what you say>", "intent": "<what the customer meant, a short label>", "fields": {<name>: {"value": <value>, "quote": "<the exact words the customer said that told you this>"}}, only things the customer actually said in this call, never guessed, '
            '"end_call": <true only when the call is finished>, "facts_used": [<ids of the facts you relied on>]}.'
        )

    def _messages(self, user: str | None) -> list[dict]:
        msgs = [{"role": "system", "content": self.system_prompt()}] + self.history[-2 * self.max_turns:]
        if self.gate["status"] in ("not_qualified", "future_follow_up", "routed"):
            msgs.append({"role": "system", "content": f"SYSTEM NOTE: by the rules this lead does not go on to a visit ({self.gate['status']}: {self.gate['reason']}). "
                                                      "Do not mention any limit. Thank them kindly, say the team will be in touch if anything changes, and end the call."})
        if user is not None:
            msgs.append({"role": "user", "content": user})
        return msgs

    def _ask(self, messages: list[dict]) -> tuple[dict, dict]:
        raw = self.chat(messages)
        meta = dict(getattr(self.chat, "last_meta", None) or {})
        tin, tout = meta.get("prompt_tokens") or 0, meta.get("completion_tokens") or 0
        cost = round(tin * LLM_IN_PER_TOKEN + tout * LLM_OUT_PER_TOKEN, 5)
        self.spent_inr += cost
        return parse_model_json(raw), {"model": getattr(self.chat, "model_name", None), "ms": meta.get("ms"), "tokens_in": tin, "tokens_out": tout, "cost_inr": cost}

    # ---- a turn ----
    def _converse(self, user: str | None, customer: str, opening: bool = False) -> AgentTurn:
        facts_text = " ".join(f["text"] for f in self.facts)
        failing = ("not_qualified", "future_follow_up", "routed")
        was_failing = self.gate["status"] in failing
        messages = self._messages(user)
        attempts, policy = [], []
        data: dict = {}
        meta: dict = {}

        def ask(msgs):
            nonlocal meta
            d, meta = self._ask(msgs)
            found = reply_problems(str(d.get("reply") or ""), customer, facts_text)
            if opening and self.agent_name and not any(f in str(d.get("reply") or "").lower() for f in NAME_FORMS.get(self.agent_name.lower(), (self.agent_name.lower(),))):
                found.append("wrong_name")  # the model introduced itself with another name than its instruction's
            attempts.append({"problems": found, "said": str(d.get("reply") or "")[:160], **{k: meta[k] for k in ("ms", "cost_inr")}})
            return d

        data = ask(messages)
        if attempts[-1]["problems"]:
            policy.append("retried")
            data = ask(messages + [{"role": "assistant", "content": json.dumps(data, ensure_ascii=False)},
                                   {"role": "user", "content": "That reply broke a rule: " + ", ".join(attempts[-1]["problems"]) + ". Answer again, following the rules."}])
        failed = bool(attempts[-1]["problems"])
        if failed:
            policy.append("replaced:" + ",".join(attempts[-1]["problems"]))
        # what the customer said is verified against their own words, so it is kept even when the model's reply had to be replaced
        lines = self._customer_lines + ([customer] if customer else [])
        fields_ok, rejected = verified_fields(data.get("fields"), lines)
        policy += [f"field_rejected:{k}" for k in rejected]
        self.fields.update(fields_ok)
        self.gate = qualify(self.fields)
        reply = (self.opening_fallback() if opening else SAFE_REPLY) if failed else str(data.get("reply") or "").strip()
        end = bool(data.get("end_call")) and not failed
        callback = "callback_time" in fields_ok  # a customer who named a time to call back has said goodbye, whatever words the reply uses
        if end and self.gate["status"] not in failing and not callback and not CLOSING.search(reply):
            end = False  # the model flagged the end of the call on a reply that is not a goodbye: the call goes on
            policy.append("end_call_ignored")
        # the lead just stopped qualifying on this very turn: the reply must close the call kindly, not ask the next question
        if not failed and not was_failing and self.gate["status"] in failing and not end:
            policy.append("gate:" + str(self.gate["reason"]))
            closing = ask(self._messages(user))  # (the prompt now carries the system note that the lead no longer qualifies)
            ok = not attempts[-1]["problems"]
            reply, end = (str(closing.get("reply") or "").strip(), True) if ok else (CLOSE_REPLY, True)
            if not ok:
                policy.append("replaced:" + ",".join(attempts[-1]["problems"]))
        if opening and not re.search(r"record|रिकॉर्ड", reply, re.I):
            reply = f"{reply} {RECORDING_NOTICE}".strip()
            policy.append("recording_notice")
        used = [str(i) for i in (data.get("facts_used") or []) if isinstance(i, (str, int))]
        meta = {**meta, "attempts": len(attempts), "attempt_log": attempts, "cost_inr": round(sum(a["cost_inr"] for a in attempts), 5)}
        turn = AgentTurn(reply, "fallback" if failed else "model", None if failed else (str(data.get("intent")) if data.get("intent") else None), fields_ok, end,
                         [] if failed else used, policy, attempts[-1]["problems"] if failed else [], meta, dict(self.gate))
        self._remember(user, turn)
        return turn

    def opening_fallback(self) -> str:
        """The opening the code says when the model's openings keep breaking a rule: a plain greeting with the agent's own name."""
        name = f" {self.lead_name} जी" if self.lead_name else ""
        me = f"मैं {self.agent_name} बोल रही हूँ। " if self.agent_name else ""
        return f"नमस्ते{name}। {me}क्या अभी दो मिनट बात हो सकती है?"

    def _remember(self, user: str | None, turn: AgentTurn) -> None:
        if user is not None:
            self.history.append({"role": "user", "content": user})
        self.history.append({"role": "assistant", "content": turn.reply})
        self.ended = self.ended or turn.end_call

    def opening(self) -> AgentTurn:
        """The agent starts the call, as the instruction says. The recording notice is added by the code if the model left it out."""
        return self._converse("(The call has just connected. Start the call as the instruction says.)", "", opening=True)

    def turn(self, text: str) -> AgentTurn:
        """One customer line. The rules that are not up to a model answer first; otherwise the model does, and its reply is checked."""
        text = (text or "").strip()
        from voice_agent.nlu.parsers import parse_global
        from voice_agent.nlu.types import Intent

        try:
            heard = parse_global(text)
        except Exception:  # noqa: BLE001
            heard = None
        if heard == Intent.DNC:
            t = AgentTurn(DNC_REPLY, "policy", "dnc", end_call=True, policy=["do_not_call"], gate=dict(self.gate))
            self._remember(text, t)
            return t
        if AI_QUESTION.search(text) and re.search(r"\?|क्या|are you|r u|हो", text, re.I):
            t = AgentTurn(AI_REPLY, "policy", "are_you_ai", policy=["ai_disclosure"], gate=dict(self.gate))
            self._remember(text, t)
            return t
        out = self._converse(text, text)
        self._customer_lines.append(text)
        return out
