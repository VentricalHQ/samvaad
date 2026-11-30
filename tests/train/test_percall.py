import sys
import textwrap

import pytest

from voice_agent.train import percall, registry
from voice_agent.train.percall import PerCallTrainer, gate


def vs(corpus=(0.52, 0.52), real=(0.79, 0.79), gold=(1.0, 1.0)):
    return {"parent": "2.2.0", "benchmarks": {"corpus_test": {"parent": corpus[0], "new": corpus[1]}, "real_bot_calls": {"parent": real[0], "new": real[1]},
                                              "concern_holdout": {"parent": 0.5, "new": 0.1}},
            "gold": {"n": 18, "parent": gold[0], "new": gold[1]}}


def test_the_gate_passes_a_model_that_is_no_worse_on_the_corpus_test_the_real_calls_and_gold():
    assert gate(vs())[0] and gate(vs(corpus=(0.52, 0.53), real=(0.79, 0.80)))[0]  # equal or better; (other benchmarks are not part of the gate)


def test_the_gate_refuses_a_worse_model_and_says_where():
    ok, reason = gate(vs(corpus=(0.52, 0.51)))
    assert not ok and "corpus_test: 0.51 < 0.52" in reason and "2.2.0" in reason
    assert not gate(vs(real=(0.79, 0.77)))[0] and not gate(vs(gold=(1.0, 0.9)))[0]
    assert not gate(None)[0]


def test_the_gate_tolerance_is_explicit():
    assert not gate(vs(corpus=(0.52, 0.518)), tolerance=0.0)[0] and gate(vs(corpus=(0.52, 0.518)), tolerance=0.005)[0]


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A stand-in training command and registry: no corpus, no model files."""
    state = {"made_current": [], "registered": [], "record": {"vs_parent": vs()}, "returncode": 0}
    script = tmp_path / "fake_train.py"
    script.write_text(textwrap.dedent("""
        import sys
        print("args:", " ".join(sys.argv[1:]))
        print("saved 2.3.0-exp.1 (custom; groups ['prev']): minor bump from 2.2.0")
        sys.exit(0)
    """))
    monkeypatch.setattr(percall, "current_version", lambda d: "2.2.0")
    monkeypatch.setattr(registry, "get_conn", lambda url=None: None)
    monkeypatch.setattr(registry, "runs", lambda d, conn=None, family="intent": ({"2.3.0-exp.1": state["record"]}, "2.2.0"))
    monkeypatch.setattr(registry, "register", lambda rec, d, conn=None: state["registered"].append(rec))
    monkeypatch.setattr(PerCallTrainer, "_make_current", lambda self, exp, conn: state["made_current"].append(exp))
    trainer = PerCallTrainer(tmp_path, models_dir=tmp_path / "models", command=[sys.executable, str(script)], background=False)
    return trainer, state


def test_a_run_trains_on_the_corpus_gold_and_approved_corrections_locally(world):
    trainer, state = world
    job = trainer.request("call-1")
    assert job["state"] == "done" and job["version"] == "2.3.0-exp.1" and job["call_ids"] == ["call-1"]
    cmd = trainer._command("2.2.0", ["call-1"])
    for flag in ("--corpus", "--gold-train", "3", "--corrections", "--experiment", "--parent", "2.2.0", "--calls", "call-1"):
        assert flag in cmd
    assert "nice" in PerCallTrainer(trainer.data_dir, background=False)._command("2.2.0", [])[:1]  # the real command runs at the lowest priority


def test_a_run_that_passes_the_gate_becomes_current_and_its_record_says_which_calls_taught_it(world):
    trainer, state = world
    job = trainer.request(["call-1", "call-2"])
    assert job["promoted"] is True and state["made_current"] == ["2.3.0-exp.1"]
    assert state["registered"][0]["percall"] == {"call_ids": ["call-1", "call-2"], "passed": True, "reason": job["reason"], "promoted": True}


def test_a_run_that_does_not_pass_stays_an_experiment_with_the_reason(world):
    trainer, state = world
    state["record"]["vs_parent"] = vs(corpus=(0.52, 0.50))
    job = trainer.request("call-1")
    assert job["state"] == "done" and job["promoted"] is False and "corpus_test" in job["reason"] and state["made_current"] == []
    assert state["registered"][0]["percall"]["passed"] is False  # kept as a record, with why


def test_a_failed_run_is_recorded_not_raised(world, monkeypatch):
    trainer, state = world
    trainer.command = [sys.executable, "-c", "import sys; print('boom'); sys.exit(3)"]
    job = trainer.request("call-1")
    assert job["state"] == "failed" and "training failed" in job["reason"] and state["made_current"] == []


def test_calls_asked_for_during_a_run_go_into_the_next_run(world):
    trainer, state = world
    trainer.running = True
    answer = trainer.request("call-2")
    assert answer["state"] == "queued" and trainer.pending == {"call-2"}
    trainer.running = False
    job = trainer.request("call-3")
    assert job["call_ids"] == ["call-2", "call-3"]  # both calls in one run


def test_jobs_are_kept_and_a_restart_marks_a_running_one_failed(world, tmp_path):
    trainer, _ = world
    trainer.request("call-1")
    again = PerCallTrainer(tmp_path, models_dir=tmp_path / "models", background=False)
    assert again.listing()["jobs"][0]["state"] == "done"
    trainer.jobs.append({"id": "x", "state": "running", "call_ids": []})
    trainer._save()
    assert PerCallTrainer(tmp_path, background=False).jobs[-1]["state"] == "failed"


def test_the_promotion_gate_uses_the_human_gold_only_never_the_opus_labelled_rows():
    v = vs()
    v["gold_opus"] = {"n": 100, "parent": 0.9, "new": 0.1, "note": "labels made by a model"}  # far worse on the model's labels
    assert gate(v)[0]  # still passes: only the corpus test, the real calls and the HUMAN gold decide
