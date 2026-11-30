"""/api/script: the console's script page (versions, editing, going live).
Mounted with `app.include_router(create_router(store, rewrite_chat=...))`.

Nothing here changes a call by itself: an edit makes a NEW version that is not live; `live` (or `rollback`) is a separate step."""
import io
import logging
import wave
from typing import Literal

import numpy as np
from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from voice_agent.nlu.rewrite import mostly_devanagari, rewrite_for_bot
from voice_agent.script_store import Conflict, Invalid, NotStable, ReadOnly, ScriptStore

log = logging.getLogger(__name__)


class Change(BaseModel):
    line_id: str
    op: Literal["set", "add", "remove"] = "set"  # set: replace the text of variant `index`; add: a new variant; remove: drop variant `index`
    mood: str = "normal"                         # the variant group: normal, empathetic, brisk, continue
    index: int | None = None
    text: str | None = None


class Edit(BaseModel):
    base_version: str
    changes: list[Change] = Field(min_length=1)
    note: str = ""
    author: str = "console"
    confirm_locked: bool = False


class Live(BaseModel):
    version: str


class Mark(BaseModel):
    version: str
    status: Literal["candidate", "stable", "deprecated"]
    note: str = ""
    by: str = ""


class Validate(BaseModel):
    version: str


PREVIEW_MAX_CHARS = 300


def create_router(store: ScriptStore, rewrite_chat=None, data_dir=None, tts=None) -> APIRouter:
    """`rewrite_chat(messages) -> str` puts text written in another language into the bot's Hindi (None: only Hindi is accepted).
    `data_dir`: where the analysed calls are (per-version stats). `tts` (speech.tts.Tts): the voice for /preview (None: no preview)."""
    router = APIRouter()

    def known(version: str) -> str:
        try:
            store.get(version)
        except KeyError:
            raise HTTPException(404, {"code": "not_found", "reason": f"no version {version}"})
        return version

    @router.get("/api/script/versions")
    def versions():
        rows = store.versions()
        return {"editable": store.editable, "live": next((v["version"] for v in rows if v["is_live"]), None),
                "latest": rows[0]["version"] if rows else None, "versions": rows}

    @router.get("/api/script/version/{version}")
    def version(version: str):
        return store.view(known(version))

    @router.get("/api/script/diff")
    def diff(a: str, b: str):
        return store.diff(known(a), known(b))

    async def in_the_bots_words(change: Change) -> tuple[dict, dict | None]:
        """The change as a dict, its text put into the bot's Hindi when it was written in another language (original_text kept). The second
        value is an error entry when the text could not be converted."""
        out = change.model_dump()
        text = (change.text or "").strip()
        if change.op == "remove" or not text or mostly_devanagari(text):
            return out, None
        try:
            if rewrite_chat is None:
                raise RuntimeError("no language model is configured")
            new, changed = await rewrite_for_bot(text, rewrite_chat)
        except Exception as exc:
            log.warning("could not rewrite a script edit: %r", exc)
            return out, {"line_id": change.line_id, "mood": change.mood, "index": change.index,  # (the detail is in the log, not the reason)
                         "reasons": ["not in Hindi, and it could not be converted just now: write it in Hindi or try again"]}
        if changed:
            out["text"], out["original_text"] = new, text
        return out, None

    @router.post("/api/script/bump")
    def bump(body: Edit):
        """What saving these changes would create, without saving: {base_version, next_version, bump: patch|minor, reason}. The server decides
        the bump from the change set; a major version never comes from an edit. Same errors as /edit (409, 422, 403)."""
        try:
            return store.plan(body.base_version, [c.model_dump() for c in body.changes], body.confirm_locked)
        except Conflict as exc:
            raise HTTPException(409, {"code": "conflict", "latest": exc.latest, "reason": str(exc)})
        except ReadOnly as exc:
            raise HTTPException(403, {"code": "read_only", "reason": str(exc)})
        except Invalid as exc:
            raise HTTPException(422, {"code": "invalid", "errors": exc.errors})

    @router.post("/api/script/edit", status_code=201)
    async def edit(body: Edit):
        converted, errors = [], []
        for change in body.changes:
            item, error = await in_the_bots_words(change)
            converted.append(item)
            if error:
                errors.append(error)
        if errors:
            raise HTTPException(422, {"code": "invalid", "errors": errors})
        try:
            return store.edit(body.base_version, converted, body.note, body.author, body.confirm_locked)
        except Conflict as exc:
            raise HTTPException(409, {"code": "conflict", "latest": exc.latest, "reason": str(exc)})
        except ReadOnly as exc:
            raise HTTPException(403, {"code": "read_only", "reason": str(exc)})
        except Invalid as exc:
            raise HTTPException(422, {"code": "invalid", "errors": exc.errors})

    @router.get("/api/script/stats")
    def stats():
        """Per script version, over the analysed calls (the script_version report as JSON)."""
        from voice_agent.learning import by_version  # noqa: PLC0415

        rows = by_version(data_dir) if data_dir is not None else {}
        return {"versions": [{"version": v, "calls": m["calls"], "outcomes": m["outcomes"], "repeats": m["repeated_asks"],
                              "faq_misses": m["faq_misses"], "avg_call_s": m["avg_call_s"], "avg_questions": m["avg_questions"],
                              "annoyed_or_repeat": m["annoyed_or_repeat"]} for v, m in sorted(rows.items())]}

    @router.get("/api/script/preview")
    async def preview(text: str, tone: str = "warm"):
        """The line spoken in the bot's voice, as audio/wav (live speech: it costs a little). `text` may hold placeholders, which are
        filled with example values."""
        text = " ".join(text.split())
        if not text or len(text) > PREVIEW_MAX_CHARS:
            raise HTTPException(422, {"code": "invalid", "reason": f"the text must be 1-{PREVIEW_MAX_CHARS} characters"})
        if tts is None:
            raise HTTPException(503, {"code": "no_voice", "reason": "no voice is configured on this server"})
        for key, value in {"name": "Pankaj", "agent": "Pari", "size": "400 square feet", "when": "आज शाम छह बजे", "roof": "लेंटर वाली",
                           "amount": "तीन हज़ार", "city": "Pune", "item": "छत"}.items():
            text = text.replace("{%s}" % key, value)
        try:
            pcm, rate = await tts.synth_async(text, tone)
        except Exception as exc:
            log.warning("script preview failed: %r", exc)
            raise HTTPException(502, {"code": "voice_failed", "reason": "the voice could not speak this just now"})
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(np.asarray(pcm, dtype=np.int16).tobytes())
        return Response(buf.getvalue(), media_type="audio/wav")

    @router.get("/api/personas")
    def personas():
        """Who can speak on a call, for the console's picker: {personas: [{id, name, gender, has_live_script, live_script}], default}. `has_live_script`: a call with this persona can start."""
        from voice_agent.personas import DEFAULT, list_personas

        out = []
        for p in list_personas():
            try:
                live_version = store.live(p.id)["version"]
            except KeyError:
                live_version = None
            out.append({"id": p.id, "name": p.name, "gender": p.gender, "has_live_script": live_version is not None, "live_script": live_version,
                        "scripts": store.live_scripts(p.id)})  # the live script of each family: [{family, version, label: "SOP script" | "Our script"}]
        return {"personas": out, "default": DEFAULT}

    @router.post("/api/script/status")
    def set_status(body: Mark):
        """Mark a version candidate (automated checks passed), stable (only from candidate, after the manual test calls) or deprecated, with a note and who
        marks it. Metadata only: no new version, the hash is unchanged. Only a stable version can be made live."""
        try:
            return store.mark(known(body.version), body.status, body.note, body.by)
        except ReadOnly as exc:
            raise HTTPException(403, {"code": "read_only", "reason": str(exc)})
        except Invalid as exc:
            raise HTTPException(422, {"code": "invalid", "errors": exc.errors})

    @router.post("/api/script/validate")
    def validate(body: Validate):
        """Advice only: check a version against the stable one before it (20+ analysed calls, no worse booked share, not-interested share, repeated asks
        or FAQ misses). Returns {version, passed, reasons, calls, previous_stable}; it never changes a status."""
        from voice_agent.learning import by_version  # noqa: PLC0415

        known(body.version)
        rows = by_version(data_dir) if data_dir is not None else {}
        try:
            if not store.editable:
                raise ReadOnly("the script store is read-only (no DATABASE_URL)")
            return store.validate(body.version, rows.get(body.version), rows.get(store.previous_stable(body.version) or ""))
        except ReadOnly as exc:
            raise HTTPException(403, {"code": "read_only", "reason": str(exc)})

    def make_live(version: str, rollback: bool = False):
        try:
            return store.set_live(known(version), rollback=rollback)
        except ReadOnly as exc:
            raise HTTPException(403, {"code": "read_only", "reason": str(exc)})
        except NotStable as exc:
            raise HTTPException(422, {"code": "not_stable", "status": exc.status, "reason": str(exc)})

    @router.post("/api/script/live")
    def live(body: Live):
        return make_live(body.version)

    @router.post("/api/script/rollback")
    def rollback(body: Live):  # the same step as `live`, on an older version (a deprecated one that was live before is allowed)
        return make_live(body.version, rollback=True)

    return router
