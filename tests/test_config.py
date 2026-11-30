from pathlib import Path

import pytest

from voice_agent.config import load_settings

ENV_VARS = [
    "STT_VAD_THRESHOLD", "STT_MIN_SPEECH_MS", "BACKCHANNEL", "BARGE_IN", "CONVERSATION_MODE",
    "SARVAM_API_KEY", "INPUT_DEVICE", "OUTPUT_DEVICE", "MODE", "TTS_SPEAKER",
    "VOICE_ID", "AGENT_NAME", "STT_SILENCE_MS", "RECORDING_CAP_INR", "NATURAL_MODE", "NO_INPUT_TIMEOUT_S", "DATA_DIR", "PORT",
]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    for v in ENV_VARS:
        monkeypatch.delenv(v, raising=False)
    monkeypatch.chdir(tmp_path)
    # load_dotenv() looks next to the module, not at the cwd, so a real repo .env would leak in
    monkeypatch.setattr("voice_agent.config.load_dotenv", lambda *a, **k: False)


def test_load_settings_defaults_and_missing_key(monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "x")
    s = load_settings()
    assert s.sarvam_api_key == "x"
    assert s.input_device is None and s.output_device is None
    assert s.mode == "browser"
    assert s.tts_speaker == "ritu_hi_customer_warm"
    assert s.voice_id is None
    assert s.agent_name == "Pari"
    assert s.stt_silence_ms == 500
    assert s.no_input_timeout_s == 8.0
    assert s.data_dir == Path("data")
    assert s.port == 8765

    monkeypatch.delenv("SARVAM_API_KEY")
    with pytest.raises(RuntimeError, match="SARVAM_API_KEY"):
        load_settings()


@pytest.mark.parametrize("mode", ["browser", "bridge", "local"])
def test_mode_accepted(monkeypatch, mode):
    monkeypatch.setenv("SARVAM_API_KEY", "x")
    monkeypatch.setenv("MODE", mode)
    assert load_settings().mode == mode


def test_mode_invalid_raises(monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "x")
    monkeypatch.setenv("MODE", "sip")
    with pytest.raises(RuntimeError, match="MODE"):
        load_settings()


def test_stt_vad_settings_defaults_and_parse(monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "x")
    s = load_settings()
    assert s.stt_vad_threshold == 0.6 and s.stt_min_speech_ms == 250
    monkeypatch.setenv("STT_VAD_THRESHOLD", "0.8")
    monkeypatch.setenv("STT_MIN_SPEECH_MS", "400")
    s = load_settings()
    assert s.stt_vad_threshold == 0.8 and s.stt_min_speech_ms == 400


def test_backchannel_defaults_off_and_validates(monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "x")
    monkeypatch.delenv("BACKCHANNEL", raising=False)
    assert load_settings().backchannel == "off"
    monkeypatch.setenv("BACKCHANNEL", "on")
    assert load_settings().backchannel == "on"
    monkeypatch.setenv("BACKCHANNEL", "sometimes")
    with pytest.raises(RuntimeError, match="BACKCHANNEL"):
        load_settings()


def test_conversation_mode_defaults_to_script_and_validates(monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "x")
    monkeypatch.delenv("CONVERSATION_MODE", raising=False)
    assert load_settings().conversation_mode == "script"
    monkeypatch.setenv("NATURAL_MODE", "on")
    monkeypatch.setenv("CONVERSATION_MODE", "natural")
    assert load_settings().conversation_mode == "natural"
    monkeypatch.setenv("CONVERSATION_MODE", "Script")
    assert load_settings().conversation_mode == "script"
    monkeypatch.setenv("CONVERSATION_MODE", "freestyle")
    with pytest.raises(RuntimeError, match="CONVERSATION_MODE"):
        load_settings()


def test_barge_in_is_normal_unless_smart_is_asked_for(monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "x")
    assert load_settings().barge_in == "normal"
    monkeypatch.setenv("BARGE_IN", "smart")
    assert load_settings().barge_in == "smart"
    monkeypatch.setenv("BARGE_IN", "wild")
    with pytest.raises(RuntimeError, match="BARGE_IN"):
        load_settings()


def test_the_recording_cap_defaults_to_30_rupees(monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "x")
    assert load_settings().recording_cap_inr == 30.0
    monkeypatch.setenv("RECORDING_CAP_INR", "12.5")
    assert load_settings().recording_cap_inr == 12.5


def test_natural_mode_is_off_unless_asked_for_and_a_natural_default_falls_back_to_script(monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "x")
    monkeypatch.delenv("NATURAL_MODE", raising=False)
    assert load_settings().natural_mode is False
    monkeypatch.setenv("CONVERSATION_MODE", "natural")
    assert load_settings().conversation_mode == "script"  # off: no call runs the responder by accident
    monkeypatch.setenv("NATURAL_MODE", "on")
    s = load_settings()
    assert s.natural_mode is True and s.conversation_mode == "natural"
