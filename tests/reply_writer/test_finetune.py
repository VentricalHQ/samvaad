import json
import signal
import sys
import time

from voice_agent.reply_writer import ft_prepare, ft_render, ft_supervise


def row(i, kind, gender="female"):
    return {"id": f"c{i}:{gender[0]}", "kind": kind, "label": "price" if kind == "objection" else "bill", "persona_gender": gender, "target": "जी समझ सकती हूँ, visit में expert बता देंगे।",
            "context": [{"role": "customer", "text": "बहुत महँगा है"}], "call_id": f"c{i}"}


def test_selection_repeats_objections_and_questions_and_caps_the_ordinary_moments():
    rows = [row(i, "objection") for i in range(10)] + [row(i, "question") for i in range(10, 20)] + [row(i, "answer") for i in range(20, 120)] + [row(i, "other") for i in range(120, 220)]
    out = ft_prepare.select(rows, max_answer=30, max_other=10)
    kinds = [r["kind"] for r in out]
    assert kinds.count("objection") == 10 * 4 and kinds.count("question") == 10 * 3 and kinds.count("answer") == 30 and kinds.count("other") == 10
    assert ft_prepare.select(rows, 0, 30, 10) == ft_prepare.select(rows, 0, 30, 10)  # the same seed, the same rows


def test_prepare_writes_chat_rows_in_the_inference_format_with_curated_repeated(tmp_path):
    data = tmp_path / "rw"
    data.mkdir()
    for name, rows in (("train", [row(1, "objection"), row(2, "answer", "male")]), ("val", [row(3, "question")])):
        (data / f"{name}.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    (data / "curated.jsonl").write_text(json.dumps({"label": "annoyance", "customer": "बार बार फोन क्यों करते हो", "reply": "जी, माफ़ कीजिए, मैं आपका ज़्यादा समय नहीं लूँगी।"}, ensure_ascii=False), encoding="utf-8")
    report = ft_prepare.prepare(data, tmp_path / "ft", curated_repeat=5)
    rows = [json.loads(l) for l in open(tmp_path / "ft" / "rows_train.jsonl", encoding="utf-8")]
    assert report["curated_rows"] == 2 and len([r for r in rows if r["id"].startswith("curated")]) == 10  # both genders, five times each
    for r in rows:
        assert [m["role"] for m in r["messages"]] == ["system", "user", "assistant"] and "Never state a price" not in r["messages"][0]["content"]
    male = next(r for r in rows if r["id"].startswith("curated") and r["id"].endswith(":m"))
    assert "Rohit, a man" in male["messages"][0]["content"] and "लूँगा" in male["messages"][2]["content"]  # the curated reply, in the male grammar


def test_the_prompt_is_rendered_with_the_generation_prompt_and_the_reply_plus_end_token():
    class Tok:
        eos_token = "<|im_end|>"

        def apply_chat_template(self, messages, tokenize, add_generation_prompt, enable_thinking):
            assert not tokenize and add_generation_prompt and enable_thinking is False
            return "".join(f"<{m['role']}>{m['content']}" for m in messages) + "<assistant>"

    r = ft_render.render(Tok(), [{"role": "system", "content": "S"}, {"role": "user", "content": "U"}, {"role": "assistant", "content": "जी"}])
    assert r == {"prompt": "<system>S<user>U<assistant>", "completion": "जी<|im_end|>"}


def test_the_supervisor_pauses_the_training_while_a_call_is_active_and_resumes_after(tmp_path):
    states = iter([False, True, True, False, False])
    log = []
    code = ft_supervise.supervise([sys.executable, "-c", "import time; time.sleep(1.2)"], "x", poll_s=0.15, active=lambda url: next(states, False), nice=False, log=log.append, sleep=time.sleep)
    assert code == 0 and "paused: a call is active" in log and "resumed" in log and log.index("resumed") > log.index("paused: a call is active")


def test_an_unreadable_health_page_counts_as_a_call():
    assert ft_supervise.call_active("http://127.0.0.1:1/nothing", timeout=0.2) is None
