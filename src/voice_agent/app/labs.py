"""Labs (ITT-109): try one model at a time, or several side by side, without touching a call.

    GET  /api/labs               the labs, and which engines and models of each can answer right now
    POST /api/labs/listen        multipart: file (a PCM16 WAV), engines (comma list), channel, start, end, allow_paid
    WS   /api/labs/listen/live   ?engine=suno: send 16 kHz PCM16 chunks, get partial / final text back as it is heard (free listeners only)
    POST /api/labs/understand    {text, stage, prev, prev_customer, summary, version}: Samjho's reading of a line, next to what the rules make of it
    GET  /api/labs/choose/lines  ?script=: the approved lines of a script, to pick candidates from
    POST /api/labs/choose        {label, candidates, prev_line, summary, version, script}: Chuno ranks the candidate lines
    POST /api/labs/write         {customer, label, moves, script, persona}: Likho words a reply, with the checks and the approved-line fallback
    POST /api/labs/pipeline      start a call in memory; POST .../{id}/turn (text or audio) runs one customer line through every stage; DELETE .../{id} ends it

Nothing here writes to a call record, the training corpus, the model registry or the script: a lab only reads and runs. A listener that costs money (Sarvam) is
refused unless the request says allow_paid, and refused outright above the rupee cap, before any audio is sent.
"""
import asyncio
import io
import json
import os
import time
import wave
from collections.abc import Awaitable, Callable

import numpy as np
from fastapi import APIRouter, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field, field_validator

from voice_agent.evals.sarvam_runner import INR_PER_MIN

RATE = 16000
MAX_AUDIO_S = 60.0  # one lab run is one short clip, not a call
MAX_UPLOAD_BYTES = 12_000_000
ENGINE_TIMEOUT_S = 45.0
DEFAULT_MAX_INR = 5.0

Engine = Callable[[bytes], Awaitable[dict]]  # PCM16 16 kHz mono -> {"text", "final_ms", ...}


def decode_wav(data: bytes, channel: int = 0, start: float = 0.0, end: float | None = None) -> bytes:
    """A PCM16 WAV as PCM16 16 kHz mono bytes, one channel, optionally cut to [start, end] seconds. Raises ValueError for anything else."""
    from scipy.signal import resample_poly

    try:
        with wave.open(io.BytesIO(data)) as w:
            sr, channels, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
            frames = w.readframes(w.getnframes())
    except (wave.Error, EOFError) as exc:
        raise ValueError("not a readable WAV file") from exc
    if width != 2:
        raise ValueError("the WAV must be 16-bit PCM")
    if not 0 <= channel < channels:
        raise ValueError(f"channel {channel} does not exist: the file has {channels}")
    a = np.frombuffer(frames, np.int16).reshape(-1, channels)[:, channel].astype(np.float32) / 32768
    a = a[int(max(start, 0) * sr): int(end * sr) if end else None]
    if sr != RATE:
        a = resample_poly(a, RATE, sr)
    return (np.clip(a, -1, 1) * 32767).astype(np.int16).tobytes()


def suno_engine(settings, url: str | None = None) -> Engine:
    """A listener that speaks Suno's WebSocket protocol (Suno itself, or another engine such as Whisper behind the same server)."""

    async def run(pcm: bytes) -> dict:
        from voice_agent.speech.stt import Final, Partial, SttError
        from voice_agent.speech.suno import SunoSession

        async def audio():
            step = RATE * 2 // 5  # 200 ms chunks, sent as fast as the server takes them: the times below are the engine's, not real time
            for i in range(0, len(pcm), step):
                yield pcm[i: i + step]

        t0 = time.perf_counter()
        ms = lambda: round((time.perf_counter() - t0) * 1000)  # noqa: E731
        partials: list[str] = []
        finals: list[str] = []
        conf: list[dict] = []
        first = last = None
        errors: list[str] = []
        async for ev in SunoSession(settings, url=url).run(audio()):
            if isinstance(ev, Partial):
                partials.append(ev.text)
                first = ms() if first is None else first
            elif isinstance(ev, Final):
                finals.append(ev.text)
                last = ms()
                if ev.confidence:
                    conf.append(ev.confidence)
            elif isinstance(ev, SttError):
                errors.append(ev.message)
                if ev.fatal:
                    break
        if errors and not finals:
            raise RuntimeError(errors[-1])
        out = {"text": " ".join(t for t in finals if t).strip(), "partials": partials[-12:], "first_partial_ms": first, "final_ms": last}
        if conf:
            out["confidence"] = {"mean": round(sum(c.get("mean", 0) for c in conf) / len(conf), 3), "min": round(min(c.get("min", 0) for c in conf), 3)}
        return out

    return run


def sarvam_engine(settings, text_fn=None) -> Engine:
    """Sarvam's speech-to-text, the call the agent itself makes. The time is one request, network included: it is not comparable with a streaming listener's."""

    async def run(pcm: bytes) -> dict:
        fn = text_fn
        if fn is None:
            from voice_agent.speech.fallback import sarvam_turn_text as fn  # noqa: PLC0415
        t0 = time.perf_counter()
        text = await fn(settings, pcm)
        return {"text": text or "", "partials": [], "first_partial_ms": None, "final_ms": round((time.perf_counter() - t0) * 1000)}

    return run


def default_listeners(settings) -> tuple[dict[str, tuple[str, Engine]], set[str], dict[str, str | None]]:
    """({engine id: (label, engine)}, the ids that cost money, {engine id: websocket url or None}). LABS_LISTEN_URLS adds more Suno-protocol servers, e.g. {"whisper": "ws://127.0.0.1:8096"}."""
    from voice_agent.speech.suno import suno_url

    listeners: dict[str, tuple[str, Engine]] = {"suno": ("Samvaad Suno", suno_engine(settings))}
    urls: dict[str, str | None] = {"suno": suno_url()}
    try:
        extra = json.loads(os.environ.get("LABS_LISTEN_URLS") or "{}")
    except ValueError:
        extra = {}
    for name, url in (extra.items() if isinstance(extra, dict) else []):
        if isinstance(name, str) and isinstance(url, str) and name not in ("suno", "sarvam"):
            listeners[name] = (name.capitalize(), suno_engine(settings, url))
            urls[name] = url
    listeners["sarvam"] = ("Sarvam", sarvam_engine(settings))
    urls["sarvam"] = None
    return listeners, {"sarvam"}, urls


LIVE_MAX_BYTES = int(MAX_AUDIO_S * RATE * 2)  # one live run is at most MAX_AUDIO_S of audio
STAGES = ("identity", "opening", "interest", "bill", "meter", "roof_type", "roof_pipe", "roof_area", "property", "noc", "location", "name_match", "discom", "timeline", "finance")


class IntentModels:
    """Samjho's model files in DATA_DIR/models, loaded once per version. Read-only."""

    def __init__(self, data_dir):
        from voice_agent.train import registry

        self.directory = registry.models_dir(data_dir)
        self._cache: dict = {}

    def versions(self) -> dict:
        """The Samvaad releases on this machine, each with the Samjho version inside it."""
        from voice_agent.train.shadow import available_models, resolve_call_models

        try:
            found = available_models(self.directory)
            parts = {m["version"]: resolve_call_models(m["version"], self.directory) for m in found.get("models", [])}
            models = [{**m, "samjho": parts[m["version"]].get("intent"), "chuno": parts[m["version"]].get("chooser"), "likho": parts[m["version"]].get("writer")} for m in found.get("models", [])]
            return {"models": models, "default_model": found.get("default_model")}
        except Exception:  # noqa: BLE001 (no models folder on this machine)
            return {"models": [], "default_model": None}

    def get(self, version: str | None):
        """Samjho for a Samvaad release (or a plain Samjho version); the current one when none is asked for."""
        from voice_agent.train.shadow import load_shadow, resolve_call_models

        key = version or "current"
        if key not in self._cache:
            samjho = resolve_call_models(version, self.directory).get("intent")
            paths = ([self.directory / f"intent-{samjho}.joblib"] if samjho else []) + ([] if version else [self.directory / "intent-current.joblib"])
            self._cache[key] = next((m for p in paths if p.exists() and (m := load_shadow(p)) is not None), None)
        return self._cache[key]


class UnderstandBody(BaseModel):
    text: str = Field(max_length=500)
    stage: str | None = Field(default=None, max_length=30)
    prev: str | None = Field(default=None, max_length=300)  # the bot's previous line
    prev_customer: str | None = Field(default=None, max_length=300)
    summary: str | None = Field(default=None, max_length=300)
    version: str | None = Field(default=None, pattern=r"^[0-9][0-9A-Za-z._-]{0,20}$")

    @field_validator("text")
    @classmethod
    def _text(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("type or paste a line to read")
        return v


def read_intent(model, text: str, stage: str | None, context: dict) -> dict:
    """Samjho's reading of one line, the top candidates, whether the call flow would act on it, and what the deterministic rules make of the same line."""
    from voice_agent.nlu.parsers import parse_for_stage, parse_global
    from voice_agent.train.samvad import DECISIONS, DEFAULT_MIN_CONF, allowed_at, assist

    ctx = {k: v for k, v in {**context, "stage": stage}.items() if v}
    reading = model.timed_predict(text, ctx)
    probs = model.predict_proba([text], [ctx])[0]
    order = sorted(range(len(probs)), key=lambda i: -probs[i])[:5]
    top = [{"label": str(model.classes[i]), "confidence": round(float(probs[i]), 4)} for i in order]
    label = str(reading["label"])
    intent, detected = DECISIONS.get(label, (None, None))
    acts = assist(model, text, context, stage, DEFAULT_MIN_CONF) is not None
    rules: dict = {"global": None, "stage": None}
    try:
        g = parse_global(text)
        rules["global"] = g.value if g is not None else None
        st = parse_for_stage(stage, text) if stage else None
        if st is not None:
            rules["stage"] = {"intent": st.intent.value, "fields": {k: str(v) for k, v in st.fields.items()}}
    except Exception:  # noqa: BLE001 (a rule failing must not hide the model's reading)
        pass
    return {"label": label, "confidence": round(float(reading["confidence"]), 4), "ms": reading.get("ms"), "version": reading.get("model_version"), "top": top,
            "intent": intent, "detected": detected, "acts": acts, "min_conf": DEFAULT_MIN_CONF, "allowed_here": allowed_at(label, stage), "rules": rules}


def _default_instruction() -> str:
    from voice_agent.agent import DEFAULT_INSTRUCTION

    return DEFAULT_INSTRUCTION


def _labels() -> list[str]:
    from voice_agent.train.samvad import DECISIONS

    return list(DECISIONS)


class ChooseBody(BaseModel):
    label: str = Field(min_length=1, max_length=40)
    candidates: list[str] = Field(min_length=1, max_length=12)
    prev_line: str | None = Field(default=None, max_length=80)
    summary: str | None = Field(default=None, max_length=300)
    version: str | None = Field(default=None, pattern=r"^[0-9][0-9A-Za-z._-]{0,20}$")
    script: str = Field(default="live", max_length=40)


class WriteBody(BaseModel):
    customer: str = Field(min_length=1, max_length=500)
    label: str | None = Field(default=None, max_length=40)
    moves: list[str] = Field(min_length=1, max_length=6)
    script: str = Field(default="live", max_length=40)
    persona: str = Field(default="pari", pattern=r"^(pari|rohit)$")
    stage: str | None = Field(default=None, max_length=30)

    @field_validator("customer")
    @classmethod
    def _customer(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("type what the customer said")
        return v


class PipelineStartBody(BaseModel):
    script: str | None = Field(default=None, max_length=40)
    mode: str = Field(default="script", pattern=r"^(script|agent)$")
    instruction: str | None = Field(default=None, max_length=6000)
    allow_paid: bool = False
    lead_name: str | None = Field(default=None, max_length=60)


def create_router(settings, listeners=None, paid=None, urls=None, max_inr: float | None = None, reachable=None, session_factory=None, intent=None, choosers=None, writer=None, pipelines=None, agent_chat=None) -> APIRouter:
    """`listeners` {id: (label, engine)}, `paid` the ids that cost money, `urls` {id: websocket url or None}; `reachable(url)` is an async check; `session_factory(engine_id)` makes the live session (default: a SunoSession on the engine's url); `intent` has .versions() and .get(version) for Samjho. All default from `settings` and the environment."""
    if listeners is None:
        listeners, paid_default, urls_default = default_listeners(settings)
        paid = paid_default if paid is None else paid
        urls = urls_default if urls is None else urls
    paid = set(paid or ())
    urls = urls or {}
    cap = max_inr if max_inr is not None else float(os.environ.get("LABS_MAX_INR") or DEFAULT_MAX_INR)
    from voice_agent.app import labs_flow as flow

    data_dir = getattr(settings, "data_dir", "data")
    if intent is None:
        intent = IntentModels(data_dir)
    choosers = choosers or flow.ChooserModels(data_dir)
    writer = writer or flow.Writer(data_dir)

    async def hear(pcm: bytes) -> dict:
        return await listeners["suno"][1](pcm)

    if agent_chat is None:
        from voice_agent.nlu.interpreter import llm_enabled, sarvam_chat

        if getattr(settings, "sarvam_api_key", "") and llm_enabled():
            agent_chat = lambda: sarvam_chat(settings, temperature=0.3, max_tokens=400, json_mode=True)  # noqa: E731
    pipelines = pipelines or flow.Pipelines(intent, choosers, writer, listen=hear if "suno" in listeners else None, agent_chat=agent_chat)
    router = APIRouter(prefix="/api/labs")
    live_engines = [i for i in listeners if i not in paid and urls.get(i)]  # engines that speak the streaming protocol and are free

    async def is_up(engine_id: str) -> bool:
        url = urls.get(engine_id)
        if engine_id in paid:
            return bool(getattr(settings, "sarvam_api_key", ""))
        if url is None:
            return True
        check = reachable
        if check is None:
            from voice_agent.speech.suno import _available as check  # noqa: PLC0415
        try:
            return bool(await check(url, 1.0))
        except Exception:  # noqa: BLE001
            return False

    @router.get("")
    async def listing():
        up = await asyncio.gather(*(is_up(i) for i in listeners))
        engines = [{"id": i, "label": listeners[i][0], "available": ok, "paid": i in paid, "live": i in live_engines} for i, ok in zip(listeners, up)]
        models = await asyncio.get_running_loop().run_in_executor(None, intent.versions)
        loop = asyncio.get_running_loop()
        writer_up = await loop.run_in_executor(None, writer.available)
        return {"max_inr": cap, "labs": [
            {"id": "pipeline", "title": "Pipeline", "component": "Every stage", "status": "ready", "scripts": flow.script_names(),
             "agent_available": pipelines.agent_chat is not None, "default_instruction": _default_instruction(), "agent_cap_inr": pipelines.agent_cap_inr},
            {"id": "listen", "title": "Listen", "component": "Samvaad Suno", "status": "ready", "engines": engines},
            {"id": "understand", "title": "Understand", "component": "Samvaad Samjho", "status": "ready", "models": models.get("models", []),
             "default_model": models.get("default_model"), "stages": list(STAGES)},
            {"id": "choose", "title": "Choose", "component": "Samvaad Chuno", "status": "ready", "models": models.get("models", []), "default_model": models.get("default_model"),
             "scripts": flow.script_names(), "labels": sorted(_labels())},
            {"id": "write", "title": "Write", "component": "Samvaad Likho", "status": "ready", "scripts": flow.script_names(), "personas": ["pari", "rohit"],
             "writer_url": writer.url, "writer_available": writer_up, "stages": list(STAGES)},
            {"id": "speak", "title": "Speak", "component": "Samvaad Bolo", "status": "planned"},
        ]}

    @router.post("/listen")
    async def listen(file: UploadFile = File(...), engines: str = Form(...), channel: int = Form(0), start: float = Form(0.0),
                     end: float | None = Form(None), allow_paid: bool = Form(False)):
        ids = [e.strip() for e in engines.split(",") if e.strip()]
        if not ids:
            raise HTTPException(422, "pick at least one engine")
        unknown = [i for i in ids if i not in listeners]
        if unknown:
            raise HTTPException(422, f"unknown engine: {', '.join(unknown)}")
        raw = await file.read(MAX_UPLOAD_BYTES + 1)
        if len(raw) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "the file is too large for a lab run")
        try:
            pcm = decode_wav(raw, channel, start, end)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        audio_s = len(pcm) / 2 / RATE
        if audio_s < 0.2:
            raise HTTPException(422, "the clip is empty")
        if audio_s > MAX_AUDIO_S:
            raise HTTPException(422, f"the clip is {audio_s:.0f} s; a lab run takes at most {MAX_AUDIO_S:.0f} s")
        cost = round(audio_s / 60 * INR_PER_MIN, 2) if any(i in paid for i in ids) else 0.0
        if cost > cap:
            raise HTTPException(422, f"this run would cost about Rs {cost:.2f}, over the Rs {cap:g} cap: nothing was sent")
        if cost and not allow_paid:
            raise HTTPException(409, f"this run costs about Rs {cost:.2f} (Sarvam): send allow_paid to confirm")

        async def one(engine_id: str) -> dict:
            label, engine = listeners[engine_id]
            base = {"engine": engine_id, "label": label, "paid": engine_id in paid}
            try:
                out = await asyncio.wait_for(engine(pcm), ENGINE_TIMEOUT_S)
                return {**base, "ok": True, **out}
            except Exception as exc:  # noqa: BLE001 (one engine failing must not hide the others)
                return {**base, "ok": False, "error": str(exc) or type(exc).__name__}

        results = await asyncio.gather(*(one(i) for i in ids))
        return {"audio_s": round(audio_s, 2), "cost_inr": cost, "results": results}

    @router.websocket("/listen/live")
    async def live(ws: WebSocket, engine: str = "suno"):
        """Words as they are heard: the browser sends 16 kHz PCM16 chunks, the server answers with {"event": speech_start | speech_end | partial | final | error | done}. Nothing is stored."""
        await ws.accept()
        if engine not in live_engines:
            await ws.send_json({"event": "error", "message": f"{engine} cannot listen live"})
            await ws.close()
            return

        async def audio():
            got = 0
            while got < LIVE_MAX_BYTES:
                try:
                    msg = await ws.receive()
                except WebSocketDisconnect:
                    return
                if msg.get("type") == "websocket.disconnect" or msg.get("text") == "end":
                    return
                chunk = msg.get("bytes")
                if chunk:
                    got += len(chunk)
                    yield chunk

        if session_factory is not None:
            session = session_factory(engine)
        else:
            from voice_agent.speech.suno import SunoSession  # noqa: PLC0415

            session = SunoSession(settings, url=urls[engine])
        try:
            from voice_agent.speech.stt import Final, Partial, SpeechEnded, SpeechStarted, SttError  # noqa: PLC0415

            async for ev in session.run(audio()):
                if isinstance(ev, SpeechStarted):
                    out = {"event": "speech_start"}
                elif isinstance(ev, SpeechEnded):
                    out = {"event": "speech_end"}
                elif isinstance(ev, Partial):
                    out = {"event": "partial", "text": ev.text}
                elif isinstance(ev, Final):
                    out = {"event": "final", "text": ev.text, "confidence": ev.confidence}
                elif isinstance(ev, SttError):
                    out = {"event": "error", "message": ev.message}
                else:
                    continue
                await ws.send_json(out)
            await ws.send_json({"event": "done"})
        except (WebSocketDisconnect, RuntimeError):
            return
        except Exception as exc:  # noqa: BLE001
            try:
                await ws.send_json({"event": "error", "message": str(exc) or type(exc).__name__})
            except Exception:  # noqa: BLE001
                pass
        finally:
            try:
                await ws.close()
            except Exception:  # noqa: BLE001
                pass

    @router.post("/understand")
    async def understand(body: UnderstandBody):
        loop = asyncio.get_running_loop()
        model = await loop.run_in_executor(None, intent.get, body.version)
        if model is None:
            raise HTTPException(503, "no Samjho model is on this machine" if not body.version else f"Samjho {body.version} is not on this machine")
        context = {"prev": body.prev, "prev_customer": body.prev_customer, "summary": body.summary}
        try:
            return await loop.run_in_executor(None, read_intent, model, body.text, body.stage, context)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(500, f"Samjho could not read that line: {exc}")

    @router.get("/choose/lines")
    async def choose_lines(script: str = "live"):
        data = flow.load_script(script)
        return {"script": script, "table": flow.script_table(data), "lines": flow.line_options(data)}

    @router.post("/choose")
    async def choose(body: ChooseBody):
        loop = asyncio.get_running_loop()
        data = flow.load_script(body.script)
        texts = {o["id"]: o["text"] for o in flow.line_options(data)}
        unknown = [c for c in body.candidates if c not in texts]
        if unknown:
            raise HTTPException(422, f"not a line of script {body.script}: {', '.join(unknown)}")
        chooser, parts = await loop.run_in_executor(None, choosers.get, body.version)
        if chooser is None:
            raise HTTPException(503, "no Chuno model is on this machine" if not body.version else f"Chuno for Samvaad {body.version} is not on this machine")
        table = flow.script_table(data)
        out = await loop.run_in_executor(None, flow.rank_candidates, chooser, body.candidates, body.label, body.summary, body.prev_line, table)
        return {**out, "table": table, "controller_pick": body.candidates[0], "chuno": parts.get("chooser"), "texts": {i: texts[i] for i in body.candidates}}

    @router.post("/write")
    async def write(body: WriteBody):
        loop = asyncio.get_running_loop()
        if not await loop.run_in_executor(None, writer.available):
            raise HTTPException(503, f"Likho's server is not reachable at {writer.url}")
        data = flow.load_script(body.script)
        import copy as _copy
        import shutil
        import tempfile
        from pathlib import Path as _Path

        from voice_agent.lines import LineLibrary

        tmp = _Path(tempfile.mkdtemp(prefix="labs-write-"))
        try:
            lines = LineLibrary.from_data(_copy.deepcopy(data), "t", tmp)
            missing = [m for m in body.moves if not lines.has_line(m)]
            if missing:
                raise HTTPException(422, f"not a line of script {body.script}: {', '.join(missing)}")
            moves = [lines.line(m) for m in body.moves]
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        record = flow.lab_record(body.customer, body.label, body.stage)
        t0 = time.perf_counter()
        text, meta, gender = await writer.write(moves, record, body.persona, None)
        problems = flow.writer_problems(text, gender, body.customer, body.label) if text else []
        return {"written": text, "used": bool(text), "fallback": " ".join(u.text for u in moves), "checks": problems, "ms": round((time.perf_counter() - t0) * 1000),
                "meta": {k: meta.get(k) for k in ("source", "reason", "backend_used", "writer_version", "tokens_in", "tokens_out", "attempts") if meta.get(k) is not None}}

    @router.post("/pipeline")
    async def pipeline_start(body: PipelineStartBody):
        return await asyncio.get_running_loop().run_in_executor(None, pipelines.start, body.script, body.mode, body.instruction, body.allow_paid, body.lead_name)

    @router.post("/pipeline/{session_id}/turn")
    async def pipeline_turn(session_id: str, text: str | None = Form(None), file: UploadFile | None = File(None), writer_on: bool = Form(False, alias="writer")):
        pcm = None
        if file is not None:
            raw = await file.read(MAX_UPLOAD_BYTES + 1)
            if len(raw) > MAX_UPLOAD_BYTES:
                raise HTTPException(413, "the recording is too large")
            try:
                pcm = decode_wav(raw)
            except ValueError as exc:
                raise HTTPException(422, str(exc))
            if len(pcm) / 2 / RATE > MAX_AUDIO_S:
                raise HTTPException(422, f"a recording takes at most {MAX_AUDIO_S:.0f} s")
        return await pipelines.turn(session_id, text, pcm, writer_on)

    @router.delete("/pipeline/{session_id}", status_code=204)
    async def pipeline_end(session_id: str):
        pipelines.end(session_id)

    return router
