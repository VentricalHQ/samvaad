"""/api/human-calls: upload a human tele-caller's recording and learn from it (list, get, delete, audio).
Mounted with `app.include_router(create_router(HumanCallStore(data_dir), library, settings=settings, publish=bus.publish))`.
`library` must be the SAME ObjectionLibrary instance the /api/objections router uses."""
import asyncio
import functools
import logging
import uuid
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse

from voice_agent import human_calls
from voice_agent.human_calls import HumanCallStore
from voice_agent.objections import ObjectionLibrary
from voice_agent.speech import batch

log = logging.getLogger(__name__)

CHUNK = 1024 * 1024


def _problem(status: int, code: str, reason: str) -> HTTPException:
    return HTTPException(status, {"code": code, "reason": reason})


def create_router(store: HumanCallStore, library: ObjectionLibrary, *, settings=None, transcribe=None, chat=None, publish=None,
                  max_bytes: int = batch.MAX_BYTES, max_duration_s: float = batch.MAX_DURATION_S) -> APIRouter:
    """`settings` supplies the real Sarvam batch STT and the reviewer chat; `transcribe(path) -> segments` and `chat(messages) -> str`
    override them (tests). `publish(type, data)` is the event bus's: a `human_call` event {id, status, suggestions} on every step."""
    if transcribe is None:
        transcribe = functools.partial(batch.transcribe, settings=settings) if settings is not None else _no_stt
    if chat is None and settings is not None:
        from voice_agent.nlu.review import make_review_chat

        try:
            chat = make_review_chat(settings)
        except Exception as exc:
            log.warning("human calls: no language model (%r); uploads will fail at the analysis", exc)
    if store.fail_unfinished():
        log.warning("human calls: unfinished calls from a previous run were marked failed")
    router = APIRouter()

    def stored(call_id: str) -> dict:
        try:
            return store.read(call_id)
        except (FileNotFoundError, ValueError):
            raise HTTPException(404, "no such human call")

    @router.post("/api/human-calls", status_code=202)
    async def upload(file: UploadFile, background: BackgroundTasks, response: Response, dry_run: bool = False):
        name = file.filename or "call"
        ext = Path(name).suffix.lower()
        if ext not in batch.CODECS:
            raise _problem(422, "unsupported_format", "use an mp3, wav or m4a recording")
        store.root.mkdir(parents=True, exist_ok=True)
        tmp = store.root / f".upload-{uuid.uuid4().hex[:8]}{ext}"
        try:
            size = 0
            with tmp.open("wb") as out:
                while chunk := await file.read(CHUNK):
                    size += len(chunk)
                    if size > max_bytes:
                        raise _problem(413, "too_big", f"the recording is over {max_bytes // (1024 * 1024)} MB")
                    out.write(chunk)
            try:
                duration = await asyncio.to_thread(batch.audio_duration_s, tmp)
            except batch.BatchError as exc:
                raise _problem(422, "unreadable", str(exc))
            if duration > max_duration_s:
                raise _problem(422, "too_long", f"the recording is {duration / 60:.1f} min; the limit is {max_duration_s / 60:.0f} min")
            estimate = batch.estimate_inr(duration)
            if dry_run:
                response.status_code = 200
                return {"duration_s": round(duration, 1), "estimate_inr": round(estimate, 2)}
            call_id = store.create(name, tmp.read_bytes(), duration_s=round(duration, 1), estimate_inr=estimate)
        finally:
            tmp.unlink(missing_ok=True)
        background.add_task(human_calls.run_job, call_id, store=store, library=library, transcribe=transcribe, chat=chat, publish=publish)
        return store.read(call_id)

    @router.get("/api/human-calls")
    def list_calls():
        return {"items": store.list()}

    @router.get("/api/human-calls/{call_id}")
    def get_call(call_id: str):
        return stored(call_id)

    @router.get("/api/human-calls/{call_id}/audio")
    def audio(call_id: str):
        stored(call_id)
        try:
            return FileResponse(store.audio_path(call_id))
        except FileNotFoundError:
            raise HTTPException(404, "the recording is gone")

    @router.delete("/api/human-calls/{call_id}", status_code=204)
    def delete_call(call_id: str):
        try:
            found = human_calls.delete_call(store, library, call_id)
        except ValueError:
            found = False
        if not found:
            raise HTTPException(404, "no such human call")
        return Response(status_code=204)

    return router


def _no_stt(path):
    raise batch.BatchError("no speech-to-text is configured")
