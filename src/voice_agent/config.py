import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv


@dataclass
class Settings:
    sarvam_api_key: str
    input_device: str | None = None
    output_device: str | None = None
    mode: Literal["browser", "bridge", "local"] = "browser"
    tts_speaker: str = "ritu_hi_customer_warm"
    voice_id: str | None = None
    tts_pace: float = 1.0  # the persona's voice (Bots tab): multiplies each tone's pace; a stock voice only
    tts_pitch: float = 0.0  # ... shifts each tone's pitch
    tts_temperature: float | None = None  # ... replaces each tone's temperature when set
    agent_name: str = "Pari"
    conversation_mode: Literal["script", "natural"] = "script"  # how the bot words its lines (per call: CallRecord.mode)
    backchannel: Literal["off", "on", "sparse"] = "off"  # short listening sounds ("hmm", "ji") while the customer talks
    barge_in: Literal["normal", "smart"] = "normal"  # smart: stop on the microphone level (~200 ms) and resume the line after a bare "haan ji"
    natural_mode: bool = False  # Natural mode (the responder words the lines) is retired: off unless NATURAL_MODE=on; code kept
    stt_silence_ms: int = 500
    recording_cap_inr: float = 30.0  # most a script version's automatic line recording may spend without a person approving it
    stt_vad_threshold: float | None = 0.6  # speech-detection sensitivity; None = Sarvam's default
    stt_min_speech_ms: int | None = 250  # ignore noise bursts shorter than this; None = Sarvam's default
    no_input_timeout_s: float = 8.0
    data_dir: Path = Path("data")
    port: int = 8765


def load_settings() -> Settings:
    load_dotenv()
    env = os.environ
    key = env.get("SARVAM_API_KEY")
    if not key:
        raise RuntimeError("SARVAM_API_KEY is not set (put it in .env)")
    mode = env.get("MODE") or "browser"
    if mode not in ("browser", "bridge", "local"):
        raise RuntimeError(f"MODE must be 'browser', 'bridge' or 'local', got {mode!r}")
    conversation_mode = (env.get("CONVERSATION_MODE") or "script").lower()
    if conversation_mode not in ("script", "natural"):
        raise RuntimeError(f"CONVERSATION_MODE must be 'script' or 'natural', got {conversation_mode!r}")
    natural_mode = (env.get("NATURAL_MODE") or "off").strip().lower() in ("on", "true", "1", "yes")
    if conversation_mode == "natural" and not natural_mode:
        conversation_mode = "script"  # a stale CONVERSATION_MODE=natural must not run the responder
    backchannel = (env.get("BACKCHANNEL") or "off").lower()
    if backchannel not in ("off", "on", "sparse"):
        raise RuntimeError(f"BACKCHANNEL must be 'off', 'on' or 'sparse', got {backchannel!r}")
    barge_in = (env.get("BARGE_IN") or "normal").lower()
    if barge_in not in ("normal", "smart"):
        raise RuntimeError(f"BARGE_IN must be 'normal' or 'smart', got {barge_in!r}")
    return Settings(
        sarvam_api_key=key,
        input_device=env.get("INPUT_DEVICE") or None,
        output_device=env.get("OUTPUT_DEVICE") or None,
        mode=mode,
        tts_speaker=env.get("TTS_SPEAKER") or "ritu_hi_customer_warm",
        voice_id=env.get("VOICE_ID") or None,
        agent_name=env.get("AGENT_NAME") or "Pari",
        conversation_mode=conversation_mode,
        backchannel=backchannel,
        natural_mode=natural_mode,
        barge_in=barge_in,
        stt_silence_ms=int(env.get("STT_SILENCE_MS") or 500),
        recording_cap_inr=float(env.get("RECORDING_CAP_INR") or 30.0),
        stt_vad_threshold=float(env.get("STT_VAD_THRESHOLD") or 0.6),
        stt_min_speech_ms=int(env.get("STT_MIN_SPEECH_MS") or 250),
        no_input_timeout_s=float(env.get("NO_INPUT_TIMEOUT_S") or 8.0),
        data_dir=Path(env.get("DATA_DIR") or "data"),
        port=int(env.get("PORT") or 8765),
    )
