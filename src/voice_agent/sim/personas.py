"""Simulated-customer personas: who they are, what they will do, and what a good call with them looks like."""
from pathlib import Path

import yaml

REQUIRED = ("name", "id", "expect")
FIELD_KEYS = ("bill_amount", "meter_status", "roof_type", "roof_area_sqft", "property_type", "pincode", "city", "discom", "timeline")


def load_personas(path, only: str | None = None) -> list[dict]:
    """The personas in a YAML file (optionally only the comma-separated ids). Each needs id, name and expect.outcome; `script` is what
    the offline fake customer says, `profile` the hidden facts the LLM customer knows."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or []
    wanted = {x.strip() for x in only.split(",")} if only else None
    out, seen = [], set()
    for p in data:
        missing = [k for k in REQUIRED if k not in p]
        if missing or "outcome" not in p["expect"]:
            raise ValueError(f"persona {p.get('id', '?')}: missing {missing or ['expect.outcome']}")
        if p["id"] in seen:
            raise ValueError(f"duplicate persona id {p['id']}")
        seen.add(p["id"])
        if not wanted or p["id"] in wanted:
            out.append(p)
    if wanted and not out:
        raise ValueError(f"no persona matches {sorted(wanted)}")
    return out


def required_fields(persona: dict) -> dict:
    """The facts a good call must capture, with their true values: `expect.required` names them (from the profile), by default all
    of the profile when the call is meant to end in a booking and none otherwise."""
    profile = {k: v for k, v in (persona.get("profile") or {}).items() if k in FIELD_KEYS}
    names = persona["expect"].get("required")
    if names is None:
        names = list(profile) if persona["expect"]["outcome"] == "qualified" else []
    return {k: profile[k] for k in names if k in profile}
