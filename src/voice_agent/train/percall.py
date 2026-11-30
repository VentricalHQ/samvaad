"""Training per call (Track B): approving the corrections of a call (or "Train on this call") retrains Samvaad's intent model locally, in the background.

    request(call_ids)  queue a run; calls asked for while a run is going are coalesced into the next one (one run at a time)
    A run = `nice -n 19 python -m voice_agent.train.run --corpus --prod-batches N --groups prev --gold-train 3 --corrections --experiment --parent <current>`:
    the corpus, the production batches, the confirmed gold rows x3 and every APPROVED correction. It costs no paid call (local only).
    Gate: the new pre-release is made current (intent-current.joblib, a new bundle) ONLY if it is no worse than the current one, on the same sets, on the
    held-out corpus test, the real bot calls and the gold agreement. Otherwise it stays an experimental record with the reason. The models are loaded per call, so
    a swap only affects the next call; nothing is restarted and a call in progress is not touched.
    Each run's record says which calls it learned from (`taught_by_calls`) and the gate's verdict (`percall`).
Jobs are kept in DATA_DIR/percall/jobs.json.
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from voice_agent.train import registry

TOLERANCE = float(os.environ.get("PERCALL_TOLERANCE", "0.0"))  # how much lower than the current model a metric may be and still pass


def gate(vs_parent: dict | None, tolerance: float = TOLERANCE) -> tuple[bool, str]:
    """(passes, reason) from a run's vs_parent block: no worse than the parent on every held-out benchmark and on the gold agreement."""
    if not vs_parent:
        return False, "no comparison with the current model was made"
    worse = [f"{name}: {b['new']} < {b['parent']}" for name, b in vs_parent.get("benchmarks", {}).items()
             if name in ("corpus_test", "real_bot_calls") and b["new"] < b["parent"] - tolerance]
    gold = vs_parent.get("gold")
    if gold and gold["new"] < gold["parent"] - tolerance:
        worse.append(f"gold: {gold['new']} < {gold['parent']}")
    if worse:
        return False, "worse than " + vs_parent["parent"] + " on " + "; ".join(worse)
    names = [n for n in vs_parent.get("benchmarks", {}) if n in ("corpus_test", "real_bot_calls")]
    return True, f"no worse than {vs_parent['parent']} on {', '.join(names)}" + (" and gold" if gold else "")


def current_version(directory: Path) -> str | None:
    return registry.runs(directory, registry.get_conn())[1]


class PerCallTrainer:
    def __init__(self, data_dir, models_dir: Path | None = None, command: list[str] | None = None, background: bool = True, prod_batches: int | None = None):
        self.data_dir = Path(data_dir)
        self.path = self.data_dir / "percall" / "jobs.json"
        self.models_dir = Path(models_dir) if models_dir else registry.models_dir(self.data_dir)
        self.command = command  # the training command up to its flags (tests give a stand-in)
        self.background, self.prod_batches = background, prod_batches
        self._lock = threading.RLock()
        self.pending: set[str] = set()
        self.jobs: list[dict] = json.loads(self.path.read_text(encoding="utf-8")) if self.path.is_file() else []
        self.running = False
        for job in self.jobs:
            if job["state"] in ("queued", "running"):  # a restart killed it
                job.update(state="failed", reason="the server restarted during the run")

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.jobs, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def listing(self) -> dict:
        with self._lock:
            return {"running": self.running, "pending_calls": sorted(self.pending), "jobs": list(reversed(self.jobs))[:50]}

    def request(self, call_ids: list[str] | str, delay_s: float = 0.0) -> dict:
        """Ask for a run that learns from these calls. Returns the job (or the one it was folded into). With `delay_s` the run starts that long after the
        LAST request, so approving ten corrections of a call is one run."""
        ids = [call_ids] if isinstance(call_ids, str) else list(call_ids)
        with self._lock:
            self.pending.update(ids)
            if self.running:
                return {"state": "queued", "call_ids": sorted(self.pending), "reason": "a run is going; these calls go into the next one"}
            if delay_s > 0 and self.background:
                if getattr(self, "_timer", None):
                    self._timer.cancel()
                self._timer = threading.Timer(delay_s, self._flush)
                self._timer.daemon = True
                self._timer.start()
                return {"state": "queued", "call_ids": sorted(self.pending), "reason": f"starts {int(delay_s)} s after the last request"}
            return self._start()

    def _flush(self) -> None:
        with self._lock:
            if self.pending and not self.running:
                self._start()

    def _start(self) -> dict:
        ids = sorted(self.pending)
        self.pending.clear()
        job = {"id": f"pc-{int(time.time())}", "call_ids": ids, "state": "running", "started_at": time.time(), "version": None, "promoted": False, "reason": None}
        self.jobs.append(job)
        self.running = True
        self._save()
        if self.background:
            threading.Thread(target=self._run, args=(job,), daemon=True).start()
        else:
            self._run(job)
        return job

    def _command(self, parent: str, ids: list[str]) -> list[str]:
        base = self.command or ["nice", "-n", "19", sys.executable, "-m", "voice_agent.train.run"]
        return [*base, "--corpus", *(["--prod-batches", str(self.prod_batches)] if self.prod_batches else []), "--groups", "prev", "--gold-train", "3",
                "--corrections", "--experiment", "--parent", parent, "--calls", ",".join(ids), "--note", f"per-call training on {', '.join(ids) or 'approved corrections'}"]

    def _run(self, job: dict) -> None:
        try:
            parent = current_version(self.models_dir)
            if not parent:
                raise RuntimeError("no current intent model to compare with")
            proc = subprocess.run(self._command(parent, job["call_ids"]), capture_output=True, text=True, env={**os.environ, "DATA_DIR": str(self.data_dir)})
            out = proc.stdout + proc.stderr
            found = re.search(r"saved (\S+) \(", out)
            if proc.returncode != 0 or not found:
                raise RuntimeError("training failed: " + (out.strip().splitlines() or ["no output"])[-1][:200])
            version = found.group(1)
            conn = registry.get_conn()
            try:
                all_runs, _ = registry.runs(self.models_dir, conn)
                record = all_runs[version]
                ok, reason = gate(record.get("vs_parent"))
                registry.register({**record, "percall": {"call_ids": job["call_ids"], "passed": ok, "reason": reason, "promoted": ok}}, self.models_dir, conn)
                if ok:  # (after the verdict is on the experiment's record: the release is cut from it)
                    self._make_current(version, conn)
            finally:
                if conn is not None:
                    conn.close()
            job.update(state="done", version=version, promoted=ok, reason=reason)
        except Exception as exc:  # a run never takes the server down
            job.update(state="failed", reason=f"{type(exc).__name__}: {exc}"[:300])
        finally:
            job["finished_at"] = time.time()
            with self._lock:
                self.running = False
                self._save()
                if self.pending:
                    self._start()

    def _make_current(self, experiment: str, conn) -> None:
        """The experiment becomes the release and intent-current.joblib; a Samvaad bundle with the current reply chooser is made current."""
        from voice_agent.train import bundle as bundles

        release = registry.cut_release(experiment, self.models_dir, conn) if not registry.is_release(experiment) else experiment
        registry.promote(release, self.models_dir, conn)
        chooser = registry.runs(self.models_dir, conn, "reply-chooser")[1]
        if chooser:
            try:
                version = bundles.create_bundle(self.models_dir, release, chooser, conn, note=f"per-call training: intent {release}")
                bundles.promote_bundle(version, self.models_dir, conn)
            except Exception:
                pass  # the bundle is a label; the intent model is already current
