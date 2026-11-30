"""/api/gold: the labelling screen's API for the gold set (see voice_agent.train.gold).

    GET  /api/gold/candidates[?unlabelled=1&offset=&limit=]   {total, labels, candidates: [{id, text, prev, prev_customer, llm_label, label}]}
    POST /api/gold/{id}  {"label": "price"}                    confirms (or {"label": null} clears); returns the new progress
    GET  /api/gold/progress                                    {candidates, confirmed, remaining, target, active, by_label, agree_with_llm_pct}
Candidates hold masked corpus text: the file stays on the machine and out of git.
"""
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from voice_agent.train.gold import GoldStore


class Confirm(BaseModel):
    label: str | None = None


def create_router(data_dir: str | Path | None = None) -> APIRouter:
    import os

    store = GoldStore(data_dir or os.environ.get("DATA_DIR") or "data")
    router = APIRouter(prefix="/api/gold", tags=["gold"])

    @router.get("/candidates")
    def candidates(unlabelled: int = 0, offset: int = 0, limit: int = 200):
        return store.listing(bool(unlabelled), max(offset, 0), max(1, min(limit, 500)))

    @router.get("/progress")
    def progress():
        return store.progress()

    @router.post("/{cid}")
    def confirm(cid: str, body: Confirm):
        try:
            return store.confirm(cid, body.label)
        except KeyError:
            raise HTTPException(404, f"no such candidate: {cid}")
        except ValueError as exc:
            raise HTTPException(422, str(exc))

    return router
