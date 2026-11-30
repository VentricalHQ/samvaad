"""Batch speech-to-text WITH speaker diarization for an uploaded recording (a human tele-caller's call).

Sarvam's batch job API: create_job -> upload_files -> start -> wait_until_complete -> download_outputs. It is blocking, so
callers run it off the event loop. Output segments are [{speaker, start_s, end_s, text}] in time order.
"""
import json
import logging
import tempfile
from pathlib import Path

log = logging.getLogger(__name__)

STT_MODEL = "saaras:v4"
STT_INR_PER_MIN = 0.59  # Sarvam batch STT with diarization
ANALYSIS_INR = 0.1      # the roles and analysis chat calls (rough)
MAX_DURATION_S = 20 * 60
MAX_BYTES = 50 * 1024 * 1024
POLL_S = 5
TIMEOUT_S = 900

# file extension -> the SDK's input_audio_codec (Sarvam reads these natively: no ffmpeg needed)
CODECS = {".mp3": "mp3", ".wav": "wav", ".m4a": "x-m4a"}


class BatchError(RuntimeError):
    """The recording could not be read or transcribed."""


def codec_for(path) -> str:
    try:
        return CODECS[Path(path).suffix.lower()]
    except KeyError:
        raise BatchError(f"unsupported audio format {Path(path).suffix!r}: use mp3, wav or m4a") from None


def audio_duration_s(path) -> float:
    try:
        import mutagen

        info = mutagen.File(str(path))
        return float(info.info.length)
    except Exception as exc:
        raise BatchError(f"could not read the audio: {type(exc).__name__}") from exc


def stt_cost_inr(duration_s: float) -> float:
    return duration_s / 60 * STT_INR_PER_MIN


def estimate_inr(duration_s: float) -> float:
    """Transcription plus the analysis chat."""
    return stt_cost_inr(duration_s) + ANALYSIS_INR


def parse_output(data) -> list[dict]:
    """The job's output JSON as time-ordered segments. Entries without text, times or a speaker are dropped."""
    block = data.get("diarized_transcript") if isinstance(data, dict) else None
    entries = block.get("entries") if isinstance(block, dict) else None
    segments = []
    for e in entries if isinstance(entries, list) else []:
        try:
            text = " ".join(str(e["transcript"]).split())
            if text:
                segments.append({"speaker": str(e["speaker_id"]), "start_s": float(e["start_time_seconds"]),
                                 "end_s": float(e["end_time_seconds"]), "text": text})
        except (KeyError, TypeError, ValueError):
            continue
    return sorted(segments, key=lambda s: s["start_s"])


def transcribe(path, settings=None, client=None, *, language="hi-IN", num_speakers=2, poll_s=POLL_S, timeout_s=TIMEOUT_S) -> list[dict]:
    """Diarized segments for the recording at `path`. Raises BatchError. `client` is a SarvamAI (injectable for tests)."""
    path = Path(path)
    codec = codec_for(path)
    if client is None:
        from sarvamai import SarvamAI

        client = SarvamAI(api_subscription_key=settings.sarvam_api_key)
    try:
        job = client.speech_to_text_job.create_job(
            model=STT_MODEL, mode="codemix", language_code=language, with_diarization=True, with_timestamps=True,
            num_speakers=num_speakers, input_audio_codec=codec)
        job.upload_files([str(path)])
        job.start()
        status = job.wait_until_complete(poll_interval=poll_s, timeout=timeout_s)
        if status.job_state.lower() != "completed":
            raise BatchError("the transcription job failed")
        failed = job.get_file_results()["failed"]
        if failed:
            raise BatchError(f"the transcription job failed: {failed[0].get('error_message') or 'unknown error'}")
        with tempfile.TemporaryDirectory() as out:
            job.download_outputs(out)
            files = list(Path(out).glob("*.json"))
            if not files:
                raise BatchError("the transcription job returned no output")
            return parse_output(json.loads(files[0].read_text(encoding="utf-8")))
    except BatchError:
        raise
    except Exception as exc:  # network, SDK or timeout: one error type for the job runner
        raise BatchError(f"transcription failed: {type(exc).__name__}: {exc}"[:200]) from exc
