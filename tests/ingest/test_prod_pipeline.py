"""The prod-recording pipeline for one call: download -> local ASR -> language check -> masking -> store, with the audio deleted. All fakes."""
import os

import pytest

from voice_agent.db import migrate
from voice_agent.ingest import prod_pipeline as pp

HINDI_TURNS = [
    {"role": "agent", "start_s": 0, "end_s": 3, "text": "नमस्ते Rajesh जी, मैं Neha सोलर स्क्वायर से बोल रही हूं"},
    {"role": "customer", "start_s": 4, "end_s": 8, "text": "हां बोलिए, मेरा नंबर नौ आठ सात छह पांच चार तीन दो एक शून्य है"},
    {"role": "agent", "start_s": 9, "end_s": 12, "text": "आपका मकान नंबर 45 है ना, और बिल कितना आता है"},
    {"role": "customer", "start_s": 13, "end_s": 15, "text": "तीन हजार रुपये आता है"},
]
MARATHI_TURNS = [{"role": "agent" if i % 2 == 0 else "customer", "start_s": i, "end_s": i + 1,
                  "text": "तुम्ही काय करता आपण उद्या भेटू मला सांगा तुमचं बिल किती आहे नाही म्हटलं तरी आम्ही काही करतो"} for i in range(8)]


def job(pg, call_id="po-1", **kw):
    migrate.run(pg)
    pg.execute("insert into pipeline_jobs (call_id, run_id, stage, record_ref, lead_id, quality, agent_tier, agent_ref, duration_s, disposition, lead_stage, state) "
               "values (%s, 'run-1', 'queued', 'ref1', 'L1', %s, 'top', 'ag1', 295, 'Meeting Scheduled', 'Call Later', 'Uttar Pradesh')", (call_id, kw.get("quality", "good")))
    return dict(pg.execute("select * from pipeline_jobs where call_id = %s", (call_id,)).fetchone() and
                zip([d.name for d in pg.execute("select * from pipeline_jobs limit 0").description], pg.execute("select * from pipeline_jobs where call_id = %s", (call_id,)).fetchone()))


class Env:
    def __init__(self, turns, prior_calls=0, names=("Rajesh", "Kumar", "Neha")):
        self.turns, self.prior, self.names, self.paths = turns, prior_calls, list(names), []

    def deps(self):
        def download(url, path):
            self.paths.append(path)
            open(path, "wb").write(b"mp3")
        return dict(fetch_record=lambda ref: {"audio_url": "https://example.invalid/a.mp3", "created_at": None, "agent_name": "Neha Singh"},
                    fetch_names=lambda ref, lead: self.names, prior_calls=lambda lead, created: self.prior, download=download,
                    asr=lambda path: [dict(t) for t in self.turns], common=frozenset())


def test_a_hindi_call_is_stored_masked_with_its_tags_and_the_audio_is_deleted(pg):
    j = job(pg)
    env = Env(HINDI_TURNS)
    out = pp.process_job(pg, j, **env.deps())
    assert out == "transcribed"
    assert pg.execute("select stage, error, transcribed_at is not null from pipeline_jobs where call_id='po-1'").fetchone() == ("labelling", None, True)   # waits for its labels
    row = pg.execute("select source, call_type, call_kind, language, quality, agent_tier, agent_ref, lead_id, duration_s, stage from source_calls where call_id='po-1'").fetchone()
    assert row[0] == "prod_ozonetel" and row[2] == "tele_fresh"
    assert row[1] == "FRESH_CALL" and row[3] == "hi" and row[4:8] == ("good", "top", "ag1", "L1") and float(row[8]) == 295
    texts = [t for (t,) in pg.execute("select text from call_turns where call_id='po-1' order by idx")]
    blob = " ".join(texts)
    assert "Rajesh" not in blob and "Neha" not in blob and "नौ आठ" not in blob and "45" not in blob
    assert "[number]" in blob and "[address]" in blob and "[name]" in blob
    assert [r for (r,) in pg.execute("select role from call_turns where call_id='po-1' order by idx")] == ["agent", "customer", "agent", "customer"]
    masked = pg.execute("select meta->'masked' from source_calls where call_id='po-1'").fetchone()[0]
    assert masked["number"] >= 1 and masked["address"] >= 1 and masked["name"] >= 2
    assert env.paths and not os.path.exists(env.paths[0])                                                    # no audio is kept


def test_a_call_with_earlier_calls_to_the_lead_is_a_followup(pg):
    out = pp.process_job(pg, job(pg), **Env(HINDI_TURNS, prior_calls=3).deps())
    assert out == "transcribed" and pg.execute("select call_type from source_calls where call_id='po-1'").fetchone()[0] == "FOLLOWUP_CALL"


def test_a_marathi_call_is_dropped_and_nothing_is_stored(pg):
    env = Env(MARATHI_TURNS)
    out = pp.process_job(pg, job(pg), **env.deps())
    assert out == "failed"
    assert pg.execute("select stage, error from pipeline_jobs where call_id='po-1'").fetchone() == ("failed", "marathi")
    assert pg.execute("select count(*) from source_calls").fetchone()[0] == 0 and not os.path.exists(env.paths[0])


def test_a_surviving_name_fails_the_call_and_stores_nothing(pg, monkeypatch):
    monkeypatch.setattr(pp, "scrub_turn", lambda text, names, common: text)            # a scrub that fails to mask anything
    out = pp.process_job(pg, job(pg), **Env(HINDI_TURNS).deps())
    assert out == "failed" and pg.execute("select error from pipeline_jobs where call_id='po-1'").fetchone()[0].startswith("masking")
    assert pg.execute("select count(*) from source_calls").fetchone()[0] == 0


def test_an_error_marks_the_job_failed_and_still_deletes_the_audio(pg):
    env = Env(HINDI_TURNS)
    deps = env.deps()

    def boom(path):
        raise RuntimeError("model crashed")
    out = pp.process_job(pg, job(pg), **{**deps, "asr": boom})
    assert out == "failed" and "model crashed" in pg.execute("select error from pipeline_jobs where call_id='po-1'").fetchone()[0]
    assert not os.path.exists(env.paths[0])


def test_run_queue_goes_batch_by_batch_is_resumable_and_stops_cleanly(pg):
    migrate.run(pg)
    for cid, batch in (("po-1", 2), ("po-2", 1), ("po-3", 1), ("po-4", 2)):
        pg.execute("insert into pipeline_jobs (call_id, run_id, stage, record_ref, lead_id, batch) values (%s, 'run-1', 'queued', 'r', 'L', %s)", (cid, batch))
    order = []
    env = Env(HINDI_TURNS)
    deps = env.deps()
    deps["download"] = lambda url, path: (order.append(path), open(path, "wb").write(b"x"))
    counts = pp.run_queue(pg, batch=1, **deps)
    assert counts == {"transcribed": 2, "failed": 0, "stopped": False}
    assert [r[0] for r in pg.execute("select call_id from pipeline_jobs where stage = 'labelling' order by call_id")] == ["po-2", "po-3"]       # batch 1 only
    assert pp.run_queue(pg, batch=1, **deps) == {"transcribed": 0, "failed": 0, "stopped": False}
    stop_after = {"n": 0}

    def should_stop():
        stop_after["n"] += 1
        return stop_after["n"] > 1                                           # asked to stop once the first call of the next batch is done
    counts = pp.run_queue(pg, should_stop=should_stop, **deps)
    assert counts == {"transcribed": 1, "failed": 0, "stopped": True}
    assert pg.execute("select count(*) from pipeline_jobs where stage = 'queued'").fetchone()[0] == 1       # the rest wait, nothing half-done
    assert pg.execute("select count(*) from pipeline_jobs where stage in ('downloading', 'transcribing')").fetchone()[0] == 0


def test_the_stop_file_and_signal_flag(tmp_path, monkeypatch):
    f = tmp_path / "stop"
    monkeypatch.setattr(pp, "STOP_FILE", f)
    pp.STOP.clear()
    assert pp.stop_requested() is False
    f.write_text("x")
    assert pp.stop_requested() is True
    f.unlink()
    pp.STOP.set()
    assert pp.stop_requested() is True
    pp.STOP.clear()


# ---------------------------------------------------------------- labelling a batch

def _batch_call(pg, call_id, batch, stage="labelling", n=3):
    migrate.run(pg)
    pg.execute("insert into pipeline_jobs (call_id, run_id, stage, record_ref, lead_id, batch) values (%s, 'run-1', %s, 'r', 'L', %s)", (call_id, stage, batch))
    pg.execute("insert into source_calls (call_id, source, call_type, call_kind, language, meta) values (%s, 'prod_ozonetel', 'FRESH_CALL', 'tele_fresh', 'hi', '{}'::jsonb)", (call_id,))
    for i in range(n * 2):
        pg.execute("insert into call_turns (call_id, idx, role, text) values (%s, %s, %s, %s)", (call_id, i, "agent" if i % 2 == 0 else "customer", f"text {i}"))


def _chat(tokens=(1000, 100)):
    import json
    import re

    def chat(messages):
        chat.last_meta = {"prompt_tokens": tokens[0], "completion_tokens": tokens[1]}
        ids = re.findall(r"^\[(\d+)\]", messages[-1]["content"], re.M)
        agent = "TELE-CALLER" in messages[0]["content"]
        return json.dumps({i: ("greet" if agent else "answer:bill") for i in ids})
    chat.model_name = "fake"
    return chat


def test_label_batch_labels_only_that_batch_and_marks_it_done(pg, tmp_path):
    _batch_call(pg, "b1a", 1)
    _batch_call(pg, "b1b", 1)
    _batch_call(pg, "b2a", 2)
    out = pp.label_batch(pg, 1, _chat(), ["net_metering"], tmp_path, budget_inr=50)
    assert out["done"] == 2 and out["stopped"] is None and out["cost_inr"] > 0
    stages = dict(pg.execute("select call_id, stage from pipeline_jobs").fetchall())
    assert stages == {"b1a": "done", "b1b": "done", "b2a": "labelling"}
    assert pg.execute("select count(*) from turn_labels where call_id = 'b2a'").fetchone()[0] == 0                       # the next batch is untouched
    kinds = dict(pg.execute("select label_kind, count(*) from turn_labels where call_id = 'b1a' group by 1").fetchall())
    assert kinds == {"answer": 3, "agent_act": 3}


def test_label_batch_stops_at_the_budget_and_leaves_the_batch_unfinished(pg, tmp_path):
    _batch_call(pg, "b1a", 1)
    _batch_call(pg, "b1b", 1)
    out = pp.label_batch(pg, 1, _chat(tokens=(1_000_000, 0)), ["x"], tmp_path, budget_inr=5)                             # one call costs ₹10
    assert out["stopped"] == "budget" and out["done"] < 2
    assert pg.execute("select count(*) from pipeline_jobs where stage = 'labelling'").fetchone()[0] >= 1


def test_a_call_with_no_customer_turn_is_done_once_its_agent_turns_are_labelled(pg, tmp_path):
    _batch_call(pg, "solo", 1, n=1)
    pg.execute("delete from call_turns where call_id = 'solo' and role = 'customer'")
    out = pp.label_batch(pg, 1, _chat(), [], tmp_path, budget_inr=50)
    assert out["done"] == 1 and pg.execute("select stage from pipeline_jobs where call_id = 'solo'").fetchone()[0] == "done"


# ---------------------------------------------------------------- the two workers

def test_the_labeller_labels_a_batch_once_it_is_transcribed_and_waits_for_the_next(pg, tmp_path):
    _batch_call(pg, "b1a", 1)
    _batch_call(pg, "b2a", 2, stage="queued")                      # batch 2 is still waiting to be transcribed
    polls = []

    def should_stop():
        polls.append(1)
        return len(polls) > 3                                      # after a few polls of waiting for batch 2, stop
    out = pp.run_labeller(pg, [1, 2], _chat(), ["x"], tmp_path, budget_inr=50, should_stop=should_stop, poll_s=0)
    assert out["labelled_batches"] == [1] and out["stopped"] is True
    assert dict(pg.execute("select call_id, stage from pipeline_jobs").fetchall()) == {"b1a": "done", "b2a": "queued"}
    assert pg.execute("select count(*) from pipeline_spend where batch = 1").fetchone()[0] == 1


def test_the_labeller_labels_batch_two_when_it_has_been_transcribed_meanwhile(pg, tmp_path):
    _batch_call(pg, "b1a", 1)
    _batch_call(pg, "b2a", 2, stage="queued")
    state = {"n": 0}

    def should_stop():
        state["n"] += 1
        if state["n"] == 2:                                        # the transcriber finishes batch 2 while the labeller waits
            pg.execute("update pipeline_jobs set stage = 'labelling' where call_id = 'b2a'")
        return state["n"] > 12
    out = pp.run_labeller(pg, [1, 2], _chat(), ["x"], tmp_path, budget_inr=50, should_stop=should_stop, poll_s=0)
    assert out["labelled_batches"] == [1, 2] and out["stopped"] is False
    assert set(dict(pg.execute("select call_id, stage from pipeline_jobs").fetchall()).values()) == {"done"}


def test_the_budget_is_shared_across_runs_through_pipeline_spend(pg, tmp_path):
    _batch_call(pg, "b1a", 1)
    pg.execute("insert into pipeline_spend (batch, inr) values (1, 49.995)")                # nearly all of the ₹50 is already spent
    out = pp.run_labeller(pg, [1], _chat(tokens=(1_000_000, 0)), ["x"], tmp_path, budget_inr=50, should_stop=lambda: False, poll_s=0)
    assert out["labelled_batches"] == [] and out["stopped"] == "budget"
    assert pg.execute("select stage from pipeline_jobs where call_id = 'b1a'").fetchone()[0] == "labelling"      # left for later, nothing was sent


def test_the_transcriber_runs_batches_in_order_and_stops_cleanly(pg):
    migrate.run(pg)
    for cid, batch in (("po-1", 1), ("po-2", 2)):
        pg.execute("insert into pipeline_jobs (call_id, run_id, stage, record_ref, lead_id, batch) values (%s, 'run-1', 'queued', 'r', 'L', %s)", (cid, batch))
    env = Env(HINDI_TURNS)
    out = pp.run_transcriber(pg, [1, 2], should_stop=lambda: False, **env.deps())
    assert out == {"transcribed": 2, "failed": 0, "stopped": False}
    out = pp.run_transcriber(pg, [1, 2], should_stop=lambda: True, **env.deps())
    assert out["stopped"] is False                                            # nothing was left to do, so there was nothing to interrupt


# ---------------------------------------------------------------- rate limits and dead workers

class _ApiError(Exception):
    def __init__(self, status):
        super().__init__(f"status_code: {status}")
        self.status_code = status


def test_a_rate_limit_or_server_error_is_waited_out_not_fatal(pg, tmp_path, monkeypatch):
    from voice_agent.ingest import label_calls as lc

    monkeypatch.setattr(lc, "RETRY_SLEEP_S", 0)
    _batch_call(pg, "b1a", 1)
    good, calls = _chat(), {"n": 0}

    def chat(messages):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise _ApiError(429 if calls["n"] == 1 else 503)
        return good(messages)
    chat.model_name = "fake"
    chat.last_meta = None
    out = pp.run_labeller(pg, [1], chat, ["x"], tmp_path, budget_inr=50, should_stop=lambda: False, poll_s=0)
    assert out["labelled_batches"] == [1] and pg.execute("select stage from pipeline_jobs").fetchone()[0] == "done"


def test_the_labeller_tries_the_batch_again_after_a_round_that_failed_and_gives_up_when_nothing_moves(pg, tmp_path, monkeypatch):
    from voice_agent.ingest import label_calls as lc

    monkeypatch.setattr(lc, "RETRY_SLEEP_S", 0)
    _batch_call(pg, "b1a", 1)
    good, calls = _chat(), {"n": 0}

    def flaky(messages):
        calls["n"] += 1
        if calls["n"] <= 30:                                       # longer than a whole round of attempts
            raise _ApiError(429)
        return good(messages)
    flaky.model_name = "fake"
    flaky.last_meta = None
    out = pp.run_labeller(pg, [1], flaky, ["x"], tmp_path, budget_inr=50, should_stop=lambda: False, poll_s=0)
    assert out["labelled_batches"] == [1] and out["stopped"] is False

    _batch_call(pg, "b2a", 2)

    def dead(messages):
        raise _ApiError(500)
    dead.model_name = "fake"
    dead.last_meta = None
    out = pp.run_labeller(pg, [2], dead, ["x"], tmp_path, budget_inr=50, should_stop=lambda: False, poll_s=0)
    assert out["labelled_batches"] == [] and out["stopped"] == "stalled"


def test_a_worker_heartbeat_says_running_then_finished_or_stopped(pg):
    migrate.run(pg)
    status = lambda role: pg.execute("select status from pipeline_workers where role = %s", (role,)).fetchone()[0]
    with pp.Heartbeat(pg, "labeller", every_s=0.01) as hb:
        assert status("labeller") == "running"
        hb.finished = True
    assert status("labeller") == "finished"
    with pp.Heartbeat(pg, "transcriber", every_s=0.01):
        pass
    assert status("transcriber") == "stopped"                      # left without finishing its batches
