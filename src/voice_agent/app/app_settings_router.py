"""GET/PUT /api/settings and GET /api/settings/audit (TECH-92)."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from voice_agent.app_settings import AppSettings, Invalid


class Change(BaseModel):
    changes: dict
    by: str = ""


def create_router(settings: AppSettings) -> APIRouter:
    router = APIRouter()

    @router.get("/api/settings")
    def get_settings():
        return settings.describe()

    @router.put("/api/settings")
    def put_settings(body: Change):
        try:
            return settings.put(body.changes, body.by)
        except Invalid as exc:
            raise HTTPException(422, {"errors": exc.errors}) from None

    @router.get("/api/settings/audit")
    def audit(limit: int = 50, key: str | None = None):
        return settings.audit(limit, key)

    return router
