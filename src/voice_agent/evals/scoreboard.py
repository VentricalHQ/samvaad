"""The Phase 0 scoreboard: the same three numbers for every listener, on the same fixed set of turns.

    python -m voice_agent.evals.scoreboard --reference REF.jsonl --results suno.jsonl whisper.jsonl sarvam.jsonl \
        [--budget evals/scoreboard/budget.json] [--engines evals/scoreboard/engines.json] [--out-md results.md] [--out-json results.json]

reference: one JSON per line {"id", "reference" (what was actually said, human-corrected), "entities" (optional)}
    entities: {"phone": "9876543210", "city": ["पुणे", "Pune"], "amount": "3000", ...}  a value, or a list of acceptable spellings.
    Digit kinds (phone, pincode, amount, number) are matched on the digits alone; every other kind (name, city, company, ...) on the letters, ignoring spaces, punctuation and the nukta.
results: one file per engine, one JSON per line {"id", "text", "ms" (the engine's time for the turn), "first_partial_ms" (optional), "engine"}  (what scripts/suno_transcribe.py writes)
budget:  {"final_ms": ..., "first_partial_ms": ..., "percentile": 95}: the per-turn latency budget (see docs/scoreboard.md)
engines: {"<engine>": {"needs_outside_service": true|false}}: the independence column

Error rate: corpus WER and CER (total edits over total reference words or characters), plus entity accuracy (the share of annotated entities found in the text) overall and per kind.
Latency: p50 and the budget percentile of the time to final and of the time to first partial, and the share of turns inside the budget.
Independence: whether the engine needs an outside service to work. Every engine has to cover every reference turn, so the columns compare like with like.
"""
import argparse
import json
import re
import statistics
import unicodedata
from pathlib import Path

DIGIT_KINDS = {"phone", "pincode", "amount", "number"}
PUNCT = re.compile(r"[\s।,.?!'’\-:;\"()]+")


def _strip(text: str) -> str:
    t = unicodedata.normalize("NFD", text or "").replace("़", "")
    return unicodedata.normalize("NFC", t).lower()


def words(text: str) -> list[str]:
    return [w for w in PUNCT.split(_strip(text)) if w]


def letters(text: str) -> str:
    return PUNCT.sub("", _strip(text))


def edits(hyp: list, ref: list) -> int:
    """Levenshtein distance between two sequences."""
    prev = list(range(len(ref) + 1))
    for i, a in enumerate(hyp, 1):
        cur = [i]
        for j, b in enumerate(ref, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a != b)))
        prev = cur
    return prev[-1]


def entity_found(kind: str, wanted, text: str) -> bool:
    options = wanted if isinstance(wanted, list) else [wanted]
    if kind in DIGIT_KINDS:
        digits = re.sub(r"\D", "", text or "")
        return any(re.sub(r"\D", "", str(o)) and re.sub(r"\D", "", str(o)) in digits for o in options)
    hay = letters(text)
    return any(letters(str(o)) and letters(str(o)) in hay for o in options)


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    k = max(0, min(len(s) - 1, -(-len(s) * p // 100) - 1))  # nearest rank
    return s[int(k)]


def read_jsonl(path) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def score_engine(name: str, refs: list[dict], rows: list[dict], budget: dict, needs_outside: bool) -> dict:
    by_id = {r["id"]: r for r in rows}
    missing = [r["id"] for r in refs if r["id"] not in by_id]
    if missing:
        raise ValueError(f"{name}: no result for {len(missing)} reference turns, first {missing[:3]}")
    w_edits = w_total = c_edits = c_total = 0
    found: dict[str, list[int]] = {}
    final, partial = [], []
    for ref in refs:
        row = by_id[ref["id"]]
        text = row.get("text") or ""
        rw, hw = words(ref["reference"]), words(text)
        w_edits += edits(hw, rw)
        w_total += len(rw)
        rc, hc = letters(ref["reference"]), letters(text)
        c_edits += edits(list(hc), list(rc))
        c_total += len(rc)
        for kind, wanted in (ref.get("entities") or {}).items():
            hit, n = found.setdefault(kind, [0, 0])
            found[kind] = [hit + entity_found(kind, wanted, text), n + 1]
        if row.get("ms") is not None:
            final.append(float(row["ms"]))
        if row.get("first_partial_ms") is not None:
            partial.append(float(row["first_partial_ms"]))
    p = budget.get("percentile", 95)
    hits, total = sum(h for h, _ in found.values()), sum(n for _, n in found.values())
    return {
        "engine": name, "turns": len(refs),
        "wer": round(w_edits / w_total, 4) if w_total else None, "cer": round(c_edits / c_total, 4) if c_total else None,
        "entity_accuracy": round(hits / total, 4) if total else None,
        "entity_by_kind": {k: {"accuracy": round(h / n, 4), "count": n} for k, (h, n) in sorted(found.items())},
        "final_ms": {"p50": statistics.median(final) if final else None, f"p{p}": percentile(final, p), "within_budget": _within(final, budget.get("final_ms"))},
        "first_partial_ms": {"p50": statistics.median(partial) if partial else None, f"p{p}": percentile(partial, p), "within_budget": _within(partial, budget.get("first_partial_ms"))},
        "needs_outside_service": needs_outside,
    }


def _within(values: list[float], limit) -> float | None:
    if not values or limit is None:
        return None
    return round(sum(v <= limit for v in values) / len(values), 4)


def scoreboard(refs: list[dict], results: dict[str, list[dict]], budget: dict, engines: dict) -> list[dict]:
    out = []
    for name, rows in results.items():
        if name not in engines:
            raise ValueError(f"{name}: not in the engines file, so its independence is unknown")
        out.append(score_engine(name, refs, rows, budget, bool(engines[name]["needs_outside_service"])))
    return out


def _pct(x) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def _ms(x) -> str:
    return "n/a" if x is None else f"{x:.0f}"


def markdown(board: list[dict], budget: dict, turns: int) -> str:
    p = budget.get("percentile", 95)
    kinds = sorted({k for r in board for k in r["entity_by_kind"]})
    head = ["Listener", "WER", "CER", "Entities"] + [k for k in kinds] + [f"Final p50 / p{p} (ms)", f"First partial p50 / p{p} (ms)", "In budget (final)", "Outside service"]
    lines = [f"Scored on {turns} turns. Latency budget: final {budget.get('final_ms')} ms, first partial {budget.get('first_partial_ms')} ms at p{p}.", "",
             "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in board:
        cells = [r["engine"], _pct(r["wer"]), _pct(r["cer"]), _pct(r["entity_accuracy"])]
        cells += [_pct(r["entity_by_kind"].get(k, {}).get("accuracy")) for k in kinds]
        f, fp = r["final_ms"], r["first_partial_ms"]
        cells += [f"{_ms(f['p50'])} / {_ms(f.get(f'p{p}'))}", f"{_ms(fp['p50'])} / {_ms(fp.get(f'p{p}'))}", _pct(f["within_budget"]), "yes" if r["needs_outside_service"] else "no"]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    here = Path(__file__).resolve().parents[3] / "evals" / "scoreboard"
    ap = argparse.ArgumentParser()
    ap.add_argument("--reference", required=True)
    ap.add_argument("--results", nargs="+", required=True)
    ap.add_argument("--budget", default=str(here / "budget.json"))
    ap.add_argument("--engines", default=str(here / "engines.json"))
    ap.add_argument("--out-md")
    ap.add_argument("--out-json")
    args = ap.parse_args(argv)
    refs = read_jsonl(args.reference)
    results: dict[str, list[dict]] = {}
    for path in args.results:
        rows = read_jsonl(path)
        names = {r.get("engine") for r in rows}
        if len(names) != 1 or None in names:
            raise SystemExit(f"{path}: every row needs the same 'engine' field, found {sorted(map(str, names))}")
        results[names.pop()] = rows
    budget = json.loads(Path(args.budget).read_text(encoding="utf-8"))
    engines = json.loads(Path(args.engines).read_text(encoding="utf-8"))
    board = scoreboard(refs, results, budget, engines)
    table = markdown(board, budget, len(refs))
    print(table)
    if args.out_md:
        Path(args.out_md).write_text(table, encoding="utf-8")
    if args.out_json:
        Path(args.out_json).write_text(json.dumps(board, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
