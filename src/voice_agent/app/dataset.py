"""Read-only dataset API over the corpus in Postgres (masked text only; the database holds nothing else).

    GET /api/dataset/summary            counts by source, call kind, language and quality; labelled share; label distributions
    GET /api/dataset/pipeline           live progress of the local transcription pipeline (pipeline_jobs): stages, rate, ETA
    GET /api/dataset/calls?...          a paged list of calls (no transcript text)
    GET /api/dataset/calls/{call_id}    one call with its masked turns and their labels

Wire it with `app.include_router(dataset.create_router(connect))`, where `connect()` returns a context manager yielding a psycopg connection (the app
needs DATABASE_URL for that). Every query is a SELECT.
"""
from fastapi import APIRouter, HTTPException, Query

STAGES = ("queued", "downloading", "transcribing", "labelling", "done", "failed")
ACTIVE = ("downloading", "transcribing", "labelling")
TRANSCRIBING = ("downloading", "transcribing")   # the work the transcription ETA is about (labelling comes after)
RATE_WINDOW_MIN = 20
WORKER_STALE_S = 60        # a worker that has not beaten for this long is shown as stopped
CUSTOMER_KINDS = ("answer", "objection", "question", "intent", "other")
MAX_LIMIT = 200


def _counts(conn, sql: str, params=()) -> dict:
    return {k: n for k, n in conn.execute(sql, params).fetchall() if k is not None}


def create_router(connect) -> APIRouter:
    router = APIRouter(prefix="/api/dataset")

    @router.get("/summary")
    def summary():
        with connect() as c:
            q1 = lambda sql, *a: c.execute(sql, a).fetchone()[0]  # noqa: E731
            labelled = {}
            for side, kinds in (("customer", CUSTOMER_KINDS), ("agent", ("agent_act",))):
                labelled[side] = {
                    "total": q1("SELECT count(*) FROM call_turns t JOIN training_calls c USING (call_id) WHERE t.role = %s", side),
                    # turns with at least one label: join from the labels (a few thousand rows per call set), not a lookup per turn
                    "labelled": q1("SELECT count(*) FROM (SELECT DISTINCT l.call_id, l.idx FROM turn_labels l JOIN training_calls c USING (call_id) "
                                   "WHERE l.source = 'llm' AND l.label_kind = ANY(%s)) x", list(kinds))}
            total = sum(v["total"] for v in labelled.values())
            return {
                "calls": q1("SELECT count(*) FROM source_calls"), "training_calls": q1("SELECT count(*) FROM training_calls"),
                "turns": q1("SELECT count(*) FROM call_turns"),
                "turns_by_side": _counts(c, "SELECT role, count(*) FROM call_turns GROUP BY 1 ORDER BY 2 DESC"),
                "by_source": _counts(c, "SELECT source, count(*) FROM source_calls GROUP BY 1 ORDER BY 2 DESC"),
                "by_kind": _counts(c, "SELECT call_kind, count(*) FROM source_calls GROUP BY 1 ORDER BY 2 DESC"),
                "languages": _counts(c, "SELECT language, count(*) FROM source_calls GROUP BY 1 ORDER BY 2 DESC"),
                "by_quality": _counts(c, "SELECT COALESCE(quality, 'unrated'), count(*) FROM source_calls GROUP BY 1 ORDER BY 2 DESC"),
                "labelled": {side: {"labelled": v["labelled"], "total": v["total"]} for side, v in labelled.items()},
                "labelled_pct": (sum(v["labelled"] for v in labelled.values()) / total) if total else 0,
                "by_label_kind": _counts(c, "SELECT l.label_kind, count(*) FROM turn_labels l JOIN training_calls t USING (call_id) WHERE l.source = 'llm' GROUP BY 1 ORDER BY 2 DESC"),
                "labels": {
                    "customer_intent": _counts(c, "SELECT l.label_kind || ':' || l.label, count(*) FROM turn_labels l JOIN training_calls t USING (call_id) "
                                                  "WHERE l.source = 'llm' AND l.label_kind = ANY(%s) GROUP BY 1 ORDER BY 2 DESC LIMIT 80", (list(CUSTOMER_KINDS),)),
                    "agent_act": _counts(c, "SELECT l.label, count(*) FROM turn_labels l JOIN training_calls t USING (call_id) "
                                            "WHERE l.source = 'llm' AND l.label_kind = 'agent_act' GROUP BY 1 ORDER BY 2 DESC LIMIT 80")}}

    @router.get("/pipeline")
    def pipeline():
        with connect() as c:
            by_stage = {s: 0 for s in STAGES}
            by_stage.update(_counts(c, "SELECT stage, count(*) FROM pipeline_jobs GROUP BY 1"))
            total = sum(by_stage.values())
            run = c.execute("SELECT run_id FROM pipeline_jobs ORDER BY created_at DESC, call_id LIMIT 1").fetchone()
            n_done, minutes = c.execute(
                "SELECT count(*), EXTRACT(EPOCH FROM (now() - min(started_at))) / 60 FROM pipeline_jobs WHERE transcribed_at > now() - make_interval(mins => %s)",
                (RATE_WINDOW_MIN,)).fetchone()
            spent = float(c.execute("SELECT COALESCE(sum(inr), 0) FROM pipeline_spend").fetchone()[0])
            batch_rows = c.execute("SELECT batch, stage, count(*) FROM pipeline_jobs WHERE batch IS NOT NULL GROUP BY 1, 2 ORDER BY 1").fetchall()
            beats = c.execute("SELECT role, status, beat_at > now() - make_interval(secs => %s) FROM pipeline_workers", (WORKER_STALE_S,)).fetchall()
        workers = {"transcriber": "stopped", "labeller": "stopped"}                       # a worker that never ran, or has not beaten for a while, is stopped
        workers.update({role: "stopped" if status == "running" and not fresh else status for role, status, fresh in beats})
        rate = float(n_done) / max(float(minutes or 0), 1.0) if n_done else 0.0
        remaining = by_stage["queued"] + sum(by_stage[s] for s in TRANSCRIBING)
        eta = (0.0 if total else None) if remaining == 0 else (remaining / rate if rate > 0 else None)
        per: dict[int, dict] = {}
        for b, stage, n in batch_rows:
            per.setdefault(b, {s: 0 for s in STAGES})[stage] = n
        batches = []
        for b in sorted(per):
            st = per[b]
            left = st["queued"] + sum(st[s] for s in TRANSCRIBING)
            transcribed = st["labelling"] + st["done"]
            if left == 0 and st["labelling"] == 0 and st["done"] > 0:
                status = "done"
            elif left == 0 and st["labelling"] > 0:
                status = "labelling"
            elif sum(st[s] for s in TRANSCRIBING) > 0 or (st["queued"] > 0 and transcribed > 0):
                status = "transcribing"
            else:
                status = "queued"
            batches.append({"batch": b, "total": sum(st.values()), "queued": st["queued"], "transcribing": sum(st[s] for s in ("downloading", "transcribing")),
                            "transcribed": transcribed, "labelled": st["done"], "failed": st["failed"], "status": status,
                            "eta_minutes": 0.0 if left == 0 else round(left / rate, 1) if rate > 0 else None})
        return {"workers": workers, "transcriber": workers["transcriber"], "labeller": workers["labeller"], "batches": batches, "spent_inr": round(spent, 2), "transcribed": by_stage["labelling"] + by_stage["done"], "labelling_pending": by_stage["labelling"],
                "total": total, "done": by_stage["done"], "failed": by_stage["failed"], "active": sum(by_stage[s] for s in ACTIVE), "stages": by_stage,
                "by_stage": by_stage, "rate_per_min": round(rate, 3), "eta_minutes": None if eta is None else round(eta, 1),
                "eta_s": None if eta is None else round(eta * 60), "current_run": run[0] if run else None}

    @router.get("/calls")
    def calls(source: str | None = None, call_kind: str | None = None, language: str | None = None, quality: str | None = None, labelled: str | None = None,
              limit: int = Query(50, ge=1), offset: int = Query(0, ge=0)):
        limit = min(limit, MAX_LIMIT)
        where, params = [], []
        for col, val in (("source", source), ("call_kind", call_kind), ("language", language), ("quality", quality)):
            if val:
                where.append(f"s.{col} = %s")
                params.append(val)
        if labelled in ("yes", "no"):
            where.append(("" if labelled == "yes" else "NOT ") + "EXISTS (SELECT 1 FROM turn_labels l WHERE l.call_id = s.call_id AND l.source = 'llm')")
        clause = ("WHERE " + " AND ".join(where)) if where else ""
        with connect() as c:
            total = c.execute(f"SELECT count(*) FROM source_calls s {clause}", params).fetchone()[0]
            rows = c.execute(
                f"SELECT s.call_id, s.source, s.call_kind, s.language, s.quality, s.agent_tier, s.call_type, s.stage, s.duration_s, "
                f"(SELECT count(*) FROM call_turns t WHERE t.call_id = s.call_id), "
                f"(SELECT count(DISTINCT l.idx) FROM turn_labels l WHERE l.call_id = s.call_id AND l.source = 'llm') "
                f"FROM source_calls s {clause} ORDER BY s.imported_at DESC, s.call_id LIMIT %s OFFSET %s", params + [limit, offset]).fetchall()
        keys = ("call_id", "source", "call_kind", "language", "quality", "agent_tier", "call_type", "stage", "duration_s", "turns", "labelled_turns")
        items = [dict(zip(keys, (float(v) if k == "duration_s" and v is not None else v for k, v in zip(keys, r)))) for r in rows]
        return {"total": total, "limit": limit, "offset": offset, "items": items}

    @router.get("/calls/{call_id}")
    def one_call(call_id: str):
        with connect() as c:
            head = c.execute("SELECT call_id, source, call_kind, language, quality, agent_tier, call_type, stage, duration_s FROM source_calls WHERE call_id = %s", (call_id,)).fetchone()
            if head is None:
                raise HTTPException(404, "no such call")
            labels: dict[int, list] = {}
            for idx, kind, label, source, worked in c.execute("SELECT idx, label_kind, label, source, worked FROM turn_labels WHERE call_id = %s ORDER BY idx, label_kind", (call_id,)):
                labels.setdefault(idx, []).append({"kind": kind, "label": label, "source": source, "worked": worked})
            turns = [{"idx": i, "role": role, "speaker": spk, "start_s": float(s) if s is not None else None, "end_s": float(e) if e is not None else None, "text": text,
                      "labels": labels.get(i, [])}
                     for i, role, spk, s, e, text in c.execute("SELECT idx, role, speaker, start_s, end_s, text FROM call_turns WHERE call_id = %s ORDER BY idx", (call_id,))]
        keys = ("call_id", "source", "call_kind", "language", "quality", "agent_tier", "call_type", "stage", "duration_s")
        call = dict(zip(keys, head))
        call["duration_s"] = float(call["duration_s"]) if call["duration_s"] is not None else None
        return {"call": call, "turns": turns}

    return router
