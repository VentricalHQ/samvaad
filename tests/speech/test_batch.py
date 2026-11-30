"""Batch speech-to-text with diarization for an uploaded recording. The Sarvam client is a fake."""
import json
import wave
from types import SimpleNamespace

import pytest

from voice_agent.speech import batch


class FakeJob:
    def __init__(self, output, state="completed", fail=False):
        self.output, self.state, self.fail, self.calls = output, state, fail, []

    def upload_files(self, paths):
        self.calls.append(("upload", [p for p in paths]))
        return True

    def start(self):
        self.calls.append(("start",))

    def wait_until_complete(self, poll_interval=5, timeout=600):
        self.calls.append(("wait", poll_interval, timeout))
        return SimpleNamespace(job_state=self.state)

    def get_file_results(self):
        if self.fail:
            return {"successful": [], "failed": [{"file_name": "x", "error_message": "bad audio"}]}
        return {"successful": [{"file_name": "x"}], "failed": []}

    def download_outputs(self, output_dir):
        import os

        name = os.path.basename(self.calls[0][1][0])
        with open(os.path.join(output_dir, name + ".json"), "w", encoding="utf-8") as f:
            json.dump(self.output, f)
        return True


class FakeClient:
    def __init__(self, job):
        self.job, self.kwargs = job, None
        self.speech_to_text_job = SimpleNamespace(create_job=self._create)

    def _create(self, **kwargs):
        self.kwargs = kwargs
        return self.job


OUTPUT = {"diarized_transcript": {"entries": [
    {"transcript": "ji batayiye", "start_time_seconds": 5.0, "end_time_seconds": 6.0, "speaker_id": "1"},
    {"transcript": "Namaste, SolarSquare se bol raha hoon", "start_time_seconds": 0.0, "end_time_seconds": 4.0, "speaker_id": "0"},
    {"transcript": "  ", "start_time_seconds": 7.0, "end_time_seconds": 7.5, "speaker_id": "1"},
]}}


def test_segments_are_sorted_and_empty_ones_dropped():
    segs = batch.parse_output(OUTPUT)
    assert segs == [{"speaker": "0", "start_s": 0.0, "end_s": 4.0, "text": "Namaste, SolarSquare se bol raha hoon"},
                    {"speaker": "1", "start_s": 5.0, "end_s": 6.0, "text": "ji batayiye"}]


def test_parse_output_tolerates_junk():
    assert batch.parse_output({}) == []
    assert batch.parse_output({"diarized_transcript": None}) == []
    assert batch.parse_output({"diarized_transcript": {"entries": [{"transcript": "x"}]}}) == []


def test_transcribe_runs_the_job_with_diarization(tmp_path):
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"x")
    job = FakeJob(OUTPUT)
    client = FakeClient(job)
    segs = batch.transcribe(audio, client=client, poll_s=0)
    assert [c[0] for c in job.calls] == ["upload", "start", "wait"]
    assert client.kwargs["with_diarization"] is True and client.kwargs["num_speakers"] == 2
    assert client.kwargs["with_timestamps"] is True and client.kwargs["language_code"] == "hi-IN"
    assert client.kwargs["mode"] == "codemix" and client.kwargs["input_audio_codec"] == "mp3"
    assert len(segs) == 2


def test_m4a_uses_the_m4a_codec(tmp_path):
    audio = tmp_path / "call.m4a"
    audio.write_bytes(b"x")
    client = FakeClient(FakeJob(OUTPUT))
    batch.transcribe(audio, client=client, poll_s=0)
    assert client.kwargs["input_audio_codec"] == "x-m4a"


def test_failed_job_raises(tmp_path):
    audio = tmp_path / "call.wav"
    audio.write_bytes(b"x")
    with pytest.raises(batch.BatchError, match="failed"):
        batch.transcribe(audio, client=FakeClient(FakeJob(OUTPUT, state="failed")), poll_s=0)


def test_failed_file_raises_with_the_reason(tmp_path):
    audio = tmp_path / "call.wav"
    audio.write_bytes(b"x")
    with pytest.raises(batch.BatchError, match="bad audio"):
        batch.transcribe(audio, client=FakeClient(FakeJob(OUTPUT, fail=True)), poll_s=0)


def test_unsupported_extension():
    with pytest.raises(batch.BatchError, match="unsupported"):
        batch.codec_for("call.txt")


def test_duration_of_a_wav(tmp_path):
    path = tmp_path / "a.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000)
        w.writeframes(b"\x00\x00" * 8000 * 3)
    assert batch.audio_duration_s(path) == pytest.approx(3.0, abs=0.01)


def test_duration_of_unreadable_audio_raises(tmp_path):
    path = tmp_path / "a.mp3"
    path.write_bytes(b"not audio")
    with pytest.raises(batch.BatchError, match="read"):
        batch.audio_duration_s(path)


def test_estimate_is_per_minute_plus_analysis():
    assert batch.stt_cost_inr(60) == pytest.approx(0.59)
    assert batch.estimate_inr(120) == pytest.approx(2 * 0.59 + batch.ANALYSIS_INR)


def test_transcribe_end_to_end_on_a_real_sarvam_output_file(tmp_path):
    """download_outputs -> temp dir -> parse, against the JSON a real diarized job returned (synthetic two-voice clip, ids redacted)."""
    from pathlib import Path

    real = json.loads((Path(__file__).parent / "fixtures" / "batch_output.json").read_text(encoding="utf-8"))
    audio = tmp_path / "clip.wav"
    audio.write_bytes(b"x")
    segs = batch.transcribe(audio, client=FakeClient(FakeJob(real)), poll_s=0)
    assert len(segs) == 14 and {s["speaker"] for s in segs} == {"0", "1"}
    assert [s["start_s"] for s in segs] == sorted(s["start_s"] for s in segs)
    assert segs[0]["speaker"] == "0" and segs[1]["text"].startswith("हाँ बोलिए")
