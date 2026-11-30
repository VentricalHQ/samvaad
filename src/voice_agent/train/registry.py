"""Model versions: what was trained, on what, how it scored on the fixed benchmarks, and which one is current.

    python -m voice_agent.train.registry list
    python -m voice_agent.train.registry show v3
    python -m voice_agent.train.registry promote 1.2.0  # copies intent-1.2.0.joblib to intent-current.joblib, what SHADOW_MODEL loads
    python -m voice_agent.train.registry compare 1.1.0 1.2.0
    python -m voice_agent.train.registry backfill       # 1.0.0-1.2.0 (the old v1-v3) from what is known (unknowns marked)
    python -m voice_agent.train.registry migrate        # rename vN records, files and database rows to semantic versions

Versions are semantic (MAJOR.MINOR.PATCH), computed from the parent version, never chosen by hand (a wrong manual one is refused):
    MAJOR  the contract with the app changes: classes added, removed or renamed
    MINOR  new or more data, or optional context groups added or removed; same classes
    PATCH  a retrain on the same data and the same contract (a fix, a parameter)
The old v1, v2, ... names still work everywhere as aliases.

Model families: "intent" (the intent classifier, the default) and "reply-chooser". A family has its own versions (each starts at 1.0.0), files
(<family>-<version>.joblib, <family>-current.joblib), registry file (registry.json for intent, registry-<family>.json) and its rows in model_runs
(version "<family>:<version>"; the family's current pointer lives in its registry file, because model_runs allows one current row only).
Files: DATA_DIR/models/intent-<version>.joblib + .json (the record) + .manifest.jsonl.gz, registry.json (all records + the current pointer).
When DATABASE_URL works, records are also upserted into the Postgres table model_runs (DDL below) and listing reads from there;
without a database the JSON file is the registry. Models never go in git.
"""
import argparse
import gzip
import hashlib
import json
import os
import re
import shutil
import statistics
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

MODEL_RUNS_DDL = """
CREATE TABLE IF NOT EXISTS model_runs (
    version     text PRIMARY KEY,               -- v1, v2, ...
    created_at  timestamptz NOT NULL,
    git_commit  text,
    status      text NOT NULL DEFAULT 'trained',  -- trained | backfilled
    is_current  boolean NOT NULL DEFAULT false,   -- what the pod's SHADOW_MODEL loads; at most one row
    record      jsonb NOT NULL                    -- the full record: data snapshot, groups, params, benchmark metrics, latency, notes
);
CREATE UNIQUE INDEX IF NOT EXISTS model_runs_one_current ON model_runs (is_current) WHERE is_current;
"""


def models_dir(data_dir: str | Path | None = None) -> Path:
    return Path(data_dir or os.environ.get("DATA_DIR") or "data") / "models"


# ------------------------------------------------------------------ measuring
def evaluate(model, rows: list[dict]) -> dict:
    """accuracy, macro-F1 (over the classes in the truth) and per-class precision/recall/F1/support."""
    from sklearn.metrics import accuracy_score, precision_recall_fscore_support

    truth = [r["label"] for r in rows]
    predicted = [str(p) for p, _ in model.predict_many([r["text"] for r in rows], [{g: r.get(g) for g in ("prev", "prev_customer", "stage", "topic", "summary")} for r in rows])]
    labels = sorted(set(truth) | set(predicted))
    p, r, f, support = precision_recall_fscore_support(truth, predicted, labels=labels, zero_division=0)
    per_class = {lab: {"precision": round(float(a), 3), "recall": round(float(b), 3), "f1": round(float(c), 3), "support": int(d)}
                 for lab, a, b, c, d in zip(labels, p, r, f, support)}
    in_truth = [lab for lab in labels if per_class[lab]["support"]]
    from voice_agent.train.lang import by_language

    context_of = lambda r: {g: r.get(g) for g in ("prev", "prev_customer", "stage", "topic", "summary")}  # noqa: E731
    return {"n": len(rows), "accuracy": round(float(accuracy_score(truth, predicted)), 4),
            "macro_f1": round(sum(per_class[lab]["f1"] for lab in in_truth) / len(in_truth), 4) if in_truth else None, "per_class": per_class,
            "by_language": by_language(model, rows, context_of), **_by_quality(truth, predicted, rows)}


def _by_quality(truth: list, predicted: list, rows: list[dict]) -> dict:
    """Accuracy split by the quality tag of the call (good / average / bad for production calls, "original" for the first corpus), when rows have one."""
    if not any("quality" in r for r in rows):
        return {}
    groups: dict[str, list[int]] = {}
    for t, p, r in zip(truth, predicted, rows):
        g = groups.setdefault(r.get("quality") or "original", [0, 0])
        g[0] += t == p
        g[1] += 1
    return {"by_quality": {k: {"n": n, "accuracy": round(ok / n, 4)} for k, (ok, n) in sorted(groups.items())}}


def measure_latency(model, texts: list[str], contexts: list[dict | None] | None = None, n: int = 300) -> dict:
    times = []
    for i in range(n):
        start = time.perf_counter()
        model.predict(texts[i % len(texts)], (contexts or [None])[i % len(contexts or [None])])
        times.append((time.perf_counter() - start) * 1000)
    times = times[10:]
    return {"p50_ms": round(statistics.median(times), 2), "p95_ms": round(statistics.quantiles(times, n=100)[94], 2), "n": len(times)}


def git_info() -> dict:
    def run(*args):
        try:
            return subprocess.run(["git", *args], capture_output=True, text=True, timeout=5).stdout.strip()
        except Exception:
            return ""
    return {"git_commit": run("rev-parse", "--short", "HEAD") or None, "git_dirty": bool(run("status", "--porcelain", "--untracked-files=no"))}


def require_pod(conn, action: str) -> None:
    """Training happens in the pod. The registry in the database is shared (the laptop reaches the same one through a port-forward), so a run outside the pod
    may only add EXPERIMENT records: it must not cut a release, make a model current or make a bundle. The pod's image sets TRAINER_HOST=pod. (No database
    connection = a private file registry, nothing shared: free to use.)"""
    if conn is not None and os.environ.get("TRAINER_HOST", "").strip().lower() != "pod":
        raise SystemExit(f"refusing to {action}: the registry is shared and only the pod may change releases or the current model (TRAINER_HOST=pod); "
                         "runs elsewhere are experiment records only")


# ------------------------------------------------------------------ storage
FAMILIES = ("intent", "reply-chooser", "reply-writer", "suno")
FAMILY_NAMES = {"intent": "Samvaad Samjho", "reply-chooser": "Samvaad Chuno", "reply-writer": "Samvaad Likho", "suno": "Samvaad Suno"}  # Ashwin's names: Samjho (understands), Chuno (chooses), Likho (writes), Suno (listens), later Bolo (speaks); keys and file names do not change  # display names; versions and file names do not change


def _registry_file(family: str) -> str:
    return "registry.json" if family == "intent" else f"registry-{family}.json"


def _key(family: str, version: str) -> str:
    """The model_runs primary key: the plain version for the intent family (as it always was), "<family>:<version>" for the others."""
    return version if family == "intent" else f"{family}:{version}"


def _load_model(family: str, path: Path):
    if family == "reply-chooser":
        from voice_agent.train.chooser import ReplyChooser

        return ReplyChooser.load(path)
    from voice_agent.train.classifier import IntentClassifier

    return IntentClassifier.load(path)


def _read(directory: Path, family: str = "intent") -> dict:
    path = directory / _registry_file(family)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"current": None, "runs": {}}


def _write(directory: Path, registry: dict, family: str = "intent") -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / _registry_file(family)).write_text(json.dumps(registry, ensure_ascii=False, indent=1), encoding="utf-8")


SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-exp\.(\d+))?$")


def semver_key(version: str) -> tuple[int, int, int, int, int]:
    """Sort key: 2.0.0-exp.1 < 2.0.0-exp.2 < 2.0.0 < 2.0.1 (an experiment sorts before the release it may become)."""
    m = SEMVER.match(version)
    return (int(m[1]), int(m[2]), int(m[3]), 0 if m[4] else 1, int(m[4] or 0)) if m else (0, 0, 0, 0, 0)


def is_release(version: str) -> bool:
    m = SEMVER.match(version)
    return bool(m) and not m[4]


def base_of(version: str) -> str:
    """2.0.0-exp.3 -> 2.0.0"""
    return version.split("-")[0]


def highest_release(all_runs: dict) -> dict | None:
    found = [v for v in all_runs if is_release(v)]
    return all_runs[max(found, key=semver_key)] if found else None


def contract_of(model) -> dict:
    """What the app depends on: the classes the model can answer and the optional context groups it uses."""
    return {"classes": sorted(str(c) for c in model.classes), "groups": sorted(model.groups)}


def compute_version(parent: dict | None, contract: dict, data_hash: str | None) -> tuple[str, str, str]:
    """(version, bump, reason) from the parent record. Classes changed: MAJOR. Groups or data changed: MINOR. Otherwise PATCH."""
    if not parent:
        return "1.0.0", "initial", "first model"
    major, minor, patch = semver_key(parent["version"])[:3]
    old = parent.get("contract") or {}
    added, removed = sorted(set(contract["classes"]) - set(old.get("classes", []))), sorted(set(old.get("classes", [])) - set(contract["classes"]))
    if added or removed:
        return f"{major + 1}.0.0", "major", f"classes changed: +{added} -{removed}"
    gained, lost = sorted(set(contract["groups"]) - set(old.get("groups", []))), sorted(set(old.get("groups", [])) - set(contract["groups"]))
    if gained or lost:
        return f"{major}.{minor + 1}.0", "minor", f"optional context groups changed: +{gained} -{lost}"
    if data_hash != (parent.get("data") or {}).get("hash") or not data_hash:
        return f"{major}.{minor + 1}.0", "minor", "training data changed"
    return f"{major}.{minor}.{patch + 1}", "patch", "same data and contract"


def resolve(name: str, all_runs: dict) -> str:
    """A version name or an old alias (v3) as the semantic version it stands for; KeyError if there is none."""
    from voice_agent.train.shadow import LEGACY_ALIASES

    if name in all_runs:
        return name
    for version, record in all_runs.items():
        if name in (record.get("aliases") or []):
            return version
    if LEGACY_ALIASES.get(name) in all_runs:
        return LEGACY_ALIASES[name]
    raise KeyError(name)


def get_conn(url: str | None = None):
    """A Postgres connection, or None when there is no DATABASE_URL, no driver or no database (the JSON file is the registry then)."""
    try:
        from voice_agent.train.corpus import connect

        return connect(url)
    except Exception:
        return None


def db_upsert(conn, record: dict, is_current: bool = False) -> None:
    with conn.cursor() as cur:
        if is_current and record.get("family", "intent") == "intent":  # (model_runs allows one current row: only the intent family uses it)
            cur.execute("UPDATE model_runs SET is_current = false WHERE is_current")
        cur.execute(
            "INSERT INTO model_runs (version, created_at, git_commit, status, is_current, record) VALUES (%s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (version) DO UPDATE SET record = EXCLUDED.record, git_commit = EXCLUDED.git_commit, status = EXCLUDED.status",
            (_key(record.get("family", "intent"), record["version"]), record["created_at"], record.get("git_commit"), record.get("status", "trained"), is_current,
             json.dumps(record, ensure_ascii=False)))
    conn.commit()


def db_set_current(conn, version: str) -> None:
    with conn.cursor() as cur:
        cur.execute("UPDATE model_runs SET is_current = (version = %s)", (version,))
    conn.commit()


def register(record: dict, directory: Path, conn=None) -> None:
    """Add a record to registry.json (always) and to model_runs (when a connection is given and works)."""
    family = record.get("family", "intent")
    registry = _read(directory, family)
    registry["runs"][record["version"]] = record
    _write(directory, registry, family)
    (directory / f"{family}-{record['version']}.json").write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    if conn is not None:
        try:
            db_upsert(conn, record, is_current=registry.get("current") == record["version"])
        except Exception as exc:
            print(f"model_runs not updated ({type(exc).__name__}); registry.json has it")


# ------------------------------------------------------------------ training-set manifest
def row_id(row: dict) -> str:
    """A stable id for a training example: its normalised text and label."""
    from voice_agent.nlu.parsers import normalize

    return hashlib.sha1(f"{normalize(row['text'])}\t{row['label']}".encode("utf-8")).hexdigest()[:12]


def write_manifest(rows: list[dict], path: Path) -> int:
    """One line per training example: {id, source, label, label_source, text}, gzipped. Holds customer text: keep it out of git, like the models."""
    with gzip.open(path, "wt", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps({"id": row_id(r), "source": r.get("source") or "", "label": r["label"], "label_source": r.get("label_source") or "",
                                "text": r["text"]}, ensure_ascii=False) + "\n")
    return len(rows)


def read_manifest(path: Path) -> list[dict]:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def diff_manifests(old: list[dict], new: list[dict]) -> dict[str, dict]:
    """{source: {"added", "removed", "kept"}} counting examples by id; a relabelled text counts as removed + added."""
    ids = lambda rows: {(r["source"], r["id"]) for r in rows}  # noqa: E731
    a, b = ids(old), ids(new)
    out: dict[str, dict] = {}
    for source in sorted({s for s, _ in a | b}):
        sa, sb = {i for s, i in a if s == source}, {i for s, i in b if s == source}
        out[source] = {"added": len(sb - sa), "removed": len(sa - sb), "kept": len(sa & sb)}
    return out


def save_version(model, record: dict, directory: Path, conn=None, manifest: list[dict] | None = None, version: str | None = None,
                 parent: str | None = None, experiment: int | None = None, base: str | None = None,
                 family: str = "intent") -> str:
    """Write intent-<version>.joblib, .json and the manifest, and register. The version is computed from the parent (default: the highest
    release) and the model's contract; a `version` that differs is refused. `experiment` n registers it as a pre-release <base>-exp.n, which
    uses no release number (`base`: the shared release number of a run's variants). It goes into the model's meta so live readings carry it."""
    if experiment is None:
        require_pod(conn, "register a release")
    directory.mkdir(parents=True, exist_ok=True)
    all_runs, _ = runs(directory, conn, family)
    parent_record = all_runs[resolve(parent, all_runs)] if parent else highest_release(all_runs)
    contract = contract_of(model)
    computed, bump, reason = compute_version(parent_record, contract, (record.get("data") or {}).get("hash"))
    if version and version != computed:
        raise ValueError(f"version {version} refused: against parent {parent_record['version'] if parent_record else None} this change is a "
                         f"{bump} bump ({reason}), so the version is {computed}")
    if experiment is not None:
        computed = f"{base or computed}-exp.{experiment}"
    if computed in all_runs:
        raise ValueError(f"version {computed} already exists; pick the parent it should derive from with parent=")
    version = computed
    model.meta["version"] = version
    record = {**record, "family": family, "version": version, "kind": "experiment" if experiment is not None else "release",
              "parent": parent_record["version"] if parent_record else None, "bump": bump, "bump_reason": reason,
              "contract": contract, **({"internal": model.internal} if hasattr(model, "internal") else {}), "aliases": record.get("aliases", []), "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "files": {"model": f"{family}-{version}.joblib", "record": f"{family}-{version}.json"}}
    model.save(directory / f"{family}-{version}.joblib")
    if manifest is not None:
        record["files"]["manifest"] = f"{family}-{version}.manifest.jsonl.gz"
        record["data"] = {**record.get("data", {}), "manifest_rows": write_manifest(manifest, directory / record["files"]["manifest"])}
    from voice_agent.train import changelog as cl

    info = record.pop("experiment", None) or {}
    if experiment is not None:
        sibling = all_runs.get(f"{computed.split('-')[0]}-exp.1") if experiment > 1 else None
        record["changelog"] = cl.experiment_changelog(record, sibling, info.get("hypothesis") or "", info.get("variant") or "", record.get("note") or "")
    else:
        record["changelog"] = cl.release_changelog(record, parent_record, directory, record.get("note") or "", record.pop("fixes", None))
    register(record, directory, conn)
    return version


def cut_release(experiment: str, directory: Path, conn=None, family: str = "intent") -> str:
    """Make the real release (2.0.0) from an experiment (2.0.0-exp.1): same model, re-stamped, with a link back; the experiment stays as a record."""
    require_pod(conn, "cut a release")
    all_runs, _ = runs(directory, conn, family)
    release = base_of(experiment)
    if release in all_runs:
        raise SystemExit(f"{release} already exists (cut from {all_runs[release].get('promoted_from')}); an experiment can only become its own base version")
    exp = dict(all_runs[experiment])
    model = _load_model(family, directory / f"{family}-{experiment}.joblib")
    model.meta["version"] = release
    model.save(directory / f"{family}-{release}.joblib")
    files = {"model": f"{family}-{release}.joblib", "record": f"{family}-{release}.json"}
    if (exp.get("files") or {}).get("manifest") and (directory / exp["files"]["manifest"]).exists():
        files["manifest"] = f"{family}-{release}.manifest.jsonl.gz"
        shutil.copy2(directory / exp["files"]["manifest"], directory / files["manifest"])
    from voice_agent.train import changelog as cl

    parent = all_runs.get(exp.get("parent") or "")
    cut = {**exp, "version": release, "kind": "release", "promoted_from": experiment, "released_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "files": files, "aliases": exp.get("aliases", [])}
    cut["changelog"] = cl.release_changelog(cut, parent, directory, exp.get("note") or "")
    cut["changelog"]["experiment"] = {"from": experiment, "hypothesis": (exp.get("changelog") or {}).get("hypothesis"), "result": (exp.get("changelog") or {}).get("result")}
    register(cut, directory, conn)
    register({**cl.set_verdict(exp, "promoted"), "released_as": release, "aliases": []}, directory, conn)  # the old names point to the release now
    for v, other in all_runs.items():  # the experiments of the same run that were not chosen are discarded (unless someone already marked them kept)
        if v != experiment and not is_release(v) and base_of(v) == release and (other.get("changelog") or {}).get("verdict", "pending") == "pending":
            register(cl.set_verdict(other, "discarded"), directory, conn)
    return release


def promote(version: str, directory: Path, conn=None, family: str = "intent") -> Path:
    """Make `version` (or an old alias like v3) the current one: intent-current.joblib (what SHADOW_MODEL loads) becomes a copy of it.
    An experiment (2.0.0-exp.1) first becomes the real release (2.0.0), linked to it; the other experiments stay as records."""
    require_pod(conn, "make a model current")
    try:
        version = resolve(version, runs(directory, conn, family)[0])
    except KeyError:
        raise SystemExit(f"no such model: {version}")
    if not is_release(version):  # an experiment: cut its release first
        try:
            version = cut_release(version, directory, conn, family)
        except KeyError:
            raise SystemExit(f"no such model: {version}")
    source = directory / f"{family}-{version}.joblib"
    if not source.exists():
        raise SystemExit(f"no such model: {source}")
    target = directory / f"{family}-current.joblib"
    shutil.copy2(source, target)
    registry = _read(directory, family)
    registry["current"] = version
    _write(directory, registry, family)
    if conn is not None and family == "intent":
        try:
            db_set_current(conn, version)
        except Exception as exc:
            print(f"model_runs not updated ({type(exc).__name__})")
    return target


def runs(directory: Path, conn=None, family: str = "intent") -> tuple[dict, str | None]:
    """({version: record}, current), from the database when it answers, else the family's registry file."""
    registry = _read(directory, family)
    if conn is not None:
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT version, record, is_current FROM model_runs ORDER BY created_at")
                found = [(v, r if isinstance(r, dict) else json.loads(r), c) for v, r, c in cur.fetchall()]
            found = [(r["version"], r, c) for _, r, c in found if r.get("family", "intent") == family]
            if found:
                # only the intent family has a current row in the table; the others keep their pointer in their registry file
                current = next((v for v, _, c in found if c), None) if family == "intent" else registry.get("current")
                return {v: r for v, r, _ in found}, current or registry.get("current")
        except Exception:
            pass
    return registry["runs"], registry.get("current")


# ------------------------------------------------------------------ reporting
def _sort_key(version: str) -> tuple[int, int, int, int, int]:
    return semver_key(version)


# ------------------------------------------------------------------ lifecycle: experimental -> candidate -> stable -> deprecated
STATUSES = ("experimental", "candidate", "stable", "deprecated")
STATUS_ORDER = {"stable": 0, "candidate": 1, "deprecated": 2, "experimental": 3}  # selectors list stable first
MAX_P95_MS = 25.0
MAX_RECALL_DROP = 0.10
MIN_CLASS_ROWS = 5
MIN_LIVE_CALLS = 20


def status_of(version: str, record: dict) -> str:
    """experimental for a pre-release; for a release the recorded status (candidate until it is validated)."""
    if not is_release(version):
        return "experimental"
    return (record.get("lifecycle") or {}).get("status", "candidate")


def display_text(version: str, record: dict, current: str | None) -> str:
    """e.g. "Samvaad Samjho 2.0.0 · stable · current"."""
    name = FAMILY_NAMES.get(record.get("family", "intent"), "Samvaad")
    return " · ".join([f"{name} {version}", status_of(version, record)] + (["current"] if version == current else []))


def set_status(directory: Path, version: str, status: str, note: str, conn=None, family: str = "intent", gates: list | None = None) -> dict:
    """Set a release's lifecycle status by hand (history, or a decision), with a note. The gates for `stable` are checked by stabilize()."""
    if status not in STATUSES or status == "experimental":
        raise ValueError(f"status must be one of candidate, stable, deprecated (got {status!r}); experiments are experimental by name")
    all_runs, _ = runs(directory, conn, family)
    version = resolve(version, all_runs)
    if not is_release(version):
        raise ValueError(f"{version} is an experiment: cut a release from it first (promote)")
    record = dict(all_runs[version])
    record["lifecycle"] = {"status": status, "since": datetime.now(timezone.utc).isoformat(timespec="seconds"), "note": note, **({"gates": gates} if gates else {})}
    register(record, directory, conn)
    return record


def live_agreement(data_dir: Path, version: str, key: str = "shadow") -> dict:
    """Live shadow agreement of a version from the per-call analyses (learning/runs.jsonl): {calls, n, agree, pct}."""
    path = Path(data_dir) / "learning" / "runs.jsonl"
    calls = n = agree = 0
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                by = ((json.loads(line).get(key) or {}).get("by_version") or {}).get(version)
            except json.JSONDecodeError:
                continue
            if by and by.get("n"):
                calls, n, agree = calls + 1, n + by["n"], agree + by["agree"]
    return {"calls": calls, "n": n, "agree": agree, "pct": round(100 * agree / n, 1) if n else None}


def check_gates(candidate: dict, reference: dict | None, data_dir: Path, family: str = "intent") -> list[dict]:
    """The stable gates for a candidate against the reference (the previous stable, else the previous release). Each result: {gate, ok, waived, detail}."""
    out = []

    def add(gate, ok, detail, waived=False):
        out.append({"gate": gate, "ok": bool(ok) or waived, "waived": waived, "detail": detail})

    cb, rb = candidate.get("benchmarks") or {}, (reference or {}).get("benchmarks") or {}
    # (a) at least as good as the reference on the frozen benchmarks that do not change: the 57 real bot turns, and gold once it exists
    names = [n for n in ("real_bot_calls", "gold") if n in cb and n in rb] if reference else []  # (corpus_test grows with the corpus, so it is not a gate)
    if reference is None:
        add("a_benchmarks", True, "no earlier release to compare with", waived=True)
    elif not names:
        add("a_benchmarks", False, "no frozen benchmark is measured for both versions: re-measure on the current benchmarks first")
    for n in names:
        if cb[n].get("hash") != rb[n].get("hash"):
            add(f"a_benchmarks:{n}", False, f"the {n} set changed ({rb[n].get('hash')} -> {cb[n].get('hash')}): not comparable, re-measure the reference")
        else:
            add(f"a_benchmarks:{n}", cb[n]["accuracy"] >= rb[n]["accuracy"], f"{n}: accuracy {cb[n]['accuracy']} vs {rb[n]['accuracy']} ({reference['version']})")
    # (b) no class with enough rows loses more than 10 points of recall
    for n in names:
        if cb[n].get("hash") != rb[n].get("hash"):
            continue
        drops = [f"{c} {rb[n]['per_class'][c]['recall']:.2f}->{cb[n]['per_class'].get(c, {}).get('recall', 0):.2f}" for c, v in (rb[n].get("per_class") or {}).items()
                 if v.get("support", 0) >= MIN_CLASS_ROWS and rb[n]["per_class"][c]["recall"] - cb[n]["per_class"].get(c, {}).get("recall", 0) > MAX_RECALL_DROP]
        if rb[n].get("per_class"):
            add(f"b_recall:{n}", not drops, f"{n}: " + (f"recall fell by more than 10 points for {', '.join(drops)}" if drops else "no class with >=5 rows dropped more than 10 points"))
    # (c) latency
    p95 = (candidate.get("latency") or {}).get("p95_ms")
    add("c_latency", p95 is not None and p95 <= MAX_P95_MS, f"p95 {p95} ms (limit {MAX_P95_MS})")
    # (d) live shadow agreement
    if reference is None:
        add("d_live", True, "first stable release: live agreement is waived", waived=True)
    elif family != "intent":
        add("d_live", True, "live agreement per chooser version is not tracked yet: waived", waived=True)
    else:
        ref_live, live = live_agreement(data_dir, reference["version"]), live_agreement(data_dir, candidate["version"])
        if ref_live["calls"] < MIN_LIVE_CALLS:
            add("d_live", True, f"the reference has {ref_live['calls']} live shadow calls (< {MIN_LIVE_CALLS}): nothing to hold the candidate to yet", waived=True)
        elif live["calls"] < MIN_LIVE_CALLS:
            add("d_live", False, f"{live['calls']} live shadow calls for {candidate['version']}, need {MIN_LIVE_CALLS}")
        else:
            add("d_live", live["pct"] >= ref_live["pct"], f"live agreement {live['pct']}% over {live['calls']} calls vs {ref_live['pct']}% for {reference['version']}")
    return out


def stabilize(version: str, directory: Path, conn=None, family: str = "intent", data_dir: Path | None = None) -> tuple[bool, list[dict]]:
    """Make a release stable if it passes the gates (older stables become deprecated); refuse with the reasons otherwise."""
    all_runs, _ = runs(directory, conn, family)
    version = resolve(version, all_runs)
    if not is_release(version):
        raise ValueError(f"{version} is an experiment: cut a release from it first (promote)")
    older = sorted((v for v in all_runs if is_release(v) and semver_key(v) < semver_key(version)), key=semver_key)
    stables = [v for v in older if status_of(v, all_runs[v]) == "stable"]
    reference = all_runs[stables[-1] if stables else older[-1]] if (stables or older) else None
    results = check_gates({**all_runs[version], "version": version}, reference and {**reference}, data_dir or directory.parent, family)
    if not all(r["ok"] for r in results):
        return False, results
    for v in stables:
        set_status(directory, v, "deprecated", f"superseded by {version}", conn, family)
    set_status(directory, version, "stable", "passed the stable gates" + (f" against {reference['version']}" if reference else ""), conn, family, results)
    return True, results


def format_list(all_runs: dict, current: str | None, show_all: bool = False) -> str:
    out = [f"{'version':14} {'status':12} {'bump':8} {'created':20} {'commit':9} {'groups':22} {'p95 ms':>6}  benchmarks (macro-F1 / accuracy)"]
    hidden = [v for v in all_runs if not is_release(v)]
    for v in sorted(all_runs if show_all else [v for v in all_runs if is_release(v)], key=_sort_key):
        r = all_runs[v]
        marks = "  ".join(f"{n}={b.get('macro_f1')}/{b.get('accuracy')}" for n, b in (r.get("benchmarks") or {}).items()) or "-"
        label = v + (f" ({','.join(r['aliases'])})" if r.get("aliases") else "") + ("*" if v == current else "") + (f" ->{r['released_as']}" if r.get("released_as") else "")
        out.append(f"{label:14} {status_of(v, r):12} {str(r.get('bump') or '-'):8} {str(r.get('created_at', ''))[:19]:20} {str(r.get('git_commit') or '?'):9} "
                   f"{','.join(r.get('groups') or []) or 'none':22} {(r.get('latency') or {}).get('p95_ms', '-')!s:>6}  {marks}"
                   + ("  [backfilled]" if r.get("status") == "backfilled" else ""))
    out.append("* = current (what SHADOW_MODEL loads)" + ("" if show_all or not hidden else f"; {len(hidden)} experiments hidden (list --all)"))
    return "\n".join(out)


def format_show(record: dict) -> str:
    return json.dumps(record, ensure_ascii=False, indent=1)


def compare(a: dict, b: dict, directory: Path | None = None) -> str:
    out = [f"{a['version']} -> {b['version']}"]
    for name in sorted(set(a.get("benchmarks") or {}) | set(b.get("benchmarks") or {})):
        x, y = (a.get("benchmarks") or {}).get(name), (b.get("benchmarks") or {}).get(name)
        if not x or not y:
            out.append(f"{name}: only in {a['version'] if x else b['version']}")
            continue
        warn = "" if x["hash"] == y["hash"] else f"  !! benchmark changed ({x['hash']} -> {y['hash']}), not comparable"
        out.append(f"{name} (n={y['n']}): accuracy {x['accuracy']} -> {y['accuracy']}, macro-F1 {x['macro_f1']} -> {y['macro_f1']}{warn}")
        if not warn:
            moves = sorted(((y["per_class"].get(c, {}).get("f1", 0) - x["per_class"].get(c, {}).get("f1", 0), c)
                            for c in set(x["per_class"]) | set(y["per_class"])), key=lambda m: m[0])
            out.append("   F1 per class, biggest moves: " + ", ".join(f"{c} {d:+.2f}" for d, c in (moves[:3] + moves[-3:]) if abs(d) >= 0.01))
    out += _data_diff(a, b, directory)
    la, lb = a.get("latency") or {}, b.get("latency") or {}
    out.append(f"latency p50/p95 ms: {la.get('p50_ms')}/{la.get('p95_ms')} -> {lb.get('p50_ms')}/{lb.get('p95_ms')}")
    return "\n".join(out)


def _data_diff(a: dict, b: dict, directory: Path | None) -> list[str]:
    files = [(r.get("files") or {}).get("manifest") for r in (a, b)]
    if not directory or not all(files) or not all((directory / f).exists() for f in files):
        return ["training data: no manifest for both versions, cannot diff"]
    diff = diff_manifests(read_manifest(directory / files[0]), read_manifest(directory / files[1]))
    lines = [f"training data by source (rows added / removed / kept):"]
    lines += [f"   {s}: +{d['added']} -{d['removed']} ={d['kept']}" for s, d in diff.items() if d["added"] or d["removed"]] or ["   no change"]
    return lines


# ------------------------------------------------------------------ backfill
HISTORY = {
    "1.0.0": {"alias": "v1", "files": ["aug.joblib", "intent-v1.joblib", "intent-1.0.0.joblib"], "created_at": "2026-11-26T19:40:00+00:00", "git_commit": "c0da8c0",
              "data": "export (780 rows) + synthetic paraphrases (1145 rows) = 1690 rows, 20 classes", "parent": None, "bump": "initial",
              "notes": "first shadow model on the pod; trained before slot answers and question features; its old 91% hold-out and 70% eval figures were leaky"},
    "1.1.0": {"alias": "v2", "files": ["intent-v2.joblib", "intent-1.1.0.joblib"], "created_at": "2026-11-26T20:30:00+00:00", "git_commit": "e668885",
              "data": "export + synthetic + slot answers (664) + evals/utterances + evals/objections = 2818 rows, 23 classes", "parent": "1.0.0", "bump": "minor",
              "notes": "adds real slot-answer phrasings as 'answer' (new data)"},
    "1.2.0": {"alias": "v3", "files": ["intent-v3.joblib", "intent-1.2.0.joblib"], "created_at": "2026-11-27T09:00:00+00:00", "git_commit": "fa8bcbf",
              "data": "same 2818 rows as v2", "parent": "1.1.0", "bump": "minor",
              "notes": "adds question-word and question-mark features; deployed as intent-current on the pod"},
}


def backfill(directory: Path, data_dir: Path, conn=None) -> list[str]:
    """Register the first three models (the old v1-v3) as 1.0.0, 1.1.0 and 1.2.0, with what is known; unknowns are marked."""
    from voice_agent.train.benchmarks import benchmark_sets
    from voice_agent.train.classifier import IntentClassifier

    sets = benchmark_sets(data_dir)
    done = []
    for version, info in HISTORY.items():
        source = next((directory / f for f in info["files"] if (directory / f).exists()), None)
        if source is None:
            print(f"{version}: no model file found ({info['files']}), skipped")
            continue
        model = IntentClassifier.load(source)
        model.meta["version"] = version
        target = directory / f"intent-{version}.joblib"
        model.save(target)
        texts = [r["text"] for s in sets.values() for r in s["rows"]][:20] or ["haan"]
        record = {"version": version, "aliases": [info["alias"]], "status": "backfilled", "created_at": info["created_at"], "git_commit": info["git_commit"],
                  "git_dirty": None, "note": info["notes"], "groups": list(model.groups), "params": model.params(), "contract": contract_of(model),
                  "parent": info["parent"], "bump": info["bump"], "bump_reason": "assigned by hand when versions became semantic (history)",
                  "data": {"description": info["data"], "sources": "UNKNOWN: exact files and hashes were not recorded", "hash": None},
                  "benchmarks": {n: {"hash": s["hash"], "n": s["n"], **evaluate(model, s["rows"])} for n, s in sets.items()},
                  "latency": measure_latency(model, texts), "files": {"model": target.name, "record": f"intent-{version}.json"},
                  "unknowns": ["data snapshot hash", "exact training row list", "whether the 57 real turns were excluded (they were not used for training)"]}
        register(record, directory, conn)
        done.append(version)
    return done


def rename_version(directory: Path, old: str, new: str, conn=None, extra: dict | None = None, family: str = "intent") -> None:
    """Rename a version everywhere: files, the model's own stamp, registry.json (and its current pointer) and the model_runs row."""
    all_runs, _ = runs(directory, conn, family)
    record = dict(all_runs[old])
    model = _load_model(family, directory / f"{family}-{old}.joblib")
    model.meta["version"] = new
    for suffix in (".json", ".manifest.jsonl.gz"):
        if (directory / f"{family}-{old}{suffix}").exists():
            (directory / f"{family}-{old}{suffix}").rename(directory / f"{family}-{new}{suffix}")
    model.save(directory / f"{family}-{new}.joblib")
    (directory / f"{family}-{old}.joblib").unlink(missing_ok=True)
    record.update(version=new, files={k: f.replace(f"{family}-{old}.", f"{family}-{new}.") for k, f in (record.get("files") or {}).items()}, **(extra or {}))
    registry = _read(directory, family)
    registry["runs"].pop(old, None)
    registry["runs"][new] = record
    if registry.get("current") == old:
        registry["current"] = new
    _write(directory, registry, family)
    (directory / f"{family}-{new}.json").write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    if conn is not None:
        try:
            with conn.cursor() as cur:
                cur.execute("UPDATE model_runs SET version = %s, record = %s WHERE version = %s", (_key(family, new), json.dumps(record, ensure_ascii=False), _key(family, old)))
            conn.commit()
        except Exception as exc:
            conn.rollback()
            print(f"model_runs row {old} not renamed ({type(exc).__name__})")


def migrate(directory: Path, conn=None) -> dict[str, str]:
    """Rename records, files and database rows made under the old vN names to semantic versions (idempotent).
    v1-v3 are the fixed history; later ones get their version computed in order from the parent, like a new run would."""
    from voice_agent.train.classifier import IntentClassifier

    all_runs, current = runs(directory, conn)
    old = sorted((v for v in all_runs if re.fullmatch(r"v\d+", v)), key=lambda v: int(v[1:]))
    fixed = {info["alias"]: version for version, info in HISTORY.items()}
    renamed: dict[str, str] = {}
    migrated: dict[str, dict] = {}  # the records as renamed so far, new version -> record (a later one derives from them)
    for name in old:
        record = dict(all_runs[name])
        model = IntentClassifier.load(directory / f"intent-{name}.joblib")
        contract = contract_of(model)
        if name in fixed:
            version, bump, reason = fixed[name], HISTORY[fixed[name]]["bump"], "assigned by hand when versions became semantic (history)"
            parent = HISTORY[fixed[name]]["parent"]
        else:
            semvers = {v: r for v, r in {**all_runs, **migrated}.items() if SEMVER.match(v)}
            parent_record = semvers[max(semvers, key=semver_key)] if semvers else None
            if parent_record and "contract" not in parent_record:
                parent_record = {**parent_record, "contract": contract_of(IntentClassifier.load(directory / f"intent-{parent_record['version']}.joblib"))}
            version, bump, reason = compute_version(parent_record, contract, (record.get("data") or {}).get("hash"))
            parent = parent_record["version"] if parent_record else None
        model.meta["version"] = version
        for suffix in (".joblib", ".json", ".manifest.jsonl.gz"):
            src = directory / f"intent-{name}{suffix}"
            if src.exists() and suffix != ".joblib":
                src.rename(directory / f"intent-{version}{suffix}")
        model.save(directory / f"intent-{version}.joblib")
        (directory / f"intent-{name}.joblib").unlink(missing_ok=True)
        files = {k: f.replace(f"intent-{name}.", f"intent-{version}.") for k, f in (record.get("files") or {}).items()}
        record.update(version=version, aliases=sorted(set((record.get("aliases") or []) + [name])), parent=parent, bump=bump, bump_reason=reason,
                      contract=contract, files=files)
        renamed[name] = version
        migrated[version] = record
        registry = _read(directory)
        registry["runs"].pop(name, None)
        registry["runs"][version] = record
        if registry.get("current") == name:
            registry["current"] = version
        _write(directory, registry)
        (directory / f"intent-{version}.json").write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
        if conn is not None:
            try:
                with conn.cursor() as cur:
                    cur.execute("UPDATE model_runs SET version = %s, record = %s WHERE version = %s", (version, json.dumps(record, ensure_ascii=False), name))
                conn.commit()
            except Exception as exc:
                conn.rollback()
                print(f"model_runs row {name} not renamed ({type(exc).__name__})")
    return renamed


def add_languages(directory: Path, data_dir: Path, conn=None, family: str = "intent") -> list[str]:
    """Metadata only: give every record of the family a `languages` block (the support statement, rows per language from its manifest when it has
    one, else unknown) and, for the benchmark sets that exist unchanged, accuracy per language. No model version changes."""
    from voice_agent.train import lang
    from voice_agent.train.benchmarks import benchmark_sets

    sets = benchmark_sets(data_dir) if family == "intent" else {}
    all_runs, _ = runs(directory, conn, family)
    done = []
    for version, record in sorted(all_runs.items(), key=lambda kv: semver_key(kv[0])):
        files = record.get("files") or {}
        manifest = directory / files["manifest"] if files.get("manifest") else None
        if family == "reply-chooser":
            record["languages"] = lang.languages_record(None, "the reply chooser ranks by the customer's intent label, not by text; it inherits the intent classifier's language coverage")
        elif manifest is not None and manifest.exists():
            record["languages"] = lang.languages_record([r["text"] for r in read_manifest(manifest)])
        else:
            record["languages"] = lang.languages_record(None, "UNKNOWN: this version has no training manifest, so rows per language were not recorded")
        model_path = directory / files.get("model", f"{family}-{version}.joblib")
        if family == "intent" and model_path.exists():
            model = _load_model(family, model_path)
            for name, bench in (record.get("benchmarks") or {}).items():
                current = sets.get(name)
                if current and current["hash"] == bench.get("hash"):  # the same frozen set: slice it by language
                    bench["by_language"] = lang.by_language(model, current["rows"], lambda r: {g: r.get(g) for g in ("prev", "prev_customer")})
        register(record, directory, conn)
        done.append(version)
    return done


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="voice_agent.train.registry")
    ap.add_argument("--dir", type=Path, help="models directory (default DATA_DIR/models)")
    ap.add_argument("--family", default="intent", choices=FAMILIES, help="which model family (default intent)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list").add_argument("--all", action="store_true", help="include experiments (pre-releases)")
    sub.add_parser("show").add_argument("version")
    sub.add_parser("promote").add_argument("version")
    c = sub.add_parser("compare")
    c.add_argument("a")
    c.add_argument("b")
    sub.add_parser("backfill")
    sub.add_parser("migrate")
    bp = sub.add_parser("bundle", help="Samvaad bundles: one version for Samjho (intent) + Chuno (reply chooser)")
    bsub = bp.add_subparsers(dest="bcmd", required=True)
    bsub.add_parser("list")
    bsub.add_parser("show").add_argument("version")
    bsub.add_parser("promote").add_argument("version")
    bc = bsub.add_parser("create")
    bc.add_argument("--intent", required=True)
    bc.add_argument("--chooser", required=True)
    bc.add_argument("--writer", help="the reply-writer version (default: the parent bundle's)")
    bc.add_argument("--suno", help="the Suno (listener) version (default: the parent bundle's)")
    bc.add_argument("--first-version", help="only for the very first bundle (history)")
    bc.add_argument("--note", default="")
    bump = bc.add_mutually_exclusive_group()
    bump.add_argument("--minor", action="store_true", help="a significant, measurable improvement or a component added: 0.x.0 (without a flag a bundle change is a patch)")
    bump.add_argument("--major", action="store_true", help="a massive change (a new STT, the writer the default for all calls, a new architecture or base model): x.0.0")
    bump.add_argument("--patch", action="store_true", help="say patch explicitly: the only way to a bundle with unchanged components (a record correction)")
    sub.add_parser("changelog", help="backfill plain-language changelogs on the versions made before changelogs existed")
    st = sub.add_parser("stabilize", help="make a release stable if it passes the gates (refuses with the reasons)")
    st.add_argument("version")
    ss = sub.add_parser("set-status", help="set a release's status by hand: candidate, stable (no gate check) or deprecated, with a note")
    ss.add_argument("version")
    ss.add_argument("status", choices=["candidate", "stable", "deprecated"])
    ss.add_argument("--note", required=True)
    sub.add_parser("languages", help="add the languages block to every record of the family (metadata only)")
    sub.add_parser("ddl")
    args = ap.parse_args(argv)
    directory = args.dir or models_dir()
    if args.cmd == "ddl":
        print(MODEL_RUNS_DDL)
        return 0
    conn = get_conn()
    try:
        if args.cmd == "backfill":
            print("backfilled:", backfill(directory, directory.parent, conn))
            return 0
        if args.cmd == "bundle":
            from voice_agent.train import bundle as bundles

            existing, current = runs(directory, conn, bundles.FAMILY)
            comps = bundles.component_runs(directory, conn)
            if args.bcmd == "list":
                for v in sorted(existing, key=semver_key, reverse=True):
                    b = bundles.summary(v, existing[v], current, comps)
                    print(f"{b['display']:40} " + ", ".join(f"{c['family']} {c['version']} ({c['status']})" for c in b["components"]))
            elif args.bcmd == "show":
                print(json.dumps(bundles.summary(resolve(args.version, existing), existing[resolve(args.version, existing)], current, comps), ensure_ascii=False, indent=1))
            elif args.bcmd == "create":
                print("created Samvaad", bundles.create_bundle(directory, args.intent, args.chooser, conn, args.note, args.first_version, args.writer, "major" if args.major else "minor" if args.minor else "patch" if args.patch else None, args.suno))
            elif args.bcmd == "promote":
                record = bundles.promote_bundle(args.version, directory, conn)
                print(f"Samvaad {record['version']} is current: Samjho {record['components']['intent']} + Chuno {record['components']['reply-chooser']}"
                      + (f" + reply writer {record['components']['reply-writer']} (adapter on the host)" if record["components"].get("reply-writer") else "")
                      + " (copy intent-current.joblib and reply-chooser-current.joblib to the pod's /data/models)")
            return 0
        if args.cmd == "changelog":
            from voice_agent.train import history

            print("changelogs added to:", history.backfill_changelogs(directory, conn))
            return 0
        if args.cmd == "stabilize":
            ok, results = stabilize(args.version, directory, conn, args.family, directory.parent)
            for r in results:
                print(("PASS " if r["ok"] and not r["waived"] else "WAIVED " if r["waived"] else "FAIL ") + f"{r['gate']}: {r['detail']}")
            print("stable" if ok else "refused: not stable")
            return 0 if ok else 1
        if args.cmd == "set-status":
            set_status(directory, args.version, args.status, args.note, conn, args.family)
            print(f"{args.version} is now {args.status}")
            return 0
        if args.cmd == "languages":
            print("languages added to:", add_languages(directory, directory.parent, conn, args.family))
            return 0
        if args.cmd == "migrate":
            print("renamed:", migrate(directory, conn))
            return 0
        if args.cmd == "promote":
            print("current ->", promote(args.version, directory, conn, args.family), f"(copy it to the pod's /data/models/{args.family}-current.joblib)")
            return 0
        all_runs, current = runs(directory, conn, args.family)
        if args.cmd == "list":
            print(format_list(all_runs, current, args.all))
        elif args.cmd == "show":
            print(format_show(all_runs[resolve(args.version, all_runs)]))
        elif args.cmd == "compare":
            print(compare(all_runs[resolve(args.a, all_runs)], all_runs[resolve(args.b, all_runs)], directory))
    except KeyError as exc:
        print(f"unknown version {exc}")
        return 1
    finally:
        if conn is not None:
            conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
