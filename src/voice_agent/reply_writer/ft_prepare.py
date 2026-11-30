"""Fine-tuning data for Samvaad's reply writer (TECH-91), stage 1 (main environment): the chat rows.

train rows = the dataset's train split sampled by moment kind (objection/question/intent moments in full and repeated by their over-sample weight; ordinary answers and
"other" moments sampled), plus the hand-written curated examples repeated CURATED_REPEAT times (the gold standard for objection and rude moments). Each row is
prompt.training_messages(): the same short prompt the writer sends at inference, with the human reply as the answer. Stage 2 (ft_render, in the mlx environment)
turns these into prompt/completion text with the base model's own chat template.

    python -m voice_agent.reply_writer.ft_prepare --out data/reply_writer/ft"""
import argparse
import json
import random
from pathlib import Path

from voice_agent.nlu.responder import load_fact_sheet
from voice_agent.personas import load_persona
from voice_agent.reply_writer.dataset import OVERSAMPLE
from voice_agent.reply_writer.prompt import training_messages
from voice_agent.reply_writer.retrieve import load_curated

CURATED_REPEAT = 5
MAX_ANSWER, MAX_OTHER = 1200, 600  # ordinary answers and unlabelled moments taught less: they are most of the corpus and the least interesting
PERSONA_FOR = {"female": "pari", "male": "rohit"}


def select(rows: list[dict], seed: int = 0, max_answer: int = MAX_ANSWER, max_other: int = MAX_OTHER) -> list[dict]:
    """Which rows, and how many times each: kinds with an over-sample weight in full x weight; answer and other capped (sampled, once)."""
    rng = random.Random(seed)
    out: list[dict] = []
    for kind in ("objection", "question", "intent"):
        out += [r for r in rows if r["kind"] == kind for _ in range(OVERSAMPLE[kind])]
    for kind, cap in (("answer", max_answer), ("other", max_other)):
        pool = [r for r in rows if r["kind"] == kind]
        out += rng.sample(pool, min(cap, len(pool)))
    rng.shuffle(out)
    return out


def to_messages(rows: list[dict], personas: dict, fact_sheet: dict) -> list[dict]:
    return [{"id": r["id"], "kind": r["kind"], "label": r["label"], "messages": training_messages(r, personas[r["persona_gender"]], fact_sheet)} for r in rows]


def prepare(data_dir: Path, out: Path, seed: int = 0, curated_repeat: int = CURATED_REPEAT) -> dict:
    rows = {name: [json.loads(l) for l in open(data_dir / f"{name}.jsonl", encoding="utf-8") if l.strip()] for name in ("train", "val")}
    personas = {g: load_persona(p).style for g, p in PERSONA_FOR.items()}
    facts = load_fact_sheet()
    curated_path = data_dir / "curated.jsonl"
    curated = load_curated(curated_path) if curated_path.is_file() else []
    train = to_messages(select(rows["train"], seed), personas, facts) + to_messages(curated, personas, facts) * curated_repeat
    random.Random(seed).shuffle(train)
    val = to_messages(random.Random(seed).sample(rows["val"], min(300, len(rows["val"]))), personas, facts)
    out.mkdir(parents=True, exist_ok=True)
    for name, data in (("rows_train", train), ("rows_valid", val)):
        with open(out / f"{name}.jsonl", "w", encoding="utf-8") as f:
            f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in data)
    kinds = {}
    for r in train:
        kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
    report = {"train_rows": len(train), "valid_rows": len(val), "by_kind": kinds, "curated_rows": len(curated), "curated_repeat": curated_repeat}
    (out / "prepare.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    return report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=Path("data/reply_writer"))
    ap.add_argument("--out", type=Path, default=Path("data/reply_writer/ft"))
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    print(json.dumps(prepare(args.data, args.out, args.seed), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
