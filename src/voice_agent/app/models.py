"""/api/models: read-only view of the intent-classifier versions (the registry in voice_agent.train.registry), for the console's Models page.

    All take ?family=intent|reply-chooser (default intent); GET /api/models/families lists them.
    GET /api/models[?all=1]          releases (and experiments with all=1), newest first: the changelog
    GET /api/models/options          the models a call can be started with (files present here) and the default
    GET /api/models/compare?a=&b=    metric deltas on the benchmarks both versions share, and the training-data diff when both manifests are here
    GET /api/models/{version}        the full record with per-class metrics (an old name like v4 works too)

Reads the Postgres table model_runs when DATABASE_URL is set and answers, else DATA_DIR/models/registry.json (on a pod: copy or mount it
there; `registry promote` and kubectl cp keep it current). Nothing here writes.
"""
import os
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query

from voice_agent.train import registry


def _family(family: str) -> str:
    if family not in registry.FAMILIES:
        raise HTTPException(404, f"no such model family: {family} (have {', '.join(registry.FAMILIES)})")
    return family


def _load(directory: Path, family: str = "intent") -> tuple[dict, str | None, str]:
    """(runs, current, source): from the database when DATABASE_URL is set and answers, else the family's registry file."""
    conn = registry.get_conn() if os.environ.get("DATABASE_URL") else None
    try:
        all_runs, current = registry.runs(directory, conn, family)
        return all_runs, current, "database" if conn is not None and all_runs else "file"
    finally:
        if conn is not None:
            conn.close()


def _bundles(directory: Path) -> tuple[dict, str | None, dict, str]:
    """(bundle runs, current bundle, components {family: runs}, source): the Samvaad bundles and the component registries they point to."""
    from voice_agent.train import bundle

    conn = registry.get_conn() if os.environ.get("DATABASE_URL") else None
    try:
        existing, current = registry.runs(directory, conn, bundle.FAMILY)
        comps = bundle.component_runs(directory, conn)
        return existing, current, comps, "database" if conn is not None and existing else "file"
    finally:
        if conn is not None:
            conn.close()


def _summary(version: str, r: dict, current: str | None) -> dict:
    data = r.get("data") or {}
    return {
        "version": version, "family": r.get("family", "intent"), "family_name": registry.FAMILY_NAMES.get(r.get("family", "intent")), "kind": r.get("kind") or ("release" if registry.is_release(version) else "experiment"), "aliases": r.get("aliases") or [],
        "is_current": version == current, "created_at": r.get("created_at"), "released_at": r.get("released_at"),
        "status": registry.status_of(version, r), "status_note": (r.get("lifecycle") or {}).get("note"), "status_since": (r.get("lifecycle") or {}).get("since"),
        "gates": (r.get("lifecycle") or {}).get("gates"), "display": registry.display_text(version, r, current), "origin": r.get("status"),
        "bump": r.get("bump"), "bump_reason": r.get("bump_reason"), "note": r.get("note"), "parent": r.get("parent"),
        "promoted_from": r.get("promoted_from"), "released_as": r.get("released_as"), "git_commit": r.get("git_commit"),
        "changelog": r.get("changelog"), "languages": r.get("languages"), "groups": r.get("groups") or [], "classes": len((r.get("contract") or {}).get("classes") or []),
        "data": {"total_rows": data.get("total_rows"), "hash": data.get("hash"), "description": data.get("description"), "corpus": data.get("corpus"),
                 "sources": [{"name": s.get("name"), "rows": s.get("rows")} for s in data["sources"]] if isinstance(data.get("sources"), list) else data.get("sources"),
                 "corpus_policy": data.get("corpus_policy") or None},
        "benchmarks": {name: {"accuracy": b.get("accuracy"), "macro_f1": b.get("macro_f1"), "n": b.get("n"), "hash": b.get("hash"), "by_language": b.get("by_language")}
                       for name, b in (r.get("benchmarks") or {}).items()},
        "latency": {"p50_ms": (r.get("latency") or {}).get("p50_ms"), "p95_ms": (r.get("latency") or {}).get("p95_ms")},
    }


def create_router(data_dir: str | Path | None = None) -> APIRouter:
    router = APIRouter(prefix="/api/models", tags=["models"])
    directory = registry.models_dir(data_dir)

    @router.get("/families")
    def families():
        """The model families the registry holds: intent (the intent classifier) and reply-chooser."""
        return {"families": [{"family": f, "name": registry.FAMILY_NAMES[f], "models": len(_load(directory, f)[0]), "current": _load(directory, f)[1]}
                             for f in registry.FAMILIES]}

    @router.get("")
    def list_models(all: int = Query(0), family: str | None = Query(None), view: str = Query("bundles")):
        """view=bundles (default): the Samvaad releases, each = intent + reply chooser. view=components, or a family: the component models."""
        if family is None and view != "components":
            from voice_agent.train import bundle

            existing, current, comps, source = _bundles(directory)
            return {"view": "bundles", "family": bundle.FAMILY, "family_name": "Samvaad", "current": current, "source": source, "experiments_hidden": 0,
                    "models": [bundle.summary(v, existing[v], current, comps) for v in sorted(existing, key=lambda v: (registry.semver_key(v), str(existing[v].get("created_at") or "")), reverse=True)]}
        family = family or "intent"
        all_runs, current, source = _load(directory, _family(family))
        shown = [v for v in all_runs if all or registry.is_release(v)]
        return {"view": "components", "family": family, "family_name": registry.FAMILY_NAMES[family], "current": current, "source": source, "experiments_hidden": 0 if all else sum(1 for v in all_runs if not registry.is_release(v)),
                "models": [_summary(v, all_runs[v], current) for v in sorted(shown, key=lambda v: (registry.semver_key(v), str(all_runs[v].get("created_at") or "")), reverse=True)]}

    @router.get("/live-agreement")
    def live_agreement(script: str | None = Query(None)):
        """Per Samvaad version (family samvad; an older call under its component version), how often the shadow models agreed with the live controller
        on the saved real calls (a scan of DATA_DIR/calls). ?script=5.0.0 keeps only the calls that ran that script version."""
        from voice_agent.store import CallStore
        from voice_agent.train.shadow import live_agreement_by_version

        store = CallStore(Path(data_dir or "data"))
        records = []
        for row in store.list():
            try:
                records.append(store.load(row["id"]))
            except Exception:  # an unreadable record is skipped, not fatal
                continue
        return {"versions": live_agreement_by_version(records, script)}

    @router.get("/options")
    def model_options():
        """{models: [{version, is_current}], default_model}: what a call can be started with (releases whose file is on this machine)."""
        from voice_agent.train.shadow import available_models

        return available_models(directory)

    @router.get("/compare")
    def compare_models(a: str, b: str, family: str = Query("intent")):
        all_runs, current, source = _load(directory, _family(family))
        try:
            va, vb = registry.resolve(a, all_runs), registry.resolve(b, all_runs)
        except KeyError as exc:
            raise HTTPException(404, f"no such model version: {exc.args[0]}")
        ra, rb = all_runs[va], all_runs[vb]
        benchmarks = {}
        for name in sorted(set(ra.get("benchmarks") or {}) | set(rb.get("benchmarks") or {})):
            x, y = (ra.get("benchmarks") or {}).get(name), (rb.get("benchmarks") or {}).get(name)
            if not x or not y:
                benchmarks[name] = {"comparable": False, "reason": f"only in {va if x else vb}"}
                continue
            same = x.get("hash") == y.get("hash")
            entry = {"comparable": same, "n": [x.get("n"), y.get("n")], "a": {"accuracy": x.get("accuracy"), "macro_f1": x.get("macro_f1")},
                     "b": {"accuracy": y.get("accuracy"), "macro_f1": y.get("macro_f1")}}
            if same:
                entry["delta"] = {k: round((y.get(k) or 0) - (x.get(k) or 0), 4) for k in ("accuracy", "macro_f1")}
                classes = set(x.get("per_class") or {}) | set(y.get("per_class") or {})
                entry["per_class_f1_delta"] = {c: round(((y.get("per_class") or {}).get(c) or {}).get("f1", 0) - ((x.get("per_class") or {}).get(c) or {}).get("f1", 0), 3)
                                               for c in sorted(classes)}
            else:
                entry["reason"] = "the benchmark set changed between the two versions"
            benchmarks[name] = entry
        data_diff = None
        files = [(r.get("files") or {}).get("manifest") for r in (ra, rb)]
        if all(files) and all((directory / f).exists() for f in files):
            data_diff = registry.diff_manifests(registry.read_manifest(directory / files[0]), registry.read_manifest(directory / files[1]))
        return {"a": _summary(va, ra, current), "b": _summary(vb, rb, current), "benchmarks": benchmarks, "data_diff": data_diff,
                "data_diff_note": None if data_diff is not None else "manifests are not available for both versions here",
                "latency": {"a": (ra.get("latency") or {}), "b": (rb.get("latency") or {})}, "source": source}

    @router.get("/{version}")
    def get_model(version: str, family: str | None = Query(None), view: str = Query("bundles")):
        if family is None and view != "components":  # a bundle version; anything else falls through to the intent component of that version (as before)
            from voice_agent.train import bundle

            existing, current, comps, source = _bundles(directory)
            try:
                v = registry.resolve(version, existing)
            except KeyError:
                v = None
            if v is not None:
                out = bundle.summary(v, existing[v], current, comps)
                for part in out["components"]:
                    fam_runs = comps[part["family"]]
                    part["model"] = {**_summary(part["version"], fam_runs[part["version"]], None), "record": fam_runs[part["version"]]} if part["version"] in fam_runs else None
                return {**out, "view": "bundles", "source": source}
        family = family or "intent"
        all_runs, current, source = _load(directory, _family(family))
        try:
            v = registry.resolve(version, all_runs)
        except KeyError:
            raise HTTPException(404, f"no such model version: {version}")
        r = all_runs[v]
        return {**_summary(v, r, current), "source": source, "record": r}

    return router


def call_options_provider(data_dir: str | Path | None = None):
    """For Track A's CallOptions: `call_options.add(*call_options_provider(settings.data_dir))`.
    The provider gives {"models": [{version, is_current}], "default_model"} for GET /api/call/options; the check turns a call start with a
    model_version this machine does not have into a reason (a 422 before the call starts). No model_version means the current one."""
    from voice_agent.train.shadow import LEGACY_ALIASES, available_models

    directory = registry.models_dir(data_dir)

    def provider() -> dict:
        return available_models(directory)

    def check(chosen: dict) -> str | None:
        version = chosen.get("model_version")
        if not version:
            return None
        known = {m["version"] for m in available_models(directory)["models"]}
        known |= {m["components"]["intent"] for m in available_models(directory)["models"] if m.get("components")}  # a plain intent version still works
        return None if LEGACY_ALIASES.get(version, version) in known else f"unknown model {version}"

    return provider, check
