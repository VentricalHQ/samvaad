"""Labs (ITT-109): Choose (Samvaad Chuno), Write (Samvaad Likho) and the Pipeline, every stage of one call turn.

Read-only: nothing here writes to a call record, the corpus, the models or the script. A Pipeline call lives in memory (and a temporary folder for its question
bank) until it is ended or expires.
"""
import asyncio
import copy
import os
import re
import shutil
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from fastapi import HTTPException

SESSION_TTL_S = 1800.0
MAX_SESSIONS = 20
SCRIPT_FILE = "lead_qualification.yaml"
ECHO_PREFIXES = ("ack_", "say_back_")  # echoes of what the customer said: never a choice of their own


# ---- scripts -----------------------------------------------------------------------------------------------------------------------------

def _base() -> Path:
    from voice_agent.lines import content_path

    return content_path().parent


def script_names() -> list[str]:
    """"live" (the content folder's own script) and every versioned script folder, newest last."""
    folders = [p.name for p in _base().iterdir() if p.is_dir() and (p / SCRIPT_FILE).is_file()]
    return ["live"] + sorted(folders, key=lambda n: ([int(x) for x in re.findall(r"\d+", n)] or [0], n))


def script_dir(name: str) -> Path:
    if name not in script_names():
        raise HTTPException(422, f"unknown script: {name}")
    return _base() if name == "live" else _base() / name


def load_script(name: str) -> dict:
    return yaml.safe_load((script_dir(name) / SCRIPT_FILE).read_text(encoding="utf-8"))


def script_table(data: dict) -> int:
    """The act table that ranks a script's candidates: 5 for a 5.x script or later, 2 for a 2.x to 4.x, else 1 (mirrors the call's own rule)."""
    try:
        major = int(str(data.get("script_version") or "1").split(".")[0])
    except ValueError:
        major = 1
    return 5 if major >= 5 else 2 if major >= 2 else 1


def plain(text: str) -> str:
    """A line as a person reads it: the agent's name filled in, the lead's name left open, and the first of each {g:a|b} gender pair."""
    text = text.replace("{agent}", "Pari").replace("{name}", "…")
    return re.sub(r"\{g:([^|}]*)\|[^}]*\}", r"\1", text)


def line_options(data: dict) -> list[dict]:
    out = []
    for entry in data.get("lines") or []:
        lid = entry.get("id")
        variants = (entry.get("text") or {}).get("normal") or next(iter((entry.get("text") or {}).values()), [])
        if lid and variants and not lid.startswith(ECHO_PREFIXES):
            out.append({"id": lid, "text": plain(str(variants[0]))})
    return out


# ---- Chuno -------------------------------------------------------------------------------------------------------------------------------

class ChooserModels:
    """Chuno's model files in DATA_DIR/models, loaded once per Samvaad release. Read-only."""

    def __init__(self, data_dir):
        from voice_agent.train import registry

        self.directory = registry.models_dir(data_dir)
        self._cache: dict = {}

    def get(self, version: str | None):
        """(Chuno or None, the release's component versions)."""
        from voice_agent.train.shadow import load_chooser_for_call, resolve_call_models

        key = version or "current"
        if key not in self._cache:
            parts = resolve_call_models(version, self.directory)
            chooser = load_chooser_for_call(parts["chooser"], self.directory) if parts.get("chooser") else None
            self._cache[key] = (chooser, parts)
        return self._cache[key]


def rank_candidates(chooser, candidates: list[str], label: str | None, summary: str | None, prev_line: str | None, table: int) -> dict:
    from voice_agent.train.samvad import decide

    return decide(chooser, candidates, {"label": label, "summary": summary or "", "prev_line": prev_line}, script_version=table)


# ---- Likho -------------------------------------------------------------------------------------------------------------------------------

class Writer:
    """Samvaad Likho behind a local OpenAI-compatible server (the mlx server of an adapter version). LABS_WRITER_URL, else http://127.0.0.1:8090."""

    def __init__(self, data_dir="data", url: str | None = None):
        self.data_dir = data_dir
        self.url = (url or os.environ.get("LABS_WRITER_URL") or "http://127.0.0.1:8090").rstrip("/")

    def available(self) -> bool:
        from voice_agent.reply_writer.local_chat import available

        try:
            return bool(available(self.url))
        except Exception:  # noqa: BLE001
            return False

    async def write(self, moves: list, record, persona_id: str = "pari", topic: str | None = None) -> tuple[str | None, dict, str]:
        """(the reply or None, what the writer says about how it went, the persona's gender). Never touches the database: no approved-reply pool."""
        from voice_agent.nlu.responder import load_fact_sheet
        from voice_agent.personas import load_persona
        from voice_agent.reply_writer.local_chat import local_chat
        from voice_agent.samvad_writer import SamvadWriter, load_index

        persona = load_persona(persona_id)
        writer = SamvadWriter(local_chat(self.url, max_tokens=60, temperature=0.0), persona, load_fact_sheet(), index=load_index(self.data_dir), approved=None)
        text = await writer.write(moves, record, topic=topic)
        return text, dict(writer.last_meta or {}), str(getattr(persona, "gender", "female") or "female")


def writer_problems(text: str, gender: str, customer: str, label: str | None) -> list[str]:
    from voice_agent.reply_writer.checks import check_reply

    try:
        return list(check_reply(text, gender, customer_text=customer, label=label))
    except Exception:  # noqa: BLE001
        return []


def lab_record(customer: str, label: str | None, stage: str | None = None):
    """A one-turn call record for the Write lab: the customer's line with the label it was read as."""
    from voice_agent.flow.record import CallRecord, Turn
    from voice_agent.train.samvad import DECISIONS

    intent, detected = DECISIONS.get(label or "", (label, None))
    rec = CallRecord(call_id="lab", lead_name="Customer", started_at=time.time(), stage=stage or "bill")
    rec.turns.append(Turn("customer", customer, time.time(), intent=intent, detected=detected, source="parser"))
    return rec


# ---- the Pipeline ------------------------------------------------------------------------------------------------------------------------

@dataclass
class PipelineSession:
    id: str
    script: str
    table: int
    call: object
    tmp: Path
    opening: str
    created: float = field(default_factory=time.time)
    last: float = field(default_factory=time.time)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    mode: str = "script"  # "script" (the controller and the approved script) or "agent" (the instruction-led agent, no script)
    agent: object | None = None


def _ms(t0: float) -> int:
    return round((time.perf_counter() - t0) * 1000)


def _top(items: list[dict], n: int = 3) -> str:
    return ", ".join(f"{i['label'] if 'label' in i else i['id']} {round(i.get('confidence', i.get('score', 0)) * 100)}%" for i in items[:n])


class Pipelines:
    """Calls kept in memory for the Pipeline lab, each with its own controller. `listen(pcm)` turns audio into text (the free listener)."""

    def __init__(self, intents, choosers: ChooserModels, writer: Writer, listen=None, agent_chat=None, agent_cap_inr: float | None = None):
        self.intents, self.choosers, self.writer, self.listen = intents, choosers, writer, listen
        self.agent_chat = agent_chat  # () -> chat(messages) -> str, or None when the language model is not available
        self.agent_cap_inr = agent_cap_inr if agent_cap_inr is not None else float(os.environ.get("LABS_AGENT_MAX_INR") or 1.0)
        self.sessions: dict[str, PipelineSession] = {}

    def _sweep(self) -> None:
        now = time.time()
        for sid in [s for s, v in self.sessions.items() if now - v.last > SESSION_TTL_S]:
            self.end(sid)

    def end(self, sid: str) -> None:
        s = self.sessions.pop(sid, None)
        if s is not None:
            shutil.rmtree(s.tmp, ignore_errors=True)

    def start_agent(self, instruction: str | None, allow_paid: bool, lead_name: str | None) -> dict:
        """An instruction-led call: no script. The language model costs money, so it is confirmed first and capped."""
        from voice_agent.agent import AgentSession
        from voice_agent.nlu.responder import load_fact_sheet

        if self.agent_chat is None:
            raise HTTPException(503, "Instruction-led mode needs Sarvam's language model: set SARVAM_API_KEY and leave SARVAM_LLM on")
        if not allow_paid:
            raise HTTPException(409, "Instruction-led mode uses Sarvam's language model: about Rs 0.03 a turn, so a ten-turn call is about Rs 0.30 (capped at Rs "
                                     f"{self.agent_cap_inr:g}). Send allow_paid to confirm")
        facts = load_fact_sheet()
        session = AgentSession(self.agent_chat(), instruction, facts["facts"], facts["never"], lead_name=lead_name)
        first = session.opening()
        sid = uuid.uuid4().hex[:12]
        self.sessions[sid] = PipelineSession(sid, "instruction", 0, None, Path(tempfile.gettempdir()) / f"labs-agent-{sid}", first.reply, mode="agent", agent=session)
        return {"session_id": sid, "scripts": script_names(), "script": "instruction", "persona": "pari", "opening": first.reply, "stage": session.gate["status"], "mode": "agent",
                "spent_inr": round(session.spent_inr, 4), "policy": first.policy}

    def start(self, script: str | None, mode: str = "script", instruction: str | None = None, allow_paid: bool = False, lead_name: str | None = None) -> dict:
        from voice_agent.lines import LineLibrary
        from voice_agent.objections import ObjectionLibrary
        from voice_agent.textsim import TextCall, offline_interpret

        self._sweep()
        if len(self.sessions) >= MAX_SESSIONS:
            raise HTTPException(429, "too many Pipeline calls are open: end one first")
        if mode == "agent":
            return self.start_agent(instruction, allow_paid, lead_name)
        name = script or "live"
        data = load_script(name)
        tmp = Path(tempfile.mkdtemp(prefix="labs-pipeline-"))
        try:
            seed = script_dir(name) / "questions.yaml"
            lines = LineLibrary.from_data(copy.deepcopy(data), "t", tmp)
            call = TextCall("Customer", lines, offline_interpret, objections=ObjectionLibrary(tmp / "bank", questions_seed_path=seed if seed.is_file() else None))
            call.controller.live_transfer = False
            model = self.intents.get(None)
            if model is not None:
                call.controller.assist = self._assist(call, model)
            opening = " ".join(u.text for u in call.start().utterances)
        except Exception:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
        sid = uuid.uuid4().hex[:12]
        self.sessions[sid] = PipelineSession(sid, name, script_table(data), call, tmp, opening)
        return {"session_id": sid, "scripts": script_names(), "script": name, "persona": "pari", "opening": opening, "stage": call.record.stage}

    @staticmethod
    def _context(call) -> dict:
        from voice_agent.train.summary import call_summary, summary_tokens

        s = call_summary(call.controller, call.record)
        return {"prev": s["last_bot"], "prev_customer": s["prev_customer"], "stage": s["stage"], "topic": s["current_topic"], "summary": summary_tokens(s)}

    def _assist(self, call, model):
        """What a Samvaad-led call does when the rules do not understand a remark: ask Samjho (the same mapping the call session uses)."""
        from voice_agent.nlu.types import Intent, Interpretation, Sentiment
        from voice_agent.train import samvad

        def assist(text: str, stage: str):
            out = samvad.assist(model, text, self._context(call), stage, 0.6)
            if not out or out.get("unsure") or out["intent"] in ("dnc", "wrong_number", "language", "question"):
                return None
            try:
                intent = Intent(out["intent"])
            except ValueError:
                return None
            fields = {"objection_type": out["detected"]} if intent == Intent.OBJECTION and out["detected"] else {}
            return Interpretation(intent, fields, sentiment=Sentiment.IRRITATED if intent == Intent.COMPLAINT else Sentiment.NEUTRAL, source="llm")

        return assist

    async def turn(self, sid: str, text: str | None, pcm: bytes | None, writer_on: bool) -> dict:
        from voice_agent.app.labs import read_intent
        from voice_agent.samvad_writer import split_reply
        from voice_agent.train.shadow import live_label
        from voice_agent.train.summary import call_summary, summary_tokens

        s = self.sessions.get(sid)
        if s is None:
            raise HTTPException(404, "this Pipeline call is not open (it may have expired): start a new one")
        async with s.lock:
            s.last = time.time()
            call, loop, stages = s.call, asyncio.get_running_loop(), []
            all_t0 = time.perf_counter()
            heard = (text or "").strip()

            # 1-2: the customer says it; Suno listens when it was spoken
            if pcm is not None:
                if self.listen is None:
                    raise HTTPException(503, "no listener is available for audio: type the line instead")
                t0 = time.perf_counter()
                out = await self.listen(pcm)
                heard = (out.get("text") or "").strip()
                if not heard:
                    raise HTTPException(422, "no speech was heard in that recording")
                stages.append({"id": "input", "status": "ran", "ms": None, "summary": f"Spoken, {len(pcm) / 32000:.1f} s of audio", "detail": {}})
                conf = out.get("confidence") or {}
                stages.append({"id": "listen", "status": "ran", "ms": out.get("final_ms") or _ms(t0), "summary": heard,
                               "detail": {"confidence": f"{round(conf['mean'] * 100)}% (weakest word {round(conf['min'] * 100)}%)" if conf else None}})
            else:
                if not heard:
                    raise HTTPException(422, "type or record what the customer says")
                stages.append({"id": "input", "status": "ran", "ms": None, "summary": "Typed", "detail": {}})
                stages.append({"id": "listen", "status": "skipped", "ms": None, "summary": "Nothing to listen to: you typed it", "detail": {}})

            if s.mode == "agent":
                return await self._agent_turn(s, heard, stages, all_t0, loop)
            stage_before = call.record.stage
            ctx = self._context(call)
            summary = summary_tokens(call_summary(call.controller, call.record))
            prev_line = next((t.line_id for t in reversed(call.record.turns) if t.speaker == "bot" and t.line_id), None)

            # 3: Samjho and the rules read it
            model = self.intents.get(None)
            if model is None:
                stages.append({"id": "understand", "status": "skipped", "ms": None, "summary": "No Samjho model on this machine", "detail": {}, "note": "The rules still read the line inside Decide."})
            else:
                t0 = time.perf_counter()
                r = await loop.run_in_executor(None, read_intent, model, heard, stage_before, {k: ctx.get(k) for k in ("prev", "prev_customer", "summary")})
                stages.append({"id": "understand", "status": "ran", "ms": _ms(t0), "summary": f"{r['label']} ({round(r['confidence'] * 100)}%)",
                               "detail": {"version": r.get("version"), "candidates": _top(r["top"]), "the call would act on it": r["acts"],
                                          "rules at any stage": r["rules"]["global"], "rules for this stage": (r["rules"]["stage"] or {}).get("intent")}})

            # 4: the controller decides what to say
            t0 = time.perf_counter()
            reply = await call.say(heard)
            decide_ms = _ms(t0)
            cust = next((t for t in reversed(call.record.turns) if t.speaker == "customer"), None)
            ids = [u.line_id for u in reply.utterances]
            ended = bool(getattr(call, "ended", False)) or bool(reply.end_call)
            outcome = getattr(call.record.outcome, "value", call.record.outcome)
            stages.append({"id": "decide", "status": "ran", "ms": decide_ms,
                           "summary": f"{stage_before} → {call.record.stage}: {', '.join(ids) or 'nothing to say'}",
                           "detail": {"read as": f"{cust.intent}{'/' + cust.detected if cust and cust.detected else ''} by the {cust.source}" if cust else None,
                                      "move": getattr(reply, "branch", None), "candidates offered": ", ".join(reply.candidates or []) or None,
                                      "ends the call": reply.end_call or None, "hands over": getattr(reply, "handover", None) or None}})

            # 5: Chuno picks among the candidates
            chooser, _parts = self.choosers.get(None)
            label = live_label(cust.intent, cust.detected) if cust else None
            if chooser is None or not reply.candidates or not label:
                why = "No Chuno model on this machine" if chooser is None else "No candidates to choose between" if not reply.candidates else "Nothing to rank without a reading"
                stages.append({"id": "choose", "status": "skipped", "ms": None, "summary": why, "detail": {}})
            else:
                t0 = time.perf_counter()
                pick = await loop.run_in_executor(None, rank_candidates, chooser, list(reply.candidates), label, summary, prev_line, s.table)
                kept = " (kept the controller's own pick)" if pick.get("guess") else ""  # (no backslash or nested quotes inside an f-string: Python 3.11 rejects both)
                stages.append({"id": "choose", "status": "fallback" if pick.get("guess") else "ran", "ms": _ms(t0),
                               "summary": f"{pick.get('id')}{kept}",
                               "detail": {"ranking": _top(pick.get("ranked") or []), "why not Chuno's pick": pick.get("reason"), "label": label, "version": pick.get("chooser_version")},
                               "note": "Observed only: the controller's line is the one used here."})

            # 6: Likho words the reply
            reply_text = " ".join(u.text for u in reply.utterances)
            if not writer_on:
                stages.append({"id": "write", "status": "skipped", "ms": None, "summary": "Likho is off: the approved lines are used", "detail": {}})
            else:
                split = split_reply(reply)
                if split is None:
                    stages.append({"id": "write", "status": "skipped", "ms": None, "summary": "Not a moment for Likho",
                                   "detail": {}, "note": "Only answers to the customer are worded. The state, the gates and the endings stay the script's."})
                elif not self.writer.available():
                    stages.append({"id": "write", "status": "error", "ms": None, "summary": "Likho's server is not reachable", "detail": {"server": self.writer.url},
                                   "note": "The approved lines are used."})
                else:
                    head, tail = split
                    t0 = time.perf_counter()
                    written, meta, gender = await self.writer.write(head, call.record, "pari", getattr(reply, "topic", None))
                    problems = writer_problems(written, gender, heard, label) if written else []
                    if written:
                        reply_text = " ".join([written] + [u.text for u in tail])
                    stages.append({"id": "write", "status": "ran" if written else "fallback", "ms": _ms(t0), "summary": written or "Likho's reply was not used: the approved lines stay",
                                   "detail": {"source": meta.get("backend_used"), "why not": None if written else meta.get("reason"), "checks": ", ".join(problems) or ("passed" if written else None),
                                              "examples used": len(meta.get("example_ids") or []) or None, "adapter": meta.get("writer_version")}})

            # 7: Bolo speaks (planned)
            stages.append({"id": "speak", "status": "planned", "ms": None, "summary": reply_text, "detail": {}, "note": "Samvaad Bolo is planned. This is the text that would be spoken."})

            return {"text": heard, "reply": reply_text, "spoken_line": ", ".join(ids) or None, "stages": stages, "total_ms": _ms(all_t0),
                    "call": {"stage_before": stage_before, "stage_after": call.record.stage, "ended": ended, "outcome": outcome}}

    async def _agent_turn(self, s: PipelineSession, heard: str, stages: list, all_t0: float, loop) -> dict:
        """One customer line through the instruction-led agent: the stages are the same seven, with Policy where the controller was and Converse where the writer was."""
        from voice_agent.app.labs import read_intent

        agent = s.agent
        if agent.spent_inr >= self.agent_cap_inr:
            raise HTTPException(429, f"this call has spent Rs {agent.spent_inr:.2f}, the Rs {self.agent_cap_inr:g} cap for a Labs call: start a new call")
        before = agent.gate["status"]
        last_agent = next((m["content"] for m in reversed(agent.history) if m["role"] == "assistant"), None)
        model = self.intents.get(None)
        if model is None:
            stages.append({"id": "understand", "status": "skipped", "ms": None, "summary": "No Samjho model on this machine", "detail": {}})
        else:
            t0 = time.perf_counter()
            r = await loop.run_in_executor(None, read_intent, model, heard, None, {"prev": last_agent})
            stages.append({"id": "understand", "status": "ran", "ms": _ms(t0), "summary": f"{r['label']} ({round(r['confidence'] * 100)}%)",
                           "detail": {"version": r.get("version"), "candidates": _top(r["top"]), "rules at any stage": r["rules"]["global"]},
                           "note": "For your information: in this mode the agent reads the line itself."})
        t0 = time.perf_counter()
        t = await loop.run_in_executor(None, agent.turn, heard)
        took = _ms(t0)
        meta = t.meta or {}
        fired = ", ".join(t.policy) or None
        stages.append({"id": "decide", "status": "ran", "ms": None,
                       "summary": ("A fixed rule answered: " + (fired or "")) if t.source == "policy" else ("The rules held" + (f": {fired}" if fired else "")),
                       "detail": {"qualification": agent.gate["status"] + (f" ({agent.gate['reason']})" if agent.gate.get("reason") else ""),
                                  "what the customer told us": ", ".join(f"{k}={v}" for k, v in agent.fields.items()) or None, "problems found": ", ".join(t.problems) or None}})
        stages.append({"id": "choose", "status": "skipped", "ms": None, "summary": "Not used here: there is no script to choose from", "detail": {}})
        if t.source == "policy":
            stages.append({"id": "write", "status": "skipped", "ms": None, "summary": "A rule answered, so the model was not asked", "detail": {}})
        else:
            stages.append({"id": "write", "status": "fallback" if t.source == "fallback" else "ran", "ms": took, "summary": t.reply,
                           "detail": {"model": meta.get("model"), "meant": t.intent, "facts used": ", ".join(t.facts_used) or None, "tries": meta.get("attempts"),
                                      "tokens": f"{meta.get('tokens_in', 0)} in, {meta.get('tokens_out', 0)} out", "cost of this turn": f"Rs {meta.get('cost_inr', 0):.3f}",
                                      "this call so far": f"Rs {agent.spent_inr:.3f}"},
                           **({"note": "Both of the model's replies broke a rule, so a safe line is said instead."} if t.source == "fallback" else {})})
        stages.append({"id": "speak", "status": "planned", "ms": None, "summary": t.reply, "detail": {}, "note": "Samvaad Bolo is planned. This is the text that would be spoken."})
        return {"text": heard, "reply": t.reply, "spoken_line": None, "stages": stages, "total_ms": _ms(all_t0),
                "call": {"stage_before": before, "stage_after": agent.gate["status"], "ended": agent.ended, "outcome": agent.gate["status"] if agent.ended else None, "spent_inr": round(agent.spent_inr, 4)}}
