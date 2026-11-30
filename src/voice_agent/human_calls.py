"""Learning from a human tele-caller's recorded call: an uploaded recording is transcribed (batch STT with diarization), the
caller and customer are told apart, the call is analysed against the bot's approved lines, and the useful parts become SUGGESTED
objections-library entries for the operator to approve. Nothing here changes how the bot behaves.

Files: DATA_DIR/human_calls/<id>/{audio.<ext>, record.json}. record.json holds the status, the turns, the analysis, the cost, the
suggestions made and the ones dropped (with why).
"""
import asyncio
import json
import logging
import os
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

from voice_agent.nlu import human_call
from voice_agent.objections import ObjectionLibrary, claims_check
from voice_agent.speech import batch

log = logging.getLogger(__name__)

SOURCE = "human_call"  # created_by on the library entries
STATUSES = ("queued", "transcribing", "analysing", "done", "failed")


# Masculine first-person verb forms ("सकता हूँ", "raha hoon", "गया था"): Pari speaks in the feminine. Flagged for the operator, never rewritten.
_MASCULINE = re.compile(
    r"(?:सकता|रहा|करता|बताता|देता|लेता|आता|जाता|चाहता|समझता|जानता|गया)\s*(?:हूँ|हूं|था)(?!\w)|"
    r"\b(?:sakta|raha|karta|batata|deta|leta|aata|jaata|chahta|samajhta|jaanta|gaya)\s+(?:hoon|hun|hu|tha)\b", re.I)
GENDER_NOTE = "Check gender: Pari speaks in the feminine (सकती/रही/करती)"


_FEMININE = re.compile(
    r"(?:सकती|रही|करती|बताती|देती|लेती|आती|जाती|चाहती|समझती|जानती|गई)\s*(?:हूँ|हूं|थी)(?!\w)|"
    r"\b(?:sakti|rahi|karti|batati|deti|leti|aati|jaati|chahti|samajhti|jaanti|gayi|gai)\s+(?:hoon|hun|hu|thi)\b", re.I)


def masculine_form(text: str) -> bool:
    return bool(_MASCULINE.search(text))


def wrong_gender_form(text: str, gender: str = "female") -> bool:
    """First-person verb forms of the other gender than the persona's ("सकता हूँ" for a woman, "सकती हूँ" for a man)."""
    return bool((_FEMININE if gender == "male" else _MASCULINE).search(text))


def gender_note(name: str = "Pari", gender: str = "female") -> str:
    return f"Check gender: {name} speaks in the {'masculine (सकता/रहा/करता)' if gender == 'male' else 'feminine (सकती/रही/करती)'}"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


class HumanCallStore:
    def __init__(self, data_dir):
        self.root = Path(data_dir) / "human_calls"

    def _dir(self, call_id: str) -> Path:
        if not call_id or Path(call_id).name != call_id or call_id in (".", ".."):
            raise ValueError(f"invalid human call id: {call_id!r}")
        return self.root / call_id

    def create(self, filename: str, audio: bytes, duration_s: float, estimate_inr: float) -> str:
        """Store the audio and a queued record; returns the new id."""
        call_id = "hc-" + uuid.uuid4().hex[:10]
        folder = self._dir(call_id)
        folder.mkdir(parents=True)
        ext = Path(filename).suffix.lower()
        (folder / f"audio{ext}").write_bytes(audio)
        self._write(call_id, {"id": call_id, "filename": filename, "status": "queued", "created_at": _now(),
                              "duration_s": duration_s, "estimate_inr": round(estimate_inr, 2), "error": None, "roles": None,
                              "turns": [], "analysis": None, "cost": None, "suggestions": [], "dropped": []})
        return call_id

    def audio_path(self, call_id: str) -> Path:
        found = sorted(self._dir(call_id).glob("audio.*"))
        if not found:
            raise FileNotFoundError(call_id)
        return found[0]

    def _write(self, call_id: str, record: dict) -> None:
        path = self._dir(call_id) / "record.json"
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)  # a reader never sees a half-written record

    def read(self, call_id: str) -> dict:
        path = self._dir(call_id) / "record.json"
        try:
            return json.loads(path.read_text(encoding="utf-8"))  # FileNotFoundError if absent
        except ValueError as exc:
            raise FileNotFoundError(call_id) from exc

    def update(self, call_id: str, **fields) -> dict:
        record = {**self.read(call_id), **fields}
        self._write(call_id, record)
        return record

    def list(self) -> list[dict]:
        rows = []
        for path in self.root.glob("*/record.json") if self.root.is_dir() else []:
            try:
                d = json.loads(path.read_text(encoding="utf-8"))
                rows.append({"id": d["id"], "filename": d["filename"], "status": d["status"], "created_at": d["created_at"],
                             "duration_s": d.get("duration_s"), "estimate_inr": d.get("estimate_inr"),
                             "cost_inr": (d.get("cost") or {}).get("total_inr"), "suggestions": len(d.get("suggestions") or []),
                             "outcome": (d.get("analysis") or {}).get("outcome"), "error": d.get("error")})
            except Exception as exc:  # one broken record must not break the list
                log.warning("skipping unreadable human call %s: %r", path, exc)
        return sorted(rows, key=lambda r: r["created_at"], reverse=True)

    def delete(self, call_id: str) -> bool:
        folder = self._dir(call_id)
        if not folder.is_dir():
            return False
        shutil.rmtree(folder)
        return True

    def fail_unfinished(self) -> int:
        """Calls a restart cut off (queued, transcribing or analysing) become failed. Returns how many."""
        n = 0
        for row in self.list():
            if row["status"] not in ("done", "failed"):
                self.update(row["id"], status="failed", error="interrupted by a restart: delete it and upload again")
                n += 1
        return n


# ---------------------------------------------------------------- suggestions

def _before(turns: list[dict], i: int) -> str | None:
    return next((turns[j]["text"] for j in range(i - 1, -1, -1) if turns[j]["speaker"] == "agent"), None)


def make_suggestions(library: ObjectionLibrary, call_id: str, turns: list[dict], analysis: dict) -> tuple[list[dict], list[dict]]:
    """(made, dropped). Customer phrasings -> examples; the human's replies -> proposed rebuttals (claims-checked, and only where the
    customer moved on); a question's wording -> an example of its topic and the human's answer -> a proposed answer for it."""
    made: list[dict] = []
    dropped: list[dict] = []

    def propose(type_: str, kind: str, text: str, i: int, reason: str) -> None:
        if kind == "rebuttal" and (why := claims_check(text)):
            dropped.append({"turn_index": i, "type": type_, "kind": kind, "text": text, "why": why})
            return
        if library.has_near(text, kind):
            dropped.append({"turn_index": i, "type": type_, "kind": kind, "text": text, "why": "already in the library"})
            return
        try:
            if kind == "rebuttal" and masculine_form(text):
                reason = f"{reason}. {GENDER_NOTE}"
            entry = library.add(type_, kind, text, status="suggested", created_by=SOURCE, reason=reason, call_id=call_id,
                                turn_index=i, context={"before": _before(turns, i), "line": text})
        except ValueError as exc:  # a duplicate, a rejected one or a text the library refuses
            dropped.append({"turn_index": i, "type": type_, "kind": kind, "text": text, "why": str(exc)})
            return
        made.append({"id": entry["id"], "type": type_, "kind": kind, "text": text, "turn_index": i})

    for o in analysis["objections"]:
        i = o["turn_index"]
        propose(o["type"], "example", o["customer_text"], i, "A customer said this to the human caller")
        if not o["agent_response_text"]:
            continue
        if o["outcome_after"] == "lost":
            dropped.append({"turn_index": i, "type": o["type"], "kind": "rebuttal", "text": o["agent_response_text"],
                            "why": "the customer was lost after this reply"})
        else:
            propose(o["type"], "rebuttal", o["agent_response_text"], i, "The human caller's reply; the customer moved on")
    for q in analysis["questions"]:
        i = q["turn_index"]
        if "?" in (q["agent_answer_text"] or ""):  # the caller asked something back: the customer's remark was a statement, not a question
            dropped += [{"turn_index": i, "type": q["topic"], "kind": kind, "text": q["text"] if kind == "example" else q["agent_answer_text"],
                         "why": "not a question that was answered: the caller's reply is itself a question"} for kind in ("example", "rebuttal")]
            continue
        propose(q["topic"], "example", q["text"], i, "A customer asked this on the human call")
        if q["agent_answer_text"]:
            propose(q["topic"], "rebuttal", q["agent_answer_text"], i, "The human caller's answer to this question")
    return made, dropped


# ---------------------------------------------------------------- the job

async def run_job(call_id: str, *, store: HumanCallStore, library: ObjectionLibrary, transcribe, chat, publish=None,
                  scrub_terms=()) -> None:
    """transcribing -> analysing -> done (or failed, with the reason in `error`). Runs on the event loop; the blocking steps go to
    a thread. `transcribe(path) -> segments`, `chat(messages) -> str`, `publish(type, data)` is the event bus's."""

    def status(value: str, count: int = 0, **fields) -> None:
        store.update(call_id, status=value, **fields)
        if publish:
            publish("human_call", {"id": call_id, "status": value, "suggestions": count})

    try:
        status("transcribing")
        segments = await asyncio.to_thread(transcribe, store.audio_path(call_id))
        if not segments:
            raise RuntimeError("no speech found in the recording")
        if chat is None:
            raise RuntimeError("no language model is configured")
        duration = store.read(call_id)["duration_s"]
        roles = await asyncio.to_thread(human_call.assign_roles, chat, segments)
        turns = human_call.build_turns(segments, roles)
        status("analysing", roles=roles, turns=turns)
        analysis = await asyncio.to_thread(human_call.analyse, chat, turns, library, scrub_terms)
        made, dropped = make_suggestions(library, call_id, turns, analysis)
        cost = {"stt_inr": round(batch.stt_cost_inr(duration), 4), "analysis_inr": batch.ANALYSIS_INR}
        cost["total_inr"] = round(cost["stt_inr"] + cost["analysis_inr"], 4)
        status("done", len(made), analysis=analysis, suggestions=made, dropped=dropped, cost=cost, error=None)
    except Exception as exc:
        log.warning("human call %s failed: %r", call_id, exc)
        reason = str(exc) or type(exc).__name__
        try:
            status("failed", error=reason[:200])
        except Exception:  # the call was deleted while it ran
            log.warning("human call %s vanished before it could be marked failed", call_id)


def delete_call(store: HumanCallStore, library: ObjectionLibrary, call_id: str) -> bool:
    """Remove the audio and everything derived: the stored record and the suggestions still waiting for approval. Approved entries are
    the operator's now and stay."""
    if not store.delete(call_id):
        return False
    for item in library.items(status="suggested", source=SOURCE, call_id=call_id):
        library.delete(item["id"])
    return True
