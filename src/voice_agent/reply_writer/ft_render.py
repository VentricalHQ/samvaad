"""Fine-tuning data, stage 2 (run in the mlx environment, no voice_agent imports): chat rows -> {prompt, completion} text with the base model's own chat template.

The prompt is rendered exactly as the model is prompted at inference (generation prompt added, Qwen3 thinking switched off), and the completion is the human reply plus the end token,
so training and inference agree. Run: .venv-mlx/bin/python src/voice_agent/reply_writer/ft_render.py <model> <rows_dir> <out_dir>"""
import json
import sys
from pathlib import Path


def render(tokenizer, messages: list[dict]) -> dict:
    prompt = tokenizer.apply_chat_template(messages[:-1], tokenize=False, add_generation_prompt=True, enable_thinking=False)
    return {"prompt": prompt, "completion": messages[-1]["content"] + (tokenizer.eos_token or "")}


def main(model: str, rows_dir: str, out_dir: str) -> None:
    from transformers import AutoTokenizer

    tok = AutoTokenizer.from_pretrained(model)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for src, dst in (("rows_train", "train"), ("rows_valid", "valid")):
        rows = [json.loads(l) for l in open(Path(rows_dir) / f"{src}.jsonl", encoding="utf-8") if l.strip()]
        with open(out / f"{dst}.jsonl", "w", encoding="utf-8") as f:
            f.writelines(json.dumps(render(tok, r["messages"]), ensure_ascii=False) + "\n" for r in rows)
        lens = sorted(len(tok(render(tok, r["messages"])["prompt"] + r["messages"][-1]["content"])["input_ids"]) for r in rows[:300])
        print(f"{dst}: {len(rows)} rows; tokens per row (first 300) median {lens[len(lens) // 2]}, p95 {lens[int(.95 * len(lens))]}, max {lens[-1]}")


if __name__ == "__main__":
    main(*sys.argv[1:4])
