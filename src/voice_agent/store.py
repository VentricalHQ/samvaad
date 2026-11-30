import json
import logging
import os
from pathlib import Path

from voice_agent.flow.record import CallRecord

log = logging.getLogger(__name__)


class CallStore:
    """One folder per call: <data_dir>/calls/<call_id>/{record.json, recording.wav}."""

    def __init__(self, data_dir: Path):
        self.root = Path(data_dir) / "calls"
        self.library_file = Path(data_dir) / "objections.json"

    def _dir(self, call_id: str) -> Path:
        if not call_id or Path(call_id).name != call_id or call_id in (".", ".."):
            raise ValueError(f"invalid call id: {call_id!r}")
        return self.root / call_id

    def save(self, record: CallRecord) -> Path:
        folder = self._dir(record.call_id)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "record.json"
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(record.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)  # a reader never sees a half-written record
        return path

    def recording_path(self, call_id: str) -> Path:
        folder = self._dir(call_id)
        folder.mkdir(parents=True, exist_ok=True)
        return folder / "recording.wav"

    def load(self, call_id: str) -> CallRecord:
        path = self._dir(call_id) / "record.json"
        try:
            return CallRecord.from_dict(json.loads(path.read_text(encoding="utf-8")))  # FileNotFoundError if absent
        except (ValueError, TypeError, KeyError) as exc:  # a corrupt or foreign record is "not there" for the callers, never a crash
            log.warning("unreadable call record %s: %r", path, exc)
            raise FileNotFoundError(call_id) from exc

    def _suggestions_by_call(self) -> dict[str, int]:
        """How many objections-library entries (rejected ones left out) came from each call."""
        try:
            entries = json.loads(self.library_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        counts: dict[str, int] = {}
        for e in entries:
            if e.get("call_id") and e.get("status") != "rejected":
                counts[e["call_id"]] = counts.get(e["call_id"], 0) + 1
        return counts

    def list(self) -> list[dict]:
        rows = []
        suggestions = self._suggestions_by_call()
        for path in self.root.glob("*/record.json") if self.root.is_dir() else []:
            try:
                d = json.loads(path.read_text(encoding="utf-8"))
                rows.append({"id": d["call_id"], "name": d["lead_name"], "started_at": d["started_at"],
                             "outcome": d.get("outcome"), "sub_outcome": d.get("sub_outcome"),
                             "ended_at": d.get("ended_at"), "suggestions": suggestions.get(d["call_id"], 0),
                             "score": d.get("lead_score"), "mode": d.get("mode") or "script",
                             "callback_label": (d.get("fields") or {}).get("callback_label"),
                             "callback_at": (d.get("fields") or {}).get("callback_at"),
                             "writer_version": (d.get("models") or {}).get("writer_version")})  # the Samvaad writer adapter version that wrote on the call (A/B), None = the default server or no Samvaad writer
            except Exception as exc:  # a corrupt record must not break the history page
                log.warning("skipping unreadable call record %s: %r", path, exc)
                continue
        return sorted(rows, key=lambda r: r["started_at"], reverse=True)
