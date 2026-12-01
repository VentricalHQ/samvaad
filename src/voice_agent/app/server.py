"""Operator console server: JSON + SSE under /api, built console served at /."""
import asyncio
import inspect
import json
import os
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, WebSocket
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from voice_agent.config import Settings
from voice_agent.events import EventBus
from voice_agent.flow.controller import OPTIONAL_STAGES, STAGES

CHECKOUT_DIST = Path(__file__).resolve().parents[3] / "console" / "dist"
_ID_RE = re.compile(r"^[\w-]+$")


class StartCall(BaseModel):
    lead_name: str
    mode: Literal["script", "natural", "agent"] | None = None  # None = the configured default; anything else is a 422
    script_version: str | None = None  # a saved script version for this call (None = the live one); see GET /api/call/options
    model_version: str | None = None  # the intent model for this call (Track B; None = the current one): passed to the session factory as given

    persona: str | None = None  # who speaks on this call (a persona id; None = pari): its name, voice and live script (GET /api/personas)
    instruction: str | None = Field(default=None, max_length=6000)  # mode "agent": the written instruction the agent follows (None = the lead-qualification one)
    brain: Literal["sarvam", "samvad"] | None = None  # the same switch under its clearer name: "samvad" = Samvaad end to end (its own models; Sarvam's chat only as the writer's backup), "sarvam" = as before
    speed: list[Literal["cache", "first_sentence", "race"]] | None = None  # "experimental speed" for Likho: which switches are ON for this call (default none: all OFF)
    listener: Literal["sarvam", "suno"] | None = None  # who hears the customer on this call: Sarvam's STT (default) or Samvaad Suno (Whisper on this Mac); Sarvam if Suno is down at call start
    writer_backend: Literal["sarvam", "samvad"] | None = None  # which model writes the replies on this call (default: the server's WRITER_BACKEND)
    writer_version: str | None = Field(default=None, pattern=r"^[0-9][0-9A-Za-z._-]{0,20}$")  # which Samvaad writer adapter version writes on this call (GET /api/call/options writer_versions: those whose server answers); None = the default server
    samvad_writes: bool | None = None  # Samvaad writes the words of the answers on this call (default off; the controller still decides the state and the move)
    samvad_led: bool | None = None  # Samvaad decides the questions for this call (needs a reply chooser; see GET /api/call/options)
    experimental_speed: bool | None = None  # guess the next line on the STT partials and prepare it (TECH-91; default: the Settings page's experimental_speed, off)
    stt_silence_ms: int | None = None  # end-of-turn silence for this call (Track B: 500 or 400; see GET /api/call/options)

    @field_validator("lead_name")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("lead_name is required")
        return v


def create_app(
    settings: Settings,
    bus: EventBus,
    store,
    session_factory: Callable[[str, str], object],
    replay=None,
    hub=None,
    objections=None,
    human_calls=None,
    script=None,
    models=None,
    gold=None,
    prewarm=None,
    voice_test=None,
    recording=None,
    corrections=None,
    scorecards=None,
    app_settings=None,
    candidates=None,
    candidate_sink=None,
    bots=None,
    call_options=None,
    leads=None,
    dataset=None,
    labs=None,
    dist_dir: Path | None = None,
) -> FastAPI:
    """session_factory(lead_name, mode) -> object with async run(), stop(), take_over(); mode is
    "script" or "natural" (the request's choice, else settings.conversation_mode).
    `replay` is the replayed record's path when started with --replay (shown in /api/health).
    `human_calls` is the /api/human-calls router (voice_agent.app.human_calls.create_router); it must have been built
    with the SAME ObjectionLibrary as the objections router, and is included before the catch-all too.
    `objections` is the /api/objections router (voice_agent.app.objections.create_router); it is
    included before the console's catch-all so the API is never answered with index.html.
    `dataset` is the read-only /api/dataset router over the training corpus (voice_agent.app.dataset.create_router; Track D), included before the catch-all.
    `script` is the /api/script router (voice_agent.app.script.create_router), included before the catch-all as well.
    `hub` is the AudioHub that bridges the browser's audio socket to the session; when given, a
    call can only start while a browser is connected. Replay runs without a hub."""
    app = FastAPI(title="Voice agent console")
    state: dict = {"session": None, "task": None}

    def running() -> bool:
        t = state["task"]
        return t is not None and not t.done()

    def active_call() -> dict | None:
        """{call_id, started_at, lead_name_masked} from POST /api/calls until the session ends, else None. call_id is None for the first moments, until the
        session has opened its record."""
        if not running():
            return None
        record = getattr(state["session"], "record", None)
        return {"call_id": getattr(record, "call_id", None), "started_at": getattr(record, "started_at", None) or state.get("started_at"),
                "lead_name_masked": False}

    async def run_session(session) -> None:
        try:
            await session.run()
        except Exception as e:  # the console must show failures, not die silently
            bus.publish("error", {"message": f"{type(e).__name__}: {e}"})

    @app.get("/api/health")
    def health():
        return {
            "mode": settings.mode,
            "input_device": settings.input_device,
            "output_device": settings.output_device,
            "agent_name": (getattr(getattr(state["session"], "record", None), "agent_name", None) if running() else None) or settings.agent_name,  # the running call's own
            "persona": getattr(getattr(state["session"], "record", None), "persona", None) if running() else None,
            "conversation_mode": settings.conversation_mode,
            "stages": [s for s in STAGES if s != "ended"],  # the console follows the controller's order
            "optional_stages": list(OPTIONAL_STAGES),  # shown muted in the stepper when unfilled
            "voice": "cloned" if settings.voice_id else settings.tts_speaker,
            "sarvam_key": bool(settings.sarvam_api_key),
            "replay": str(replay) if replay else None,
            "audio_connected": bool(hub.connected) if hub is not None else None,
            "active_call": active_call(),  # null when idle: a deploy must wait while this is set
        }

    @app.get("/api/events")
    async def events():
        async def stream():
            async for ev in bus.subscribe():
                yield f"data: {json.dumps(ev)}\n\n"

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    async def maybe_await(value):
        if inspect.isawaitable(value):
            await value

    @app.websocket("/api/audio")
    async def audio(ws: WebSocket):
        """Browser audio: binary mic chunks up; the hub sends format/PCM/stop messages down."""
        if hub is None or hub.connected:  # one browser at a time, or a second tab would steal the call
            await ws.close(code=4409)
            return
        await ws.accept()
        await maybe_await(hub.connect(ws.send_bytes, ws.send_json))
        try:
            while True:
                msg = await ws.receive()
                if msg["type"] == "websocket.disconnect":
                    break
                if msg.get("bytes") is not None:
                    await maybe_await(hub.feed_mic(msg["bytes"]))
        finally:
            await maybe_await(hub.disconnect())

    @app.get("/api/call/options")
    def get_call_options():
        """What a test call may be started with: {scripts: [{version, is_live}], default_script, ...}. One answer for every selector."""
        return call_options.as_dict() if call_options is not None else {"scripts": [], "default_script": None}

    @app.post("/api/calls")
    async def start_call(body: StartCall):
        if running():
            raise HTTPException(409, "a call is already running")
        if hub is not None and not hub.connected:
            raise HTTPException(409, "Open the audio panel and connect devices first")
        if (body.mode or settings.conversation_mode) == "natural" and not getattr(settings, "natural_mode", False):
            raise HTTPException(422, {"code": "natural_mode_disabled", "reason": "natural mode is disabled"})
        if (body.mode or settings.conversation_mode) == "agent":  # an instruction-led call: Sarvam's language model, Suno to listen, text to speak (no text-to-speech)
            from voice_agent.nlu.interpreter import llm_enabled  # noqa: PLC0415
            from voice_agent.speech import suno as _suno  # noqa: PLC0415

            if not (llm_enabled() and getattr(settings, "sarvam_api_key", "")):
                raise HTTPException(422, {"code": "agent_needs_llm", "reason": "an instruction-led call needs Sarvam's language model: set SARVAM_API_KEY and leave SARVAM_LLM on"})
            if not _suno.available():
                raise HTTPException(409, {"code": "suno_not_running", "reason": "an instruction-led call listens with Suno, and Suno is not running"})
        chosen = body.model_dump(exclude_none=True, exclude={"lead_name", "mode", "brain"})
        if body.brain and not body.writer_backend:
            chosen["writer_backend"] = body.brain  # "brain" is the clearer name for the same per-call switch (writer_backend still works)
        if body.samvad_led is None and call_options is not None and call_options.as_dict().get("samvad_led"):
            chosen["samvad_led"] = True  # Samvaad-led is the default when a chooser is loaded; an explicit false opts out
        if body.samvad_writes is None and call_options is not None and call_options.as_dict().get("default_samvad_writes"):
            chosen["samvad_writes"] = True  # Samvaad writes replies by default when its data files are there; an explicit false opts out
        if app_settings is not None:  # the saved settings are the defaults of what the call did not choose
            from voice_agent.app_settings import call_defaults  # noqa: PLC0415

            def live_script(persona, family):
                try:
                    return call_options.store.live(persona, family)["version"]
                except (KeyError, AttributeError):
                    return None

            chosen.update(call_defaults(app_settings, chosen, live_script))
        if chosen and call_options is not None and (reason := call_options.problem(chosen)):
            raise HTTPException(422, {"code": "invalid", "reason": reason})
        # (a factory that does not know the selectors is only given them when one was chosen)
        session = session_factory(body.lead_name, body.mode or settings.conversation_mode, **chosen)
        if app_settings is not None:  # the call keeps the settings it ran with (on its record), and the delay of its thinking filler
            from voice_agent.app_settings import settings_used  # noqa: PLC0415

            session.effective_settings = used = settings_used(app_settings, chosen)
            if getattr(session, "record", None) is not None:
                session.record.app_settings = used  # (the record is made when the session is built)
            if "filler_delay_s" in app_settings.saved() and hasattr(session, "filler_delay_s"):
                session.filler_delay_s = app_settings.saved()["filler_delay_s"]
        if candidate_sink is not None:
            session.candidate_sink = candidate_sink  # (a writer-spoken reply is kept for review: see CallSession._say_generated)
        state["session"] = session
        state["started_at"] = time.time()
        state["task"] = asyncio.create_task(run_session(session))
        return {"status": "started"}

    @app.post("/api/calls/current/stop")
    def stop_call():
        if not running():
            raise HTTPException(409, "no call is running")
        state["session"].stop()
        return {"status": "stopping"}

    @app.post("/api/calls/current/takeover")
    def takeover():
        if not running():
            raise HTTPException(409, "no call is running")
        state["session"].take_over()
        return {"status": "handover"}

    @app.get("/api/calls")
    def list_calls():
        return store.list()

    def load_or_404(call_id: str):
        if not _ID_RE.match(call_id):
            raise HTTPException(404, "call not found")
        try:
            return store.load(call_id)
        except FileNotFoundError:
            raise HTTPException(404, "call not found")

    @app.get("/api/calls/{call_id}")
    def get_call(call_id: str):
        return load_or_404(call_id).to_dict()

    @app.get("/api/calls/{call_id}/recording")
    def get_recording(call_id: str):
        if not _ID_RE.match(call_id):
            raise HTTPException(404, "recording not found")
        path = store.recording_path(call_id)
        if not path.is_file():
            raise HTTPException(404, "recording not found")
        return FileResponse(path, media_type="audio/wav")

    if objections is not None:
        app.include_router(objections)
    if leads is not None:  # /api/leads: leads the bot made itself (the owners tenants gave us)
        app.include_router(leads)
    if labs is not None:  # /api/labs: try one model, or several side by side, without touching a call (ITT-109)
        app.include_router(labs)
    if script is not None:  # /api/script: script versions (Track A)
        app.include_router(script)
    if human_calls is not None:  # /api/human-calls: upload a human call and learn from it
        app.include_router(human_calls)
    if prewarm is not None:  # POST /api/calls/prewarm: the opening line is synthesised while the operator dials (Track B)
        app.include_router(prewarm)
    if scorecards is not None:  # /api/calls/{id}/scorecard and /api/scorecards: how human the bot sounded (Track B)
        app.include_router(scorecards)
    if corrections is not None:  # POST /api/calls/{id}/corrections and /api/samvad/corrections: people correct Samvaad (Track B)
        app.include_router(corrections)
    if candidates is not None:  # /api/candidate-replies: the writer's spoken replies, to approve or reject (TECH-91)
        app.include_router(candidates)
    if recording is not None:  # /api/recording: lines of a stable script are recorded automatically (Track B)
        app.include_router(recording)
    if bots is not None:  # /api/bots: the Bots tab (TECH-92)
        app.include_router(bots)
    if app_settings is not None:  # /api/settings: the Settings page (TECH-92)
        from voice_agent.app.app_settings_router import create_router as settings_router  # noqa: PLC0415

        app.include_router(settings_router(app_settings))
    if voice_test is not None:  # /api/voice-test: the blind voice rating (Track B)
        app.include_router(voice_test)
    if gold is not None:  # /api/gold: the gold-set labelling screen (Track B)
        app.include_router(gold)
    if dataset is not None:  # /api/dataset: the corpus in Postgres, read-only (Track D)
        app.include_router(dataset)
    if models is not None:  # /api/models: the intent-classifier versions (read-only; Track B)
        app.include_router(models)

    # CONSOLE_DIST is needed when the package is installed rather than run from a checkout.
    dist = dist_dir or Path(os.environ.get("CONSOLE_DIST") or CHECKOUT_DIST)
    if (dist / "index.html").is_file():
        if (dist / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}")
        def spa(path: str):
            if path.startswith("api/"):
                raise HTTPException(404)
            candidate = (dist / path).resolve()
            if path and candidate.is_file() and dist.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(dist / "index.html")

    return app
