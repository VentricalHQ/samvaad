"""Which script a call ran. The line library yaml declares a `script_version` (semver) and a `changelog`; a content hash of every line
text plus the flow config (the stages and caps in the controller) says whether the script really changed, so a hand edit that forgot
to bump the version still shows up.

    python -m voice_agent.script_version show
    python -m voice_agent.script_version diff <rev-a> <rev-b>     (two git revisions of the yaml)
    python -m voice_agent.script_version report [--data-dir DIR]  (per-version metrics of the analysed calls)
"""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path

import yaml

FLOW_CONSTANTS = ("STAGES", "OPTIONAL_STAGES", "TOPICAL", "GUARDED", "MAX_STAGE_ASKS", "MAX_COMPLAINTS", "MAX_FREE_REPEATS",
                  "MAX_MIDCALL_FAQS", "MAX_CLOSE_QUESTIONS", "MAX_CALLBACK_DAYS", "MAX_REBUTTALS")
YAML_PATH = "content/lead_qualification.yaml"


def digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True, default=list).encode("utf-8")).hexdigest()[:12]


def flow_config() -> dict:
    from voice_agent.flow import controller

    return {name: getattr(controller, name) for name in FLOW_CONSTANTS if hasattr(controller, name)}


def script_info(data: dict) -> dict:
    """{version, hash} of a loaded yaml: the hash covers the line and FAQ texts and the flow config, not the version or changelog."""
    content = {k: v for k, v in data.items() if k not in ("script_version", "changelog", "languages", "superseded_by")}
    return {"version": str(data.get("script_version") or "0.0.0"), "hash": digest({"content": content, "flow": flow_config()})}


def _texts(data: dict) -> dict[str, list]:
    return {e["id"]: [f"{mood}: {t}" for mood, ts in e["text"].items() for t in ts] for e in data.get("lines", []) + data.get("faq", [])}


def diff_content(old: dict, new: dict) -> dict:
    """Line-level changes between two contents: {added: [{id, variants}], removed: [{id}], changed: [{id, removed: [texts], added: [texts]}]}.
    A variant is "<mood>: <text>"."""
    before, after = _texts(old), _texts(new)
    return {"added": [{"id": i, "variants": after[i]} for i in sorted(after.keys() - before.keys())],
            "removed": [{"id": i} for i in sorted(before.keys() - after.keys())],
            "changed": [{"id": i, "removed": [t for t in before[i] if t not in after[i]], "added": [t for t in after[i] if t not in before[i]]}
                        for i in sorted(before.keys() & after.keys()) if before[i] != after[i]]}


def diff(a: str, b: str, repo: Path | None = None) -> str:
    """Line-level diff of the yaml between two git revisions: + added, - removed, ~ changed (with the old and new texts)."""
    from voice_agent.lines import REPO_ROOT

    cwd = Path(repo) if repo else REPO_ROOT

    def load(rev: str) -> dict:
        shown = subprocess.run(["git", "show", f"{rev}:./{YAML_PATH}"], cwd=cwd, capture_output=True, text=True, encoding="utf-8")
        if shown.returncode:
            raise SystemExit(f"cannot read {YAML_PATH} at {rev}: {shown.stderr.strip()}")
        return yaml.safe_load(shown.stdout)

    old, new = load(a), load(b)
    changes = diff_content(old, new)
    out = [f"{a} ({old.get('script_version', '?')}) -> {b} ({new.get('script_version', '?')})"]
    for item in changes["added"]:
        out.append(f"+ {item['id']}")
        out += [f"    {t}" for t in item["variants"]]
    for item in changes["removed"]:
        out.append(f"- {item['id']}")
    for item in changes["changed"]:
        out.append(f"~ {item['id']}")
        out += [f"    - {t}" for t in item["removed"]]
        out += [f"    + {t}" for t in item["added"]]
    if len(out) == 1:
        out.append("no line changes")
    return "\n".join(out)


def _show() -> None:
    from voice_agent.lines import content_path

    data = yaml.safe_load(content_path().read_text(encoding="utf-8"))
    info = script_info(data)
    print(f"script_version {info['version']}  hash {info['hash']}  lines {len(data.get('lines', []))}  faq {len(data.get('faq', []))}")
    for entry in data.get("changelog") or []:
        print(f"  {entry.get('version')}  {entry.get('date', '')}  {entry.get('note', '')}")


def _report(data_dir: str) -> None:
    from voice_agent.learning import by_version

    report = by_version(data_dir)
    if not report:
        print("no analysed calls yet")
    for version, m in sorted(report.items()):
        mix = ", ".join(f"{k} {v}" for k, v in sorted(m["outcomes"].items()))
        print(f"{version}: {m['calls']} calls | {mix} | questions/call {m['avg_questions']} | repeated asks {m['repeated_asks']} | "
              f"FAQ misses {m['faq_misses']} | avg {m['avg_call_s']} s | annoyed/repeat {m['annoyed_or_repeat']}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m voice_agent.script_version")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show")
    d = sub.add_parser("diff")
    d.add_argument("a")
    d.add_argument("b")
    r = sub.add_parser("report")
    r.add_argument("--data-dir", default="data")
    args = p.parse_args(argv)
    if args.cmd == "show":
        _show()
    elif args.cmd == "diff":
        print(diff(args.a, args.b))
    else:
        _report(args.data_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
