"""Samvaad bundles: one version for the whole product. "Samvaad 2.0.0" = {intent: 2.0.0, reply-chooser: 1.0.0}.

The two components keep their own versions internally; a bundle is what is current, stable and selectable per call. Its version is computed from its
parent bundle by the rule in compute_bundle_version (README.md): PATCH by default, MINOR (--minor) and MAJOR (--major) only when asked for. Stored in registry-samvad.json (and model_runs
as "samvad:<version>"). A bundle's status is derived from its components (stable only if every component is stable) unless set by hand.

    python -m voice_agent.train.registry bundle list | show V | create --intent A --chooser B [--first-version X] [--note ..] | promote V
"""
from datetime import datetime, timezone
from pathlib import Path

from voice_agent.train import registry
from voice_agent.train.changelog import metric_deltas

FAMILY = "samvad"
COMPONENTS = ("intent", "reply-chooser", "reply-writer", "suno")  # (a bundle from before the writer has just the first two; Suno is the listener)


def _all(directory: Path, conn=None) -> tuple[dict, str | None]:
    return registry.runs(directory, conn, FAMILY)


def compute_bundle_version(parent: dict | None, components: dict[str, str], bump: str | None = None) -> tuple[str, str, str]:
    """(version, bump, reason). The rule (Ashwin): a change is a PATCH by default (any component's new version, a retrain, a record fix); MINOR only when asked for (bump="minor": a
    significant, measurable improvement, or a component added); MAJOR only when asked for (bump="major": a massive change: a new STT, the writer the default for all calls, a new
    architecture or base model). bump="patch" says patch explicitly and is the only way to a bundle with unchanged components (a record correction). A component's own major/minor/patch
    does not decide the bundle's bump."""
    if bump not in (None, "patch", "minor", "major"):
        raise ValueError(f"bump must be patch, minor or major (or left out for a patch), got {bump!r}")
    if not parent:
        return "1.0.0", "initial", "first bundle"
    major, minor, patch = registry.semver_key(parent["version"])[:3]
    old = parent["components"]
    changed = {c: (old.get(c), v) for c, v in components.items() if old.get(c) != v}
    reason = ", ".join(f"{c} {a} -> {b}" for c, (a, b) in changed.items()) or "no component change"
    if bump == "major":
        return f"{major + 1}.0.0", "major", f"{reason} (a massive change, asked for with --major)"
    if bump == "minor":
        return f"{major}.{minor + 1}.0", "minor", f"{reason} (a significant measurable improvement or a component added, asked for with --minor)"
    if not changed and bump != "patch":
        raise ValueError(f"this bundle already exists: {parent['version']} has the same components (use --patch for a record fix without a component change)")
    return f"{major}.{minor}.{patch + 1}", "patch", reason + (" (asked for with --patch)" if bump == "patch" else "")


def component_runs(directory: Path, conn=None) -> dict[str, dict]:
    return {f: registry.runs(directory, conn, f)[0] for f in COMPONENTS}


def status_of(record: dict, comps: dict[str, dict]) -> str:
    """The bundle's status: set by hand, else stable only if every component is stable, deprecated if all are, else candidate."""
    explicit = (record.get("lifecycle") or {}).get("status")
    if explicit:
        return explicit
    statuses = [registry.status_of(v, comps[f][v]) for f, v in record["components"].items() if v in comps.get(f, {})]
    if statuses and all(s == "stable" for s in statuses):
        return "stable"
    return "deprecated" if statuses and all(s == "deprecated" for s in statuses) else "candidate"


def bundle_changelog(record: dict, parent: dict | None, comps: dict[str, dict], note: str = "") -> dict:
    """What is new in a bundle: which component changed and what each of those versions changed, plus the intent model's metric deltas."""
    changed = []
    for family, version in record["components"].items():
        old = ((parent or {}).get("components") or {}).get(family)
        if old != version:
            changelog = (comps.get(family, {}).get(version) or {}).get("changelog") or {}
            changed.append({"family": family, "family_name": registry.FAMILY_NAMES.get(family), "from": old, "to": version, "summary": changelog.get("summary")})
    intent_now, intent_old = (comps["intent"].get(record["components"]["intent"]) or {}), (comps["intent"].get(((parent or {}).get("components") or {}).get("intent")) or {})
    metrics = metric_deltas(intent_now, intent_old) if parent else {}
    summary = "first Samvaad release" if not parent else "; ".join(f"{c['family_name']} {c['from']} -> {c['to']}" + (f" ({c['summary']})" if c["summary"] else "") for c in changed)
    return {"summary": summary, "parent": (parent or {}).get("version"), "components_changed": changed, "metrics": metrics, "notes": note or None,
            "data": {"added": None, "removed": None, "by_source": None, "note": "see the components' own changelogs"}, "features": [], "labels": {"added": [], "removed": []},
            "fixes": [], "unknowns": []}


def create_bundle(directory: Path, intent: str, chooser: str, conn=None, note: str = "", first_version: str | None = None, writer: str | None = None, bump: str | None = None, suno: str | None = None) -> str:
    """Register a bundle of two component releases. The version is computed from the parent bundle (the highest); `first_version` is only for the
    very first bundle (history), and anything else that differs from the computed version is refused."""
    registry.require_pod(conn, "create a Samvaad bundle")
    comps = component_runs(directory, conn)
    components = {}
    for family, wanted in (("intent", intent), ("reply-chooser", chooser)):
        version = registry.resolve(wanted, comps[family])
        if not registry.is_release(version):
            raise ValueError(f"{family} {version} is an experiment: cut a release from it first")
        components[family] = version
    existing, _ = _all(directory, conn)
    parent = existing[max(existing, key=registry.semver_key)] if existing else None
    writer = writer or ((parent or {}).get("components") or {}).get("reply-writer")  # (a bundle keeps the parent's writer unless a new one is named)
    if writer:
        components["reply-writer"] = registry.resolve(writer, comps["reply-writer"])
    suno = suno or ((parent or {}).get("components") or {}).get("suno")
    if suno:
        components["suno"] = registry.resolve(suno, comps["suno"])
    version, bump, reason = compute_bundle_version(parent, components, bump)
    if first_version:
        if parent:
            raise ValueError("first_version is only for the first bundle")
        version, reason = first_version, "assigned by hand (history): the first bundle takes the version of the intent model it started from"
    record = {"family": FAMILY, "version": version, "kind": "release", "components": components, "parent": (parent or {}).get("version"), "bump": bump,
              "bump_reason": reason, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "aliases": [], "note": note}
    record["changelog"] = bundle_changelog(record, parent, comps, note)
    registry.register(record, directory, conn)
    return version


def promote_bundle(version: str, directory: Path, conn=None) -> dict:
    """Make a bundle current: its components become the current intent model and the current reply chooser (the files the pod loads)."""
    registry.require_pod(conn, "make a Samvaad bundle current")
    existing, _ = _all(directory, conn)
    version = registry.resolve(version, existing)
    record = existing[version]
    for family, component in record["components"].items():
        if family in ("reply-writer", "suno"):  # no model file in the registry: the adapter stays on the host that serves it; only the pointer moves
            state = registry._read(directory, family)
            state["current"] = component
            registry._write(directory, state, family)
            continue
        registry.promote(component, directory, conn, family)
    state = registry._read(directory, FAMILY)
    state["current"] = version
    registry._write(directory, state, FAMILY)
    return record


def summary(version: str, record: dict, current: str | None, comps: dict[str, dict]) -> dict:
    status = status_of(record, comps)
    parts = [{"family": f, "family_name": registry.FAMILY_NAMES.get(f), "version": v,
              "status": registry.status_of(v, comps[f][v]) if v in comps.get(f, {}) else None} for f, v in record["components"].items()]
    return {"version": version, "family": FAMILY, "family_name": "Samvaad", "kind": "release", "aliases": record.get("aliases") or [], "is_current": version == current,
            "status": status, "display": " · ".join([f"Samvaad {version}", status] + (["current"] if version == current else [])), "created_at": record.get("created_at"),
            "bump": record.get("bump"), "bump_reason": record.get("bump_reason"), "note": record.get("note"), "parent": record.get("parent"),
            "components": parts, "changelog": record.get("changelog"), "languages": _languages(record, comps)}


def _languages(record: dict, comps: dict[str, dict]) -> dict | None:
    return ((comps.get("intent") or {}).get(record["components"].get("intent")) or {}).get("languages")
