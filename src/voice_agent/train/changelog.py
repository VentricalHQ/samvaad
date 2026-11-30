"""What is new in each model version, in words a person can read: stored on the record as `changelog` and shown on the Models page.

A release: summary, data (rows added/removed per source, from the manifests), features, labels, fixes, metric deltas against its parent.
An experiment: hypothesis, variant, result (deltas against the sibling baseline) and a verdict (pending, kept, discarded, promoted).
Written automatically from the manifests and metrics when a version is registered, with the person's `note` added; older versions are backfilled by hand
(train.registry changelog) with unknowns marked.
"""
from pathlib import Path

BENCH_LABELS = {"real_bot_calls": "{n} real bot turns", "gold": "{n} gold-labelled turns", "corpus_test": "corpus test ({n} turns)"}


def _pct(x) -> str:
    return f"{100 * x:.1f}%"


def metric_deltas(record: dict, other: dict | None) -> dict:
    """Accuracy of `record` against `other` on each benchmark they share: {bench: {label, metric, from, to, delta, text}}. A benchmark whose set
    changed between the two is listed without a comparison."""
    out = {}
    mine, theirs = record.get("benchmarks") or {}, (other or {}).get("benchmarks") or {}
    for name, b in mine.items():
        label = BENCH_LABELS.get(name, name).format(n=b.get("n"))
        o = theirs.get(name)
        if o is None:
            continue
        if o.get("hash") != b.get("hash"):
            out[name] = {"label": label, "metric": "accuracy", "from": None, "to": b.get("accuracy"), "delta": None,
                         "text": f"{label}: {_pct(b['accuracy'])} (the benchmark set changed, so not compared)"}
        else:
            out[name] = {"label": label, "metric": "accuracy", "from": o["accuracy"], "to": b["accuracy"], "delta": round(b["accuracy"] - o["accuracy"], 4),
                         "text": f"{label}: {_pct(o['accuracy'])} -> {_pct(b['accuracy'])}"}
    return out


def data_change(record: dict, parent: dict | None, directory: Path | None = None) -> dict:
    """Rows added/removed per source from the two manifests when both exist; else only the row counts."""
    from voice_agent.train import registry

    files = [((r or {}).get("files") or {}).get("manifest") for r in (parent, record)]
    if directory and all(files) and all((directory / f).exists() for f in files):
        diff = registry.diff_manifests(registry.read_manifest(directory / files[0]), registry.read_manifest(directory / files[1]))
        changed = {s: d for s, d in diff.items() if d["added"] or d["removed"]}
        return {"added": sum(d["added"] for d in diff.values()), "removed": sum(d["removed"] for d in diff.values()), "by_source": changed, "note": None}
    now, before = (record.get("data") or {}).get("total_rows"), ((parent or {}).get("data") or {}).get("total_rows")
    note = "no training manifest for one of the two versions, so rows per source are not known" if parent else None
    delta = (now - before) if now is not None and before is not None else None
    return {"added": max(delta, 0) if delta is not None else None, "removed": max(-delta, 0) if delta is not None else None, "by_source": None, "note": note}


def release_changelog(record: dict, parent: dict | None, directory: Path | None = None, note: str = "", fixes: list[str] | None = None) -> dict:
    """The changelog of a release against its parent (None parent: the first one)."""
    contract, old = record.get("contract") or {}, (parent or {}).get("contract") or {}
    added = sorted(set(contract.get("classes", [])) - set(old.get("classes", [])))
    removed = sorted(set(old.get("classes", [])) - set(contract.get("classes", [])))
    gained = sorted(set(contract.get("groups", [])) - set(old.get("groups", [])))
    lost = sorted(set(old.get("groups", [])) - set(contract.get("groups", [])))
    data = data_change(record, parent, directory) if parent else {"added": (record.get("data") or {}).get("total_rows"), "removed": 0, "by_source": None, "note": None}
    features = [f"uses the context group '{g}'" for g in gained] + [f"no longer uses the context group '{g}'" for g in lost]
    internal, old_internal = record.get("internal") or {}, (parent or {}).get("internal") or {}
    if internal.get("acts") and old_internal.get("acts") and internal["acts"] != old_internal["acts"]:
        features.append(f"internal act set {old_internal['acts']} -> {internal['acts']} (what the app depends on is unchanged)")
    metrics = metric_deltas(record, parent) if parent else {}
    parts = []
    if not parent:
        parts.append("first version")
    if data.get("added") or data.get("removed"):
        parts.append(f"training data +{data.get('added') or 0}/-{data.get('removed') or 0} rows")
    if added or removed:
        parts.append(f"labels changed ({len(added)} added, {len(removed)} removed)")
    parts += features
    parts += [m["text"] for m in metrics.values() if m.get("delta") is not None][:1]
    return {"summary": "; ".join(parts) or "same data and labels", "parent": (parent or {}).get("version"), "data": data, "features": features,
            "labels": {"added": added, "removed": removed}, "fixes": list(fixes or []), "metrics": metrics, "notes": note or None, "unknowns": []}


def experiment_changelog(record: dict, baseline: dict | None, hypothesis: str, variant: str, note: str = "") -> dict:
    """The changelog of an experiment: what was tested, what differs, how it did against the sibling baseline (the verdict starts as pending)."""
    metrics = metric_deltas(record, baseline) if baseline else {}
    return {"hypothesis": hypothesis, "variant": variant, "notes": note or None,
            "result": {"baseline": (baseline or {}).get("version"), "metrics": metrics,
                       "text": "; ".join(m["text"] for m in metrics.values() if m.get("delta") is not None) or ("this is the baseline" if not baseline else "no benchmark in common")},
            "verdict": "pending"}


def set_verdict(record: dict, verdict: str) -> dict:
    if verdict not in ("pending", "kept", "discarded", "promoted"):
        raise ValueError(f"verdict must be pending, kept, discarded or promoted (got {verdict!r})")
    changelog = dict(record.get("changelog") or {})
    changelog["verdict"] = verdict
    return {**record, "changelog": changelog}
