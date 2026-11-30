"""Record a script's lines when it goes stable (Track B): /api/recording.

A stable script version is the one customers hear, so its non-personalised line variants should be pre-recorded (wav + .key beside the line library) and not
synthesised live. The queue finds stable versions that have no job yet, works out what recording would cost (text already in the TTS cache is free),
and runs the job when the estimate is within the cap per run (RECORDING_CAP_INR, default ₹30); above it the job waits for POST .../approve.
Every job keeps its estimate and actual cost; they are in GET /api/recording for the Script page. Jobs are stored in DATA_DIR/recording/jobs.json.

    GET  /api/recording                    {cap_inr, jobs: [{version, state, estimate, result, ...}]}; also looks for stable versions with no job
    POST /api/recording/{version}/queue    queue a saved version by hand (a retry, or a version that is not stable)
    POST /api/recording/{version}/approve  run a job that is waiting because its estimate is over the cap
states: waiting_approval, running, done, failed
"""
import json
import threading
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from voice_agent import warm


class RecordingQueue:
    def __init__(self, data_dir, store, library_for, tts_factory, assets: Path, cap_inr: float = 30.0, background: bool = True):
        """`store.versions()` -> [{version, status}], `store.get(version)` raises KeyError for an unknown one; `library_for(version)` -> LineLibrary;
        `tts_factory(version)` -> the Tts of the voice that script's persona speaks in (with the disk cache on); `assets` is where the wavs go (ASSETS_DIR)."""
        self.path = Path(data_dir) / "recording" / "jobs.json"
        self.store, self.library_for, self.tts_factory, self.assets = store, library_for, tts_factory, Path(assets)
        self.cap_inr, self.background = cap_inr, background
        self._lock = threading.RLock()
        self._run_lock = threading.Lock()  # one recording at a time
        self.jobs: dict[str, dict] = json.loads(self.path.read_text(encoding="utf-8")) if self.path.is_file() else {}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.jobs, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def scan(self) -> None:
        """Queue every stable version that has no job yet."""
        with self._lock:
            for row in self.store.versions():
                if row.get("status") == "stable" and row["version"] not in self.jobs:
                    self.queue(row["version"])

    def queue(self, version: str) -> dict:
        """Work out the cost (no spend) and start the job, or leave it waiting when the estimate is over the cap. KeyError for an unknown version."""
        self.store.get(version)
        with self._lock:
            if self.jobs.get(version, {}).get("state") in ("running",):
                return self.jobs[version]
            tts = self.tts_factory(version)
            jobs = warm.line_jobs(self.library_for(version), self.assets, tts.voice_key)
            estimate = warm.estimate_lines(tts, jobs)
            over = estimate["inr"] > self.cap_inr
            self.jobs[version] = {"version": version, "state": "waiting_approval" if over else "running", "estimate": estimate, "cap_inr": self.cap_inr,
                                  "queued_at": time.time(), "result": None}
            self._save()
            if not over:
                self._start(version)
            return self.jobs[version]

    def approve(self, version: str) -> dict:
        with self._lock:
            job = self.jobs.get(version)
            if not job or job["state"] != "waiting_approval":
                raise ValueError("nothing is waiting for approval")
            job["state"] = "running"
            self._save()
            self._start(version)
            return job

    def _start(self, version: str) -> None:
        if self.background:
            threading.Thread(target=self._run, args=(version,), daemon=True).start()
        else:
            self._run(version)

    def _run(self, version: str) -> None:
        with self._run_lock:
            try:
                tts = self.tts_factory(version)
                jobs = warm.line_jobs(self.library_for(version), self.assets, tts.voice_key)  # again: another job may have recorded some meanwhile
                result = warm.record_lines(tts, jobs, cap_inr=float("inf"))  # the cap was checked on the estimate; the approval covers the rest
                state = "done" if not result["failed"] else "failed"
            except Exception as exc:  # a job never takes the server down
                result, state = {"written": 0, "chars": 0, "inr": 0.0, "failed": 1, "error": f"{type(exc).__name__}: {exc}"[:200]}, "failed"
            with self._lock:
                self.jobs[version].update(state=state, result=result, finished_at=time.time())
                self._save()

    def listing(self) -> dict:
        self.scan()
        with self._lock:
            return {"cap_inr": self.cap_inr, "jobs": sorted(self.jobs.values(), key=lambda j: j["queued_at"], reverse=True)}


# Which recorded lines let someone hear a persona: a greeting-type line, an empathy line and a close, in that order. First match wins; a line with a
# placeholder is never recorded, so it never appears. A persona whose script has none of them simply has fewer samples.
GREETING_IDS = ("intro", "enquiry_check", "pitch_visit")
CLOSE_IDS = ("close_offer", "goodbye", "callback_close", "nq_close")


def recorded_samples(library, assets: Path) -> list[dict]:
    """Up to three short lines of this script whose wav is already recorded (and current), for the console's "Hear voice". Never synthesises anything."""
    missing = {j["wav"] for j in warm.line_jobs(library, assets, library.voice_key)}
    rows = [r for r in library.all_static() if assets / library.voice_key / f"{r[0]}__{r[1]}__{r[2]}.wav" not in missing]

    def first(pred):
        return next((r for r in rows if pred(r)), None)

    picks = [("greeting", next((r for i in GREETING_IDS if (r := first(lambda x, i=i: x[0] == i and x[1] == "normal"))), None)),
             ("empathy", first(lambda x: x[1] == "empathetic" and "समझ" in x[4]) or first(lambda x: x[1] == "empathetic")),
             ("close", next((r for i in CLOSE_IDS if (r := first(lambda x, i=i: x[0] == i and x[1] == "normal"))), None))]
    return [{"kind": kind, "line_id": r[0], "mood": r[1], "n": r[2], "text": r[4]} for kind, r in picks if r]


def create_router(queue: RecordingQueue) -> APIRouter:
    router = APIRouter()

    def samples_of(persona_id: str) -> tuple[str | None, list[dict], object | None]:
        from voice_agent.personas import load_persona

        try:
            load_persona(persona_id)
        except KeyError:
            raise HTTPException(404, f"no persona {persona_id}")
        try:
            version = queue.store.live(persona_id)["version"]
        except KeyError:
            return None, [], None  # nothing live for this persona: nothing to play
        library = queue.library_for(version)
        return version, recorded_samples(library, queue.assets), library

    @router.get("/api/personas/{persona_id}/samples")
    def persona_samples(persona_id: str):
        """What to play for "Hear voice": [{kind, line_id, text, url}] from this persona's live script, already recorded (no live TTS)."""
        version, samples, _ = samples_of(persona_id)
        return [{"kind": x["kind"], "line_id": x["line_id"], "text": x["text"], "url": f"/api/personas/{persona_id}/samples/{x['line_id']}/{x['mood']}/{x['n']}"} for x in samples]

    @router.get("/api/personas/{persona_id}/samples/{line_id}/{mood}/{n}")
    def persona_sample_audio(persona_id: str, line_id: str, mood: str, n: int):
        _, samples, library = samples_of(persona_id)
        if not any(x["line_id"] == line_id and x["mood"] == mood and x["n"] == n for x in samples):  # only the lines listed above, never a path from the URL
            raise HTTPException(404, "no such sample")
        return FileResponse(queue.assets / library.voice_key / f"{line_id}__{mood}__{n}.wav", media_type="audio/wav")

    @router.get("/api/recording")
    def listing():
        return queue.listing()

    @router.post("/api/recording/{version}/queue")
    def queue_version(version: str):
        try:
            return queue.queue(version)
        except KeyError:
            raise HTTPException(404, f"no script version {version}")

    @router.post("/api/recording/{version}/approve")
    def approve(version: str):
        try:
            return queue.approve(version)
        except ValueError as exc:
            raise HTTPException(409, str(exc))

    return router
