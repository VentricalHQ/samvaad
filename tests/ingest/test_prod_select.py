"""Choosing which prod calls to transcribe: buckets good / average / bad, agent tiers, one call per lead, Hindi regions only."""
import random

import pytest

from voice_agent.ingest import prod_select as ps


@pytest.mark.parametrize("raw, expected", [("00:04:55", 295), ("00:02:00", 120), ("01:00:01", 3601), ("", None), (None, None), ("4:55", None), ("00:00:xx", None)])
def test_parse_duration(raw, expected):
    assert ps.parse_duration(raw) == expected


def row(i, agent="a1", disp="Call Later", stage="Call Later", dur=300, lead=None):
    return {"ref": f"r{i}", "lead_id": lead or f"L{i}", "agent": agent, "disposition": disp, "stage": stage, "duration_s": dur}


def test_agents_are_tiered_by_meetings_booked():
    rows = [row(i, agent=f"top{i % 2}", disp="Meeting Scheduled") for i in range(10)] + [row(100 + i, agent="mid", disp="Meeting Scheduled") for i in range(3)] + \
           [row(200 + i, agent="low") for i in range(5)]
    tiers = ps.agent_tiers(rows, top_n=2)
    assert tiers["top0"] == tiers["top1"] == "top" and tiers["mid"] == "mid" and tiers["low"] == "low"


def lead_info(ids):
    return {i: {"state": "Uttar Pradesh", "stage": "x"} for i in ids}


def population():
    rows = []
    rows += [row(i, agent=f"top{i % 3}", disp="Meeting Scheduled") for i in range(300)]                             # good candidates (top agents)
    rows += [row(1000 + i, agent=f"mid{i % 4}", disp="Call Later" if i % 2 else "GENRAL ENQUIRY") for i in range(200)]
    rows += [row(2000 + i, agent=f"mid{i % 4}", disp="Call Later", stage="Lead - Not Interested") for i in range(100)]
    rows += [row(3000 + i, agent="low", disp="Call Later") for i in range(50)]
    rows += [row(4000 + i, agent="mid0", disp="Meeting Scheduled", dur=60) for i in range(10)]                      # too short: never chosen
    return rows


def test_plan_fills_the_buckets_one_call_per_lead_in_hindi_regions_only():
    rows = population()
    rows += [row(5000 + i, agent="top0", disp="Meeting Scheduled") for i in range(40)]
    info = lambda ids: {i: {"state": "Maharashtra" if i.startswith("L5") else "Uttar Pradesh"} for i in ids}   # noqa: E731
    plan = ps.plan(rows, info, targets={"good": 30, "average": 15, "bad": 10}, rng=random.Random(1), top_n=3)
    by = {q: [p for p in plan if p["quality"] == q] for q in ("good", "average", "bad")}
    assert (len(by["good"]), len(by["average"]), len(by["bad"])) == (30, 15, 10)
    assert len({p["lead_id"] for p in plan}) == len(plan)                                                     # one per lead
    assert all(p["state"] == "Uttar Pradesh" for p in plan) and not any(p["lead_id"].startswith("L5") for p in plan)
    assert all(p["agent_tier"] == "top" and p["disposition"] == "Meeting Scheduled" for p in by["good"])
    assert all(p["agent_tier"] == "mid" and p["disposition"] in ("Call Later", "GENRAL ENQUIRY") for p in by["average"])
    assert all(p["stage"] in ps.BAD_STAGES for p in by["bad"])
    assert all(120 <= p["duration_s"] <= 600 for p in plan)


def test_plan_is_reproducible_and_reports_a_shortfall():
    rows = population()
    a = ps.plan(rows, lead_info, targets={"good": 5, "average": 5, "bad": 5}, rng=random.Random(7), top_n=3)
    b = ps.plan(rows, lead_info, targets={"good": 5, "average": 5, "bad": 5}, rng=random.Random(7), top_n=3)
    assert [p["ref"] for p in a] == [p["ref"] for p in b]
    short = ps.plan(rows, lead_info, targets={"good": 5000, "average": 5, "bad": 5}, rng=random.Random(7), top_n=3)
    assert len([p for p in short if p["quality"] == "good"]) == 300                                            # takes what exists
    assert ps.summarize(short)["by_quality"]["good"] == 300


def test_hindi_state_check():
    assert ps.hindi_region("Uttar Pradesh") and ps.hindi_region("delhi") and ps.hindi_region("Madhya Pradesh")
    assert not ps.hindi_region("Maharashtra") and not ps.hindi_region("Karnataka") and not ps.hindi_region(None) and not ps.hindi_region("")


def test_call_ids_do_not_expose_the_mongo_id():
    cid = ps.call_id_for("66a1b2c3d4e5f6a7b8c9d0e1")
    assert cid.startswith("po-") and "66a1" not in cid and cid == ps.call_id_for("66a1b2c3d4e5f6a7b8c9d0e1")
    assert ps.agent_ref("EMP123") != "EMP123" and ps.agent_ref("EMP123") == ps.agent_ref("EMP123")


def test_lead_ids_are_converted_back_to_object_ids_for_the_lookup():
    from bson import ObjectId

    oid = ObjectId()
    assert ps.to_object_id(str(oid)) == oid and ps.to_object_id("not-an-id") == "not-an-id" and ps.to_object_id(oid) == oid


def test_lead_info_queries_with_object_ids_and_maps_back_to_strings():
    from bson import ObjectId

    oid = ObjectId()
    seen = []

    class Coll:
        def find(self, flt, projection=None, **kw):
            seen.append(flt)
            return iter([{"_id": oid, "site_address": {"state": "Bihar"}, "stage": "Call Later"}])

    class DB:
        def __getitem__(self, name):
            return Coll()
    out = ps.make_lead_info(DB())([str(oid)])
    assert seen[0] == {"_id": {"$in": [oid]}} and out == {str(oid): {"state": "Bihar", "stage": "Call Later"}}


def test_batches_have_the_same_mix_and_spread_each_agent_across_them():
    chosen = []
    for q, n in (("good", 38 * 5), ("average", 18 * 5 + 2), ("bad", 14 * 5 + 1)):
        for i in range(n):
            chosen.append({"ref": f"{q}{i}", "quality": q, "agent_ref": f"ag{i % 7}", "lead_id": f"{q}{i}"})
    ps.assign_batches(chosen, 5)
    sizes = [sum(1 for c in chosen if c["batch"] == b) for b in range(1, 6)]
    assert max(sizes) - min(sizes) <= 1 and sum(sizes) == len(chosen)
    for q in ("good", "average", "bad"):
        per = [sum(1 for c in chosen if c["batch"] == b and c["quality"] == q) for b in range(1, 6)]
        assert max(per) - min(per) <= 1
    for ag in ("ag0", "ag3"):
        per = [sum(1 for c in chosen if c["batch"] == b and c["agent_ref"] == ag) for b in range(1, 6)]
        assert max(per) - min(per) <= 3                                                          # no batch holds all of one agent's calls
    assert {c["batch"] for c in chosen} == {1, 2, 3, 4, 5}


def test_save_records_the_batch_and_skips_leads_already_in_the_pipeline(pg):
    from voice_agent.db import migrate

    migrate.run(pg)
    pg.execute("insert into pipeline_jobs (call_id, run_id, stage, record_ref, lead_id) values ('old', 'r0', 'done', 'x', 'LEAD1')")
    rows = [{"call_id": "po-a", "ref": "ra", "lead_id": "LEAD1", "quality": "good", "agent_tier": "top", "agent_ref": "a", "duration_s": 300, "disposition": "d", "stage": "s", "state": "UP", "batch": 1},
            {"call_id": "po-b", "ref": "rb", "lead_id": "LEAD2", "quality": "bad", "agent_tier": "mid", "agent_ref": "b", "duration_s": 300, "disposition": "d", "stage": "s", "state": "UP", "batch": 2}]
    assert ps.save(pg, rows, "run-x") == 1
    assert pg.execute("select call_id, batch, stage from pipeline_jobs where run_id = 'run-x'").fetchall() == [("po-b", 2, "queued")]
