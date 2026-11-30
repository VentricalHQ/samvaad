import asyncio
import wave
from types import SimpleNamespace

import numpy as np

from voice_agent.evals import sarvam_runner as sr


def write_wav(path, seconds=1.0, rate=8000, channels=2):
    t = np.arange(int(seconds * rate)) / rate
    left = (np.sin(2 * np.pi * 440 * t) * 8000).astype(np.int16)
    data = np.stack([left, np.zeros_like(left)], axis=1) if channels == 2 else left
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(data.tobytes())


class FakeStt:
    def __init__(self, transcript="नमस्ते"):
        self.calls, self.transcript = [], transcript

    async def transcribe(self, **kw):
        self.calls.append(kw)
        return SimpleNamespace(transcript=self.transcript)


class FakeClient:
    def __init__(self, transcript="नमस्ते"):
        self.speech_to_text = FakeStt(transcript)


def test_a_turn_is_resampled_to_16k_mono_pcm16(tmp_path):
    write_wav(tmp_path / "a.wav", seconds=1.0, rate=8000)
    pcm = sr.load_turn({"wav": str(tmp_path / "a.wav")})
    assert len(pcm) == 16000 * 2  # one second at 16 kHz, 2 bytes a sample


def test_start_and_end_cut_the_turn_out_of_a_longer_recording(tmp_path):
    write_wav(tmp_path / "a.wav", seconds=4.0, rate=16000)
    pcm = sr.load_turn({"wav": str(tmp_path / "a.wav"), "start": 1.0, "end": 3.0})
    assert len(pcm) == 2 * 16000 * 2


def test_each_turn_goes_through_the_agents_own_sarvam_call_and_comes_back_in_the_results_format(tmp_path):
    write_wav(tmp_path / "a.wav", seconds=1.0)
    client = FakeClient("मेरा बिल 3000 है")
    rows = asyncio.run(sr.run([{"id": "t1", "wav": str(tmp_path / "a.wav")}], SimpleNamespace(sarvam_api_key="unused"), client=client))
    assert rows[0]["id"] == "t1" and rows[0]["text"] == "मेरा बिल 3000 है" and rows[0]["engine"] == "sarvam" and rows[0]["audio_s"] == 1.0 and rows[0]["ms"] >= 0
    call = client.speech_to_text.calls[0]
    assert call["mode"] == "codemix" and call["language_code"] == "hi-IN" and call["file"][2] == "audio/wav"


def test_an_empty_transcript_is_written_as_empty_text_not_dropped(tmp_path):
    write_wav(tmp_path / "a.wav")
    rows = asyncio.run(sr.run([{"id": "t1", "wav": str(tmp_path / "a.wav")}], SimpleNamespace(sarvam_api_key="unused"), client=FakeClient("")))
    assert rows[0]["text"] == ""  # the scoreboard counts it as a miss: a skipped turn would be an error there


def test_a_run_over_the_cap_is_refused_before_any_request(tmp_path):
    import pytest

    write_wav(tmp_path / "a.wav", seconds=60.0, rate=8000)  # one minute: about Rs 0.59
    client = FakeClient()
    rows = [{"id": "t1", "wav": str(tmp_path / "a.wav")}]
    with pytest.raises(sr.OverBudget, match="nothing was sent"):
        asyncio.run(sr.run(rows, SimpleNamespace(sarvam_api_key="unused"), client=client, max_inr=0.5))
    assert client.speech_to_text.calls == []
    assert len(asyncio.run(sr.run(rows, SimpleNamespace(sarvam_api_key="unused"), client=client, max_inr=1.0))) == 1


def test_the_estimate_counts_minutes_of_audio_at_the_rate():
    minutes, inr = sr.estimate([b"\0\0" * 16000 * 30] * 2)  # two 30-second turns
    assert minutes == 1.0 and round(inr, 2) == 0.59


def test_dry_run_needs_no_key_and_sends_nothing(tmp_path, capsys):
    write_wav(tmp_path / "a.wav", seconds=30.0)
    m = tmp_path / "m.jsonl"
    m.write_text('{"id": "t1", "wav": "%s"}\n' % (tmp_path / "a.wav"))
    assert sr.main(["--manifest", str(m), "--dry-run"]) == 0
    assert "nothing sent" in capsys.readouterr().out


def test_a_real_run_without_a_cap_is_refused(tmp_path):
    import pytest

    write_wav(tmp_path / "a.wav")
    m = tmp_path / "m.jsonl"
    m.write_text('{"id": "t1", "wav": "%s"}\n' % (tmp_path / "a.wav"))
    with pytest.raises(SystemExit, match="--max-inr is required"):
        sr.main(["--manifest", str(m), "--out", str(tmp_path / "o.jsonl")])
