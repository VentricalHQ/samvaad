"""The prompt of Samvaad's reply writer (TECH-91), model-agnostic: the same builder drives Sarvam's chat model, a local mlx model, or the fine-tuning data.

build_prompt(persona, label, context_turns, ...) -> Prompt(messages, system, user, fact_ids, example_ids): persona and gender, the hard rules, the slice of the fact sheet
that matters for this moment, what to do for this kind of moment, the examples (hand-written first, then retrieved), and the last turns of the call.
Nothing here calls a model. The reply is checked afterwards by checks.check_reply (and, live, by the controller's own guardrails)."""
import json
import re
from dataclasses import dataclass, field

# which facts of content/fact_sheet.yaml matter for a moment label (ids); a label not listed gets only the general ones
LABEL_FACTS: dict[str, list[str]] = {
    "price": ["financing", "free_visit"], "price_total": ["financing", "free_visit"], "think_later": ["free_visit"], "trust": ["customers", "end_to_end", "after_sales", "since", "team", "rating", "what_we_do", "hq"],
    "roof_safety": ["structural_check", "wind"], "monsoon": ["weather"], "maintenance": ["after_sales", "lifespan"], "competitor": ["competitor", "free_visit"],
    "subsidy_amount": ["subsidy_process"], "visit_free": ["free_visit"], "visit_what": ["free_visit"], "company_background": ["customers", "end_to_end", "since", "team", "rating", "what_we_do", "hq", "coverage", "experience_centre"],
    "how_solar_works": ["weather", "lifespan"], "what_next": ["free_visit"], "not_interested": [], "annoyance": [], "dnc": [], "complaint": [],
}
GENERAL_FACTS = ["free_visit"]
CALM_LABELS = {"annoyance", "complaint", "not_interested", "dnc"}
OBJECTION_LABELS = {"price", "think_later", "trust", "roof_safety", "monsoon", "maintenance", "competitor", "ask_family"}

MOVE_RULES = {
    "calm": ("The customer is annoyed, rude or has said no. Stay calm and polite; never argue, never mirror rudeness, never defend the company. Apologise once in a few words. "
             "Do NOT rebut or sell. Offer to call back at a better time, or say a polite goodbye. After a clear no: thank them and say goodbye, nothing more."),
    "objection": ("The customer has an objection. Acknowledge it softly in a few words, give AT MOST ONE true fact from the fact sheet below, then invite the free visit or ask "
                  "the next question. One soft rebuttal only; if they push back again, offer a callback instead."),
    "question": ("The customer asked a question. Answer it ONLY from the fact sheet below, in one or two short sentences. If the fact sheet does not cover it, say the expert will "
                 "explain it in the free visit. Never guess a number."),
    "answer": "The customer gave an ordinary answer. Acknowledge it in 2 to 4 words, then (if there is a pending question) ask it once as the last thing you say.",
}

HARD_RULES = [
    "Reply in ONE or TWO short sentences, at most 30 words, as spoken Hindi in Devanagari. Keep only product words in Latin letters (solar, EMI, visit, expert, subsidy).",
    "Never state a price, rupee amount, percentage, saving, subsidy amount, discount, guarantee, warranty period or deadline. Never promise anything.",
    "Never say a visit or slot is confirmed: say it is noted and the team will confirm on WhatsApp.",
    "Never repeat, quote or mock the customer's words; never answer rudeness with rudeness. Reply with something new that moves the call on.",
    "Never say you are human or give a life story; do not mention being an AI unless asked.",
    "The customer is always आप (respectful), never addressed in a gendered form.",
]


@dataclass
class Prompt:
    messages: list[dict]
    system: str
    user: str
    fact_ids: list[str] = field(default_factory=list)
    example_ids: list[str] = field(default_factory=list)


def move_kind(label: str | None) -> str:
    if label == "question":  # the live label of a customer question whose topic is not known: answer it from the fact sheet
        return "question"
    if label in CALM_LABELS:
        return "calm"
    if label in OBJECTION_LABELS:
        return "objection"
    if label and label not in ("answer", "other") and label in LABEL_FACTS:
        return "question"
    return "answer"


def gender_rule(name: str, gender: str) -> str:
    if gender == "male":
        return f"You are {name}, a man. Speak about yourself in the masculine only (सकता हूँ, रहा हूँ, करता हूँ, करूँगा), never रही, सकती, करती, करूँगी."
    return f"You are {name}, a woman. Speak about yourself in the feminine only (सकती हूँ, रही हूँ, करती हूँ, करूँगी), never रहा, सकता, करता, करूँगा."


def facts_for(label: str | None, fact_sheet: dict) -> list[dict]:
    if label == "question":
        return list(fact_sheet.get("facts", []))  # any topic: all the approved facts, and nothing else
    wanted = LABEL_FACTS.get(label or "", GENERAL_FACTS) if (label or "") in LABEL_FACTS else GENERAL_FACTS
    by_id = {f["id"]: f for f in fact_sheet.get("facts", [])}
    return [by_id[i] for i in wanted if i in by_id]


FINAL_LINE = "Reply with the spoken words only, nothing else."
RETRIEVED_HEAD = "Approved replies for this moment (adapt one to this customer, in your own words, at most 20 words):"


def build_prompt(persona: dict, label: str | None, context_turns: list[dict], *, fact_sheet: dict, gender: str | None = None, examples: list[dict] | None = None,
                 pending_question: str | None = None, max_turns: int = 6, with_rules: bool = True, retrieved: list[str] | None = None) -> Prompt:
    """`persona`: the persona's yaml dict (name, company, gender, style list). `examples`: [{customer, reply, ...}] best first (hand-written first). `with_rules=False`
    is the short form used as the fine-tuning prompt (the model learns the rules; the persona, gender, label and conversation are all it is given)."""
    gender = gender or persona.get("gender") or "female"
    name = persona.get("name", "Pari")
    kind = move_kind(label)
    facts = facts_for(label, fact_sheet)
    lines = [f"You write ONE reply for {name}, a {persona.get('company', 'SolarSquare')} tele-caller on a phone call to a customer who asked about solar. {gender_rule(name, gender)}"]
    if with_rules:
        if persona.get("style"):
            lines.append("Style: " + " ".join(persona["style"][:6]))
        lines.append("Rules:\n" + "\n".join(f"- {r}" for r in HARD_RULES))
    lines.append(f"This moment ({label or 'unknown'}): {MOVE_RULES[kind]}")
    if facts:
        lines.append("Fact sheet (the only facts you may state):\n" + "\n".join(f"- {f['text']}" for f in facts))
    elif kind != "calm":
        lines.append("Fact sheet: nothing for this moment; state no facts.")
    ex = [e for e in (examples or []) if e.get("reply")]
    if ex and with_rules:
        lines.append("Examples of how good callers answered similar moments (copy the manner, not the words):\n" + "\n".join(
            f"- customer: {e['customer']}\n  reply: {e['reply']}" for e in ex))
    lines.append(FINAL_LINE)
    system = "\n\n".join(lines)
    if retrieved:  # the 0.3.0 training form, byte for byte: one block right before the final line ("adapt one of these approved replies"); no block when there is nothing
        system = system[: -len(FINAL_LINE)] + RETRIEVED_HEAD + "\n" + "\n".join(f"- {r}" for r in retrieved) + "\n\n" + FINAL_LINE
    turns = context_turns[-max_turns:]
    convo = "\n".join(f"{'Customer' if t['role'] == 'customer' else name}: {t['text']}" for t in turns)
    user = f"Conversation so far:\n{convo}\n" + (f"\nAsk this question after your acknowledgement, once, as the last thing you say: {pending_question}\n" if pending_question and kind == "answer" else "") \
        + f"\nWrite {name}'s next reply."
    return Prompt([{"role": "system", "content": system}, {"role": "user", "content": user}], system, user, [f["id"] for f in facts],
                  [e.get("call_id", "") for e in ex])


def training_messages(example: dict, persona: dict, fact_sheet: dict) -> list[dict]:
    """The chat form of one dataset row for fine-tuning: the short prompt (no rules or examples) and the human reply as the answer."""
    p = build_prompt({**persona, "name": persona.get("name", "Pari")}, example.get("label"), example["context"], fact_sheet=fact_sheet,
                     gender=example["persona_gender"], with_rules=False)
    return [*p.messages, {"role": "assistant", "content": example["target"]}]


# ---------------------------------------------------------------------------------------------- the chat-model form (Sarvam): plain words, few-shot turns
JSON_NOTE = ' Answer as JSON with one key: {"reply": "<the spoken words>"} (the JSON switch is what stops the model from thinking aloud).'
PLAIN_RULES = (
    "Reply in Hindi written in Devanagari (देवनागरी). Use English words only for: solar, visit, EMI, quotation, WhatsApp, team, expert, subsidy, design. "
    "Never write Hindi in Roman letters. One or two short sentences, at most 25 words. No numbers, prices, percentages, savings or promises. "
    "Never repeat or quote the customer's words, and never answer rudeness with rudeness. Do not introduce yourself or say your name. Never begin with समझ सकती हूँ, समझ रही हूँ or समझ सकता हूँ, "
    "vary how you start, and use at most one empathy phrase in the whole call. Mention only a fact from the list below, at most one, "
    "and nothing else about the company (no subsidy, warranty, financing or other topic that is not in the list); the free visit may always be offered at the end. "
    "Reply with the spoken words only, on one line, nothing else."
)


def build_fewshot(persona: dict, label: str | None, context_turns: list[dict], *, fact_sheet: dict, gender: str | None = None, examples: list[dict] | None = None,
                  pending_question: str | None = None, max_turns: int = 6, max_examples: int = 4, as_json: bool = False, memory: str = "") -> Prompt:
    """The prompt for a chat model that has not been fine-tuned (Sarvam): the rules in plain words at the top of the system message, the gender form, what to do for this kind of moment and
    the facts that may be stated, then the examples as real user/assistant turns (few-shot), then the conversation. `examples`: [{customer, reply, call_id}] hand-written first."""
    gender = gender or persona.get("gender") or "female"
    name = persona.get("name", "Pari")
    kind = move_kind(label)
    facts = facts_for(label, fact_sheet)
    system = [PLAIN_RULES + (JSON_NOTE if as_json else ""), gender_rule(name, gender), f"You are {name} from {persona.get('company', 'SolarSquare')}, calling a customer who asked about solar. {MOVE_RULES[kind]}"]
    if facts:
        system.append("The only facts you may state:\n" + "\n".join(f"- {f['text']}" for f in facts))
    elif kind != "calm":
        system.append("There is no fact to state for this moment.")
    if memory:
        system.append(memory)
    ex = [e for e in (examples or []) if e.get("reply")][:max_examples]
    messages = [{"role": "system", "content": "\n\n".join(system)}]
    for e in ex:
        said = json.dumps({"reply": e["reply"]}, ensure_ascii=False) if as_json else e["reply"]
        messages += [{"role": "user", "content": f"Customer: {e['customer']}"}, {"role": "assistant", "content": said}]
    convo = "\n".join(f"{'Customer' if t['role'] == 'customer' else name}: {t['text']}" for t in context_turns[-max_turns:])
    ask = f"{convo}\n" + (f"(After your acknowledgement, ask this once, last: {pending_question})\n" if pending_question and kind == "answer" else "") + f"{name}:"
    messages.append({"role": "user", "content": ask})
    return Prompt(messages, messages[0]["content"], ask, [f["id"] for f in facts], [e.get("call_id", "") for e in ex])


# ---------------------------------------------------------------------------------------------- call memory: what the customer has told us, what we have already answered
KNOWN_LABELS = {"bill_amount": "bill", "bill_over_1500": "bill above 1,500", "meter_status": "meter", "roof_type": "roof", "roof_area_sqft": "roof area (sqft)",
                "property_type": "property", "noc_ok": "NOC", "name_match": "meter name", "discom": "discom", "city": "city", "pincode": "pincode", "timeline": "timeline",
                "loan_interest": "loan interest", "subsidy_interest": "subsidy interest", "slot": "visit slot", "slot_pref": "preferred time"}
ASKED_AGAIN_FORM = "जैसा मैंने बताया,"
SAID_WORDS = 14  # how much of an earlier answer the memory repeats


def _short(text: str, words: int = SAID_WORDS) -> str:
    parts = text.split()
    return " ".join(parts[:words]) + (" ..." if len(parts) > words else "")


def known_facts(fields: dict) -> str:
    """"bill 3000; roof rcc; city Pune": what the call has captured (a whitelist: no names, numbers or addresses)."""
    out = []
    for key, name in KNOWN_LABELS.items():
        value = fields.get(key)
        if value in (None, "", [], {}):
            continue
        out.append(f"{name} {'yes' if value is True else 'no' if value is False else str(value)[:24]}")
    return "; ".join(out)


def answered_topics(turns: list) -> dict[str, str]:
    """{topic label: the reply given (the latest)} for every earlier customer moment that was an objection or a question and was answered, scripted or written. A turn is read from its
    customer turn's label (live_label of intent/detected) and the bot turns that follow it."""
    from voice_agent.train.shadow import live_label

    said: dict[str, str] = {}
    for i, t in enumerate(turns):
        if t.speaker != "customer":
            continue
        label = live_label(getattr(t, "intent", None), getattr(t, "detected", None))
        if label not in LABEL_FACTS or label in CALM_LABELS:
            continue
        nxt = next((j for j in range(i + 1, len(turns)) if turns[j].speaker == "customer"), len(turns))
        reply = " ".join(b.text for b in turns[i + 1:nxt] if b.speaker == "bot" and not (b.line_id or "").startswith(("ack_", "say_back_", "bridge", "filler_")))
        if reply.strip():
            said[label] = reply.strip()
    return said


PENDING_LINE = "End with this question, once, word for word, as the last thing you say: {q}"


def samvad_memory(fields: dict, answered: dict[str, str]) -> str:
    """The 0.4.0 'CALL MEMORY:' block of Samvaad's own writer: the captured facts and the last 4 answered topics; no openers line, no AGAIN line (those stay Sarvam-only). Must stay byte-equal
    to samvad-writer/prompt04.py, which the model was trained on (tests/reply_writer/fixtures/ref04_cases.jsonl)."""
    lines = []
    known = known_facts(fields or {})
    if known:
        lines.append(f"Known (never ask for or question these): {known}.")
    if answered:
        lines.append("Already answered this call: " + "; ".join(f"{k} -> \"{_short(v)}\"" for k, v in list(answered.items())[-4:]) + ".")
    return ("CALL MEMORY:\n" + "\n".join(lines)) if lines else ""


def samvad_prompt(persona: dict, label: str | None, context_turns: list[dict], *, fact_sheet: dict, gender: str, retrieved: list[str], pending_question: str | None, memory: str) -> list[dict]:
    """[system, user] of the 0.4.0 prompt: the short 0.3.0 prompt, then in the user message the call memory and the pending question (never for a calm label), byte-equal to prompt04.py."""
    p = build_prompt(persona, label, context_turns, fact_sheet=fact_sheet, gender=gender, examples=[], pending_question=None, with_rules=False, retrieved=retrieved)
    tail = f"\nWrite {persona.get('name', 'Pari')}'s next reply."
    assert p.user.endswith(tail)
    body = p.user[: -len(tail)]
    if memory:
        body += f"\n{memory}\n"
    if pending_question and label not in CALM_LABELS:
        body += "\n" + PENDING_LINE.format(q=pending_question) + "\n"
    return [{"role": "system", "content": p.system}, {"role": "user", "content": body + tail}]


STOP_MATCH_WORDS = 3  # the stream stops when the text starts the pending question: its first words
STOP_AFTER_WORDS = 25  # a question not reached by now: cut at the first sentence end
STOP_MIN_WORDS = 6


def _norm_words(text: str) -> list[str]:
    return [w for w in (re.sub(r"[\s।,.!?\"'-]+", "", x).lower() for x in text.split()) if w]


def stop_at_pending(pending: str, text: str) -> str | None:
    """The 0.4.0 stop condition for the streamed reply of Samvaad's own model (the pending question is appended by us, word for word, so the model need not spend time writing it):
    the text before the pending question once the model starts it (its first 3 words), or, if the question has not begun after ~25 words, the text up to the first sentence end that
    comes after at least 6 words. None: keep streaming."""
    words = text.split()
    target = _norm_words(pending)[:STOP_MATCH_WORDS]
    if target:
        norm = [_norm_words(w)[0] if _norm_words(w) else "" for w in words]
        for i in range(len(words) - len(target) + 1):
            if norm[i:i + len(target)] == target:
                return " ".join(words[:i]).rstrip()
    if len(words) >= STOP_AFTER_WORDS:
        for i, w in enumerate(words):
            if i + 1 >= STOP_MIN_WORDS and w.rstrip("\"'")[-1:] in "।?!.":
                return " ".join(words[: i + 1])
    return None


def call_memory(fields: dict, turns: list, current_label: str | None) -> tuple[str, str | None]:
    """(the CALL MEMORY block for the prompt, the earlier answer when the customer asks about the same topic AGAIN). The block is compact (about 150 tokens at most): the captured facts,
    and the topics already answered with a short piece of each answer. `turns` are the call's turns so far, the current customer turn last (it is not counted as answered)."""
    earlier = answered_topics(turns[:-1] if turns and turns[-1].speaker == "customer" else turns)
    previous = earlier.get(current_label) if current_label else None
    known, lines = known_facts(fields), []
    if known:
        lines.append(f"Known (never ask for or question these): {known}.")
    if earlier:
        lines.append("Already answered this call: " + "; ".join(f"{k} -> \"{_short(v)}\"" for k, v in list(earlier.items())[-4:]) + ".")
    openers = [" ".join(b.text.split()[:3]) for b in turns if b.speaker == "bot" and getattr(b, "generated", False)][-6:]
    if openers:
        lines.append("Do not start like your earlier replies: " + "; ".join(f"\"{o}\"" for o in openers) + ".")
    if previous:
        lines.append(f"The customer is asking about {current_label} AGAIN. Do not repeat the earlier answer word for word: start with \"{ASKED_AGAIN_FORM}\" and say it in one short line, "
                     "or add ONE new true detail from the facts below, then move on.")
    return ("CALL MEMORY:\n" + "\n".join(lines)) if lines else "", previous
