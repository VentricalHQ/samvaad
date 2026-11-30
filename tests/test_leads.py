"""The leads the bot makes: the owner of a house, from a tenant who cannot get the owner's permission."""
import os
import uuid
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from voice_agent.app.leads import create_router
from voice_agent.flow.record import CallRecord
from voice_agent.leads import JsonLeads, PgLeads, SOURCE_OWNER_REFERRAL, after_call, lead_from_call, open_leads

PG = os.environ.get("TEST_DATABASE_URL")


@pytest.fixture(params=["json", pytest.param("pg", marks=pytest.mark.skipif(not PG, reason="TEST_DATABASE_URL not set"))])
def leads(request, tmp_path):
    if request.param == "json":
        yield JsonLeads(tmp_path)
    else:
        store = PgLeads(PG, schema=f"t_{uuid.uuid4().hex[:8]}")
        yield store
        store.drop()


def call(**fields):
    rec = CallRecord(call_id="c1", lead_name="Ramesh", started_at=0.0)
    rec.fields.update(city="Pune", pincode="411038", **fields)
    return rec


def test_a_call_with_the_owners_details_makes_one_referral_lead():
    lead = lead_from_call(call(owner_name="Suresh Patil", owner_phone="9876543210"))
    assert lead == {"name": "Suresh Patil", "phone": "9876543210", "address": "", "city": "Pune", "pincode": "411038", "source": SOURCE_OWNER_REFERRAL,
                    "referred_by": "Ramesh", "created_from_call": "c1"}
    assert lead_from_call(call()) is None
    assert lead_from_call(call(owner_name="Suresh"))["phone"] == "" and lead_from_call(call(owner_phone="9876543210"))["name"] == ""


def test_the_lead_is_stored_listed_and_made_once_per_call(leads):
    first = after_call(call(owner_name="Suresh", owner_phone="9876543210"), leads)
    again = after_call(call(owner_name="Suresh", owner_phone="9876543210"), leads)
    assert first["lead_id"] == again["lead_id"] and len(leads.list()) == 1
    row = leads.get(first["lead_id"])
    assert row["name"] == "Suresh" and row["phone"] == "9876543210" and row["status"] == "new" and row["created_at"]
    other = CallRecord(call_id="c2", lead_name="Anil", started_at=0.0)
    other.fields.update(owner_phone="9123456780")
    after_call(other, leads)
    assert [r["created_from_call"] for r in leads.list()] == ["c2", "c1"] or {r["created_from_call"] for r in leads.list()} == {"c1", "c2"}
    assert len(leads.list(source="owner_referral")) == 2 and leads.list(source="nothing") == []


def test_no_owner_details_makes_no_lead(leads):
    assert after_call(call(), leads) is None and leads.list() == []


def test_a_lead_that_cannot_be_saved_never_breaks_the_calls_ending():
    class Broken:
        def add(self, lead):
            raise RuntimeError("db down")

    assert after_call(call(owner_name="Suresh"), Broken()) is None


def test_the_api_lists_and_shows_the_leads(leads):
    made = after_call(call(owner_name="Suresh", owner_phone="9876543210"), leads)
    app = FastAPI()
    app.include_router(create_router(leads))
    client = TestClient(app)
    body = client.get("/api/leads", params={"source": "owner_referral"}).json()
    assert [l["lead_id"] for l in body["leads"]] == [made["lead_id"]] and body["leads"][0]["referred_by"] == "Ramesh"
    assert client.get(f"/api/leads/{made['lead_id']}").json()["phone"] == "9876543210"
    assert client.get("/api/leads/nope").status_code == 404 and client.get("/api/leads", params={"limit": 0}).status_code == 422


def test_without_a_database_url_the_leads_are_a_json_file_and_a_test_run_never_reaches_the_environments_database(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://nobody@127.0.0.1:1/none")
    assert isinstance(open_leads(SimpleNamespace(data_dir=tmp_path)), JsonLeads)
