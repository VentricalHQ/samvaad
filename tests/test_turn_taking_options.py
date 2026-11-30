import pytest

from voice_agent.call_options import CallOptions
from voice_agent.config import Settings, load_settings
from voice_agent.turn_taking import SILENCE_CHOICES, call_settings, options_provider


def test_the_silence_selector_lists_500_and_400_with_500_as_default():
    provider, check = options_provider(Settings(sarvam_api_key="x"))
    assert provider() == {"stt_silence_options": [{"ms": 500, "is_default": True}, {"ms": 400, "is_default": False}], "default_stt_silence_ms": 500}
    assert SILENCE_CHOICES == (500, 400)


def test_the_default_follows_the_configured_value_and_a_bad_choice_is_refused():
    provider, check = options_provider(Settings(sarvam_api_key="x", stt_silence_ms=400))
    assert provider()["default_stt_silence_ms"] == 400
    assert check({}) is None and check({"stt_silence_ms": 400}) is None and check({"stt_silence_ms": 500}) is None
    assert "stt_silence_ms" in check({"stt_silence_ms": 50})


def test_the_selector_joins_the_shared_call_options():
    options = CallOptions()
    options.add(*options_provider(Settings(sarvam_api_key="x")))
    assert options.as_dict()["default_stt_silence_ms"] == 500
    assert options.problem({"stt_silence_ms": 123}) is not None and options.problem({"stt_silence_ms": 400}) is None


def test_a_call_gets_its_own_copy_of_the_settings():
    base = Settings(sarvam_api_key="x")
    mine = call_settings(base, 400)
    assert mine.stt_silence_ms == 400 and base.stt_silence_ms == 500  # nothing else on the machine changes
    assert call_settings(base, None) is base


def test_backchannel_accepts_sparse(monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "x")
    monkeypatch.setattr("voice_agent.config.load_dotenv", lambda *a, **k: False)
    monkeypatch.setenv("BACKCHANNEL", "sparse")
    assert load_settings().backchannel == "sparse"
    monkeypatch.setenv("BACKCHANNEL", "loud")
    with pytest.raises(RuntimeError, match="BACKCHANNEL"):
        load_settings()
