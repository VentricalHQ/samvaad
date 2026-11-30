"""Rohit's voice must not change tone, delivery or loudness during a call (TECH-90). Offline: a fake Sarvam client, no paid call."""
import base64
import io
import wave
from types import SimpleNamespace

import numpy as np
import pytest

from voice_agent.config import Settings
from voice_agent.speech import tts as tts_mod
from voice_agent.speech.tts import Tts, normalise_loudness

CLONE = "svc-rohit"


def wav_b64(samples: np.ndarray, rate: int = 24000) -> str:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(samples.astype(np.int16).tobytes())
    return base64.b64encode(buf.getvalue()).decode()


def speech(amp: int, n: int = 24000) -> np.ndarray:
    return (amp * np.sin(np.linspace(0, 400 * np.pi, n))).astype(np.int16)


class CloneClient:
    """Stands in for Sarvam: clone calls can fail a set number of times; every call is recorded."""

    def __init__(self, amp: int = 3000, fail_first: int = 0, voice_ok: bool = True):
        self.clone_calls, self.stock_calls, self.fail_first, self.voice_ok, self.gets = [], [], fail_first, voice_ok, 0
        self.b64 = wav_b64(speech(amp))
        self.voice_cloning = SimpleNamespace(convert=self._clone, get_voice=self._get)
        self.text_to_speech = SimpleNamespace(convert=self._stock)

    def _clone(self, **kw):
        self.clone_calls.append(kw)
        if len(self.clone_calls) <= self.fail_first:
            raise RuntimeError("503")
        return SimpleNamespace(audio_b64=self.b64, audio=None)

    def _stock(self, **kw):
        self.stock_calls.append(kw)
        return SimpleNamespace(audios=[self.b64])

    def _get(self, voice_id):
        self.gets += 1
        if not self.voice_ok:
            raise RuntimeError("404")
        return SimpleNamespace(data=SimpleNamespace(voice_id=voice_id))


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(tts_mod, "CLONE_BACKOFF_S", (0.0, 0.0))


def cloned(client, **kw):
    return Tts(Settings(sarvam_api_key="x", voice_id=CLONE, tts_speaker="shubh_hi_customer"), client=client, **kw)


# 1. one voice per call ------------------------------------------------------------------------------
def test_a_failed_clone_synth_is_retried_with_the_clone_never_the_stock_voice():
    client = CloneClient(fail_first=2)
    audio, _ = cloned(client).synth("नमस्ते जी")
    assert len(client.clone_calls) == 3 and client.stock_calls == [] and len(audio) > 0


def test_when_the_clone_keeps_failing_the_error_is_raised_not_the_stock_voice_used():
    client = CloneClient(fail_first=99)
    with pytest.raises(RuntimeError):
        cloned(client).synth("नमस्ते जी")
    assert client.stock_calls == [] and len(client.clone_calls) == tts_mod.CLONE_RETRIES


def test_clone_availability_is_checked_once_and_a_missing_voice_is_reported():
    ok, gone = CloneClient(), CloneClient(voice_ok=False)
    t_ok, t_gone = cloned(ok), cloned(gone)
    assert t_ok.clone_available() and t_ok.clone_available() and ok.gets == 1  # asked once per Tts (one call)
    assert not t_gone.clone_available()
    assert not Tts(Settings(sarvam_api_key="x"), client=ok).clone_available()  # a stock voice has no clone to check


def test_build_session_voice_choice_is_all_or_nothing():
    from voice_agent.speech.tts import choose_call_voice

    settings = Settings(sarvam_api_key="x", voice_id=CLONE, tts_speaker="shubh_hi_customer")
    got = choose_call_voice(settings, client=CloneClient())
    assert got.voice_id == CLONE and got.tts_speaker == "shubh_hi_customer"
    fell = choose_call_voice(settings, client=CloneClient(voice_ok=False))
    assert fell.voice_id is None and fell.tts_speaker == "shubh_hi_customer"  # the whole call is shubh
    stock = Settings(sarvam_api_key="x", tts_speaker="ritu_hi_customer_warm")
    assert choose_call_voice(stock, client=CloneClient(voice_ok=False)) is stock


# 2. one delivery ------------------------------------------------------------------------------------
def test_every_mood_and_tone_gets_the_same_clone_request_and_one_cache_entry():
    client = CloneClient()
    t = cloned(client)
    for tone in ("warm", "calm", "empathetic", "brisk", "enthusiastic"):
        t.synth("एक ही लाइन", tone)
    assert len(client.clone_calls) == 1  # the tone is not part of a clone's identity
    assert set(client.clone_calls[0]) == {"voice_id", "text", "language_code"}  # no pace, temperature or pitch
    t.synth("एक ही लाइन", "brisk", temperature=0.2)  # an audit resample may not change the delivery either
    assert set(client.clone_calls[-1]) == {"voice_id", "text", "language_code"}


def test_the_disk_cache_and_recorded_lines_do_not_depend_on_the_tone_for_a_clone(tmp_path):
    t = cloned(CloneClient(), cache_root=tmp_path)
    assert t._disk_path("warm", "x") == t._disk_path("calm", "x")
    stock = Tts(Settings(sarvam_api_key="x"), client=CloneClient(), cache_root=tmp_path)
    assert stock._disk_path("warm", "x") != stock._disk_path("calm", "x")  # a stock voice still has tones


def test_recorded_and_live_use_the_same_audio_for_a_clone(tmp_path):
    client = CloneClient()
    first = cloned(client, cache_root=tmp_path)
    recorded, _ = first.synth("वही लाइन", "calm")  # what the recording job writes
    second = cloned(client, cache_root=tmp_path)  # a later call, another Tts
    live, _ = second.synth("वही लाइन", "brisk")
    assert np.array_equal(recorded, live) and len(client.clone_calls) == 1


# 3. one loudness ------------------------------------------------------------------------------------
def rms_db(x: np.ndarray) -> float:
    return 20 * np.log10(np.sqrt(np.mean((x.astype(np.float64) / 32768) ** 2)))


def test_clone_audio_is_brought_to_one_level_quiet_and_loud_alike():
    quiet = cloned(CloneClient(amp=800)).synth("a")[0]
    loud = cloned(CloneClient(amp=12000)).synth("b")[0]
    assert abs(rms_db(quiet) - rms_db(loud)) < 1.5
    assert max(np.abs(quiet)) <= 0.96 * 32768 and max(np.abs(loud)) <= 0.96 * 32768


def test_a_stock_voice_is_left_as_it_comes():
    client = CloneClient(amp=800)
    audio, _ = Tts(Settings(sarvam_api_key="x"), client=client).synth("a")
    assert np.array_equal(audio, speech(800))


def test_normalise_loudness_never_clips_and_leaves_silence_alone():
    spiky = np.concatenate([speech(500), np.array([32000], dtype=np.int16)])
    out = normalise_loudness(spiky)
    assert np.abs(out).max() <= 0.95 * 32768 + 1
    assert np.array_equal(normalise_loudness(np.zeros(100, dtype=np.int16)), np.zeros(100, dtype=np.int16))
    assert out.dtype == np.int16


# 4. the recording job ------------------------------------------------------------------------------
@pytest.fixture
def personas(tmp_path, monkeypatch):
    d = tmp_path / "personas"
    d.mkdir()
    (d / "pari.yaml").write_text("id: pari\nname: Pari\ngender: female\ntts_speaker: ritu_hi_customer_warm\n", encoding="utf-8")
    (d / "rohit.yaml").write_text(f"id: rohit\nname: Rohit\ngender: male\ntts_speaker: shubh_hi_customer\nvoice_id: {CLONE}\n", encoding="utf-8")
    monkeypatch.setattr("voice_agent.personas.personas_dir", lambda: d)


def test_a_rohit_script_is_recorded_in_rohits_clone_under_its_voice_key(personas):
    from voice_agent.speech.tts import recording_voice

    server = Settings(sarvam_api_key="x", voice_id="svc-pari-clone", tts_speaker="ritu_hi_customer_warm", agent_name="Pari")
    voice = recording_voice(server, {"persona": "rohit"}, client=CloneClient())
    assert (voice.voice_id, voice.agent_name, voice.tts_speaker) == (CLONE, "Rohit", "shubh_hi_customer")
    assert Tts(voice, client=CloneClient()).voice_key == CLONE  # the directory the calls of this persona look in; not pari's, not shubh's


def test_pari_scripts_keep_the_server_voice_and_a_missing_clone_blocks_the_recording(personas):
    from voice_agent.speech.tts import recording_voice

    server = Settings(sarvam_api_key="x", voice_id="svc-pari-clone", tts_speaker="ritu_hi_customer_warm", agent_name="Pari")
    assert recording_voice(server, {}, client=CloneClient()) is server  # no persona key = pari
    with pytest.raises(RuntimeError, match="nothing is recorded in another voice"):
        recording_voice(server, {"persona": "rohit"}, client=CloneClient(voice_ok=False))


def test_every_recorded_clone_line_is_made_with_the_same_request_whatever_its_tone(personas, tmp_path):
    from voice_agent import warm

    client = CloneClient()
    t = cloned(client, cache_root=tmp_path / "cache")
    jobs = [{"wav": tmp_path / f"l{i}.wav", "tone": tone, "text": f"line {i}"} for i, tone in enumerate(("warm", "calm", "empathetic", "brisk"))]
    warm.record_lines(t, jobs, cap_inr=float("inf"))
    assert len(client.clone_calls) == 4 and all(set(c) == {"voice_id", "text", "language_code"} and c["voice_id"] == CLONE for c in client.clone_calls)
    assert client.stock_calls == []
