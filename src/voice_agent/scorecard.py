"""Human-likeness scorecard (Track B): how human the bot sounded on a saved call, in numbers a person can compare across script versions and with the human
corpus. Read-only; no model, no cost.

Per call (call_scorecard): words per bot turn, first-audio latency, ack-word rate, "जी" rate, repeated asks, identical replies to the same concern, barge-ins,
questions per minute, question order against the blueprint, the share of replies Samvaad decided, the customer's repeat/annoyance count, the outcome.
A bot TURN here is one reply: the consecutive bot lines between two customer turns (a rebuttal plus the next question is one turn).
aggregate() groups cards by script version and Samvaad-led on/off. benchmark_from_calls() gives the same metrics from human calls (Hot / Cold), computed locally
from the corpus (python -m voice_agent.scorecard --benchmark) and cached in DATA_DIR/scorecards/benchmark.json.
"""
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

DEFINITIONS = {  # the same for the bot and the human benchmark, so they compare; the blueprint's own targets may count differently
    "bot_words_per_turn": "words in a turn; a turn is the consecutive bot (or agent) lines between two customer turns",
    "ack_rate": "share of turns (after the opening, for the bot) whose first word is an acknowledgement (हाँ, जी, ठीक, अच्छा, बढ़िया, ओके, समझ ...)",
    "ji_rate": "share of turns that contain the word जी",
    "questions_per_min": "turns containing a question mark per minute of the call",
    "first_audio_ms": "from the customer's last word to the first bot sound",
}
TARGETS = {"bot_words_per_turn": [11, 14], "first_audio_ms": [600, 1000], "ack_rate": 0.35, "ji_rate": 0.09, "questions_per_min": 1.07}
# the 5.0.0 blueprint order of the information questions (flow.order in the script)
BLUEPRINT_ORDER = ["pitch", "timeline", "bill", "meter", "name_match", "property", "noc", "roof_type", "roof_pipe", "roof_area", "slot", "location"]
ASK_STAGE = {"ask_bill": "bill", "ask_bill_over_1500": "bill", "ask_meter": "meter", "ask_name_match": "name_match", "ask_property": "property", "ask_noc": "noc",
             "ask_roof_combo": "roof_type", "ask_roof_type": "roof_type", "ask_roof_type_help": "roof_type", "ask_roof_pipe": "roof_pipe", "ask_roof_area": "roof_area",
             "ask_timeline": "timeline", "ask_timeline_finance": "timeline", "ask_location": "location", "ask_discom": "location", "ask_discom_city": "location",
             "close_offer": "slot", "close_offer_day": "slot", "offer_slots_day": "slot", "ask_preferred_day": "slot", "pitch_visit": "pitch"}
ACK_WORDS = {"हाँ", "हां", "जी", "ठीक", "अच्छा", "बढ़िया", "ओके", "ओके।", "समझ", "बिल्कुल", "सही", "haan", "ji", "ok", "okay", "achha", "theek"}
NUMERIC = ("bot_words_per_turn", "ack_rate", "ji_rate", "repeated_asks", "identical_replies", "barge_ins", "questions_per_min", "samvad_share",
           "customer_repeat_complaint")


def _words(text: str) -> list[str]:
    return [w.strip("।,.?!…\"'()") for w in text.split() if w.strip("।,.?!…\"'()")]


def _replies(turns) -> list[list]:
    """Consecutive bot turns between customer turns, each group one reply."""
    out: list[list] = []
    prev = None
    for t in turns:
        if t.speaker == "bot":
            if prev == "bot":
                out[-1].append(t)
            else:
                out.append([t])
        prev = t.speaker
    return out


def _is_ack(first) -> bool:
    words = _words(first.text)
    return bool((first.line_id or "").startswith(("ack_", "say_back_")) or (words and words[0] in ACK_WORDS))


def _pctl(values: list[float], p: float) -> float:
    values = sorted(values)
    return values[max(0, min(len(values) - 1, int(round(p * len(values) + 0.4999)) - 1))]


def _order_score(stages: list[str]) -> float | None:
    rank = {s: i for i, s in enumerate(BLUEPRINT_ORDER)}
    pairs = [(a, b) for i, a in enumerate(stages) for b in stages[i + 1:]]
    if not pairs:
        return None
    return sum(rank[a] < rank[b] for a, b in pairs) / len(pairs)


def call_scorecard(record) -> dict:
    turns = record.turns
    replies = _replies(turns)
    after_opening = replies[1:]
    words = [sum(len(_words(t.text)) for t in r) for r in replies]
    latencies = [r[0].latency_ms for r in replies if r[0].latency_ms is not None]
    bot_turns = [t for t in turns if t.speaker == "bot"]
    # asks, in the order they were said; a repeat is the same ask line said again
    asks = [t.line_id.split("@")[0] for t in bot_turns if t.line_id and t.line_id.startswith("ask_")]
    stages: list[str] = []
    for t in bot_turns:
        stage = ASK_STAGE.get((t.line_id or "").split("@")[0])
        if stage and stage != "pitch" and stage not in stages:
            stages.append(stage)
    # the same concern answered with the same words
    seen: dict[tuple, set] = defaultdict(set)
    identical = 0
    for i, t in enumerate(turns):
        if t.speaker != "customer" or t.intent not in ("objection", "question") or not t.detected:
            continue
        nxt = next((x for x in turns[i + 1:] if x.speaker == "bot" and x.line_id and not x.line_id.startswith(("ack_", "say_back_", "filler_"))), None)
        if nxt is None:
            continue
        key = (t.intent, t.detected)
        if nxt.text in seen[key]:
            identical += 1
        seen[key].add(nxt.text)
    end = record.ended_at or (turns[-1].at if turns else None)
    start = record.started_at
    minutes = (end - start) / 60 if end and start and end - start >= 5 else None
    questions = sum(1 for r in replies if any("?" in t.text for t in r))
    decided = [t for r in replies for t in r[:1] if getattr(t, "decided_by", None)]
    led = any("decided" in (t.chooser or {}) for t in turns if t.speaker == "customer")
    metrics = {
        "bot_words_per_turn": round(statistics.mean(words), 2) if words else None,
        "first_audio_ms": {"n": len(latencies), "p50": _pctl(latencies, 0.5) if latencies else None, "p95": _pctl(latencies, 0.95) if latencies else None},
        "ack_rate": round(sum(_is_ack(r[0]) for r in after_opening) / len(after_opening), 3) if after_opening else None,
        "ji_rate": round(sum("जी" in _words(" ".join(t.text for t in r)) for r in replies) / len(replies), 3) if replies else None,
        "repeated_asks": sum(n - 1 for n in Counter(asks).values() if n > 1),
        "identical_replies": identical,
        "barge_ins": sum(1 for t in bot_turns if t.interrupted),
        "questions_per_min": round(questions / minutes, 2) if minutes else None,
        "question_order": {"asked": stages, "score": None if (s := _order_score(stages)) is None else round(s, 3)},
        "samvad_share": round(sum(t.decided_by == "samvad" for t in decided) / len(decided), 3) if decided else None,
        "customer_repeat_complaint": sum(1 for t in turns if t.speaker == "customer" and t.intent in ("repeat", "complaint")),
    }
    return {"call_id": record.call_id, "script_version": (record.script or {}).get("version"), "samvad_led": led, "outcome": getattr(record.outcome, "value", record.outcome),
            "sub_outcome": record.sub_outcome, "duration_s": round(end - start, 1) if end and start else None,
            "turns": {"bot_replies": len(replies), "customer": sum(1 for t in turns if t.speaker == "customer")}, "metrics": metrics,
            "latencies_ms": latencies}


def aggregate(cards: list[dict]) -> list[dict]:
    """One group per (script version, Samvaad-led): the mean of each per-call metric over the calls that have it, latency percentiles over all first-audio
    readings, the order score averaged, outcome counts. Newest-version-first."""
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for c in cards:
        groups[(c["script_version"], c["samvad_led"])].append(c)
    out = []
    for (version, led), cs in groups.items():
        metrics: dict = {}
        for k in NUMERIC:
            vals = [c["metrics"][k] for c in cs if c["metrics"].get(k) is not None]
            metrics[k] = round(statistics.mean(vals), 3) if vals else None
        lat = [x for c in cs for x in c["latencies_ms"]]
        metrics["first_audio_ms"] = {"n": len(lat), "p50": _pctl(lat, 0.5) if lat else None, "p95": _pctl(lat, 0.95) if lat else None}
        order = [c["metrics"]["question_order"]["score"] for c in cs if c["metrics"]["question_order"]["score"] is not None]
        metrics["question_order_score"] = round(statistics.mean(order), 3) if order else None
        out.append({"script_version": version, "samvad_led": led, "calls": len(cs), "metrics": metrics, "outcomes": dict(Counter(c["outcome"] for c in cs))})
    return sorted(out, key=lambda g: (str(g["script_version"]), g["samvad_led"]), reverse=True)


# ---- the human benchmark -----------------------------------------------------------------------------------------------------

def benchmark_from_calls(calls: list[dict]) -> dict:
    """calls: [{lead_class, duration_s, agent_turns: [text...]}] -> {lead_class: {calls, bot_words_per_turn, ack_rate, ji_rate, questions_per_min}}."""
    by_class: dict[str, list[dict]] = defaultdict(list)
    for c in calls:
        by_class[c.get("lead_class") or "Unclassified"].append(c)
    out = {}
    for cls, cs in by_class.items():
        turns = [t for c in cs for t in c["agent_turns"]]
        minutes = sum(c["duration_s"] for c in cs if c.get("duration_s")) / 60
        questions = sum("?" in t for t in turns)
        out[cls] = {"calls": len(cs), "agent_turns": len(turns),
                    "bot_words_per_turn": round(statistics.mean(len(_words(t)) for t in turns), 2) if turns else None,
                    "ack_rate": round(sum(bool(_words(t)) and _words(t)[0] in ACK_WORDS for t in turns) / len(turns), 3) if turns else None,
                    "ji_rate": round(sum("जी" in _words(t) for t in turns) / len(turns), 3) if turns else None,
                    "questions_per_min": round(questions / minutes, 2) if minutes else None}
    return out


def corpus_benchmark(conn) -> dict:
    """The human benchmark from the corpus's tele-sales calls (through training_calls). Local only: it reads call text; the result is aggregates."""
    calls: dict[str, dict] = {}
    last_role: dict[str, str] = {}
    with conn.cursor() as cur:
        cur.execute("SELECT t.call_id, tc.lead_classification, tc.duration_s, t.role, t.text FROM call_turns t JOIN training_calls tc ON tc.call_id = t.call_id "
                    "WHERE t.text IS NOT NULL ORDER BY t.call_id, t.idx")
        for call_id, lead_class, duration, role, text in cur:
            call_id = str(call_id)
            c = calls.setdefault(call_id, {"lead_class": lead_class, "duration_s": float(duration) if duration else None, "agent_turns": []})
            if role == "agent":
                if last_role.get(call_id) == "agent":  # consecutive agent segments are one turn, as the bot's consecutive lines are one reply
                    c["agent_turns"][-1] += " " + text
                else:
                    c["agent_turns"].append(text)
            last_role[call_id] = role
    return benchmark_from_calls(list(calls.values()))


def main(argv: list[str] | None = None) -> int:
    import argparse
    import os
    from datetime import datetime, timezone

    ap = argparse.ArgumentParser(prog="voice_agent.scorecard")
    ap.add_argument("--benchmark", action="store_true", help="compute the human benchmark from the corpus and cache it in DATA_DIR/scorecards/benchmark.json")
    args = ap.parse_args(argv)
    if not args.benchmark:
        ap.error("nothing to do: pass --benchmark")
    from voice_agent.train import corpus

    conn = corpus.connect()
    try:
        bench = corpus_benchmark(conn)
    finally:
        conn.close()
    path = Path(os.environ.get("DATA_DIR") or "data") / "scorecards" / "benchmark.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **bench}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(bench, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
