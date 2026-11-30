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
