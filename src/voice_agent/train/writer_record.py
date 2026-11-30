"""The Samvaad reply writer as a registry component (family "reply-writer"): one record per fine-tuned adapter. The adapter files stay on the host that serves them (mlx_lm.server, see
samvad-writer/serve.sh); the registry only RECORDS them: base model, adapter name and path, training data summary, evaluation scores, decode settings, prompt form, status.

    python -m voice_agent.train.writer_record register     # 0.2.0 and 0.3.0 (history, deprecated) and 0.4.0 (candidate); only the pod may do it on the shared registry
"""
import argparse
from datetime import datetime, timezone
from pathlib import Path

from voice_agent.train import registry

FAMILY = "reply-writer"
BASE_MODEL = "mlx-community/Qwen3-1.7B-4bit"
HOST_DIR = "/Users/ashwinpandey/sse/platform/samvad-writer"
DECODE = {"temperature": 0.0, "repetition_penalty": 1.15, "repetition_context_size": 40, "max_tokens": 120, "live_max_tokens": 60, "chat_template": {"enable_thinking": False}}
LORA = {"rank": 8, "scale": 20.0, "dropout": 0.0, "layers": 16, "batch_size": 4, "learning_rate": 1e-4}
HOSTED = "the adapter files stay on the host that serves them (samvad-writer/serve.sh); this record only describes them"

HISTORY = [
    {"version": "0.2.0", "status": "deprecated", "adapter": "samvad-writer-qwen3-1.7b-0.2.0", "checkpoint": 600, "prompt_form": "short (0.2.0): no approved replies, no call memory",
     "data": {"rows_dir": "data/qwen3-1.7b-f", "train_rows": 2699, "valid_rows": 163, "hashes": {"train": "a2f2022995fde4f2", "valid": "61ee8bbc98e0af6a", "source_rows_f_train": "2e4415dfbfb4a1da", "source_rows_f_valid": "5d8fe597052e4281", "algo": "sha256[:16]"}, "note": "the rendered train file has 144 more rows than the source rows_train (2,555): added at render time and not re-traced; the rendered hash is authoritative", "summary": "human top-caller replies kept only if they pass the checks (script, length, echo, facts, gender) plus 59 curated pairs x5 (x8 for annoyance, trust, not_interested)"},
     "evaluation": {"eval60": {"n": 60, "pass_all": 36, "pass_harsh": 14, "pass_other": 22, "of_harsh": 30, "of_other": 30, "check": "check_reply(label=) at the time", "valid_loss": 1.297}},
     "latency": {"full_p50_ms": 1390, "full_p95_ms": 2280, "note": "idle GPU, 120 tokens"},
     "summary": "the first usable adapter: no Roman-script or filler replies, but 19 of 60 replies still ignored the topic (topic:not_about_it)"},
    {"version": "0.3.0", "status": "deprecated", "adapter": "samvad-writer-qwen3-1.7b-0.3.0", "checkpoint": 400, "prompt_form": "0.3: the short prompt + the 2 approved replies for the label",
     "data": {"rows_dir": "data/qwen3-1.7b-4", "train_rows": 2430, "valid_rows": 642, "hashes": {"train": "7196f84fd61c2520", "valid": "f340f34c18a44523", "source_rows4_train": "c182cbe3991eaee4", "source_rows4_valid": "d116dbd5b1519658", "source_rows4_test": "3c25b74dbac6c5ae", "algo": "sha256[:16]"}, "summary": "730 library pairs (19 types), 900 on-topic human replies, 800 curated rows (x10); every target passes check_reply(label=), at most 20 words"},
     "evaluation": {"eval60": {"n": 60, "pass_all": 40, "pass_harsh": 18, "pass_other": 22, "of_harsh": 30, "of_other": 30, "check": "check_reply(label=) at the current checks"}, "chain_sims": "4 simulated calls, GPU free: Samvaad wrote 14 of 36 asked turns; 20 of 22 refusals were missing_pending_question; own latency p50 625 ms, max 1.4 s"},
     "latency": {"full_p50_ms": 625, "note": "chain sims, GPU free"},
     "summary": "approved replies in the prompt (retrieval-augmented); did not learn to end with the pending question"},
    {"version": "0.4.0", "status": "candidate", "adapter": "samvad-writer-qwen3-1.7b-0.4.0-it400", "checkpoint": 400, "prompt_form": "0.4: 0.3 + call memory + the pending question in the user message (SAMVAD_WRITER_PROMPT=0.4)",
     "data": {"rows_dir": "data/qwen3-1.7b-6 (rows6)", "train_rows": 1261, "valid_rows": 14, "hashes": {"train": "68c5e8cc821c2abf", "valid": "36a7f15d20fab179", "source_rows6_train": "3a7c2f927a10c980", "source_rows6_valid": "bdc3e81f66b228cd", "eval60_nopend": "42fc486146bc6bf7", "eval60_pend": "0cf295e58ad35584", "eval100": "ae4c6b2c5c4ecf64", "algo": "sha256[:16]"}, "builder": "build6.py", "prompt_reference": "prompt04.py", "scorer": "score04.py", "summary": "0.3.0 recipe with the call memory block and the pending question appended word for word to every non-calm target"},
     "evaluation": {"eval60": {"n": 60, "pass_all": 54, "pass_harsh": 26, "pass_other": 28, "of_harsh": 30, "of_other": 30, "check": "check_reply(label=), no pending question in the prompt"},
                    "eval60_pending": {"n": 60, "live_ok": 52, "exact_pending": 51, "of_pending": 57, "note": "with the pending question; exact = the reply ends with it word for word"},
                    "eval100": {"n": 100, "live_ok": 90, "pass_harsh": 33, "of_harsh": 35, "checks_pass": 94, "pending_rows": 95, "exact": 90, "missing": 1, "other_question": 4, "val_loss": 0.110,
                                "checkpoints": {"it200": {"checks": 75, "harsh": 32, "val_loss": 0.138, "eval60": 48}, "it400": {"checks": 94, "harsh": 33, "val_loss": 0.110, "eval60": 54}, "it600": {"checks": 86, "harsh": 35, "val_loss": 0.092, "eval60": 55}}, "picked": "it400 (best checks and live-ok)"},
                    "sarvam_eval60": {"pass_all": 45, "pass_harsh": 20, "pass_other": 25, "check": "the same current checks, opener cut applied"}},
     "latency": {"full_p50_ms": 1600, "full_p95_ms": 2320, "streamed_p50_ms": 1030, "streamed_p95_ms": 1240, "note": "idle GPU, 30 harsh moments, max_tokens 60 (live); streamed = stop at the pending question. At max_tokens 120: full p50 1970 / p95 3020 ms, streamed p50 960 / p95 1210 ms"},
     "summary": "call memory and the pending question in the prompt; beats the Sarvam writer on eval60 (harsh 26/30 vs 20/30, other 28 vs 25); needs the streamed stop to fit the 1.5 s timeout"},
    {'version': '0.4.1',
     'status': 'candidate',
     'adapter': 'samvad-writer-qwen3-1.7b-0.4.1-it600',
     'checkpoint': 600,
     'prompt_form': '0.4 (call memory + the pending question), facts of the d1a24ec fact sheet (7 approved facts); also scored with the a4bf18d sheet '
                    '(+4 company facts, trust change)',
     'data': {'rows_dir': 'data/qwen3-1.7b-7 (rows7)',
              'train_rows': 1387,
              'valid_rows': 14,
              'summary': '0.4.0 recipe + 126 company Q&A rows (21 verified answers; figure answers dropped: 7, 12-14, 20, 50); subsidy figures excluded '
                         'from retrieval',
              'train_sha256': '8cf426e6ff3ccf2c40c9aff930eae6eb4b415012a0821aa6d89a96fd521619de',
              'adapter_sha256': '949bcbedf2de36f1911bd3b4e31b762f93696e66507a0239e51f4a6a02d1159a',
              'note': "eval100 and valid share customer texts with train (inherited from 0.4.0); the clean rows8 sets below do not; the 10 'held' "
                      'company answers WERE in this train set'},
     'evaluation': {'eval60': {'n': 60,
                               'pass_all': 59,
                               'pass_harsh': 30,
                               'pass_other': 29,
                               'of_harsh': 30,
                               'of_other': 30,
                               'check': 'check_reply(label=), no pending question, rows8 clean set'},
                    'eval60_pending': {'n': 60, 'checks_pass': 58, 'live_ok': 54, 'exact_pending': 51, 'of_pending': 57},
                    'eval100_clean': {'n': 100, 'checks_pass': 95, 'live_ok': 94, 'pass_harsh': 35, 'of_harsh': 35},
                    'evalco_paraphrase': {'n': 20, 'checks_pass': 18, 'live_ok': 18},
                    'company_held_10': {'n': 10, 'live_ok': 9, 'note': 'NOT unseen for this adapter'},
                    'own_sheet_original_run': {'eval60': 59,
                                               'eval60_pending_live_ok': 55,
                                               'eval100_live_ok': 95,
                                               'evalco': 19,
                                               'valid_loss': 0.098,
                                               'note': 'its own rows7 prompts; valid contaminated'}},
     'latency': {'full_p50_ms': 1360, 'full_p95_ms': 1820, 'note': 'eval60 no-pend, shared GPU, indicative'},
     'summary': '0.4.0 + the 7 approved company facts and verified company Q&A; best general-moment scores of the 0.4.x line on the clean sets (59/60, '
                'eval100 94/100)'},
    {'version': '0.4.2',
     'status': 'candidate',
     'adapter': 'samvad-writer-qwen3-1.7b-0.4.2-it400',
     'checkpoint': 400,
     'prompt_form': '0.4 (call memory + the pending question), facts of the a4bf18d fact sheet (7 approved facts + what_we_do, hq, coverage, '
                    'experience_centre; trust may use what_we_do and hq)',
     'data': {'rows_dir': 'data/qwen3-1.7b-8 (rows8)',
              'train_rows': 1333,
              'valid_rows': 14,
              'summary': '0.4.1 data with eval100/valid/eval60 customer texts and targets removed from train (83 rows), 10 company answers held out, 26 '
                         'company answers in train (company Hinglish cap 0.5)',
              'train_sha256': '4d6850261f655f42817be9fef7bb26276959dd0053c228ff51e9b98bb7c5346c',
              'adapter_sha256': 'ad7767f170c3277a6ea4329cee3beb4a0ddf539c366734e406fe4f378f6b637d',
              'note': 'zero customer-text/target overlap with eval60, eval100c, valid, evalco, held'},
     'evaluation': {'eval60': {'n': 60,
                               'pass_all': 55,
                               'pass_harsh': 28,
                               'pass_other': 27,
                               'of_harsh': 30,
                               'of_other': 30,
                               'check': 'check_reply(label=), no pending question, rows8 clean set'},
                    'eval60_pending': {'n': 60, 'checks_pass': 58, 'live_ok': 57, 'exact_pending': 50, 'of_pending': 57},
                    'eval100_clean': {'n': 100, 'checks_pass': 94, 'live_ok': 94, 'pass_harsh': 33, 'of_harsh': 35},
                    'evalco_paraphrase': {'n': 20, 'checks_pass': 19, 'live_ok': 19},
                    'company_held_10': {'n': 10, 'live_ok': 9, 'note': 'answers never in train'},
                    'valid_loss_clean': {'it200': 0.761, 'it400': 0.93, 'it600': 1.09, 'note': 'overfits after about it200-400'}},
     'latency': {'full_p50_ms': 1400, 'full_p95_ms': 1910, 'note': 'eval60 no-pend, shared GPU, indicative'},
     'summary': 'clean-data run: 9/10 unseen company questions (0.4.0: 5/10); weaker than 0.4.1 it600 on no-pend (55 vs 59); live calls decide between '
                'the two'},
]


def record_of(h: dict, created_at: str | None = None) -> dict:
    adapter = h["adapter"]
    return {"family": FAMILY, "version": h["version"], "kind": "release", "created_at": created_at or datetime.now(timezone.utc).isoformat(timespec="seconds"), "aliases": [],
            "base_model": BASE_MODEL, "adapter": {"name": adapter, "path": f"{HOST_DIR}/adapters/{adapter}", "checkpoint": h["checkpoint"], "lora": LORA, "hosted": HOSTED},
            "prompt_form": h["prompt_form"], "decode": DECODE, "data": h["data"], "evaluation": h["evaluation"], "latency": h["latency"],
            "lifecycle": {"status": h["status"], "note": "history: registered after the fact" if h["status"] == "deprecated" else "registered with its evaluation; not yet validated live",
                          "since": datetime.now(timezone.utc).isoformat(timespec="seconds")},
            "changelog": {"summary": h["summary"], "metrics": {}, "parent": None}, "files": {}}


def register_all(directory: Path, conn=None) -> list[str]:
    """Register the known writers. Refused on the shared registry outside the pod (it records releases)."""
    registry.require_pod(conn, "register reply-writer releases")
    existing, _ = registry.runs(directory, conn, FAMILY)
    done = []
    for h in HISTORY:
        if h["version"] in existing:
            continue  # (never overwrites: a status or score changed since is kept)
        registry.register(record_of(h), directory, conn)
        done.append(h["version"])
    return done


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="voice_agent.train.writer_record")
    ap.add_argument("cmd", choices=["register"])
    ap.add_argument("--dir", type=Path)
    args = ap.parse_args(argv)
    conn = registry.get_conn()
    try:
        print("registered:", register_all(args.dir or registry.models_dir(), conn))
    finally:
        if conn is not None:
            conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
