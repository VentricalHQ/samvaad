"""The fixed benchmarks every model version is measured on, and kept out of training. Each set is versioned by a hash of its content.

    real_bot_calls   the real bot-call turns a person labelled (DATA_DIR/candidates.labelled.jsonl)
    gold             a sample of corpus test turns a person confirmed (DATA_DIR/gold/confirmed.jsonl), once at least GOLD_MIN (150) are confirmed
    corpus_test      the corpus test calls (10%, split by call), when the corpus is available

evals/*.jsonl are NOT benchmarks: they are the library seeds and are trained on. They are reported as "seen in training" for reference only.
A metric is comparable between two versions only when the benchmark hash is the same: the registry records the hash and warns otherwise.
"""
import hashlib
import json
from pathlib import Path

from voice_agent.nlu.parsers import normalize


def content_hash(rows: list[dict]) -> str:
    lines = sorted(f"{normalize(r['text'])}\t{r['label']}" for r in rows)
    return hashlib.sha1("\n".join(lines).encode("utf-8")).hexdigest()[:12]


def _jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            row = json.loads(line)
            if (row.get("text") or "").strip() and row.get("label"):
                rows.append(row)
    return rows


GOLD_MIN = 150  # confirmed gold labels needed before `gold` counts as a benchmark


def gold_dir(data_dir: str | Path = "data") -> Path:
    return Path(data_dir) / "gold"


def _gold_rows(data_dir: Path) -> list[dict]:
    rows = _jsonl(gold_dir(data_dir) / "confirmed.jsonl") or _jsonl(data_dir / "gold.confirmed.jsonl")  # (the old location)
    rows = [r for r in rows if r.get("label_by") != "llm"]
    return rows if len(rows) >= GOLD_MIN else []  # not a benchmark until there are enough


def benchmark_sets(data_dir: str | Path = "data", corpus_test: list[dict] | None = None) -> dict[str, dict]:
    """{name: {"rows", "n", "hash"}} for the benchmarks that exist."""
    data_dir = Path(data_dir)
    found = {"real_bot_calls": _jsonl(data_dir / "candidates.labelled.jsonl"),
             "gold": _gold_rows(data_dir),
             "corpus_test": [r for r in (corpus_test or []) if r.get("label")]}
    return {name: {"rows": rows, "n": len(rows), "hash": content_hash(rows)} for name, rows in found.items() if rows}


def frozen_texts(sets: dict[str, dict]) -> set[str]:
    """Normalised texts that training must leave out."""
    return {normalize(r["text"]) for s in sets.values() for r in s["rows"]}
