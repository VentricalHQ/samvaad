"""Choose which production Ozonetel calls to transcribe locally (read-only on Mongo; no audio is touched here).

    python -m voice_agent.ingest.prod_select [--days 30] [--seed 1] [--targets 192,88,70] [--save]

Buckets (quality): good = "Meeting Scheduled" by a top agent (most meetings booked in the window); average = "Call Later" / "GENRAL ENQUIRY" by a
mid-tier agent; bad = the lead's stage is "Lead - Not Interested" / "Lead - Not Qualified". Every call is Answered, Manual, 2-10 minutes, has audio, and
the lead is in a Hindi-speaking state; one call per lead. Phone numbers, names and the API key are never read (see the projections).
"""
import argparse
import hashlib
import os
import random
import re
from collections import Counter

DAYS = 30
MIN_S, MAX_S = 120, 600
TARGETS = {"good": 192, "average": 88, "bad": 70}     # about 350, 55% / 25% / 20%
GOOD_DISPOSITION = "Meeting Scheduled"
AVERAGE_DISPOSITIONS = ("Call Later", "GENRAL ENQUIRY")
BAD_STAGES = ("Lead - Not Interested", "Lead - Not Qualified")
HINDI_STATES = frozenset(s.lower() for s in (
    "Uttar Pradesh", "Madhya Pradesh", "Rajasthan", "Delhi", "NCT of Delhi", "Haryana", "Bihar", "Jharkhand", "Chhattisgarh", "Uttarakhand",
    "Himachal Pradesh", "Chandigarh"))
COLLECTIONS = ("ozonetel_call_logs", "lead")
DENY = ("apikey", "phone", "email", "customer", "mobile", "name")   # fields the read-only wrapper refuses to project

CALL_PROJECTION = {"response.Disposition": 1, "response.CallDuration": 1, "response.AgentID": 1, "lead_id": 1, "payload_LeadStage": 1, "createdAt": 1}
LEAD_PROJECTION = {"site_address.state": 1, "stage": 1}


def parse_duration(raw):
    m = re.fullmatch(r"(\d+):(\d{2}):(\d{2})", str(raw or ""))
    return int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]) if m else None


def hindi_region(state) -> bool:
    return str(state or "").strip().lower() in HINDI_STATES


def call_id_for(ref: str) -> str:
    return "po-" + hashlib.sha1(("call:" + str(ref)).encode()).hexdigest()[:12]


def agent_ref(agent_id) -> str:
    return hashlib.sha1(("agent:" + str(agent_id)).encode()).hexdigest()[:10]


def agent_tiers(rows: list[dict], top_n: int = 5) -> dict:
    """{agent: top | mid | low}: the top_n agents by meetings booked are top; of the rest, the better half (by meetings, then calls) is mid, the rest low."""
    meetings, calls = Counter(), Counter()
    for r in rows:
        calls[r["agent"]] += 1
        meetings[r["agent"]] += r["disposition"] == GOOD_DISPOSITION
    ranked = sorted(calls, key=lambda a: (-meetings[a], -calls[a], str(a)))
    top = [a for a in ranked if meetings[a] > 0][:top_n]
    rest = [a for a in ranked if a not in top]
    half = (len(rest) + 1) // 2
    return {**{a: "top" for a in top}, **{a: "mid" for a in rest[:half]}, **{a: "low" for a in rest[half:]}}


def plan(rows: list[dict], lead_info, targets=None, rng=None, top_n: int = 5) -> list[dict]:
    """The chosen calls, tagged: [{ref, call_id, lead_id, quality, agent_tier, agent_ref, disposition, stage, duration_s, state}].
    `lead_info(lead_ids) -> {lead_id: {"state": ...}}` is asked for a shortlist only, never for every lead."""
    targets, rng = targets or TARGETS, rng or random.Random(1)
    tiers = agent_tiers(rows, top_n)
    eligible = [r for r in rows if r["duration_s"] is not None and MIN_S <= r["duration_s"] <= MAX_S]
    pools = {
        "good": [r for r in eligible if r["disposition"] == GOOD_DISPOSITION and tiers.get(r["agent"]) == "top"],
        "average": [r for r in eligible if r["disposition"] in AVERAGE_DISPOSITIONS and tiers.get(r["agent"]) == "mid" and r["stage"] not in BAD_STAGES],
        "bad": [r for r in eligible if r["stage"] in BAD_STAGES],
    }
    chosen: list[dict] = []
    used: set[str] = set()
    cache: dict[str, dict] = {}
    for quality in ("good", "average", "bad"):
        pool = [r for r in pools[quality]]
        rng.shuffle(pool)
        got = 0
        i = 0
        while got < targets.get(quality, 0) and i < len(pool):
            batch = []
            while i < len(pool) and len(batch) < max(20, 3 * (targets[quality] - got)):
                r = pool[i]
                i += 1
                if r["lead_id"] not in used:
                    batch.append(r)
            need = [r["lead_id"] for r in batch if r["lead_id"] not in cache]
            if need:
                cache.update({k: v or {} for k, v in lead_info(need).items()})
                cache.update({k: {} for k in need if k not in cache})
            for r in batch:
                info = cache.get(r["lead_id"]) or {}
                if got >= targets[quality] or r["lead_id"] in used or not hindi_region(info.get("state")):
                    continue
                used.add(r["lead_id"])
                got += 1
                chosen.append({"ref": r["ref"], "call_id": call_id_for(r["ref"]), "lead_id": r["lead_id"], "quality": quality, "agent_tier": tiers.get(r["agent"]),
                               "agent_ref": agent_ref(r["agent"]), "disposition": r["disposition"], "stage": r["stage"], "duration_s": r["duration_s"],
                               "state": info.get("state")})
    return chosen


def assign_batches(chosen: list[dict], n: int = 5) -> list[dict]:
    """Give every chosen call a batch 1..n, in place: each batch gets the same mix of qualities, and an agent's calls are spread over the batches."""
    counter = 0
    for quality in ("good", "average", "bad"):
        for c in sorted((c for c in chosen if c["quality"] == quality), key=lambda c: (c["agent_ref"], c["ref"])):
            c["batch"] = counter % n + 1
            counter += 1
    return chosen


def summarize(chosen: list[dict]) -> dict:
    return {"total": len(chosen), "by_quality": dict(Counter(c["quality"] for c in chosen)), "by_tier": dict(Counter(c["agent_tier"] for c in chosen)),
            "by_state": dict(Counter(c["state"] for c in chosen)), "by_disposition": dict(Counter(c["disposition"] for c in chosen)),
            "minutes": round(sum(c["duration_s"] for c in chosen) / 60, 1)}


# ---------------------------------------------------------------- Mongo (read-only)

def connect_prod():
    from voice_agent.ingest.readonly import connect

    return connect(os.environ["PROD_MONGO_URI"], os.environ.get("PROD_MONGO_DB") or "cmsDb-solarsquare_prod_v1", allowed=COLLECTIONS, deny_fields=DENY)


def fetch_rows(db, days: int = DAYS) -> list[dict]:
    """The window's answered, manual calls with audio, as plain rows (no phone, name or audio URL)."""
    import datetime as dt

    since = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) - dt.timedelta(days=days)
    flt = {"createdAt": {"$gte": since}, "response.Status": "Answered", "response.Type": "Manual", "response.AudioFile": {"$exists": True, "$ne": ""}}
    rows = []
    for d in db["ozonetel_call_logs"].find(flt, {**CALL_PROJECTION, "_id": 1}, max_time_ms=300000):
        r = d.get("response") or {}
        if d.get("lead_id"):
            rows.append({"ref": str(d["_id"]), "lead_id": str(d["lead_id"]), "agent": r.get("AgentID"), "disposition": r.get("Disposition") or "",
                         "stage": d.get("payload_LeadStage") or "", "duration_s": parse_duration(r.get("CallDuration"))})
    return rows


def to_object_id(value):
    """Mongo ids come back as ObjectId; we carry them as strings. The id of a lead is turned back for the lookup (anything else is left as it is)."""
    from bson import ObjectId

    try:
        return value if isinstance(value, ObjectId) else ObjectId(str(value)) if re.fullmatch(r"[0-9a-fA-F]{24}", str(value)) else value
    except Exception:
        return value


def make_lead_info(db):
    def lead_info(lead_ids):
        out = {}
        for k in range(0, len(lead_ids), 500):
            ids = [to_object_id(i) for i in lead_ids[k:k + 500]]
            for d in db["lead"].find({"_id": {"$in": ids}}, {**LEAD_PROJECTION, "_id": 1}):
                out[str(d["_id"])] = {"state": (d.get("site_address") or {}).get("state"), "stage": d.get("stage")}
        return out
    return lead_info


def save(conn, chosen: list[dict], run_id: str) -> int:
    """Queue the chosen calls in pipeline_jobs. A lead already in the pipeline, or a call already queued, is left alone. Returns how many were queued."""
    seen = {r[0] for r in conn.execute("SELECT lead_id FROM pipeline_jobs WHERE lead_id IS NOT NULL")}
    n = 0
    for c in chosen:
        if c["lead_id"] in seen:
            continue
        cur = conn.execute(
            "INSERT INTO pipeline_jobs (call_id, run_id, stage, record_ref, lead_id, quality, agent_tier, agent_ref, duration_s, disposition, lead_stage, state, batch) "
            "VALUES (%s, %s, 'queued', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (call_id) DO NOTHING",
            (c["call_id"], run_id, c["ref"], c["lead_id"], c["quality"], c["agent_tier"], c["agent_ref"], c["duration_s"], c["disposition"], c["stage"], c["state"], c.get("batch")))
        n += cur.rowcount
        seen.add(c["lead_id"])
    return n


def main(argv=None) -> None:
    import datetime as dt

    from dotenv import load_dotenv

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--days", type=int, default=DAYS)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--targets", default="192,88,70", help="good,average,bad")
    ap.add_argument("--batches", type=int, default=0, help="split the plan into this many batches with the same mix (0 = no batches)")
    ap.add_argument("--save", action="store_true", help="queue the plan in pipeline_jobs")
    args = ap.parse_args(argv)
    load_dotenv()
    g, a, b = (int(x) for x in args.targets.split(","))
    db = connect_prod()
    rows = fetch_rows(db, args.days)
    print(f"answered manual calls with audio in the last {args.days} days: {len(rows)}; 2-10 min: {sum(1 for r in rows if r['duration_s'] and MIN_S <= r['duration_s'] <= MAX_S)}")
    tiers = agent_tiers(rows)
    print("agents:", len(tiers), "| tiers:", dict(Counter(tiers.values())))
    chosen = plan(rows, make_lead_info(db), {"good": g, "average": a, "bad": b}, random.Random(args.seed))
    if args.batches:
        assign_batches(chosen, args.batches)
    s = summarize(chosen)
    if args.batches:
        s["by_batch"] = {b: dict(Counter(c["quality"] for c in chosen if c["batch"] == b)) for b in range(1, args.batches + 1)}
    for k, v in s.items():
        print(f"{k}: {v}")
    if args.save:
        import psycopg

        with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
            print("queued:", save(conn, chosen, "run-" + dt.datetime.now().strftime("%Y%m%d-%H%M")))


if __name__ == "__main__":
    main()
