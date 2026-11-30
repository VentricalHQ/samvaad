"""More training examples: an LLM paraphrases each approved example (status "synthetic").

    python -m voice_agent.train.augment               # estimate only: seeds, calls, rough Rs (no API call)
    python -m voice_agent.train.augment --run         # live: one LLM call per seed, appends to data/train/synthetic.jsonl
    options: --n 5 (paraphrases per example), --only price,trust (types), --limit 20 (seeds)

The classifier, not the live call, uses these rows. They are labelled with the seed's label and never overwrite a real or approved row.
"""
import argparse
import json
import os
import re
from pathlib import Path
from types import SimpleNamespace

from voice_agent.config import load_settings
from voice_agent.nlu.parsers import normalize
from voice_agent.objections import open_library
from voice_agent.train.data import library_rows

PROMPT = ("You write short things an Indian home-owner might say on a phone call about solar panels, in Hindi, Hinglish "
          "(Roman script) or Devanagari, like real speech. Given one remark, write {n} different ways of saying the SAME thing "
          "(same meaning, same kind of reaction), varying words, script and length (2-12 words). Do not add new facts or "
          "numbers. Reply as JSON only: {{\"paraphrases\": [\"...\", ...]}}")
CHARS_PER_TOKEN, IN_PER_TOKEN, OUT_PER_TOKEN = 3, 10 / 1e6, 25 / 1e6  # same rough model as the call session (Rs)


def seeds(library, only: set[str] | None = None, limit: int | None = None) -> list[dict]:
    skip = set() if only else {"answer", "question"}  # the Q&A bank already has many examples per topic; ask for it with --only question
    rows = [r for r in library_rows(library) if r["label"] not in skip and (not only or r["label"] in only)]
    return rows[:limit] if limit else rows


def estimate(n_seeds: int, n: int) -> dict:
    chars_in = n_seeds * (len(PROMPT) + 40)
    chars_out = n_seeds * n * 40
    inr = chars_in / CHARS_PER_TOKEN * IN_PER_TOKEN + chars_out / CHARS_PER_TOKEN * OUT_PER_TOKEN
    return {"seeds": n_seeds, "calls": n_seeds, "paraphrases_max": n_seeds * n, "approx_inr": round(inr, 2)}


def parse_paraphrases(reply: str, n: int) -> list[str]:
    match = re.search(r"\{.*\}", reply, re.S)
    try:
        items = json.loads(match.group(0)).get("paraphrases", []) if match else []
    except (json.JSONDecodeError, AttributeError):
        return []
    return [i.strip() for i in items if isinstance(i, str) and 2 <= len(i.strip()) <= 120][:n]


def paraphrase(chat, text: str, n: int) -> list[str]:
    reply = chat([{"role": "system", "content": PROMPT.format(n=n)}, {"role": "user", "content": text}])
    return parse_paraphrases(reply, n)


MAX_CONSECUTIVE_FAILURES = 3  # a dead key or no credits would otherwise burn through every seed


def augment(chat, seed_rows: list[dict], n: int, existing: set[str], stats: dict | None = None) -> list[dict]:
    """New rows {text, label, status, seed}; duplicates of anything already known (normalised) are dropped.
    `stats` (if given) gets calls, ok, failed and the first error; after 3 failures in a row the run stops."""
    known, out = {normalize(t) for t in existing}, []
    stats = stats if stats is not None else {}
    stats.update(calls=0, ok=0, failed=0, error=None)
    streak = 0
    for seed in seed_rows:
        stats["calls"] += 1
        try:
            texts = paraphrase(chat, seed["text"], n)
            stats["ok"] += 1
            streak = 0
        except Exception as exc:  # one failed call must not lose the rest, but a run of them means something is wrong
            stats["failed"] += 1
            stats["error"] = stats["error"] or f"{type(exc).__name__}: {str(exc)[:150]}"
            streak += 1
            if streak >= MAX_CONSECUTIVE_FAILURES:
                break
            continue
        for text in texts:
            if (key := normalize(text)) and key not in known:
                known.add(key)
                out.append({"text": text, "label": seed["label"], "status": "synthetic", "seed": seed["text"]})
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="voice_agent.train.augment", description="Paraphrase approved examples into synthetic training rows")
    ap.add_argument("--n", type=int, default=5)
    ap.add_argument("--only", help="comma-separated labels")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--run", action="store_true", help="make the live LLM calls (costs money); without it, only an estimate")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)

    library = open_library(SimpleNamespace(data_dir=Path(os.environ.get("DATA_DIR") or "data")))  # the estimate needs no API key
    rows = seeds(library, set(args.only.split(",")) if args.only else None, args.limit)
    est = estimate(len(rows), args.n)
    print(f"{est['seeds']} seeds -> {est['calls']} LLM calls, up to {est['paraphrases_max']} paraphrases, about Rs {est['approx_inr']}")
    if not args.run:
        print("estimate only; add --run to generate")
        return 0
    from voice_agent.nlu.interpreter import sarvam_chat

    settings = load_settings()

    out = args.out or Path(os.environ.get("DATA_DIR") or "data") / "train" / "synthetic.jsonl"
    known = {r["text"] for r in library_rows(library)}
    if out.exists():
        known |= {json.loads(line)["text"] for line in out.read_text(encoding="utf-8").splitlines() if line.strip()}
    stats: dict = {}
    new = augment(sarvam_chat(settings, temperature=0.7), rows, args.n, known, stats)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("a", encoding="utf-8") as f:
        for row in new:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    inr = estimate(stats["calls"], args.n)["approx_inr"]
    print(f"wrote {len(new)} synthetic rows to {out} ({stats['calls']} LLM calls: {stats['ok']} ok, {stats['failed']} failed, about Rs {inr})")
    if stats["error"]:
        print(f"first error: {stats['error']}" + ("; stopped after 3 failures in a row" if stats["calls"] < len(rows) else ""))
    return 0 if stats["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
