"""The gold set: corpus turns a person labelled, the frozen benchmark that is not model output.

    DATA_DIR/gold/candidates.jsonl   ~200 test-split corpus turns with the LLM's label (masked corpus text: stays local, never in git)
    DATA_DIR/gold/confirmed.jsonl    what people confirmed: {id, text, prev, prev_customer, label, label_by, confirmed_at, llm_label, call_id, turn_index}

Written atomically (temp file, then rename), one label per candidate id; confirming again replaces it. Once GOLD_MIN are confirmed, `gold` is a
benchmark in train.run (see train.benchmarks).
"""
import hashlib
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

from voice_agent.train.benchmarks import GOLD_MIN, gold_dir
from voice_agent.train.corpus import CLASSES

_lock = threading.Lock()


def candidate_id(row: dict) -> str:
    return hashlib.sha1(f"{row.get('call_id')}:{row.get('turn_index')}:{row.get('text')}".encode("utf-8")).hexdigest()[:12]


class GoldStore:
    def __init__(self, data_dir: str | Path = "data"):
        self.dir = gold_dir(data_dir)
        legacy = Path(data_dir) / "gold.candidates.jsonl"
        self.candidates_path = self.dir / "candidates.jsonl" if (self.dir / "candidates.jsonl").exists() or not legacy.exists() else legacy
        self.confirmed_path = self.dir / "confirmed.jsonl"

    @staticmethod
    def _read(path: Path) -> list[dict]:
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def candidates(self) -> list[dict]:
        rows = self._read(self.candidates_path)
        return [{**r, "id": r.get("id") or candidate_id(r)} for r in rows]

    def confirmed(self) -> dict[str, dict]:
        return {r["id"]: r for r in self._read(self.confirmed_path)}

    def listing(self, only_unlabelled: bool = False, offset: int = 0, limit: int = 200) -> dict:
        done = self.confirmed()
        items = [{"id": c["id"], "text": c["text"], "prev": c.get("prev"), "prev_customer": c.get("prev_customer"), "llm_label": c.get("llm_label"),
                  "label": (done.get(c["id"]) or {}).get("label")} for c in self.candidates()]
        if only_unlabelled:
            items = [i for i in items if not i["label"]]
        return {"total": len(items), "offset": offset, "labels": sorted(CLASSES), "candidates": items[offset:offset + limit]}

    def confirm(self, cid: str, label: str | None) -> dict:
        """Record a person's label for a candidate (None removes it). ValueError for an unknown id or a label that is not one of our classes."""
        candidate = next((c for c in self.candidates() if c["id"] == cid), None)
        if candidate is None:
            raise KeyError(cid)
        if label is not None and label not in CLASSES:
            raise ValueError(f"unknown label {label!r}")
        with _lock:
            done = self.confirmed()
            if label is None:
                done.pop(cid, None)
            else:
                done[cid] = {"id": cid, "text": candidate["text"], "prev": candidate.get("prev"), "prev_customer": candidate.get("prev_customer"), "label": label,
                             "label_by": "human", "confirmed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "llm_label": candidate.get("llm_label"), "call_id": candidate.get("call_id"), "turn_index": candidate.get("turn_index")}
            self._write(list(done.values()))
        return {"id": cid, "label": label, **self.progress()}

    @property
    def opus_path(self) -> Path:
        return self.dir / "opus_labelled.jsonl"

    @property
    def keyword_path(self) -> Path:
        return self.dir / "opus_keyword.jsonl"

    def opus_keyword(self) -> dict[str, dict]:
        """Opus labels on turns picked by KEYWORD (objection words): the selection is biased, so these rows are for TRAINING only (never an evaluation set) and their turns leave the test."""
        return {r.get("id") or candidate_id(r): r for r in self._read(self.keyword_path) if r.get("label")}

    def opus_labelled(self) -> dict[str, dict]:
        """Rows a MODEL (Opus) labelled, kept apart from what people confirmed: same row shape plus label_by="opus" and confidence high/medium/low. They may be trained on
        (high and medium) but are never part of the human gold set, never a benchmark and never in the promotion gate."""
        return {r.get("id") or candidate_id(r): r for r in self._read(self.opus_path) if r.get("label")}

    def add_confirmed(self, row: dict) -> str:
        """A label a person gave to a turn that is not one of the candidates (a real bot call's turn, from an approved correction). Replaces its earlier label."""
        cid = candidate_id(row)
        with _lock:
            done = self.confirmed()
            done[cid] = {"id": cid, "text": row["text"], "prev": row.get("prev"), "prev_customer": row.get("prev_customer"), "label": row["label"],
                         "label_by": row.get("label_by", "human"), "confirmed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                         "llm_label": row.get("llm_label"), "call_id": row.get("call_id"), "turn_index": row.get("turn_index")}
            self._write(list(done.values()))
        return cid

    def drop(self, cid: str) -> None:
        with _lock:
            done = self.confirmed()
            if done.pop(cid, None) is not None:
                self._write(list(done.values()))

    def _write(self, rows: list[dict]) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.confirmed_path.with_suffix(".jsonl.tmp")
        tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        os.replace(tmp, self.confirmed_path)  # a reader never sees half a file

    def progress(self) -> dict:
        candidates, done = self.candidates(), self.confirmed()
        ids = {c["id"] for c in candidates}
        mine = [r for i, r in done.items() if i in ids]
        by_label: dict[str, int] = {}
        for r in mine:
            by_label[r["label"]] = by_label.get(r["label"], 0) + 1
        agree = sum(1 for r in mine if r.get("llm_label") == r["label"])
        return {"candidates": len(candidates), "confirmed": len(mine), "remaining": len(candidates) - len(mine), "target": GOLD_MIN,
                "active": len(mine) >= GOLD_MIN, "by_label": dict(sorted(by_label.items())),
                "agree_with_llm_pct": round(100 * agree / len(mine), 1) if mine else None}
