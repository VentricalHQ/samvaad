import wave

import numpy as np
import pytest

from voice_agent import warm
from voice_agent.config import Settings
from voice_agent.speech.tts import Tts

DATA = {"faq": [{"id": "are_you_ai", "tone": "calm", "text": {"normal": ["मैं Pari हूँ।", "{name} जी"]}}],
        "lines": [{"id": "dnc_close", "tone": "warm", "text": {"normal": ["ठीक है, नहीं करेंगे।"]}},
                  {"id": "ask_bill", "tone": "warm", "text": {"normal": ["बिल कितना?"]}}]}
QUESTIONS = [{"id": "a", "answer": "पहला जवाब।"}, {"id": "b", "answer": "पहला जवाब।"}, {"id": "c", "answer": ""}]


class FakeClient:
    def __init__(self):
        self.calls = []
        self.text_to_speech = self

    def convert(self, **kw):
        import base64, io
        self.calls.append(kw["text"])
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000), w.writeframes(b"\x01\x00" * 240)
        return type("R", (), {"audios": [base64.b64encode(buf.getvalue()).decode()]})()


@pytest.fixture
def tts(tmp_path):
    return Tts(Settings(sarvam_api_key="x"), client=FakeClient(), cache_root=tmp_path / "cache")


def test_the_items_are_the_qa_answers_the_faq_lines_and_the_refusal_lines_without_placeholders_or_duplicates():
    items = warm.warm_items(DATA, QUESTIONS)
    assert items == [("calm", "पहला जवाब।"), ("calm", "मैं Pari हूँ।"), ("warm", "ठीक है, नहीं करेंगे।")]  # ask_bill is a recorded line, not warmed


def test_estimate_counts_only_what_is_not_cached_and_warming_spends_that(tts):
    items = warm.warm_items(DATA, QUESTIONS)
    est = warm.estimate(tts, items)
    assert est["to_make"] == 3 and est["chars"] == sum(len(t) for _, t in items) and est["inr"] == warm.rupees(est["chars"])
    done = warm.warm_cache(tts, items, cap_inr=10)
    assert done["made"] == 3 and done["chars"] == est["chars"] and len(tts.client.calls) == 3
    again = warm.warm_cache(tts, items, cap_inr=10)  # a second run costs nothing
    assert again["made"] == 0 and again["skipped"] == 3 and len(tts.client.calls) == 3


def test_a_run_over_the_cap_spends_nothing(tts):
    with pytest.raises(warm.OverCap):
        warm.warm_cache(tts, [("calm", "क" * 1000)] * 1 + [("calm", "ख" * 1000)], cap_inr=1.0)
    assert tts.client.calls == []


def test_a_failing_text_is_counted_and_does_not_stop_the_run(tts):
    real = tts.client.convert
    tts.client.convert = lambda **kw: (_ for _ in ()).throw(RuntimeError("boom")) if "पहला" in kw["text"] else real(**kw)
    done = warm.warm_cache(tts, warm.warm_items(DATA, QUESTIONS), cap_inr=10)
    assert done["failed"] == 1 and done["made"] == 2


def test_lines_are_recorded_with_keys_and_a_second_run_skips_them(tts, tmp_path):
    from voice_agent.lines import LineLibrary

    lib = LineLibrary.from_data({"lines": [{"id": "ask_bill", "tone": "warm", "text": {"normal": ["बिल कितना?", "बिल बताइए?"]}},
                                            {"id": "greet", "tone": "warm", "text": {"normal": ["नमस्ते {name} जी"]}}], "faq": []}, "v", tmp_path / "assets", agent_name="Pari")
    jobs = warm.line_jobs(lib, tmp_path / "assets", "v")
    assert len(jobs) == 2 and all("{" not in j["text"] for j in jobs)  # the personalised line is not recorded
    est = warm.estimate_lines(tts, jobs)
    assert est["paid"] == 2
    out = warm.record_lines(tts, jobs, cap_inr=5)
    assert out["written"] == 2 and out["chars"] == est["chars"]
    assert (tmp_path / "assets" / "v" / "ask_bill__normal__0.wav").exists() and (tmp_path / "assets" / "v" / "ask_bill__normal__0.wav.key").exists()
    assert warm.line_jobs(lib, tmp_path / "assets", "v") == []  # nothing left to record
    # a line edited after it was recorded is stale: it is a job again
    lib2 = LineLibrary.from_data({"lines": [{"id": "ask_bill", "tone": "warm", "text": {"normal": ["बिल कितना आता है?", "बिल बताइए?"]}}], "faq": []}, "v", tmp_path / "assets", agent_name="Pari")
    assert [j["text"] for j in warm.line_jobs(lib2, tmp_path / "assets", "v")] == ["बिल कितना आता है?"]


def test_text_already_in_the_disk_cache_costs_nothing_to_record(tts, tmp_path):
    from voice_agent.lines import LineLibrary

    tts.synth("बिल कितना?", "warm")  # warmed earlier
    lib = LineLibrary.from_data({"lines": [{"id": "ask_bill", "tone": "warm", "text": {"normal": ["बिल कितना?"]}}], "faq": []}, "v", tmp_path / "assets", agent_name="Pari")
    jobs = warm.line_jobs(lib, tmp_path / "assets", "v")
    assert warm.estimate_lines(tts, jobs)["inr"] == 0
    calls = len(tts.client.calls)
    assert warm.record_lines(tts, jobs, cap_inr=0)["written"] == 1 and len(tts.client.calls) == calls
