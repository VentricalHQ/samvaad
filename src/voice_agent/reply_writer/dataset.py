"""Phase 1 of Samvaad's reply writer (TECH-91): the training pairs, from the human corpus, locally.

A pair = the conversation so far (the last ~6 utterances, roles marked) ending at a customer moment, the moment's label (objection type / question topic /
intent / answer) and the agent's next reply (up to the customer's next turn). Source: calls rated good, by a top agent, Hot or ending in a confirmed meeting;
only through the `training_calls` view (Hindi sales calls: no Marathi, no in-person meetings, no unknown kinds). Everything is masked (the existing scrubber
and an assertion) before it is written, split by CALL, and written under DATA_DIR/reply_writer (git-ignored: corpus text is personal data and never leaves the
laptop). Each pair is written for both persona genders, the target normalised to the persona's grammar (see gender.py).

    python -m voice_agent.reply_writer.dataset            # build and print the counts
"""
import json
import os
import re
from collections import Counter, defaultdict
from pathlib import Path

from voice_agent.ingest.mask import MaskingError, assert_masked
from voice_agent.ingest.mongo_calls import scrub
from voice_agent.reply_writer.gender import first_person_gender, to_gender

CONTEXT_TURNS = 6
MAX_TARGET_WORDS = 40
MIN_TARGET_WORDS = 3
# the agent's act labels that are not a reply worth learning on their own: acknowledgements and small talk
FILLER_ACTS = {"echo_ack", "small_talk", "other", "greet", "self_intro", "enquiry_hook", "identity_check"}
KIND_PRIORITY = {"objection": 0, "question": 1, "intent": 2, "answer": 3, "other": 4}
OVERSAMPLE = {"objection": 4, "question": 3, "intent": 2, "answer": 1, "other": 1}  # how many times a moment counts when training samples from the file
PLACEHOLDER = re.compile(r"\[(?:number|email|name|address)\]")
FILLER_TEXT = re.compile(r"^[\s।,.?!\-ऀ-ॿ]*$")  # (only used with the word counts below)
SATISFIED_SQL = """
SELECT cr.call_id, cr.turn_idx, tc.lead_classification, tc.agent_tier, tc.stage, tc.meta,
       (SELECT sc.quality FROM source_calls sc WHERE sc.call_id = tc.call_id) AS quality
FROM concern_replies cr JOIN training_calls tc ON tc.call_id = cr.call_id
WHERE cr.satisfied ORDER BY cr.call_id, cr.turn_idx"""
SOURCE_SQL = """
SELECT tc.call_id, tc.lead_classification, tc.agent_tier, tc.stage, tc.meta,
       (SELECT sc.quality FROM source_calls sc WHERE sc.call_id = tc.call_id) AS quality
FROM training_calls tc
WHERE (SELECT sc.quality FROM source_calls sc WHERE sc.call_id = tc.call_id) = 'good' OR tc.agent_tier = 'top'
   OR tc.lead_classification = 'Hot' OR tc.stage ILIKE 'Meeting Confirmed%'
ORDER BY tc.call_id"""


def merge_utterances(turns: list[dict]) -> list[dict]:
    """turns [{idx, role, text, labels: [(kind, label)]}] -> utterances with consecutive same-role turns joined (role "other" dropped)."""
    out: list[dict] = []
    for t in sorted(turns, key=lambda t: t["idx"]):
        if t["role"] not in ("agent", "customer") or not (t["text"] or "").strip():
            continue
        if out and out[-1]["role"] == t["role"]:
            out[-1]["text"] += " " + t["text"].strip()
            out[-1]["idxs"].append(t["idx"])
            out[-1]["labels"] += t["labels"]
        else:
            out.append({"role": t["role"], "text": t["text"].strip(), "idxs": [t["idx"]], "labels": list(t["labels"])})
    return out


def moment_label(labels: list[tuple[str, str]]) -> tuple[str, str]:
    """The customer moment's (kind, label): the most specific of its turns' labels (objection > question > intent > answer)."""
    cust = [(k, l) for k, l in labels if k in KIND_PRIORITY and k != "agent_act"]
    return min(cust, key=lambda kl: KIND_PRIORITY[kl[0]]) if cust else ("other", "other")


# Speech of a CUSTOMER filed under the agent (the speaker labels of some calls are swapped; no reliable detector yet): the person asking the agent for a price or a
# visit, "आप लोग", "मुझे ... चाहिए", "मैं सोचकर बताता हूँ". A reply that looks like this is not a target.
CUSTOMER_LIKE = re.compile(
    r"आप\s*लोग|aap\s*log|(?:मुझे|मेरे\s+को|mujhe|mere\s+ko)\s+(?:\S+\s+){0,4}(?:चाहिए|chahiye|करवाना|लगवाना|लगाना)|"
    r"कितन[ाीे]\s+(?:\S+\s+){0,3}(?:लगेगा|लगेगी|लगेंगे|पड़ेगा|पड़ेगी|आएगा|आएगी|खर्च)|आप\s+कब\s+(?:तक\s+)?(?:आएंगे|आएँगे|आओगे|आ\s+रहे)|"
    r"मैं\s+(?:\S+\s+){0,3}सोच(?:कर|के|ता|ती)|बाद\s+में\s+(?:कॉल|फोन|फ़ोन)\s+करना|मेरे\s+पास\s+टाइम|नहीं\s+चाहिए|मेरा\s+(?:बिल|घर|मीटर)", re.I)


def fact_problem(text: str) -> str | None:
    """A reply that states a figure or a promise, or says "confirmed" (the team confirms, the bot does not), is never an example."""
    from voice_agent.objections import claims_check

    if claims_check(text):
        return "claims"
    if re.search(r"confirm|कन्फर्म|कंफर्म", text, re.I):
        return "claims"
    if re.search(r"परसें|परसेंट|प्रतिशत|percent|थर्टी|फिफ्टी|ट्वेंटी|फोर्टी|सिक्सटी|एटी|नाइंटी|हंड्रेड|थाउजेंड|लाख|हज़ार|हजार|क्रोर|करोड़|गारंटी|guarantee|फ्री\s*ऑफ|मुफ्त में|निःशुल्क", text, re.I):
        return "claims"  # a figure or a promise said in words (the transcript spells numbers out)
    return None


def target_problem(text: str, acts: list[str]) -> str | None:
    """Why this agent reply is not a training target (None = fine)."""
    if CUSTOMER_LIKE.search(text):
        return "customer_like"
    if fact_problem(text):
        return "claims"
    words = text.split()
    if len(words) > MAX_TARGET_WORDS:
        return "too_long"
    if len(words) < MIN_TARGET_WORDS:
        return "too_short"
    if acts and all(a in FILLER_ACTS for a in acts):
        return "filler_only"
    if PLACEHOLDER.search(text):
        return "placeholder"  # a name, number or address was masked in the reply: not learnable
    return None


def mask(text: str, names: list[str]) -> str:
    """The scrubbed text; MaskingError if anything identifying survives."""
    clean = scrub(text, names)
    assert_masked(clean, names)
    return clean


def call_pairs(call: dict, turns: list[dict], names: list[str], only_idxs: set[int] | None = None) -> tuple[list[dict], Counter]:
    """All pairs of one call (or only the moments that contain one of `only_idxs`), and why moments were left out."""
    dropped: Counter = Counter()
    utts = merge_utterances(turns)
    pairs = []
    for i, u in enumerate(utts):
        if u["role"] != "customer" or (only_idxs is not None and not only_idxs & set(u["idxs"])):
            continue
        if i + 1 >= len(utts) or utts[i + 1]["role"] != "agent":
            dropped["no_agent_reply"] += 1
            continue
        reply = utts[i + 1]
        acts = [l for k, l in reply["labels"] if k == "agent_act"]
        kind, label = moment_label(u["labels"])
        try:
            context = [{"role": c["role"], "text": mask(c["text"], names)} for c in utts[max(0, i - CONTEXT_TURNS + 1): i + 1]]
            target = mask(reply["text"], names)
        except MaskingError:
            dropped["pii"] += 1
            continue
        if problem := target_problem(target, acts):
            dropped[problem] += 1
            continue
        pairs.append({"call_id": call["call_id"], "turn_index": u["idxs"][-1], "idxs": u["idxs"], "kind": kind, "label": label, "context": context, "target": target,
                      "target_acts": acts, "source_gender": first_person_gender(target), "agent_tier": call.get("agent_tier"),
                      "lead_class": call.get("lead_classification"), "quality": call.get("quality")})
    return pairs, dropped


def both_genders(pair: dict) -> list[dict]:
    """The pair once per persona gender: target and the agent's own earlier turns in that gender's grammar."""
    out = []
    for gender in ("female", "male"):
        ctx = [{**c, "text": to_gender(c["text"], gender) if c["role"] == "agent" else c["text"]} for c in pair["context"]]
        out.append({**pair, "persona_gender": gender, "context": ctx, "target": to_gender(pair["target"], gender),
                    "id": f"{pair['call_id']}:{pair['turn_index']}:{gender[0]}", "weight": OVERSAMPLE[pair["kind"]]})
    return out


def call_names(call: dict) -> list[str]:
    meta = call.get("meta") or {}
    if isinstance(meta, str):
        meta = json.loads(meta)
    return [n for n in (meta.get("customer_name"), meta.get("SC")) if n and str(n).strip()]


def load_calls(conn) -> list[dict]:
    with conn.cursor() as cur:
        cur.execute(SOURCE_SQL)
        cols = [d.name for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]


def load_turns(conn, call_ids: list[str]) -> dict[str, list[dict]]:
    by_call: dict[str, list[dict]] = defaultdict(list)
    with conn.cursor() as cur:
        cur.execute("""SELECT t.call_id, t.idx, t.role, t.text,
                              COALESCE(array_agg(l.label_kind || '|' || l.label) FILTER (WHERE l.label IS NOT NULL), '{}') AS labels
                       FROM call_turns t JOIN training_calls tc ON tc.call_id = t.call_id
                       LEFT JOIN turn_labels l ON l.call_id = t.call_id AND l.idx = t.idx
                       WHERE t.call_id = ANY(%s) GROUP BY t.call_id, t.idx, t.role, t.text ORDER BY t.call_id, t.idx""", (call_ids,))
        for call_id, idx, role, text, labels in cur.fetchall():
            by_call[str(call_id)].append({"idx": idx, "role": role, "text": text, "labels": [tuple(x.split("|", 1)) for x in labels]})
    return by_call


def build(conn, seed: int = 0) -> tuple[dict[str, list[dict]], dict]:
    from voice_agent.train import corpus

    calls = load_calls(conn)
    have = {str(c["call_id"]) for c in calls}
    with conn.cursor() as cur:  # objection and question moments whose reply satisfied the customer, from any call (the rest of the corpus teaches the same moves)
        cur.execute(SATISFIED_SQL)
        cols = [d.name for d in cur.description]
        satisfied = [dict(zip(cols, r)) for r in cur.fetchall()]
    sat_by_call: dict[str, set[int]] = defaultdict(set)
    for r in satisfied:
        sat_by_call[str(r["call_id"])].add(r["turn_idx"])
    extra_idxs: dict[str, set[int]] = defaultdict(set)
    for r in satisfied:
        if str(r["call_id"]) not in have:
            extra_idxs[str(r["call_id"])].add(r["turn_idx"])
            if not any(str(c["call_id"]) == str(r["call_id"]) for c in calls):
                calls.append({k: v for k, v in r.items() if k != "turn_idx"})
    turns = load_turns(conn, [c["call_id"] for c in calls])
    splits: dict[str, list[dict]] = {"train": [], "val": [], "test": []}
    dropped: Counter = Counter()
    kinds: dict[str, Counter] = {s: Counter() for s in splits}
    for call in calls:
        only = extra_idxs.get(str(call["call_id"]))  # (a call added only for its satisfied concerns: just those moments)
        pairs, why = call_pairs(call, turns.get(str(call["call_id"]), []), call_names(call), only)
        for p in pairs:
            p["source"] = "satisfied_concern" if only is not None else "top_call"
            p["satisfied"] = bool(set(p["idxs"]) & sat_by_call.get(str(call["call_id"]), set()))
        dropped.update(why)
        split = corpus.split_of(str(call["call_id"]), seed)
        for p in pairs:
            kinds[split][p["kind"]] += 1
            splits[split] += both_genders(p)
    report = {"calls": len(calls), "extra_calls_for_satisfied_concerns": len(extra_idxs), "calls_by_split": dict(Counter(corpus.split_of(str(c["call_id"]), seed) for c in calls)),
              "moments_by_split_and_kind": {s: dict(k) for s, k in kinds.items()}, "examples_by_split": {s: len(v) for s, v in splits.items()},
              "left_out": dict(dropped), "oversample": OVERSAMPLE, "max_target_words": MAX_TARGET_WORDS, "context_turns": CONTEXT_TURNS}
    return splits, report


def write(splits: dict[str, list[dict]], report: dict, directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for name, rows in splits.items():
        with open(directory / f"{name}.jsonl", "w", encoding="utf-8") as f:
            f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    (directory / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")


def main() -> int:
    from voice_agent.train import corpus

    conn = corpus.connect()
    try:
        splits, report = build(conn)
    finally:
        conn.close()
    write(splits, report, Path(os.environ.get("DATA_DIR") or "data") / "reply_writer")
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
