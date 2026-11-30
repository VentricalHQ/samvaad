"""The production-recording pipeline, one call at a time: download the mp3 -> local mlx-whisper (two channels) -> language check -> masking -> store.

    python -m voice_agent.ingest.prod_pipeline [--limit N]        # processes the queued pipeline_jobs

Nothing leaves this Mac: Mongo is read through the read-only wrapper, the audio is downloaded to a temp dir and deleted (even on failure), and what is
stored is the MASKED transcript. Names of the customer (from the lead record) and the agent (from the call log) are used only to mask and to check the
result, in memory; they are never stored. A call whose masking check fails, or that is Marathi, is not stored (the job fails with the reason).
"""
import argparse
import os
import shutil
import signal
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path

from voice_agent.ingest import call_kind as _call_kind  # noqa: F401  (the kinds this pipeline sets)
from voice_agent.ingest import language, mask
from voice_agent.ingest.mongo_calls import scrub, upsert

SOURCE = "prod_ozonetel"
STOP = threading.Event()   # set by SIGINT / SIGTERM: finish the current call, then stop
STOP_FILE = Path(os.environ.get("PIPELINE_STOP_FILE") or Path.home() / ".voice-agent-pipeline.stop")   # `touch` it to stop the same way
PROD_NAME_FIELDS = ("response.AgentName", "response.UserName", "customer.first_name", "customer.middle_name", "customer.last_name")


def scrub_turn(text: str, names, common) -> str:
    return scrub(text, names, common)


def stop_requested() -> bool:
    return STOP.is_set() or STOP_FILE.exists()


def _set(conn, call_id: str, stage: str, error=None, finished: bool = False) -> None:
    conn.execute("UPDATE pipeline_jobs SET stage = %s, error = %s, started_at = COALESCE(started_at, now()), "
                 "finished_at = CASE WHEN %s THEN now() ELSE finished_at END WHERE call_id = %s", (stage, error, finished, call_id))


def _name_words(*names) -> list[str]:
    out: list[str] = []
    for n in names:
        if n and str(n).strip():
            out.append(" ".join(str(n).split()))
            out += [w for w in str(n).replace(".", " ").split() if len(w) >= 2]
    return list(dict.fromkeys(out))


def process_job(conn, job: dict, *, fetch_record, fetch_names, prior_calls, download, asr, common=frozenset()) -> str:
    """Run one queued job. Returns "transcribed" (stored, waiting for its labels) or "failed" (the reason is in pipeline_jobs.error)."""
    call_id = job["call_id"]
    tmp = Path(tempfile.mkdtemp(prefix="po-"))
    try:
        _set(conn, call_id, "downloading")
        rec = fetch_record(job["record_ref"])
        names = _name_words(*fetch_names(job["record_ref"], job["lead_id"]), rec.get("agent_name"))
        path = str(tmp / "call.mp3")
        download(rec["audio_url"], path)
        _set(conn, call_id, "transcribing")
        turns = asr(path)
        shutil.rmtree(tmp, ignore_errors=True)                                        # the audio is gone as soon as it is transcribed
        if not turns:
            raise RuntimeError("no speech found")
        markers, tokens = language.marker_share([t["text"] for t in turns])
        lang = language.classify(markers, tokens)
        if lang == "mr":
            _set(conn, call_id, "failed", "marathi", finished=True)
            return "failed"
        masked = []
        for t in turns:
            text = scrub_turn(t["text"], names, common)
            try:
                mask.assert_masked(text, names)
            except mask.MaskingError as exc:
                _set(conn, call_id, "failed", f"masking: {exc}", finished=True)
                return "failed"
            masked.append({**t, "text": text})
        followup = prior_calls(job["lead_id"], rec.get("created_at")) > 0
        kind = "tele_followup" if followup else "tele_fresh"
        counts = Counter()
        for t in masked:
            counts.update(mask.counts(t["text"]))
        from psycopg.types.json import Jsonb

        call = {"call_id": call_id, "lead_id": job["lead_id"], "source": SOURCE, "lead_classification": None, "lead_score": None, "qa_completeness": None,
                "pitch_sop_score": None, "stage": job["lead_stage"], "duration_s": float(job["duration_s"]) if job["duration_s"] is not None else None,
                "call_type": "FOLLOWUP_CALL" if followup else "FRESH_CALL",
                "meta": {"disposition": job["disposition"], "state": job["state"], "masked": dict(counts)}}
        rows = [{"idx": i, "start_s": t["start_s"], "end_s": t["end_s"], "speaker": t["role"].capitalize(), "role": t["role"], "text": t["text"], "text_en": None,
                 "sentiment": None} for i, t in enumerate(masked)]
        upsert(conn, call, rows)
        conn.execute("UPDATE source_calls SET quality = %s, agent_tier = %s, agent_ref = %s, language = %s, call_kind = %s WHERE call_id = %s",
                     (job["quality"], job["agent_tier"], job["agent_ref"], lang, kind, call_id))
        conn.execute("UPDATE pipeline_jobs SET transcribed_at = now() WHERE call_id = %s", (call_id,))
        _set(conn, call_id, "labelling")                                             # transcribed and masked; 'done' comes when it is labelled
        return "transcribed"
    except Exception as exc:
        _set(conn, call_id, "failed", (str(exc) or type(exc).__name__)[:200], finished=True)
        return "failed"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _jobs(conn, limit=None, batch=None):
    cols = [d.name for d in conn.execute("SELECT * FROM pipeline_jobs LIMIT 0").description]
    sql = "SELECT * FROM pipeline_jobs WHERE stage = 'queued'" + (" AND batch = %s" if batch is not None else "") + " ORDER BY batch NULLS LAST, call_id"
    rows = conn.execute(sql + (f" LIMIT {int(limit)}" if limit else ""), (batch,) if batch is not None else ()).fetchall()
    return [dict(zip(cols, r)) for r in rows]


def run_queue(conn, limit=None, batch=None, should_stop=None, **deps) -> dict:
    """Transcribe the queued jobs (one batch, or all, lowest batch first). `should_stop()` is asked before each call: a call that has started always finishes."""
    should_stop = should_stop or stop_requested
    counts = {"transcribed": 0, "failed": 0, "stopped": False}
    for job in _jobs(conn, limit, batch):
        if should_stop():
            counts["stopped"] = True
            break
        counts[process_job(conn, job, **deps)] += 1
    return counts


# ---------------------------------------------------------------- labelling a batch (masked text only goes out, never audio)

def label_batch(conn, batch: int, chat, topics, data_dir, budget_inr: float, should_stop=None) -> dict:
    """Label the transcribed calls of one batch with the model (customer pass, agent pass, one gap-fill of each), within `budget_inr`, and mark them done.
    A call counts as done when its customer pass is finished (or it has no customer turns). Returns {done, cost_inr, stopped}."""
    from voice_agent.ingest import label_calls as lc

    ids = [r[0] for r in conn.execute("SELECT call_id FROM pipeline_jobs WHERE batch = %s AND stage = 'labelling' ORDER BY call_id", (batch,))]
    spent, stopped = 0.0, None
    steps = (lambda b: lc.run(conn, chat, topics, data_dir=data_dir, call_ids=ids, budget_inr=b), lambda b: lc.run_agent(conn, chat, topics, call_ids=ids, budget_inr=b),
             lambda b: lc.fill(conn, chat, topics, call_ids=ids, budget_inr=b), lambda b: lc.run_agent(conn, chat, topics, call_ids=ids, budget_inr=b))
    for step in steps if ids else ():
        remaining = budget_inr - spent
        if remaining <= 0.01:
            stopped = "budget"
            break
        if should_stop and should_stop():
            stopped = "stop"
            break
        result = step(remaining)
        spent += result["cost_inr"]
        if result.get("stopped") == "budget":
            stopped = "budget"
            break
    cur = conn.execute(
        "UPDATE pipeline_jobs SET stage = 'done', finished_at = now() WHERE batch = %s AND stage = 'labelling' AND (EXISTS (SELECT 1 FROM call_analyses a WHERE a.call_id = pipeline_jobs.call_id) "
        "OR NOT EXISTS (SELECT 1 FROM call_turns t WHERE t.call_id = pipeline_jobs.call_id AND t.role = 'customer')) "
        "AND call_id IN (SELECT call_id FROM turn_labels WHERE label_kind = 'agent_act')", (batch,))
    return {"done": cur.rowcount, "cost_inr": round(spent, 4), "stopped": stopped}


# ---------------------------------------------------------------- the two workers: transcribing runs on batch after batch while labelling follows behind

def run_transcriber(conn, batches, should_stop=None, **deps) -> dict:
    """Transcribe the given batches in order, continuously. Stops cleanly (after the current call) when should_stop() says so."""
    total = {"transcribed": 0, "failed": 0, "stopped": False}
    for b in batches:
        counts = run_queue(conn, batch=b, should_stop=should_stop, **deps)
        total["transcribed"] += counts["transcribed"]
        total["failed"] += counts["failed"]
        print(f"BATCH {b} transcribed: {counts}", flush=True)
        if counts["stopped"]:
            total["stopped"] = True
            break
    return total


STALLED_ROUNDS = 3        # labelling rounds in a row that label nothing before the labeller gives up on a batch


class Heartbeat:
    """Marks a worker as running in `pipeline_workers` every few seconds, so the API can tell when it has died (a stale beat). Use a connection of its own.
    Set `.finished = True` before leaving when the worker did all its work: it then ends as 'finished', otherwise as 'stopped'."""

    def __init__(self, conn, role: str, every_s: float = 15.0):
        self.conn, self.role, self.every_s, self.finished = conn, role, every_s, False
        self._done = threading.Event()

    def _beat(self, status: str) -> None:
        self.conn.execute("INSERT INTO pipeline_workers (role, status) VALUES (%s, %s) ON CONFLICT (role) DO UPDATE SET status = EXCLUDED.status, beat_at = now()", (self.role, status))

    def _loop(self) -> None:
        while not self._done.wait(self.every_s):
            try:
                self._beat("running")
            except Exception as exc:                                # a missed beat is shown as a stale one; the worker carries on
                print(f"heartbeat failed: {exc!r}", flush=True)

    def __enter__(self):
        self._beat("running")
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._done.set()
        self._thread.join()
        self._beat("finished" if self.finished and exc[0] is None else "stopped")


def spent_inr(conn) -> float:
    return float(conn.execute("SELECT COALESCE(sum(inr), 0) FROM pipeline_spend").fetchone()[0])


def _batch_state(conn, batch: int) -> tuple[int, int]:
    """(calls still to be transcribed, calls transcribed and waiting for labels) in a batch."""
    pending, waiting = conn.execute(
        "SELECT count(*) FILTER (WHERE stage IN ('queued', 'downloading', 'transcribing')), count(*) FILTER (WHERE stage = 'labelling') FROM pipeline_jobs WHERE batch = %s", (batch,)).fetchone()
    return pending, waiting


def run_labeller(conn, batches, chat, topics, data_dir, budget_inr: float, should_stop=None, poll_s: float = 30.0) -> dict:
    """Label each batch as soon as the whole batch is transcribed (while the transcriber is already on the next one). The budget is shared across runs through
    pipeline_spend. A batch counts as labelled only when none of its calls is still waiting. Returns {labelled_batches, stopped}."""
    should_stop = should_stop or stop_requested
    labelled: list[int] = []
    for b in batches:
        stalled = 0
        while True:
            if should_stop():
                return {"labelled_batches": labelled, "stopped": True}
            pending, waiting = _batch_state(conn, b)
            if pending > 0:
                time.sleep(poll_s)                                  # the transcriber is still on this batch
                continue
            if waiting == 0:
                labelled.append(b)                                  # nothing to label (already done, or every call failed)
                break
            remaining = budget_inr - spent_inr(conn)
            if remaining <= 0.01:
                print("labelling budget reached: batch left unfinished", flush=True)
                return {"labelled_batches": labelled, "stopped": "budget"}
            res = label_batch(conn, b, chat, topics, data_dir, remaining, should_stop=should_stop)
            conn.execute("INSERT INTO pipeline_spend (batch, inr) VALUES (%s, %s)", (b, res["cost_inr"]))
            print(f"BATCH {b} labelled: {res}; spent so far {spent_inr(conn):.2f} of {budget_inr}", flush=True)
            _, left = _batch_state(conn, b)
            if left == 0:
                labelled.append(b)
                print(f"BATCH {b} COMPLETE", flush=True)
                break
            if res["stopped"]:
                return {"labelled_batches": labelled, "stopped": res["stopped"]}
            stalled = 0 if res["done"] else stalled + 1             # calls are left after a round of failures (rate limit, outage): ask again, give up if nothing moves
            if stalled >= STALLED_ROUNDS:
                print(f"BATCH {b}: {left} calls could not be labelled after {stalled} rounds, giving up", flush=True)
                return {"labelled_batches": labelled, "stopped": "stalled"}
            time.sleep(poll_s)
    return {"labelled_batches": labelled, "stopped": False}


# ---------------------------------------------------------------- the real dependencies (production Mongo read-only, local Whisper)

def corpus_common(conn, sample: int = 400) -> frozenset:
    """Words common across calls, from a sample of the stored (masked) calls: they are never masked as names."""
    import re

    ids = [r[0] for r in conn.execute("SELECT call_id FROM source_calls ORDER BY md5(call_id) LIMIT %s", (sample,))]
    seen: Counter = Counter()
    for cid in ids:
        words = set()
        for (t,) in conn.execute("SELECT text FROM call_turns WHERE call_id = %s", (cid,)):
            words.update(w.lower() for w in re.findall(r"[\wऀ-ॿ]+", t or ""))
        seen.update(words)
    floor = max(3, int(0.07 * len(ids)))
    return frozenset(w for w, n in seen.items() if n >= floor)


def real_deps(conn) -> dict:
    import urllib.request

    from voice_agent.ingest import local_asr
    from voice_agent.ingest.prod_select import COLLECTIONS, DENY, to_object_id
    from voice_agent.ingest.readonly import connect

    db = connect(os.environ["PROD_MONGO_URI"], os.environ.get("PROD_MONGO_DB") or "cmsDb-solarsquare_prod_v1", allowed=COLLECTIONS, deny_fields=DENY,
                 allow_fields=PROD_NAME_FIELDS)

    def fetch_record(ref):
        d = db["ozonetel_call_logs"].find_one({"_id": to_object_id(ref)}, {"response.AudioFile": 1, "response.AgentName": 1, "response.UserName": 1, "createdAt": 1})
        r = d.get("response") or {}
        return {"audio_url": r["AudioFile"], "created_at": d.get("createdAt"), "agent_name": r.get("AgentName") or r.get("UserName")}

    def fetch_names(ref, lead_id):
        d = db["lead"].find_one({"_id": to_object_id(lead_id)}, {"customer.first_name": 1, "customer.middle_name": 1, "customer.last_name": 1}) or {}
        c = d.get("customer") or {}
        return [c.get("first_name"), c.get("middle_name"), c.get("last_name")]

    def prior_calls(lead_id, created):
        if created is None:
            return 0
        return db["ozonetel_call_logs"].count_documents({"lead_id": to_object_id(lead_id), "createdAt": {"$lt": created}, "response.Status": "Answered"})

    return dict(fetch_record=fetch_record, fetch_names=fetch_names, prior_calls=prior_calls, download=lambda url, path: urllib.request.urlretrieve(url, path),
                asr=local_asr.transcribe_call, common=corpus_common(conn))


def main(argv=None) -> None:
    import dataclasses

    import psycopg
    from dotenv import load_dotenv

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--limit", type=int, help="transcribe at most this many calls (no batches, no labelling)")
    ap.add_argument("--batches", default="", help="run these batches in order, e.g. 1-5 or 1,2: each is transcribed, then labelled, before the next")
    ap.add_argument("--label", action="store_true", help="label each batch with the model once it is transcribed (masked text only)")
    ap.add_argument("--role", choices=("all", "transcribe", "label"), default="all",
                    help="all: one process does both in turn; transcribe / label: run the two workers as separate processes, so labelling follows behind transcription")
    ap.add_argument("--budget-inr", type=float, default=50.0, help="the labelling budget for the whole run")
    args = ap.parse_args(argv)
    load_dotenv()
    signal.signal(signal.SIGINT, lambda *_: STOP.set())     # finish the current call, then stop
    signal.signal(signal.SIGTERM, lambda *_: STOP.set())
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        if args.role != "all":
            lo, _, hi = (args.batches or "1-5").partition("-")
            batches = list(range(int(lo), int(hi) + 1)) if hi else [int(b) for b in (args.batches or "1-5").split(",")]
            beat_conn = psycopg.connect(os.environ["DATABASE_URL"], autocommit=True)
            if args.role == "transcribe":
                with Heartbeat(beat_conn, "transcriber") as hb:
                    out = run_transcriber(conn, batches, **real_deps(conn))
                    hb.finished = not out["stopped"]
                print(out, flush=True)
                return
            import dataclasses

            from voice_agent.config import load_settings
            from voice_agent.nlu.review import make_review_chat
            from voice_agent.objections import open_library

            tmp = tempfile.mkdtemp(prefix="po-lib-")
            settings = dataclasses.replace(load_settings(), data_dir=Path(tmp))
            with Heartbeat(beat_conn, "labeller") as hb:
                out = run_labeller(conn, batches, make_review_chat(settings), open_library(settings).topics(), tmp, args.budget_inr)
                hb.finished = out["stopped"] is False and len(out["labelled_batches"]) == len(batches)
            print(out, flush=True)
            shutil.rmtree(tmp, ignore_errors=True)
            return
        deps = real_deps(conn)
        if not args.batches:
            print(run_queue(conn, limit=args.limit, **deps), flush=True)
            return
        lo, _, hi = args.batches.partition("-")
        batches = list(range(int(lo), int(hi) + 1)) if hi else [int(b) for b in args.batches.split(",")]
        chat = topics = tmp = None
        if args.label:
            from voice_agent.config import load_settings
            from voice_agent.nlu.review import make_review_chat
            from voice_agent.objections import open_library

            tmp = tempfile.mkdtemp(prefix="po-lib-")
            settings = dataclasses.replace(load_settings(), data_dir=Path(tmp))
            topics, chat = open_library(settings).topics(), make_review_chat(settings)
        spent = 0.0
        for b in batches:
            counts = run_queue(conn, batch=b, **deps)
            print(f"BATCH {b} transcribed: {counts}", flush=True)
            if counts["stopped"]:
                print("STOP requested: stopped cleanly after the current call", flush=True)
                return
            if chat is not None:
                res = label_batch(conn, b, chat, topics, tmp, args.budget_inr - spent)
                spent += res["cost_inr"]
                print(f"BATCH {b} labelled: {res}; spent so far {spent:.2f} of {args.budget_inr}", flush=True)
                if res["stopped"]:
                    print("labelling budget reached: batch left unfinished", flush=True)
                    return
            left = conn.execute("SELECT count(*) FROM pipeline_jobs WHERE batch = %s AND stage <> 'done' AND stage <> 'failed'", (b,)).fetchone()[0]
            print(f"BATCH {b} {'COMPLETE' if left == 0 else 'NOT complete (' + str(left) + ' calls open)'}", flush=True)
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
