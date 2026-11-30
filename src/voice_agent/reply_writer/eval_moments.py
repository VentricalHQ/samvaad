"""Run Sarvam's writer (the same build_prompt, examples and checks a call with the toggle on uses) on the SAME moments as the Samvaad model's evaluation (samvad-writer/gen.py), so the two are compared like with like.

    python -m voice_agent.reply_writer.eval_moments --rows /Users/.../samvad-writer/data/rows/rows_test.jsonl --n 60 --out .../sarvam_eval60.jsonl --cap-inr 2

The moments are picked exactly as gen.py does (seed 0: half from the harsh/objection labels, half from the rest) and their conversation is read back from the row's prompt. The output rows
have gen.py's shape ({gender, id, label, kind, customer, human, model, ttft, total}) so samvad-writer/score.py scores both files. PAID (Sarvam chat), capped by --cap-inr."""
import argparse
import json
import random
import re
import time
from pathlib import Path

HARSH = {"annoyance", "not_interested", "trust", "price", "price_total", "callback", "hurry", "competitor"}


def pick(rows: list[dict], n: int, seed: int = 0) -> list[dict]:
    """gen.py's selection: shuffle the harsh/objection moments and the rest with the same seed, take n/2 of each."""
    rng = random.Random(seed)
    harsh = [r for r in rows if r["label"] in HARSH]
    rng.shuffle(harsh)
    rest = [r for r in rows if r["label"] not in HARSH]
    rng.shuffle(rest)
    return harsh[: n // 2] + rest[: n - n // 2]


def turns_of(row: dict) -> list[dict]:
    """The conversation of a row's prompt as [{role, text}] ("Customer: ..." lines are the customer, the others the agent; a continuation line belongs to the line above it)."""
    user = row["messages"][1]["content"]
    body = user.split("Conversation so far:\n", 1)[-1].split("\n\nWrite ", 1)[0]
    out: list[dict] = []
    for line in body.split("\n"):
        m = re.match(r"^(Customer|[A-Z][a-z]+): (.*)$", line)
        if m:
            out.append({"role": "customer" if m.group(1) == "Customer" else "agent", "text": m.group(2)})
        elif out and line.strip():
            out[-1]["text"] += " " + line.strip()
    return out


def main() -> int:
    from voice_agent.config import load_settings
    from voice_agent.nlu.interpreter import sarvam_chat
    from voice_agent.nlu.responder import load_fact_sheet
    from voice_agent.personas import load_persona
    from voice_agent.reply_writer.checks import check_reply
    from voice_agent.reply_writer.prompt import build_fewshot
    from voice_agent.reply_writer.retrieve import default_index, similar_replies
    from voice_agent.samvad_writer import _clean
    from voice_agent.sim.harsh import SpendCapReached, SpendMeter

    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--n", type=int, default=60)
    ap.add_argument("--cap-inr", type=float, default=2.0)
    args = ap.parse_args()
    rows = [json.loads(l) for l in open(args.rows, encoding="utf-8") if l.strip()]
    moments = pick(rows, args.n)
    settings = load_settings()
    meter = SpendMeter(args.cap_inr)
    chat = meter.wrap(sarvam_chat(settings, temperature=0.3, max_tokens=80))
    facts, index = load_fact_sheet(), default_index()
    personas = {"female": load_persona("pari").style, "male": load_persona("rohit").style}
    done = problems = 0
    with open(args.out, "w", encoding="utf-8") as f:
        for r in moments:
            gender = "male" if "a man." in r["messages"][0]["content"] else "female"
            turns = turns_of(r)
            customer = next((t["text"] for t in reversed(turns) if t["role"] == "customer"), "")
            examples = similar_replies(turns, r["label"], gender, 4, index)
            prompt = build_fewshot(personas[gender], r["label"], turns, fact_sheet=facts, gender=gender, examples=examples, as_json=True)
            t0 = time.perf_counter()
            try:
                raw = chat(prompt.messages)
            except SpendCapReached as exc:
                print("STOPPED:", exc)
                break
            except Exception as exc:
                raw = ""
                print("error", type(exc).__name__, str(exc)[:80])
            total = time.perf_counter() - t0
            text = _clean(raw)
            probs = check_reply(text, gender, customer, r["label"])
            problems += bool(probs)
            done += 1
            f.write(json.dumps({"gender": gender, "id": r["id"], "label": r["label"], "kind": r["kind"], "customer": r["messages"][1]["content"][-300:], "human": r["messages"][-1]["content"],
                                "model": text, "ttft": total, "total": total, "checks": probs, "backend": "sarvam"}, ensure_ascii=False) + "\n")
    lat = meter.latency()
    print(f"{done} moments, {done - problems} pass check_reply (label= and customer_text= given): {100 * (done - problems) / max(done, 1):.0f}%, Sarvam calls {meter.calls}, ₹{meter.inr:.2f} (cap {args.cap_inr}), latency p50 {lat['p50_ms']} ms p95 {lat['p95_ms']} ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
