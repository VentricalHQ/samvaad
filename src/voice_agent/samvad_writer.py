"""Samvaad writes the words (TECH-91), behind a per-call toggle (default OFF). The controller still decides the STATE and the MOVE (disqualify, booking, goodbye, refusal, slot:
all unchanged); at a moment where the call is answering the customer (a question, an objection, an ordinary answer with the next question pending) the WORDS come from here:
the customer's label (Samvaad's own reading) -> similar human replies -> reply_writer.prompt.build_prompt -> the call's Sarvam chat client, with a time limit -> reply_writer.checks.
A reply that fails a check, is late or errors is NOT said: the session says the approved line the script had chosen, and the reason is logged on the turn.

The class has the same `write(moves, record, ...)` shape as the retired Responder, so the session's existing live-line path (stream into TTS, fall back to the script) carries it."""
import asyncio
import json
import logging
import os
import re
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from voice_agent.reply_writer.checks import check_reply, pushes_after_no
from voice_agent.reply_writer.prompt import CALM_LABELS, build_prompt, move_kind
from voice_agent.reply_writer.retrieve import similar_replies

log = logging.getLogger(__name__)

TIMEOUT_S = 3.0  # wall-clock per reply (measured: p50 about 1.6 s, p95 about 2.4 s on sarvam-105b); the session plays a short filler at about 0.7 s while it waits
FILLER_AFTER_S = 1.2
WRITABLE_BRANCHES = {"faq", "faq-miss", "rebuttal", "ask", "re-ask"}  # the moments that answer the customer; never the greeting, pitch, close, callback, hold or an ending
PROTECTED = ("close_offer", "offer_slots", "ask_preferred_day", "close_recap", "close_whatsapp", "close_confirm", "callback", "ask_callback", "confirm_", "ask_owner_",
             "ask_can_get_permission", "owner_referral", "handover", "goodbye", "nq_close", "refuse_close", "dnc_close", "wrong_number", "silence", "noisy", "language_",
             "hold_", "greet_", "intro", "pitch_visit", "enquiry_", "identity_", "expert_callback_offer", "price_quote_callback", "price_handover_offer")  # booking, gates and endings stay the script's
ECHO = ("ack_", "say_back_", "bridge", "filler_")


APPENDED = ("intro", "pitch_visit", "enquiry_", "identity_again", "callback_confirm")  # protected lines that FOLLOW an answer: they are kept, in the controller's own words, after the written part


def split_reply(reply: Any) -> tuple[list, list] | None:
    """(the part the writer may word, the protected lines that follow it) or None when the reply is not the writer's. Only an answer to the customer is worded; the state and the move stay the
    controller's, so a reply that carries the booking, a gate, a callback or an ending is never rewritten. A protected line AFTER the answer (the intro or the pitch when a rude customer
    objects in the opening) is split off and said in its own approved words after the written part: it is not dropped."""
    from voice_agent.flow.controller import is_locked

    if not reply.utterances or reply.end_call or getattr(reply, "handover", False):
        return None
    if getattr(reply, "branch", "") not in WRITABLE_BRANCHES:
        return None
    items = list(reply.utterances)
    tail: list = []
    while items and items[-1].line_id.startswith(APPENDED) and len(items) > 1:
        tail.insert(0, items.pop())
    head = items
    if any(u.line_id.startswith(PROTECTED) or is_locked(u.line_id) for u in head):  # (the reply's own locked flag may come from the tail: only the worded part must be free)
        return None
    if getattr(reply, "locked", False) and not tail:
        return None  # a locked reply with nothing split off is the script's as a whole
    if tail and not any(not u.line_id.startswith(ECHO) for u in head):
        return None  # nothing but an echo in front of the protected line: nothing for the writer to say
    return head, tail


def writable(reply: Any) -> bool:
    return split_reply(reply) is not None


LLM_IN_PER_TOKEN = 10 / 1_000_000   # ₹ per token (the call session's cost model)
LLM_OUT_PER_TOKEN = 25 / 1_000_000
_INDEX_CACHE: dict[str, tuple[float, Any]] = {}
_INDEX_LOCK = threading.Lock()


def data_paths(data_dir: str | Path | None) -> tuple[Path, Path]:
    base = Path(data_dir or os.environ.get("DATA_DIR") or "data") / "reply_writer"
    return base / "train.jsonl", base / "curated.jsonl"


def samvad_prompt_version() -> str:
    """"0.3" (the default) or "0.4": which prompt form Samvaad's own model is served with. Set SAMVAD_WRITER_PROMPT=0.4 only when the 0.4.0 adapter is the one served."""
    return "0.4" if os.environ.get("SAMVAD_WRITER_PROMPT", "0.3").strip().startswith("0.4") else "0.3"


SPEED_FLAGS = ("cache", "first_sentence", "race")  # "experimental speed", each its own switch, all OFF by default (prompt-lookup decoding was measured and not built: ~10% faster, 2 of 30 outputs changed)
RACE_AFTER_S = 0.6  # race: Likho not done by now -> Sarvam starts in parallel; the first reply that passes the checks wins


def first_sentence(text: str, min_words: int = 3) -> str | None:
    """The first COMPLETE sentence of a stream so far (it ends with । ? ! or . and more text follows), or None."""
    m = re.search(r"^(.+?[।?!.])\s+\S", text.strip(), re.S)
    return m.group(1).strip() if m and len(m.group(1).split()) >= min_words else None


def _words_of(text: str) -> list[str]:
    return re.findall(r"[\w\u0900-\u097F]+", (text or "").lower())


def writer_available(data_dir: str | Path | None) -> bool:
    """The writer's data files (git-ignored, copied in at deploy: DATA_DIR/reply_writer/train.jsonl and curated.jsonl) are there. Without them the toggle is unavailable and calls use the script."""
    return all(p.is_file() for p in data_paths(data_dir))


def load_index(data_dir: str | Path | None):
    """The examples index of the data files, built once per file version and shared by the calls (None when the files are missing)."""
    if not writer_available(data_dir):
        return None
    from voice_agent.reply_writer.retrieve import ReplyIndex

    train, curated = data_paths(data_dir)
    key = str(train)
    stamp = max(train.stat().st_mtime, curated.stat().st_mtime)
    with _INDEX_LOCK:
        cached = _INDEX_CACHE.get(key)
        if cached and cached[0] == stamp:
            return cached[1]
        index = ReplyIndex.load(train, curated)
        _INDEX_CACHE[key] = (stamp, index)
        return index


def _clean(raw: str | None) -> str:
    """The words of a reply. The chat client asks for JSON, so a model may answer {"reply": "..."} (or text, response, answer): the string inside is the reply."""
    text = (raw or "").strip()
    if text.startswith("{"):
        try:
            data = json.loads(text)
            if isinstance(data, dict):
                text = next((str(data[k]) for k in ("reply", "text", "response", "answer", "message") if isinstance(data.get(k), str)), next((v for v in data.values() if isinstance(v, str)), ""))
        except ValueError:
            m = re.search(r'"(?:reply|text|response|answer)"\s*:\s*"(.+?)"\s*}', text, re.S)
            text = m.group(1) if m else text
    lines = [l for l in text.split("\n") if l.strip()]
    text = lines[0] if lines else ""  # one line: a model that adds notes after the reply is cut there
    text = re.sub(r"^\s*(?:\*\*)?(?:pari|rohit|agent|reply|उत्तर|जवाब)\s*(?:\*\*)?\s*[:：]\s*", "", text, flags=re.I)  # "Pari: ..." / "Reply: ..."
    return " ".join(text.strip(" \"'`“”‘’*").split())


# The moments Samvaad's own model is offered: objections only. Its replies at answer, question, hurry and other moments were off topic or garbled, so those go straight to the backup
# (Sarvam, then the script line), exactly as backend=sarvam does.
SAMVAD_LABELS = {"price", "trust", "competitor", "ask_family", "think_later", "not_interested", "roof_safety", "maintenance", "monsoon", "annoyance", "dnc"}


CLARIFICATION = re.compile(r"मतलब\s*[?？]?\s*$|मतलब\s+क्या|क्या\s+(?:पूछा|पूछ\s+रही|पूछ\s+रहे|बोला|कहा|बोल\s+रही)|आपने\s+(?:मुझसे\s+)?(?:पहले\s+)?(?:क्या|कुछ)|समझ\s+नहीं\s+आया|समझा\s+नहीं|फिर\s+से\s+बोल|दोबारा\s+बोल|मेरे\s+question\s+का\s+जवाब|क्या\s+है\s*\?\s*$", re.I)


def is_clarification(text: str) -> bool:
    """The customer is confused about what the BOT just said or asked, not asking about solar: that is for the controller's repeat/plain-wording path."""
    return bool(CLARIFICATION.search(text or ""))


MAX_ASK_STREAK = 2  # the same pending ask may end at most this many bot turns in a row; the writer never adds one more


def ask_streak(turns: list, ask_id: str | None) -> int:
    """How many of the last bot turn groups (the bot's words between two customer turns) already contained this ask line (a written turn's line_id is "gen:<ids>")."""
    if not ask_id:
        return 0
    groups: list[list] = []  # the bot's words before each customer turn
    current: list = []
    for t in turns:
        if t.speaker == "customer":
            groups.append(current)
            current = []
        else:
            current.append(t)
    if current:
        groups.append(current)
    streak = 0
    for g in reversed(groups):
        ids = [x for t in g for x in (t.line_id or "").replace("gen:", "").split("+")]
        if ask_id in ids:
            streak += 1
        else:
            break
    return streak


def writer_may_write(label: str | None) -> bool:
    """Both backends: the writer is only offered objections and real questions (the labels with facts: price, trust, competitor ..., visit_free, price_total, company_background ...).
    At an ordinary answer, "dont_know", "other" or a confused "X मतलब?" about the bot's own question the script's line is said, with no writer call."""
    from voice_agent.reply_writer.prompt import LABEL_FACTS

    return bool(label) and label in LABEL_FACTS


def samvad_may_write(label: str | None) -> bool:
    return label in SAMVAD_LABELS


PRIMARY_TIMEOUT_S = 1.5  # (SAMVAD_PRIMARY_TIMEOUT_S overrides it per writer)  # Samvaad's own model, when Sarvam is its backup: it answers in about a second on this Mac or the turn moves on


_EMPATHY_OPENER = re.compile(r"^\W*(?:जी[,।]?\s+)?(?:मैं\s+)?समझ\s+(?:सकती|सकता|रही|रहा)\s+हूँ\s*[।,.!]?\s*")


def strip_empathy_opener(text: str) -> str:
    """A reply that begins with the empathy phrase ("समझ सकती हूँ।") without it, when something is left."""
    rest = _EMPATHY_OPENER.sub("", text, count=1).strip()
    return rest if len(rest.split()) >= 3 else text


def backend_of(chat: Any) -> str:
    return getattr(chat, "backend", "sarvam")


class SamvadWriter:
    def __init__(self, chat: Callable[[list[dict]], str], persona: Any, fact_sheet: dict, timeout_s: float = TIMEOUT_S, index: Any = None, backup_chat: Callable[[list[dict]], str] | None = None,
                 primary_timeout_s: float | None = None, pre_attempts: list[dict] | None = None, approved: Any = None):
        """`chat(messages) -> str` is the call's chat client; `persona` is voice_agent.personas.Persona (name, gender, style).

        The chain per written turn (TECH-91): `chat` first (Samvaad's own model: the short prompt, `primary_timeout_s`); when it is late, errors or fails check_reply, `backup_chat` (Sarvam: the full prompt with
        call memory) for the same turn within what is left of `timeout_s` (the turn's total budget); when that fails too the approved script line is said. Without `backup_chat` it is one attempt (Sarvam only)
        with the whole `timeout_s`. `pre_attempts` are attempts already made before the call (Samvaad's server was down at call start): they are listed on every turn."""
        self.chat, self.backup_chat, self.persona, self.fact_sheet, self.timeout_s, self.index = chat, backup_chat, persona, fact_sheet, timeout_s, index
        self.primary_timeout_s = primary_timeout_s if primary_timeout_s is not None else float(os.environ.get("SAMVAD_PRIMARY_TIMEOUT_S", PRIMARY_TIMEOUT_S))
        self.pre_attempts = list(pre_attempts or [])
        self._pre: dict | None = None  # the prestart (Likho started on an STT partial): {label, pending, partial, cancel, done, result, started}
        self._prestart_note: dict | None = None  # what became of it, for the turn's last_meta
        self.speed: set[str] = set()  # the "experimental speed" switches this call asked for (SPEED_FLAGS)
        self.on_first_sentence: Callable[[str], None] | None = None  # first_sentence: told (on the event loop) when a stream has its first complete sentence
        self.approved = approved  # ApprovedPool: the two approved replies shown to Samvaad's own model ("adapt one"), as in its 0.3.0 training; None = the plain short prompt (0.2.0 and older)
        self.gender = persona.gender
        self.last_meta: dict | None = None  # what the last write did: {source, reason, backend_used, attempts, example_ids, ms, label}

    def _meta(self, source: str, reason: str | None, label: str | None, example_ids: list[str], t0: float, spent: dict | None = None, *, used: str | None = None,
              attempts: list[dict] | None = None, chat: Any = None) -> None:
        chat = chat if chat is not None else self.chat
        meta = {"source": source, "reason": reason, "example_ids": example_ids, "ms": int(1000 * (time.perf_counter() - t0)), "label": label, "backend": backend_of(chat),
                "backend_used": used or ("script" if source == "fallback" else backend_of(chat)), "attempts": [*self.pre_attempts, *(attempts or [])]}  # which model wrote the reply, and every attempt before it
        if getattr(self.chat, "writer_version", None):
            meta |= {"writer_version": self.chat.writer_version, "writer_url": self.chat.writer_url}  # which adapter server this call's Samvaad writer used (A/B per call)
        if spent:  # the tokens the chat call used (as the client reports them) and what they cost
            tokens_in, tokens_out = spent.get("prompt_tokens") or 0, (spent.get("completion_tokens") or 0)
            meta |= {"tokens_in": tokens_in, "tokens_out": tokens_out, "cost_inr": round(tokens_in * LLM_IN_PER_TOKEN + tokens_out * LLM_OUT_PER_TOKEN, 5)}
        if self._prestart_note is not None:
            meta["prestarted"] = self._prestart_note.get("hit", False)  # the model call was started on the partial transcript (experimental speed)
            meta["prestart"] = self._prestart_note
            self._prestart_note = None
        self.last_meta = meta

    def _with_guards(self, messages: list[dict], record: Any, label: str | None) -> list[dict]:
        """The last word to the model: ONE reply of at most two short sentences, never the customer's own words or insults back at them (an example of exactly that), and the
        persona's name with a colon so the model continues as the agent and not as the customer."""
        name = self.persona.name
        guard = ("\n\nONE reply only, at most 2 short sentences, spoken Hindi. Never repeat the customer's words, insults or accusations back to them: if they are rude, stay calm "
                 "and polite, say you understand, and offer a callback or say goodbye.\n"
                 "Example of what NOT to do: Customer: \"तुम लोग फ्रॉड हो\" -> reply \"तुम लोग फ्रॉड हो\" (never). Example of a good reply: \"समझ सकती हूँ, आपकी बात सही है। चाहें तो visit पर आप खुद देख सकते हैं।\"\n"
                 f"{name}:")
        out = [dict(m) for m in messages]
        out[-1]["content"] = out[-1]["content"].rstrip() + guard
        return out

    @staticmethod
    def _spent_of(chat: Any) -> dict | None:
        meta = getattr(chat, "last_meta", None)
        return dict(meta) if isinstance(meta, dict) else None

    @staticmethod
    def label_of(record: Any) -> str | None:
        from voice_agent.train.shadow import live_label

        turn = next((t for t in reversed(record.turns) if t.speaker == "customer"), None)
        return live_label(turn.intent, turn.detected) if turn is not None else None

    async def _attempt(self, chat: Any, timeout: float, record: Any, label: str | None, context: list[dict], examples: list[dict], pending: str | None) -> tuple[str | None, str | None, list[str], dict | None]:
        """One try with one chat model: (the reply or None, why not, the example ids, the tokens used). Samvaad's own model gets the SHORT prompt it was fine-tuned on (no rules, no examples, no
        guard text); any other chat model gets the plain rules, the examples as turns and the call memory."""
        raw, reason, example_ids, spent, previous = await self._gen(chat, timeout, record, label, context, examples, pending)
        if raw is None:
            return None, reason, example_ids, spent
        return self._verify(raw, record, label, pending, previous, example_ids, spent)

    async def _gen(self, chat: Any, timeout: float, record: Any, label: str | None, context: list[dict], examples: list[dict], pending: str | None, *, cancel: threading.Event | None = None,
                   tell_first_sentence: bool = True):
        """The model's raw reply: (raw text or None, why not, example ids, tokens used, the earlier answer on the same topic). `cancel` (a prestart nobody needs any more) stops the stream."""
        previous = None
        if backend_of(chat) == "samvad":
            retrieved: list[str] = []
            if self.approved is not None:
                try:
                    last = next((c["text"] for c in reversed(context) if c["role"] == "customer"), "")
                    retrieved = self.approved.retrieve(label, last, self.gender, getattr(self.persona, "id", "pari"))
                except Exception:
                    log.exception("approved replies unavailable")
            if samvad_prompt_version() == "0.4":  # the 0.4.0 adapter: call memory and the pending question (never at a calm moment) in the user message
                from voice_agent.reply_writer.prompt import answered_topics, samvad_memory, samvad_prompt

                turns = record.turns[:-1] if record.turns and record.turns[-1].speaker == "customer" else record.turns
                memory = samvad_memory(getattr(record, "fields", {}) or {}, answered_topics(turns))
                messages = samvad_prompt(self.persona.style, label, context, fact_sheet=self.fact_sheet, gender=self.gender, retrieved=retrieved, pending_question=pending, memory=memory)
                prompt = SimpleNamespace(example_ids=[])
                if label in CALM_LABELS:
                    pending = None  # (never appended after the reply either)
            else:
                prompt = build_prompt(self.persona.style, label, context, fact_sheet=self.fact_sheet, gender=self.gender, examples=[], pending_question=pending, with_rules=False, retrieved=retrieved)
                messages = prompt.messages
        else:
            from voice_agent.reply_writer.prompt import build_fewshot, call_memory

            memory, previous = call_memory(getattr(record, "fields", {}) or {}, record.turns, label)  # what the call knows and has already answered (the last six turns alone do not say)
            prompt = build_fewshot(self.persona.style, label, context, fact_sheet=self.fact_sheet, gender=self.gender, examples=examples, pending_question=pending, as_json=True, memory=memory)
            messages = self._with_guards(prompt.messages, record, label)
        example_ids = list(prompt.example_ids)
        stream_pending = pending if (samvad_prompt_version() == "0.4" and backend_of(chat) == "samvad" and pending and label not in CALM_LABELS and hasattr(chat, "stream")) else None
        try:
            if stream_pending:  # 0.4.0: stop as soon as the model starts the pending question (or runs on), then the question is appended word for word
                from voice_agent.reply_writer.prompt import stop_at_pending

                loop, told, tell = asyncio.get_running_loop(), [False], self.on_first_sentence if ("first_sentence" in self.speed and tell_first_sentence) else None

                def stopper(t: str):
                    if cancel is not None and cancel.is_set():
                        return ""  # nobody needs this reply any more: closing the stream stops the model
                    if tell is not None and not told[0] and (sentence := first_sentence(t)):
                        told[0] = True
                        loop.call_soon_threadsafe(tell, sentence)  # the voice can start preparing this sentence while the rest is still being written
                    return stop_at_pending(stream_pending, t)

                raw = await asyncio.wait_for(asyncio.to_thread(chat.stream, messages, stopper), timeout)
            else:
                raw = await asyncio.wait_for(asyncio.to_thread(chat, messages), timeout)
        except asyncio.TimeoutError:
            return None, "slow", example_ids, None, previous
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("reply writer (%s) failed: %r", backend_of(chat), exc)
            return None, f"error:{type(exc).__name__}", [], None, previous
        spent = self._spent_of(chat)
        if stream_pending and raw and "?" not in raw:
            raw = f"{raw} {stream_pending}"  # the stream was cut before the question: the question in its approved words ends the reply
        if cancel is not None and cancel.is_set():
            return None, "cancelled", example_ids, spent, previous
        return raw, None, example_ids, spent, previous

    def _verify(self, raw: str, record: Any, label: str | None, pending: str | None, previous: str | None, example_ids: list[str], spent: dict | None):
        """The checks every reply passes: (the reply or None, why not, the example ids, the tokens used)."""
        text = strip_empathy_opener(_clean(raw))  # the model keeps opening with "समझ सकती हूँ" although told not to: the rest of the reply is usually right, so the opener is cut, not the reply refused
        last_customer = next((t for t in reversed(record.turns) if t.speaker == "customer"), None)
        earlier = [t.text for t in record.turns if t.speaker == "bot" and getattr(t, "generated", False) and not getattr(t, "fallback", False)]  # this call's written replies so far
        problems = check_reply(text, self.gender, last_customer.text if last_customer is not None else None, label, previous, earlier)  # with the customer's words and the label: topic, echo and AI checks apply
        if label in ("not_interested", "dnc") or (last_customer is not None and last_customer.intent == "not_interested"):
            if pushes_after_no(text):
                problems.append("pushes_after_no")
        if pending and move_kind(label) == "answer" and "?" not in text:
            problems.append("missing_pending_question")  # the state expects its question to be asked: the customer's next answer is read as its answer
        self._candidate = text[:160]  # what was refused, for the turn's record
        if problems:
            return None, "check:" + ",".join(problems)[:120], example_ids, spent
        if pending and move_kind(label) != "answer" and "?" not in text:
            text = f"{text} {pending}"  # an answer to an objection or question: the pending question follows in its approved words
        return text, None, example_ids, spent


    # ------------------------------------------------------------------ prestart: Likho starts on the partial transcript (experimental speed)
    PRESTART_MIN_WORDS = 2

    def prestart(self, label: str, partial_text: str, record: Any, pending: str | None = None) -> None:
        """(called in a thread by the session's partial guess) Start Likho's reply for an objection while the customer is still talking. Nothing is spoken and nothing is kept unless the final
        transcript confirms it: write() reuses the result only when the label and the pending question are the same and the final starts with the partial's words; otherwise it is dropped
        (and the stream stopped). Only the 0.4 streaming path with a pending question; anything else does nothing."""
        chat = self.chat
        if backend_of(chat) != "samvad" or not hasattr(chat, "stream") or samvad_prompt_version() != "0.4" or not pending or label in CALM_LABELS:
            return
        from voice_agent.reply_writer.prompt import LABEL_FACTS

        if label not in LABEL_FACTS or not samvad_may_write(label) or len(_words_of(partial_text)) < self.PRESTART_MIN_WORDS:
            return
        old = self._pre
        if old is not None and old["label"] == label and old["pending"] == pending and not old["cancel"].is_set():
            return  # the same guess again (a longer partial): the running one stands
        self._drop_prestart("replaced")
        from voice_agent.flow.record import Turn

        state = {"label": label, "pending": pending, "partial": partial_text, "cancel": threading.Event(), "done": threading.Event(), "result": None, "started": time.perf_counter()}
        self._pre = state
        try:
            guess = SimpleNamespace(turns=[*record.turns, Turn("customer", partial_text, time.time(), intent="objection", detected=label)], fields=getattr(record, "fields", {}) or {})
            context = [{"role": "customer" if t.speaker == "customer" else "agent", "text": t.text} for t in guess.turns[-8:]]
            result = asyncio.run(self._gen(chat, self.timeout_s, guess, label, context, [], pending, cancel=state["cancel"], tell_first_sentence=False))
            state["result"] = (*result, int(1000 * (time.perf_counter() - state["started"])))
        except Exception:
            log.exception("prestart failed")
        finally:
            state["done"].set()

    def _drop_prestart(self, why: str) -> None:
        old, self._pre = self._pre, None
        if old is not None:
            old["cancel"].set()  # (the stream closes: the server stops generating)
            if not old["done"].is_set():
                self._prestart_note = self._prestart_note or {"hit": False, "reason": why}

    async def _reuse_prestart(self, label: str | None, pending: str | None, final_text: str, record: Any, t0: float):
        """The prestarted reply for this turn if it is still good: (text, example_ids, spent, ms of the model call) or None. A miss cancels the prestart at once; a hit still passes every check
        against the FINAL transcript."""
        pre, self._pre = self._pre, None
        if pre is None:
            return None
        note = {"hit": False, "partial": pre["partial"][:60], "lead_ms": int(1000 * (time.perf_counter() - pre["started"]))}
        fw, pw = _words_of(final_text), _words_of(pre["partial"])
        if label != pre["label"] or pending != pre["pending"]:
            reason = "label_changed" if label != pre["label"] else "pending_changed"
        elif fw[:len(pw)] != pw:
            reason = "final_differs_from_partial"
        else:
            reason = None
        if reason is not None:
            pre["cancel"].set()  # a wasted prestart must not hold the model: the stream is closed now and the real call goes ahead
            self._prestart_note = {**note, "reason": reason}
            return None
        waited = await asyncio.get_running_loop().run_in_executor(None, pre["done"].wait, max(0.05, min(self.primary_timeout_s, self.timeout_s - (time.perf_counter() - t0))))
        if not waited or not pre["result"]:
            pre["cancel"].set()
            self._prestart_note = {**note, "reason": "not_ready"}
            return None
        raw, why, example_ids, spent, previous, gen_ms = pre["result"]
        if raw is None:
            self._prestart_note = {**note, "reason": why or "no_reply"}
            return None
        text, why, example_ids, spent = self._verify(raw, record, label, pending, previous, example_ids, spent)
        if text is None:
            self._prestart_note = {**note, "reason": why}
            return None
        self._prestart_note = {**note, "hit": True, "gen_ms": gen_ms}
        return text, example_ids, spent, gen_ms

    async def _race(self, chain: list, t0: float, record: Any, label: str | None, context: list[dict], examples: list[dict], pending: str | None, attempts: list[dict]):
        """The race: Likho starts alone; if it is not done after RACE_AFTER_S, the backup starts in parallel; the first reply that passes the checks wins, the other is dropped. Every attempt is
        recorded (a loser as "lost_race"). Returns (text, example_ids, spent, winning chat) or None when neither produced a reply that passes."""
        async def go(n: int):
            left = self.timeout_s - (time.perf_counter() - t0)
            started = time.perf_counter()
            res = await self._attempt(chain[n], min(self.primary_timeout_s, left) if n == 0 else left, record, label, context, examples, pending)
            return n, res, int(1000 * (time.perf_counter() - started)), getattr(self, "_candidate", None)

        runs = {asyncio.ensure_future(go(0)): 0}
        done, _ = await asyncio.wait(set(runs), timeout=RACE_AFTER_S)
        raced = not done
        if raced:
            runs[asyncio.ensure_future(go(1))] = 1
        winner = None
        live = set(runs)
        while live and winner is None:
            budget = self.timeout_s - (time.perf_counter() - t0)
            done, live = await asyncio.wait(live, timeout=max(budget, 0.05), return_when=asyncio.FIRST_COMPLETED)
            if not done:
                break
            for task in done:
                n, (text, reason, ids, spent), ms, candidate = task.result()
                attempts.append({"backend": backend_of(chain[n]), "reason": reason, "ms": ms, **({"raced": True} if raced else {}),
                                 **({"refused": candidate} if reason and str(reason).startswith("check:") and candidate else {})})
                if text is not None and winner is None:
                    winner = (text, ids, spent, chain[n])
            if winner is None and not raced and not live:  # Likho failed fast: the backup is the next try, as without the race
                raced = True
                task = asyncio.ensure_future(go(1))
                runs[task] = 1
                live = {task}
        for task in live:
            task.cancel()
            attempts.append({"backend": backend_of(chain[runs[task]]), "reason": "lost_race" if winner else "no_time", **({"raced": True} if raced else {})})
        return winner

    async def write(self, moves: list, record: Any, history: list | None = None, topic: str | None = None) -> str | None:
        """The written reply, or None (then the session says the approved line, and `last_meta` says why: the chain's attempts, the backend used, the reasons)."""
        try:
            return await self._write(moves, record, history, topic)
        finally:
            if self._pre is not None:
                self._drop_prestart("unused")  # a prestart this turn did not use is stopped, never left running
            note, self._prestart_note = self._prestart_note, None
            if note is not None and self.last_meta is not None and "prestart" not in self.last_meta:
                self.last_meta["prestarted"], self.last_meta["prestart"] = False, note

    async def _write(self, moves: list, record: Any, history: list | None = None, topic: str | None = None) -> str | None:
        t0 = time.perf_counter()
        label = self.label_of(record)
        from voice_agent.reply_writer.prompt import LABEL_FACTS

        topic = (topic or "").replace("qa:", "")
        if label == "question" and topic in LABEL_FACTS:
            label = topic  # a real question: the controller knows its topic, so the facts and the topic check follow it; a "question" without a known topic is not a writer moment
        last_said = next((t.text for t in reversed(record.turns) if t.speaker == "customer"), "")
        if is_clarification(last_said):  # "X मतलब?", "आपने क्या पूछा?": about the bot's own words: the script re-asks, plainer, it is not a writer moment
            self._meta("fallback", "skipped:clarification", label, [], t0, used="script", chat=self.chat)
            return None
        if not writer_may_write(label):  # no writer call at all: the script's own line
            self._meta("fallback", "skipped:not_a_writer_moment", label, [], t0, used="script", chat=self.chat)
            return None
        try:
            context = [{"role": "customer" if t.speaker == "customer" else "agent", "text": t.text} for t in record.turns[-8:]]
            examples: list[dict] = []
            try:
                examples = similar_replies(context, label, self.gender, 4, self.index)
            except Exception:
                log.exception("reply examples unavailable")
            pending = next((u.text for u in reversed(moves) if u.line_id.startswith(("ask_", "close_offer")) and not u.line_id.startswith(ECHO)), None)
            ask_id = next((u.line_id for u in reversed(moves) if u.line_id.startswith(("ask_", "close_offer")) and not u.line_id.startswith(ECHO)), None)
            if ask_streak(record.turns, ask_id) >= MAX_ASK_STREAK:  # the same ask already ended the last two bot turns: not a third time, by the writer
                self._meta("fallback", "skipped:ask_repeated", label, [], t0, used="script", chat=self.chat)
                return None
            chain = [self.chat] + ([self.backup_chat] if self.backup_chat is not None else [])
            attempts: list[dict] = []
            example_ids: list[str] = []
            if self._pre is not None:  # Likho was started on the partial transcript: use it if the final confirms it
                hit = await self._reuse_prestart(label, pending, last_said, record, t0)
                if hit is not None:
                    text, example_ids, spent, gen_ms = hit
                    self._meta("written", None, label, example_ids, t0, spent, used="samvad", attempts=[{"backend": "samvad", "reason": None, "ms": gen_ms, "prestarted": True}], chat=self.chat)
                    return text
            for n, chat in enumerate(chain):
                if n == 0 and "race" in self.speed and len(chain) > 1 and samvad_may_write(label):
                    won = await self._race(chain, t0, record, label, context, examples, pending, attempts)
                    if won is not None:
                        text, example_ids, spent, winner = won
                        self._meta("written", None, label, example_ids, t0, spent, used=backend_of(winner), attempts=attempts, chat=winner)
                        return text
                    break
                left = self.timeout_s - (time.perf_counter() - t0)  # the turn's total budget, from its start
                timeout = min(self.primary_timeout_s, left) if n == 0 and len(chain) > 1 else left
                if n > 0 and timeout < 0.25:  # (the backup has no time left; the first try always runs with its own timeout)
                    attempts.append({"backend": backend_of(chat), "reason": "no_time"})
                    break
                if backend_of(chat) == "samvad" and len(chain) > 1 and not samvad_may_write(label):
                    attempts.append({"backend": "samvad", "reason": "skipped:answer_moment"})  # not offered: straight to the backup
                    continue
                t_attempt = time.perf_counter()
                text, reason, example_ids, spent = await self._attempt(chat, timeout, record, label, context, examples, pending)
                attempts.append({"backend": backend_of(chat), "reason": reason, "ms": int(1000 * (time.perf_counter() - t_attempt)), **({"refused": self._candidate} if reason and str(reason).startswith("check:") and getattr(self, "_candidate", None) else {})})
                if text is not None:
                    self._meta("written", None, label, example_ids, t0, spent, used=backend_of(chat), attempts=attempts, chat=chat)
                    return text
            last = attempts[-1]
            self._meta("fallback", last["reason"], label, example_ids, t0, None, used="script", attempts=attempts, chat=chain[min(len(attempts), len(chain)) - 1])
            return None
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # any error: the script's own line is said
            log.warning("reply writer failed: %r", exc)
            self._meta("fallback", f"error:{type(exc).__name__}", label, [], t0, used="script")
            return None
