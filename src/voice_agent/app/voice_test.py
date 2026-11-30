"""The blind voice test (Track B): GET /api/voice-test, GET /api/voice-test/audio/<file>, POST /api/voice-test/rating, GET /api/voice-test/results.

DATA_DIR/voice_test/ holds <letter>_<line>.wav for every voice (a letter is all a rater sees), lines.json {line id: text} and the ratings (ratings.jsonl).
KEY.json (which letter is which speaker) is never read, listed or served: it stays off the pod. A rater gives each voice on each line a score 1-5
and names one favourite voice; the latest rating from a rater for the same voice and line wins.
"""
import json
import re
import threading
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, field_validator, model_validator

_WAV = re.compile(r"^([A-Za-z0-9]+)_([A-Za-z0-9_]+)\.wav$")


class Rating(BaseModel):
    rater: str
    letter: str | None = None
    line: str | None = None
    score: int | None = None
    favourite: str | None = None

    @field_validator("rater")
    @classmethod
    def _rater(cls, v: str) -> str:
        v = v.strip()
        if not v or len(v) > 60:
            raise ValueError("rater is required (at most 60 characters)")
        return v

    @model_validator(mode="after")
    def _one_kind(self):
        if self.favourite is None and not (self.letter and self.line and self.score is not None):
            raise ValueError("give letter, line and score, or favourite")
        if self.score is not None and not 1 <= self.score <= 5:
            raise ValueError("score is 1 to 5")
        return self


def create_router(data_dir: str | Path | None = None) -> APIRouter:
    router = APIRouter(prefix="/api/voice-test")
    root = Path(data_dir or "data") / "voice_test"
    lock = threading.Lock()

    def lines() -> list[dict]:
        try:
            raw = json.loads((root / "lines.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        return [{"id": k, "text": v} for k, v in raw.items()]

    def clips() -> dict[str, dict[str, str]]:
        found: dict[str, dict[str, str]] = {}
        for f in sorted(root.glob("*.wav")) if root.is_dir() else []:
            m = _WAV.match(f.name)
            if m:
                found.setdefault(m.group(1), {})[m.group(2)] = f"/api/voice-test/audio/{f.name}"
        return found

    def ratings() -> list[dict]:
        path = root / "ratings.jsonl"
        out = []
        for row in path.read_text(encoding="utf-8").splitlines() if path.is_file() else []:
            try:
                out.append(json.loads(row))
            except ValueError:
                continue
        return out

    @router.get("")
    def listing():
        by_letter, order = clips(), [ln["id"] for ln in lines()]
        return {"lines": lines(), "voices": [{"letter": letter, "audio": {i: by_letter[letter][i] for i in order if i in by_letter[letter]}} for letter in by_letter]}

    @router.get("/audio/{name}")
    def audio(name: str):
        if not _WAV.match(name) or not (root / name).is_file():
            raise HTTPException(404, "no such clip")
        return FileResponse(root / name, media_type="audio/wav")

    @router.post("/rating")
    def rate(body: Rating):
        letters, line_ids = clips(), {ln["id"] for ln in lines()}
        for letter in (body.letter, body.favourite):
            if letter is not None and letter not in letters:
                raise HTTPException(422, f"unknown voice {letter!r}")
        if body.line is not None and body.line not in line_ids:
            raise HTTPException(422, f"unknown line {body.line!r}")
        row = body.model_dump(exclude_none=True)
        with lock:
            root.mkdir(parents=True, exist_ok=True)
            with open(root / "ratings.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return {"status": "saved"}

    @router.get("/results")
    def results():
        rows, latest, favourite = ratings(), {}, {}
        for r in rows:  # the latest rating from a rater for a voice and line wins
            if "favourite" in r:
                favourite[r["rater"]] = r["favourite"]
            elif "score" in r:
                latest[(r["rater"], r["letter"], r["line"])] = r["score"]
        voices = []
        for letter in clips():
            per_line: dict[str, list[int]] = {}
            for (_, lt, line), score in latest.items():
                if lt == letter:
                    per_line.setdefault(line, []).append(score)
            allscores = [s for v in per_line.values() for s in v]
            voices.append({"letter": letter, "mean": round(sum(allscores) / len(allscores), 2) if allscores else None, "n": len(allscores),
                           "lines": {k: {"mean": round(sum(v) / len(v), 2), "n": len(v)} for k, v in per_line.items()},
                           "favourites": sum(1 for f in favourite.values() if f == letter)})
        return {"voices": voices, "raters": len({r["rater"] for r in rows})}

    return router
