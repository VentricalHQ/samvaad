"""/api/leads: leads the bot made itself (for now the "Referred leads" list: owners a tenant gave us). Operational data: names and phone numbers."""
from fastapi import APIRouter, HTTPException, Query


def create_router(leads) -> APIRouter:
    router = APIRouter()

    @router.get("/api/leads")
    def list_leads(source: str | None = None, limit: int = Query(200, ge=1, le=1000)):
        """Newest first: [{lead_id, name, phone, address, city, pincode, source, referred_by, created_from_call, status, created_at}]."""
        return {"leads": leads.list(source, limit)}

    @router.get("/api/leads/{lead_id}")
    def get_lead(lead_id: str):
        lead = leads.get(lead_id)
        if lead is None:
            raise HTTPException(404, {"code": "not_found", "reason": f"no lead {lead_id}"})
        return lead

    return router
