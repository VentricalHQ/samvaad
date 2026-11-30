"""Run the trained classifier next to the live decision. It only records; it never changes what the bot does."""
import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING

from voice_agent.nlu.types import Intent
from voice_agent.train.data import label_for

if TYPE_CHECKING:
    from voice_agent.train.classifier import IntentClassifier

log = logging.getLogger(__name__)
# versions were "vN" before semantic versioning: readings stamped with them count under the semver
LEGACY_ALIASES = {"v1": "1.0.0", "v2": "1.1.0", "v3": "1.2.0", "v4": "2.0.0"}  # v4 is on the pod
_cache: dict[str, tuple[float, "IntentClassifier"]] = {}


def load_shadow(path: str | Path | None = None) -> "IntentClassifier | None":
    """The model named by `path` (else SHADOW_MODEL), loaded once per file version; None if unset or unreadable."""
    path = path or os.environ.get("SHADOW_MODEL")
    if not path:
        return None
    path = str(path)
    try:
        mtime = os.path.getmtime(path)
        cached = _cache.get(path)
        if cached and cached[0] == mtime:
            return cached[1]
        from voice_agent.train.classifier import IntentClassifier  # scikit-learn is only imported when a model is used

        model = IntentClassifier.load(path)
        model.predict("ठीक है")  # warm up so the first call is not slow
        _cache[path] = (mtime, model)
        return model
    except Exception as exc:  # a bad model file must never stop calls
        log.warning("shadow model not loaded (%s): %s", path, type(exc).__name__)
        return None


_chooser_cache: dict[str, tuple[float, object]] = {}


def load_chooser(path: str | Path | None = None):
    """The reply chooser named by `path` (else CHOOSER_MODEL), loaded once per file version; None if unset or unreadable."""
    path = path or os.environ.get("CHOOSER_MODEL")
    if not path:
        return None
    path = str(path)
    try:
        mtime = os.path.getmtime(path)
        cached = _chooser_cache.get(path)
        if cached and cached[0] == mtime:
            return cached[1]
        from voice_agent.train.chooser import ReplyChooser  # scikit-learn is only imported when a model is used

        model = ReplyChooser.load(path)
        model.rank(["goodbye"], "answer")  # warm up
        _chooser_cache[path] = (mtime, model)
        return model
    except Exception as exc:  # a bad file must never stop calls
        log.warning("reply chooser not loaded (%s): %s", path, type(exc).__name__)
        return None


def models_directory() -> Path:
    """Where the model files are: next to SHADOW_MODEL (/data/models on the pod), else DATA_DIR/models."""
    configured = os.environ.get("SHADOW_MODEL")
    return Path(configured).parent if configured else Path(os.environ.get("DATA_DIR") or "data") / "models"


def _file_version(path: Path) -> str | None:
    import re

    m = re.fullmatch(r"intent-(\d+\.\d+\.\d+(?:-exp\.\d+)?)\.joblib", path.name)
    return m.group(1) if m else None


def _json(path: Path) -> dict:
    import json

    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _bundle_options(directory: Path) -> dict | None:
    """The Samvaad bundles selectable on this machine (their intent file is here): stable first, newest first within a status. None without a bundle registry."""
    registry_ = _json(directory / "registry-samvad.json")
    bundles = registry_.get("runs") or {}
    if not bundles:
        return None
    from voice_agent.train import bundle
    from voice_agent.train.registry import semver_key

    comps = {"intent": _json(directory / "registry.json").get("runs", {}), "reply-chooser": _json(directory / "registry-reply-chooser.json").get("runs", {})}
    current = registry_.get("current")
    order = {"stable": 0, "candidate": 1, "deprecated": 2}
    models = []
    for version, record in bundles.items():
        if not (directory / f"intent-{record['components']['intent']}.joblib").exists() and version != current:
            continue
        models.append({"version": version, "is_current": version == current, "status": bundle.status_of(record, comps), "components": record["components"]})
    models.sort(key=lambda m: (order.get(m["status"], 1), tuple(-x for x in semver_key(m["version"]))))
    return {"models": models, "default_model": current}


def resolve_call_models(version: str | None = None, directory: Path | None = None) -> dict:
    """{bundle, intent, chooser, writer} versions for a call: a Samvaad bundle version names both components; a plain intent version names just the intent
    (the chooser is then the current one); no version means the current bundle, if there is one."""
    directory = directory or models_directory()
    registry_ = _json(directory / "registry-samvad.json")
    bundles = registry_.get("runs") or {}
    name = version or registry_.get("current")
    key = name if name in bundles else next((b for b, r in bundles.items() if name in (r.get("aliases") or [])), None)
    if key:
        comps = bundles[key]["components"]
        return {"bundle": key, "intent": comps.get("intent"), "chooser": comps.get("reply-chooser"), "writer": comps.get("reply-writer"), "suno": comps.get("suno")}
    return {"bundle": None, "intent": version, "chooser": None, "writer": None, "suno": None}


def load_chooser_for_call(version: str | None = None, directory: Path | None = None):
    """The reply chooser of a version (reply-chooser-<semver>.joblib); the current one when none is asked for or the file is missing."""
    import re

    directory = directory or models_directory()
    if version and re.fullmatch(r"\d+\.\d+\.\d+", version) and (directory / f"reply-chooser-{version}.joblib").exists():
        return load_chooser(directory / f"reply-chooser-{version}.joblib")
    return load_chooser()


def available_models(directory: Path | None = None) -> dict:
    """{"models": [{version, is_current}], "default_model": current or None}: the releases whose model file is in the models directory, newest first.
    The current one is what SHADOW_MODEL loads (named by registry.json if there is one, else by the version stamped in the file)."""
    directory = directory or models_directory()
    bundled = _bundle_options(directory)
    if bundled is not None:
        return bundled
    from voice_agent.train.registry import is_release, semver_key

    versions = sorted((v for p in directory.glob("intent-*.joblib") if (v := _file_version(p)) and is_release(v)), key=semver_key, reverse=True)
    current = None
    try:
        import json

        current = json.loads((directory / "registry.json").read_text(encoding="utf-8")).get("current")
    except Exception:
        pass
    if current is None and (directory / "intent-current.joblib").exists():
        model = load_shadow(directory / "intent-current.joblib")
        current = LEGACY_ALIASES.get(model.version, model.version) if model is not None and model.version else None
    if current and current not in versions and (directory / "intent-current.joblib").exists():
        versions.insert(0, current)  # the pod's current file may be named intent-current only
    lifecycle: dict = {}
    try:
        import json

        lifecycle = {v: (r.get("lifecycle") or {}).get("status", "candidate") for v, r in json.loads((directory / "registry.json").read_text(encoding="utf-8")).get("runs", {}).items()}
    except Exception:
        pass
    order = {"stable": 0, "candidate": 1, "deprecated": 2}
    models = [{"version": v, "is_current": v == current, "status": lifecycle.get(v, "candidate")} for v in versions]
    models.sort(key=lambda m: (order.get(m["status"], 1), tuple(-x for x in semver_key(m["version"]))))  # stable first, newest first within each status
    return {"models": models, "default_model": current}


def load_for_call(version: str | None = None, directory: Path | None = None) -> "IntentClassifier | None":
    """The model a call asked for (a semantic version or an old name like v4); the current model when none is asked for or the file is missing."""
    if not version:
        return load_shadow()
    directory = directory or models_directory()
    version = LEGACY_ALIASES.get(version, version)
    candidate = directory / f"intent-{version}.joblib"
    if candidate.exists() and _file_version(candidate):
        return load_shadow(candidate)
    log.warning("model %s not found in %s; using the current model", version, directory)
    return load_shadow()


def shadow_predict(model: "IntentClassifier | None", text: str, context: dict | None = None) -> dict | None:
    """`context`: prev (the bot's previous line), prev_customer, stage, topic; a model uses the groups it was trained with."""
    if model is None or not text.strip():
        return None
    try:
        return model.timed_predict(text, context)
    except Exception as exc:
        log.warning("shadow prediction failed: %s", type(exc).__name__)
        return None


def live_label(intent: str | None, detected: str | None = None) -> str | None:
    """The live decision in the classifier's label scheme: an objection by its type, a question as 'question'."""
    if not intent:
        return None
    if intent == Intent.OBJECTION.value:
        return label_for(intent, detected)
    return str(intent)


def agreement(pairs) -> dict:
    """pairs: (live_label, shadow_label); entries with either missing are skipped. {n, agree, pct, top_disagreements}."""
    from collections import Counter

    seen = [(a, b) for a, b in pairs if a and b]
    wrong = Counter((a, b) for a, b in seen if a != b)
    return {"n": len(seen), "agree": len(seen) - sum(wrong.values()),
            "pct": round(100 * (len(seen) - sum(wrong.values())) / len(seen), 1) if seen else None,
            "top_disagreements": [{"live": a, "shadow": b, "count": n} for (a, b), n in wrong.most_common(5)]}


def turns_agreement(turns) -> dict:
    """Agreement over customer turns that carry a `shadow` dict and the live intent/detected, plus `by_version`: the same per model version
    (readings from a model without a version count under "unversioned"), so each version's real-call agreement can be followed over time."""
    pairs, by_version = [], {}
    for t in turns:
        shadow = getattr(t, "shadow", None) or (t.get("shadow") if isinstance(t, dict) else None)
        if not shadow:
            continue
        get = (lambda k: t.get(k)) if isinstance(t, dict) else (lambda k: getattr(t, k, None))
        pair = (live_label(get("intent"), get("detected")), shadow.get("label"))
        pairs.append(pair)
        version = str(shadow.get("model_version") or "unversioned")
        by_version.setdefault(LEGACY_ALIASES.get(version, version), []).append(pair)
    result = agreement(pairs)
    result["by_version"] = {v: agreement(p) for v, p in sorted(by_version.items())}
    return result


def live_agreement_by_version(records, script: str | None = None) -> list[dict]:
    """What the shadow models said on real saved calls, per model version: the intent reading against the controller's decision and the chooser's
    pick against the controller's. A call that ran with a Samvaad bundle counts under the bundle (family "samvad"); an older call under the
    component's own version (family "intent" or "reply-chooser"). `script`: only calls that ran this script version (CallRecord.script["version"]).
    [{version, family, calls, since (ISO UTC), intent: {n, agree, pct}|None, chooser: {n, agree, pct, guessing}|None}], newest first."""
    from datetime import datetime, timezone

    groups: dict[tuple[str, str], dict] = {}

    def group(family: str, version: str, record) -> dict:
        g = groups.setdefault((family, version), {"calls": set(), "since": record.started_at, "pairs": [], "ch": [0, 0, 0]})
        g["since"] = min(g["since"], record.started_at)
        g["calls"].add(record.call_id)
        return g

    for record in records:
        if script is not None and (getattr(record, "script", None) or {}).get("version") != script:
            continue
        bundle = (getattr(record, "models", None) or {}).get("bundle")
        for t in record.turns:
            if t.speaker != "customer":
                continue
            if t.shadow:
                raw = str(t.shadow.get("model_version") or "unversioned")
                g = group("samvad", bundle, record) if bundle else group("intent", LEGACY_ALIASES.get(raw, raw), record)
                g["pairs"].append((live_label(t.intent, t.detected), t.shadow.get("label")))
            if t.chooser:
                g = group("samvad", bundle, record) if bundle else group("reply-chooser", str(t.chooser.get("chooser_version") or "unversioned"), record)
                g["ch"][0] += 1
                g["ch"][1] += bool(t.chooser.get("agree"))
                g["ch"][2] += bool(t.chooser.get("guess"))
    out = []
    for (family, version), g in groups.items():
        a = agreement(g["pairs"])
        n, agree, guessing = g["ch"]
        out.append({"version": version, "family": family, "calls": len(g["calls"]),
                    "since": datetime.fromtimestamp(g["since"], timezone.utc).isoformat(),
                    "intent": {"n": a["n"], "agree": a["agree"], "pct": a["pct"]} if a["n"] else None,
                    "chooser": {"n": n, "agree": agree, "pct": round(100 * agree / n, 1), "guessing": guessing} if n else None})
    return sorted(out, key=lambda r: r["since"], reverse=True)
