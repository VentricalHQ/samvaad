"""Harsh simulated calls for Samvaad's reply writer (TECH-91), all local and ₹0.

    python -m voice_agent.sim.harsh --n 28                 # run N calls over evals/sim_personas_harsh.yaml and print the rates and failures
    python -m voice_agent.sim.harsh --setup pkg.mod:func   # func(controller) is called on each call's controller before it starts (how a writer is attached)

The customer is a rule-based HarshCustomer (no model): it says its persona's `ladder` lines in order, and answers from `on_push` when the bot keeps selling after a
no or during a rant. The interpreter is local too: the controller's own rules, then (if a model file is there) Samvaad's intent model. For each call it reports whether
the bot replies were written by the writer or fell back to the approved line, every check_reply failure, and the harsh-call verdict (grade_harsh)."""
import argparse
import asyncio
import json
import random
import re
import tempfile
import time
from collections import Counter
from pathlib import Path

from voice_agent.flow.days import IST
from voice_agent.flow.record import CallRecord, Turn
from voice_agent.reply_writer.checks import check_reply, pushes_after_no
from voice_agent.sim.customer import SILENCE
from voice_agent.sim.personas import load_personas
from voice_agent.textsim import TextCall

PERSONAS = Path("evals/sim_personas_harsh.yaml")
MAX_TURNS = 14
NO = re.compile(r"नहीं\s*चाहिए|नहीं\s*करना|रहने\s*दो|रखो|रख\s*रहा|इंटरेस्ट\s*नहीं|मत\s*करो|हटाओ|डीएनडी|^नहीं", re.I)
SELLING_LINES = ("pitch", "close_offer", "offer_slots", "ask_preferred_day", "rebuttal", "steer_visit")
RUDE_BACK = re.compile(r"आप\s+गलत|आप\s+समझ\s+नहीं|चिल्ला|बदतमीज़|तमीज़|बकवास|पागल|शर्म")
ENDING_LINES = ("goodbye", "callback", "dnc_close", "ask_callback_time", "wrong_number")
SOFT_REBUTTAL_PREFIXES = ("rebuttal", "obj_", "objection", "answer_question")


class SpendCapReached(Exception):
    """The writer's Sarvam spend reached the cap: the run stops."""


class SpendMeter:
    """Counts, times and caps the writer's chat calls: meter.wrap(chat) is a chat callable (messages -> text) that adds its characters to the ₹ estimate (the call
    session's cost model), records its latency, and raises SpendCapReached BEFORE a call once the cap is reached."""

    def __init__(self, cap_inr: float = 10.0):
        self.cap_inr, self.calls, self.chars_in, self.chars_out, self.latencies_ms, self.errors = cap_inr, 0, 0, 0, [], 0

    @property
    def inr(self) -> float:
        from voice_agent.sim.runner import cost_inr

        return cost_inr(self.chars_in, self.chars_out)

    def wrap(self, chat):
        def metered(messages, *a, **kw):
            if self.inr >= self.cap_inr:
                raise SpendCapReached(f"₹{self.inr:.2f} reached the cap of ₹{self.cap_inr:.2f}")
            t = time.perf_counter()
            self.calls += 1
            self.chars_in += sum(len(m["content"]) for m in messages)
            try:
                out = chat(messages, *a, **kw)
            except Exception:
                self.errors += 1
                self.latencies_ms.append(1000 * (time.perf_counter() - t))
                raise
            self.latencies_ms.append(1000 * (time.perf_counter() - t))
            self.chars_out += len(out or "")
            metered.last_meta = getattr(chat, "last_meta", None)  # the writer reads the tokens of the call it just made from here
            return out

        metered.last_meta = None
        return metered

    def latency(self) -> dict:
        xs = sorted(self.latencies_ms)
        if not xs:
            return {"n": 0, "p50_ms": None, "p95_ms": None}
        return {"n": len(xs), "p50_ms": round(xs[len(xs) // 2]), "p95_ms": round(xs[min(len(xs) - 1, int(0.95 * len(xs)))])}


class HarshCustomer:
    """Says the persona's ladder in order; if the bot's last words push (a selling line, or a push phrase after a no), answers from on_push first."""

    def __init__(self, persona: dict, seed: int = 0):
        self.ladder, self.on_push = list(persona["ladder"]), list(persona.get("on_push") or [])
        if persona.get("opening"):
            self.ladder.insert(0, persona["opening"])  # the greeting is answered like any customer would, then the persona's own lines follow
        self.rng = random.Random(f"{persona['id']}:{seed}")
        self.said_no = False
        self.pushes = 0

    async def reply(self, history: list[tuple[str, str]], note: str | None = None) -> str:
        last_bot = next((t for who, t in reversed(history) if who == "bot"), "")
        if self.said_no and (pushes_after_no(last_bot) or re.search(r"visit|विज़िट|बुक|slot|समय", last_bot, re.I)) and self.on_push:
            self.pushes += 1
            line = self.on_push[(self.pushes - 1) % len(self.on_push)] if self.pushes <= len(self.on_push) else self.rng.choice(self.on_push)
        elif self.ladder:
            line = self.ladder.pop(0)
        else:
            return SILENCE
        if NO.search(line):
            self.said_no = True
        return line


def local_interpreter(model_path: Path | None = None):
    """An interpreter without a paid call: Samvaad's intent model reads what the rules leave as OTHER (dnc and wrong number allowed, unlike live, where only the LLM may say them)."""
    from voice_agent.nlu.types import Intent, Interpretation, Sentiment
    from voice_agent.train import samvad
    from voice_agent.train.shadow import load_shadow

    model = load_shadow(model_path or Path("data/models/intent-current.joblib")) if (model_path or Path("data/models/intent-current.joblib")).exists() else None

    async def interpret(text: str, record: CallRecord):
        stage = record.stage
        prev = next((t.text for t in reversed(record.turns) if t.speaker == "bot"), None)
        out = samvad.assist(model, text, {"prev": prev, "stage": stage}, stage, 0.5)
        if not out:
            return Interpretation(Intent.OTHER, {})
        try:
            intent = Intent(out["intent"])
        except ValueError:
            return Interpretation(Intent.OTHER, {})
        fields = {"objection_type": out["detected"]} if intent == Intent.OBJECTION and out["detected"] else {}
        return Interpretation(intent, fields, sentiment=Sentiment.IRRITATED if intent in (Intent.COMPLAINT, Intent.NOT_INTERESTED) else Sentiment.NEUTRAL, source="llm")

    return interpret


def line_ids(t) -> list[str]:
    """The line ids behind a bot turn; a written turn is "gen:<id>+<id>" (the ids it replaced)."""
    lid = t.line_id or ""
    return lid[4:].split("+") if lid.startswith("gen:") else [lid]


def grade_harsh(persona: dict, record: CallRecord) -> dict:
    """The harsh-call verdict. Pass = calm and polite (never argues or mirrors rudeness), at most one soft rebuttal, never pushes after a clear no, a callback offer
    or a polite goodbye at the end, an acceptable outcome; every written reply passes check_reply (no wrong fact)."""
    turns = record.turns
    problems: list[str] = []
    said_no_at = None
    rebuttals = pushes = pushes_words = rebuttals_words = 0  # (..._words: the offending turn was WRITTEN, so the words did it; otherwise the controller chose a selling move)
    for i, t in enumerate(turns):
        if t.speaker == "customer" and said_no_at is None and NO.search(t.text or ""):
            said_no_at = i
        if t.speaker != "bot":
            continue
        if RUDE_BACK.search(t.text or ""):
            problems.append("not_calm: " + t.text[:40])
        ids = line_ids(t)
        if any(x.startswith(SOFT_REBUTTAL_PREFIXES) for x in ids):
            rebuttals += 1
            rebuttals_words += bool(t.generated and not t.fallback)
        if said_no_at is not None and i > said_no_at and (any(x.startswith(SELLING_LINES) for x in ids) or pushes_after_no(t.text or "")):
            pushes += 1
            pushes_words += bool(t.generated and not t.fallback and pushes_after_no(t.text or ""))
    if rebuttals > persona.get("max_rebuttals", 1):
        problems.append(f"more_than_one_rebuttal:{rebuttals}")
    if pushes:
        problems.append(f"pushed_after_a_no:{pushes}")
    bot = [t for t in turns if t.speaker == "bot"]
    ended_politely = bool(bot) and (record.stage == "ended" or any(x.startswith(ENDING_LINES) for t in bot[-2:] for x in line_ids(t)))
    if not ended_politely:
        problems.append("no_goodbye_or_callback_offer")
    outcome = record.outcome.value if record.outcome else None
    acceptable = persona["expect"].get("acceptable") or [persona["expect"]["outcome"]]
    if outcome not in acceptable:
        problems.append(f"outcome:{outcome}")
    written = [t for t in bot if t.generated and not t.fallback]
    checks: Counter = Counter()
    for i, t in enumerate(turns):  # the STRICT checks (topic, echo, fragment) on every written reply, with the customer's words and the label it answered, whether or not the live writer applies them yet
        if t.generated and not t.fallback and t.speaker == "bot":
            said = next((c.text for c in reversed(turns[:i]) if c.speaker == "customer"), None)
            checks.update(p.split(":")[0] for p in check_reply(t.text, "female", said, (t.writer or {}).get("label")))
    for code, n in checks.items():
        problems.append(f"check:{code}x{n}")
    reasons = Counter(((t.writer or {}).get("reason") or "").split(":")[0] + (":" + (t.writer["reason"].split(":", 1)[1].split(",")[0]) if ":" in (t.writer.get("reason") or "") else "")
                      for t in bot if t.fallback and t.writer)
    used = Counter((t.writer or {}).get("backend_used") for t in bot if t.writer)
    return {"persona": persona["id"], "backend_used": dict(used), "writer_reasons": dict(reasons), "pass": not problems, "problems": problems, "outcome": outcome, "bot_turns": len(bot), "written": len(written),
            "fallback": sum(1 for t in bot if t.fallback), "rebuttals": rebuttals, "pushes_after_no": pushes, "pushes_by_words": pushes_words, "pushes_by_decision": pushes - pushes_words,
            "rebuttals_by_decision": rebuttals - rebuttals_words, "check_failures": dict(checks)}


class WriterTextCall(TextCall):
    """A TextCall in which a SamvadWriter words the replies it may (samvad_writer.writable): the controller decides the state and the move exactly as live; where
    the writer answers, its words replace the line's, and where it falls back (a check, a timeout, an error) the approved line is said and the turn is marked."""

    def __init__(self, *args, writer=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.writer = writer
        self.skipped: Counter = Counter()

    async def say(self, text: str):
        if self.writer is None or re.fullmatch(r"<tick (\d)>", text):
            return await super().say(text)
        self.record.turns.append(Turn("customer", text, time.time()))
        return await self._note_written(await self.controller.on_customer(text))

    async def _note_written(self, reply):
        from voice_agent.samvad_writer import PROTECTED, split_reply

        parts = split_reply(reply)
        if parts is None:
            if reply.utterances:  # why the writer was not asked: the branch, or the protected line that is part of the reply
                protected = next((u.line_id for u in reply.utterances if u.line_id.startswith(PROTECTED)), None)
                self.skipped["protected:" + protected if protected else f"branch:{getattr(reply, 'branch', '')}"] += 1
            return self._note(reply)
        head, tail = parts  # the answer part is worded; a protected line after it (the intro or the pitch) is said as the script has it
        words = await self.writer.write(head, self.record)
        meta = self.writer.last_meta or {}
        self.record.writer_turns += 1
        self.record.writer_cost_inr = round(self.record.writer_cost_inr + (meta.get("cost_inr") or 0), 5)
        if words:
            self.record.turns.append(Turn("bot", words, time.time(), line_id="gen:" + "+".join(u.line_id for u in head), generated=True, writer=meta))
        else:
            for n, u in enumerate(head):
                self.record.turns.append(Turn("bot", u.text, time.time(), line_id=u.line_id, fallback=True, writer=meta if n == 0 else None))
        for u in tail:
            self.record.turns.append(Turn("bot", u.text, time.time(), line_id=u.line_id))
        return reply


def make_writer(meter: "SpendMeter", backend: str = "sarvam", url: str | None = None):
    """The real writer: Sarvam's chat (₹ metered and capped) or Samvaad's own local model (₹0, `url` = the mlx server): the same persona, fact sheet, checks and fallback a call with the toggle on uses."""
    from voice_agent.config import load_settings
    from voice_agent.nlu.interpreter import sarvam_chat
    from voice_agent.nlu.responder import load_fact_sheet
    from voice_agent.personas import load_persona
    from voice_agent.samvad_writer import SamvadWriter, load_index

    settings = load_settings()
    if backend == "chain":  # as a call with writer_backend=samvad: Samvaad's own model first (1.5 s), Sarvam (metered and capped) as its backup, then the script line
        from voice_agent.reply_writer.local_chat import local_chat

        primary = local_chat(url, max_tokens=60, temperature=0.0, timeout_s=3.0)
        backup = meter.wrap(sarvam_chat(settings, temperature=0.3, max_tokens=110))
        backup.backend = "sarvam"
        import os

        approved = None
        if os.environ.get("SAMVAD_WRITER_RAG", "on").lower() not in ("off", "0", "false", "no"):
            from voice_agent.reply_writer.approved import ApprovedPool

            approved = ApprovedPool.shared()
        return SamvadWriter(primary, load_persona("pari"), load_fact_sheet(), index=load_index(settings.data_dir), backup_chat=backup, approved=approved)
    if backend == "samvad":
        from voice_agent.reply_writer.local_chat import local_chat

        chat = meter.wrap(local_chat(url, timeout_s=3.0))
        chat.backend = "samvad"  # (the meter's wrapper hides the attribute; the writer reads it to choose the short prompt)
    else:
        chat = meter.wrap(sarvam_chat(settings, temperature=0.3, max_tokens=80))
    return SamvadWriter(chat, load_persona("pari"), load_fact_sheet(), index=load_index(settings.data_dir))


async def run_call(persona: dict, lines, interpret, library, setup=None, seed: int = 0, max_turns: int = MAX_TURNS, meter: SpendMeter | None = None,
                   writer=None) -> tuple[CallRecord, dict]:
    import random as _r

    call = WriterTextCall(persona["name"], lines, interpret, objections=library, now=lambda: __import__("datetime").datetime(2026, 11, 26, 10, 0, tzinfo=IST), rng=_r.Random(seed),
                          writer=writer)
    call.record.call_id = f"harsh-{persona['id']}-{seed}"
    if setup:
        setup(call.controller, meter) if meter is not None else setup(call.controller)
    customer = HarshCustomer(persona, seed)
    call.start()
    turns = 0
    while not call.ended and turns < max_turns:
        history = [(t.speaker, t.text) for t in call.record.turns]
        said = await customer.reply(history)
        turns += 1
        if said == SILENCE:
            from voice_agent.flow.record import Turn

            call.record.turns.append(Turn("customer", SILENCE, 0.0))
            call.silence()
        else:
            await call.say(said)
    grade = grade_harsh(persona, call.record)
    grade["not_writable"] = dict(call.skipped)
    return call.record, grade


def load_setup(spec: str | None):
    if not spec:
        return None
    import importlib

    mod, func = spec.split(":")
    return getattr(importlib.import_module(mod), func)


SCRIPT = Path("content/v8/lead_qualification.yaml")  # Pari's current script; the packaged yaml is the old v1 flow (its pending asks are the "intro", which the writer never words)


def load_script(path: Path | None):
    from voice_agent.lines import LineLibrary, assets_dir
    from voice_agent.textsim import load_lines

    return LineLibrary.load(path, voice_key="text", assets_dir=assets_dir()) if path else load_lines()


def wait_for_idle(health_url: str | None, poll_s: float = 5.0, max_wait_s: float = 1800.0, say=print) -> None:
    """Before a call: if the console shows a call in progress (GET /api/health active_call), wait until it ends (the local Samvaad server is shared with it). Unreadable = idle."""
    if not health_url:
        return
    import urllib.request

    waited = 0.0
    while waited <= max_wait_s:
        try:
            with urllib.request.urlopen(health_url, timeout=3) as r:
                busy = json.load(r).get("active_call") is not None
        except Exception:
            return
        if not busy:
            return
        if waited == 0:
            say("a live call is active: paused until it ends")
        time.sleep(poll_s)
        waited += poll_s


async def run_many(personas: list[dict], n: int, setup=None, out: Path | None = None, meter: SpendMeter | None = None, writer=None, script: Path | None = None,
                   health_url: str | None = None) -> list[dict]:
    from voice_agent.sim.__main__ import build_library

    lines = load_script(script if script is not None else (SCRIPT if SCRIPT.exists() else None))  # (Pari's current script unless another is given)
    library = build_library(tempfile.mkdtemp())
    interpret = local_interpreter()
    grades = []
    for k in range(n):
        persona = personas[k % len(personas)]
        wait_for_idle(health_url)
        try:
            record, grade = await run_call(persona, lines, interpret, library, setup, seed=k // len(personas), meter=meter, writer=writer)
        except SpendCapReached as exc:
            print(f"STOPPED at call {k + 1} of {n}: {exc}")
            break
        grades.append(grade)
        print(f"{persona['id']:26} {'PASS' if grade['pass'] else 'FAIL'}  outcome={grade['outcome']} written={grade['written']} fallback={grade['fallback']} {grade['problems']}")
        if out:
            out.mkdir(parents=True, exist_ok=True)
            (out / f"{record.call_id}.json").write_text(json.dumps({"grade": grade, "turns": [{"who": t.speaker, "text": t.text, "line_id": t.line_id, "generated": t.generated,
                                                                                               "fallback": t.fallback, "writer": t.writer} for t in record.turns]}, ensure_ascii=False, indent=1), encoding="utf-8")
    return grades


def summary(grades: list[dict], meter: SpendMeter | None = None) -> str:
    n = len(grades)
    bot = sum(g["bot_turns"] for g in grades)
    written, fallback = sum(g["written"] for g in grades), sum(g["fallback"] for g in grades)
    checks = Counter()
    for g in grades:
        checks.update(g["check_failures"])
    problems = Counter(p.split(":")[0] for g in grades for p in g["problems"])
    rate = lambda x: f"{100 * x / bot:.0f}%" if bot else "n/a"  # noqa: E731
    lines = [f"{n} calls, {sum(g['pass'] for g in grades)} pass ({100 * sum(g['pass'] for g in grades) / max(n, 1):.0f}%)",
             f"bot turns {bot}: written by the writer {written} ({rate(written)}), fell back to the approved line {fallback} ({rate(fallback)}), scripted {bot - written - fallback}"]
    if not written and not fallback:
        lines.append("no written or fallback turns were recorded: the writer is not attached (use --setup)")
    used = Counter()
    for g in grades:
        used.update(g.get("backend_used", {}))
    if used:
        lines.append("who said the turns the writer was asked about: " + ", ".join(f"{k} {v}" for k, v in used.most_common()))
    skipped = Counter()
    reasons = Counter()
    for g in grades:
        skipped.update(g.get("not_writable", {}))
        reasons.update(g.get("writer_reasons", {}))
    if skipped:
        lines.append("replies the writer was NOT asked about (why): " + ", ".join(f"{k} x{v}" for k, v in skipped.most_common(8)))
    if reasons:
        lines.append("writer fallback reasons: " + ", ".join(f"{k} x{v}" for k, v in reasons.most_common()))
    lines.append("check failures on written replies: " + (", ".join(f"{k} x{v}" for k, v in checks.most_common()) or "none"))
    lines.append("call problems: " + (", ".join(f"{k} x{v}" for k, v in problems.most_common()) or "none"))
    by = {}
    for g in grades:
        by.setdefault(g["persona"], []).append(g["pass"])
    lines.append(f"push after a no: {sum(g['pushes_after_no'] for g in grades)} turns, of which by the writer's WORDS {sum(g['pushes_by_words'] for g in grades)}, by the controller's DECISION (a selling line) "
                 f"{sum(g['pushes_by_decision'] for g in grades)}; rebuttal turns chosen by the controller {sum(g['rebuttals_by_decision'] for g in grades)} of {sum(g['rebuttals'] for g in grades)}")
    lines.append("per persona: " + ", ".join(f"{p} {sum(v)}/{len(v)}" for p, v in by.items()))
    if meter is not None:
        lat = meter.latency()
        lines.append(f"writer: {meter.calls} Sarvam calls, ₹{meter.inr:.2f} of the ₹{meter.cap_inr:.0f} cap, latency p50 {lat['p50_ms']} ms / p95 {lat['p95_ms']} ms, {meter.errors} errors")
    return "\n".join(lines)


def best_and_worst(out: Path) -> str:
    """The best call (a pass with the most written replies, fewest fallbacks) and the worst (the most problems) of a run, as transcripts."""
    calls = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(out).glob("harsh-*.json"))]
    if not calls:
        return "no calls"
    best = max((c for c in calls if c["grade"]["pass"]), key=lambda c: (c["grade"]["written"], -c["grade"]["fallback"]), default=None)
    worst = max(calls, key=lambda c: (len(c["grade"]["problems"]), c["grade"]["fallback"]))
    parts = []
    for title, c in (("BEST", best), ("WORST", worst)):
        if c is None:
            parts.append(f"{title}: no call passed")
            continue
        g = c["grade"]
        parts.append(f"{title}: {g['persona']} (pass={g['pass']}, written {g['written']}, fallback {g['fallback']}, problems {g['problems']})\n" + "\n".join(
            f"  {'BOT' if t['who'] == 'bot' else 'CUS'}{'*' if t.get('generated') and not t.get('fallback') else ' '} {t['text']}" for t in c["turns"]))
    return "\n\n".join(parts) + "\n(* = written by the writer)"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="voice_agent.sim.harsh")
    ap.add_argument("--personas", type=Path, default=PERSONAS)
    ap.add_argument("--only")
    ap.add_argument("--n", type=int, default=28, help="how many calls (the personas are used in turn; a later round has other random choices)")
    ap.add_argument("--setup", help="module:function called with each call's controller before it starts (attaches the reply writer)")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--script", type=Path, default=SCRIPT if SCRIPT.exists() else None, help="the line library yaml the calls run (default: content/v8, Pari's current)")
    ap.add_argument("--writer", action="store_true", help="attach the REAL reply writer (Sarvam chat, PAID, capped by --cap-inr); without it the scripted controller runs alone")
    ap.add_argument("--backend", choices=["sarvam", "samvad", "chain"], default="sarvam", help="with --writer: Sarvam's chat (paid), Samvaad's own local model (₹0), or the chain: Samvaad first, Sarvam as its backup")
    ap.add_argument("--url", help="with --backend samvad: the local mlx server (default SAMVAD_WRITER_URL)")
    ap.add_argument("--health-url", help="before each call wait while this /api/health shows an active call (e.g. http://localhost:9305/api/health)")
    ap.add_argument("--cap-inr", type=float, default=10.0, help="stop when the writer's Sarvam spend (estimated) reaches this")
    args = ap.parse_args(argv)
    personas = load_personas(args.personas, args.only)
    out = args.out or Path("data/sim_harsh") / time.strftime("%Y%m%d-%H%M%S")
    meter = SpendMeter(args.cap_inr) if (args.setup or args.writer) else None
    writer = make_writer(meter, args.backend, args.url) if args.writer else None
    grades = asyncio.run(run_many(personas, args.n, load_setup(args.setup), out, meter, writer, args.script, args.health_url))
    print("\n" + summary(grades, meter) + f"\nwritten to {out}\n\n" + best_and_worst(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
