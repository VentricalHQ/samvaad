"""/api/bots: the Bots tab (TECH-92). Versions, candidates, status, live, rollback and a paid voice sample."""
import base64
import io
import wave

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from voice_agent.bots import FORMALITY, GENDERS, LANGUAGES, RANGES, WARMTH, BotStore, Conflict, Invalid, NotFound, NotStable

TTS_PER_CHAR = 2 / 1000  # ₹ per character, as a call's own accounting (session.TTS_PER_CHAR)


class New(BaseModel):
    id: str
    content: dict
    note: str = ""
    by: str = ""


class Change(BaseModel):
    changes: dict
    note: str = ""
    by: str = ""
    base_version: str | None = None


class Status(BaseModel):
    version: str
    status: str
    note: str = ""
    by: str = ""


class Live(BaseModel):
    version: str
    by: str = ""


class Sample(BaseModel):
    version: str | None = None
    text: str | None = None
    by: str = ""


def wav_b64(pcm, rate: int) -> str:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return base64.b64encode(buf.getvalue()).decode()


def create_router(bots: BotStore, scripts_of_persona=None, synth=None, audit=None, speakers=None) -> APIRouter:
    """`scripts_of_persona(id)` -> [{family, version, label}]; `synth(content, text)` -> (pcm int16 array, rate): the Sarvam voice of that version (only called when a person
    clicks); `audit(key, old, new, by)`; `speakers()` -> the stock speaker names."""
    router = APIRouter()

    def writable() -> None:
        if not bots.editable:
            raise HTTPException(409, "the bots are read-only here: there is no database (they are read from content/personas/*.yaml)")

    def problem(exc: Invalid) -> HTTPException:
        return HTTPException(422, {"errors": exc.errors})

    def not_found(exc) -> HTTPException:
        return HTTPException(404, f"no such bot or version: {exc}")

    def summary(bot_id: str) -> dict:
        versions = bots.versions(bot_id)
        live = bots.live(bot_id)
        shown = live or versions[0]
        c = shown["content"]
        return {"id": bot_id, "name": c["name"], "gender": c["gender"], "language": c.get("language", "hi-IN"), "live_version": live["version"] if live else None,
                "status": shown["status"], "voice": {k: c["voice"].get(k) for k in ("tts_speaker", "voice_id", "pace", "pitch", "temperature")}, "versions": len(versions),
                "scripts": scripts_of_persona(bot_id) if scripts_of_persona else []}

    @router.get("/api/bots/options")
    def options():
        def opts(values):
            return [{"value": v, "label": v.replace("_", " ").title()} for v in values]

        return {"languages": LANGUAGES, "genders": opts(GENDERS), "warmth": opts(WARMTH), "formality": opts(FORMALITY), "tts_speakers": [{"value": s, "label": s} for s in (speakers() if speakers else [])],
                "ranges": {k: list(v) for k, v in RANGES.items()}, "tts_inr_per_1000_chars": round(TTS_PER_CHAR * 1000, 4), "editable": bots.editable}

    @router.get("/api/bots")
    def list_bots():
        return {"bots": [summary(i) for i in bots.ids()], "editable": bots.editable}

    @router.get("/api/bots/{bot_id}/versions")
    def versions(bot_id: str):
        try:
            return bots.versions(bot_id)
        except NotFound as exc:
            raise not_found(exc) from None

    @router.post("/api/bots", status_code=201)
    def create(body: New):
        writable()
        try:
            return bots.create(body.id, body.content, body.note, body.by)
        except Invalid as exc:
            raise problem(exc) from None
        except Conflict as exc:
            raise HTTPException(409, str(exc)) from None

    @router.put("/api/bots/{bot_id}", status_code=201)
    def update(bot_id: str, body: Change):
        writable()
        try:
            return bots.update(bot_id, body.changes, body.note, body.by, body.base_version)
        except NotFound as exc:
            raise not_found(exc) from None
        except Invalid as exc:
            raise problem(exc) from None
        except Conflict as exc:
            raise HTTPException(409, str(exc)) from None

    @router.post("/api/bots/{bot_id}/status")
    def status(bot_id: str, body: Status):
        writable()
        try:
            return bots.mark(bot_id, body.version, body.status, body.note, body.by)
        except NotFound as exc:
            raise not_found(exc) from None
        except Invalid as exc:
            raise problem(exc) from None

    def go_live(bot_id: str, body: Live, rollback: bool):
        writable()
        try:
            return bots.set_live(bot_id, body.version, body.by, rollback=rollback)
        except NotFound as exc:
            raise not_found(exc) from None
        except NotStable as exc:
            raise HTTPException(409, str(exc)) from None
        except Invalid as exc:
            raise problem(exc) from None

    @router.post("/api/bots/{bot_id}/live")
    def live(bot_id: str, body: Live):
        return go_live(bot_id, body, False)

    @router.post("/api/bots/{bot_id}/rollback")
    def rollback(bot_id: str, body: Live):
        return go_live(bot_id, body, True)

    @router.post("/api/bots/{bot_id}/sample")
    def sample(bot_id: str, body: Sample):
        """One sample line in that version's voice. Sarvam TTS: it costs money, so it only runs when this is called; the cost is returned and recorded in the audit log."""
        try:
            row = bots.get(bot_id, body.version) if body.version else (bots.live(bot_id) or bots.versions(bot_id)[0])
        except NotFound as exc:
            raise not_found(exc) from None
        if synth is None:
            raise HTTPException(503, "no voice is configured on this server")
        text = (body.text or row["content"]["voice"].get("sample_text") or "").strip()
        if not text or len(text) > 300:
            raise HTTPException(422, {"errors": [{"field": "text", "reason": "a sample line of 1 to 300 characters is needed"}]})
        try:
            pcm, rate = synth(row["content"], text)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(502, f"the voice could not make the sample: {exc}") from None
        cost = round(len(text) * TTS_PER_CHAR, 4)
        if audit is not None:
            audit(f"bot:{bot_id}", None, {"sample": row["version"], "chars": len(text), "cost_inr": cost}, (body.by or "console").strip())
        return {"audio_b64": wav_b64(pcm, rate), "text": text, "chars": len(text), "cost_inr": cost, "version": row["version"]}

    return router
