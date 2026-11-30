"""POST /api/calls/prewarm {lead_name}: synthesise the opening of a call while the operator is still dialling, so the first words come out at once.

The console calls it when the lead's name is known (before "Start call"). It returns at once and works in the background; it never fails the request and
never touches a call. The audio waits in memory for a few minutes and is used once by the call that says it (voice_agent.speech.tts.prewarm_*).
What is prewarmed: the opening line with the name (the first variant, which is the one a fresh call says) and "is that X?" asked again. Each costs a
few rupees' worth of live TTS only if the call never starts: a name is synthesised at most once a minute.
"""
import logging
import time
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks
from pydantic import BaseModel, field_validator

log = logging.getLogger(__name__)
LINES = ("greet_identity", "identity_again")
MIN_GAP_S = 60.0
SETTLE_S = 1.5  # wait this long and drop the request if a newer one arrived: names typed letter by letter are not all synthesised


class Prewarm(BaseModel):
    lead_name: str
    script_version: str | None = None
    persona: str | None = None  # who will speak (None = pari): the opening is prewarmed in that persona's name, voice and script

    @field_validator("lead_name")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("lead_name must not be blank")
        return v.strip()


def create_router(settings, script=None, tts_factory=None, library_factory=None, settle_s: float | None = None) -> APIRouter:
    """`script` (the live script store) gives the lines of the version a call will use; `tts_factory()` and `library_factory(tts, version)` are for tests."""
    router = APIRouter(prefix="/api/calls", tags=["calls"])
    recent: dict[str, float] = {}
    latest = {"token": 0}
    wait = SETTLE_S if settle_s is None else settle_s

    def for_persona(persona_id):
        """(the settings of a call with this persona, its id): another persona than pari has its own name and voice, never the server's cloned one."""
        from dataclasses import replace

        from voice_agent.personas import DEFAULT, load_persona

        who = load_persona(persona_id)
        if who.id == DEFAULT:
            return settings, who.id
        return replace(settings, agent_name=who.name, tts_speaker=who.tts_speaker or settings.tts_speaker, voice_id=who.voice_id), who.id

    def library(tts, version, call_settings=None, persona_id=None):
        if library_factory:
            return library_factory(tts, version)
        from voice_agent.lines import LineLibrary, assets_dir, content_path

        s = call_settings or settings
        if script is not None:
            return script.library(tts.voice_key, assets_dir(), s.agent_name, version, persona=persona_id)
        return LineLibrary.load(content_path(), tts.voice_key, assets_dir(), agent_name=s.agent_name)

    def work(lead_name: str, version: str | None, token: int, persona_id: str | None = None) -> None:
        time.sleep(wait)
        if token != latest["token"]:
            return  # the operator kept typing: a newer name will be prewarmed instead
        try:
            call_settings, who = for_persona(persona_id)
            tts = tts_factory() if tts_factory else __import__("voice_agent.speech.tts", fromlist=["Tts"]).Tts(call_settings)  # memory only: no disk cache root
            tts.add_private_terms(lead_name)
            lines, chars = library(tts, version, call_settings, who), 0
            for line_id in LINES:
                utt = lines.peek(line_id, "normal", name=lead_name, agent=call_settings.agent_name) if hasattr(lines, "peek") else None
                if utt is not None and not utt.audio_path:  # a line with a recording needs nothing
                    chars += tts.prewarm(utt.text, utt.tone)
            log.info("prewarmed the opening for a call: %d characters", chars)
        except Exception as exc:  # an optimisation: it must never break anything
            log.warning("prewarm failed: %r", exc)

    @router.post("/prewarm")
    def prewarm(body: Prewarm, background: BackgroundTasks):
        key = f"{body.lead_name.lower()}|{body.persona or ''}"  # (the same name for another persona is its own prewarm)
        now = time.monotonic()
        if now - recent.get(key, -1e9) < MIN_GAP_S:
            return {"status": "already"}
        recent[key] = now
        latest["token"] += 1
        background.add_task(work, body.lead_name, body.script_version, latest["token"], body.persona)
        return {"status": "started", "lines": list(LINES)}

    router.latest = latest  # (tests move it to stand in for a newer request)
    return router
