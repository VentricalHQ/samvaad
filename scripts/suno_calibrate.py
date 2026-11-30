"""Confidence calibration for Samvaad Suno: how often is a transcript right at each confidence level, and where should the floor be?

    python scripts/suno_calibrate.py --turns suno_vs_reference.jsonl [--target-cer 0.10] [--target-share 0.90]

input: one JSON per line {"id", "text" (Suno's text), "confidence": {"mean", "min"}, "reference" (what was actually said: a human-corrected line from the listening sheet, or Sarvam's text as a proxy)}
output: a table by confidence bin (turns, median CER, share of turns at or under the target CER) and the lowest floor at which the turns ABOVE it meet the target (their share at or under
`--target-cer` is at least `--target-share`), with how many turns it would send to the fallback. CER is the character error rate on the text with spaces, punctuation and the nukta removed
(script-insensitive spelling differences like ये/यह are NOT forgiven: use a corrected reference for the final number).
"""
import argparse
import json
import re
import statistics as st
import unicodedata


def norm(text: str) -> str:
    t = unicodedata.normalize("NFD", text or "").replace("़", "")
    t = unicodedata.normalize("NFC", t).lower()
    return re.sub(r"[\s।,.?!'’\-]+", "", t)


def cer(hyp: str, ref: str) -> float:
    a, b = norm(hyp), norm(ref)
    if not b:
        return 0.0 if not a else 1.0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1] / len(b)


BINS = [0.0, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 1.01]


def calibrate(rows: list[dict], target_cer: float = 0.10, target_share: float = 0.90) -> dict:
    scored = [(float((r.get("confidence") or {}).get("mean", 1.0)), cer(r["text"], r["reference"])) for r in rows if r.get("reference") is not None]
    table = []
    for lo, hi in zip(BINS, BINS[1:]):
        c = [e for conf, e in scored if lo <= conf < hi]
        table.append({"from": lo, "to": min(hi, 1.0), "turns": len(c), "median_cer": round(st.median(c), 3) if c else None, "share_ok": round(sum(e <= target_cer for e in c) / len(c), 3) if c else None})
    best = None
    for floor in sorted({conf for conf, _ in scored} | {0.0}):
        above = [e for conf, e in scored if conf >= floor]
        if above and sum(e <= target_cer for e in above) / len(above) >= target_share:
            best = {"floor": round(floor, 3), "turns_above": len(above), "turns_to_fallback": len(scored) - len(above), "share_ok_above": round(sum(e <= target_cer for e in above) / len(above), 3),
                    "median_cer_above": round(st.median(above), 3)}
            break
    return {"turns": len(scored), "target_cer": target_cer, "target_share": target_share, "bins": table, "recommended_floor": best}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--turns", required=True)
    ap.add_argument("--target-cer", type=float, default=0.10)
    ap.add_argument("--target-share", type=float, default=0.90)
    args = ap.parse_args()
    rows = [json.loads(line) for line in open(args.turns, encoding="utf-8") if line.strip()]
    print(json.dumps(calibrate(rows, args.target_cer, args.target_share), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
