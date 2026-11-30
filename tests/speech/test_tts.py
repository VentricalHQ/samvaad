import base64
import io
import wave
from types import SimpleNamespace

import numpy as np

from voice_agent.config import Settings
from voice_agent.speech.tts import TONES, Tts


def _wav_b64(n_samples: int = 2400, rate: int = 24000) -> str:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.zeros(n_samples, dtype=np.int16).tobytes())
    return base64.b64encode(buf.getvalue()).decode()


class FakeClient:
    def __init__(self):
        self.calls = []
        self.clone_calls = []
        b64 = _wav_b64()
        self.text_to_speech = SimpleNamespace(convert=self._convert)
        self.voice_cloning = SimpleNamespace(convert=self._clone)
        self._b64 = b64

    def _convert(self, **kw):
        self.calls.append(kw)
        return SimpleNamespace(audios=[self._b64])

    def _clone(self, **kw):
        self.clone_calls.append(kw)
        return SimpleNamespace(audio_b64=self._b64, audio=None)


def test_synth_decodes_and_caches():
    client = FakeClient()
    tts = Tts(Settings(sarvam_api_key="x"), client=client)
    a, rate = tts.synth("नमस्ते", "warm")
    b, _ = tts.synth("नमस्ते", "warm")
    assert len(client.calls) == 1
    assert a.dtype == np.int16 and len(a) == 2400 and rate == 24000
    assert b is a or np.array_equal(a, b)
    kw = client.calls[0]
    assert kw["model"] == "bulbul:v4-flash"
    assert kw["speaker"] == "ritu_hi_customer_warm"
    assert kw["pace"] == TONES["warm"]["pace"]


def test_cloned_voice_path_used_when_voice_id_set():
    client = FakeClient()
    tts = Tts(Settings(sarvam_api_key="x", voice_id="v123"), client=client)
    arr, rate = tts.synth("नमस्ते")
    assert client.calls == [] and client.clone_calls[0]["voice_id"] == "v123"
    assert len(arr) == 2400 and rate == 24000


def test_tone_changes_cache_key():
    client = FakeClient()
    tts = Tts(Settings(sarvam_api_key="x"), client=client)
    tts.synth("x", "warm")
    tts.synth("x", "calm")
    assert len(client.calls) == 2


async def test_synth_async():
    client = FakeClient()
    tts = Tts(Settings(sarvam_api_key="x"), client=client)
    arr, rate = await tts.synth_async("hi")
    assert len(arr) == 2400


# ---- persistent on-disk cache ------------------------------------------------------------------------

import hashlib  # noqa: E402
import os  # noqa: E402
import time  # noqa: E402


def cached_tts(tmp_path, client=None, **kw):
    client = client or FakeClient()
    return Tts(Settings(sarvam_api_key="x"), client=client, cache_root=tmp_path / "cache", **kw), client


def test_a_second_tts_instance_reads_the_wav_from_disk_not_from_sarvam(tmp_path):
    first, client = cached_tts(tmp_path)
    audio, rate = first.synth("जी, कोई जल्दी नहीं.", "calm")
    assert len(client.calls) == 1 and first.disk_writes == 1
    digest = hashlib.sha1("calm|जी, कोई जल्दी नहीं.".encode("utf-8")).hexdigest()
    path = tmp_path / "cache" / "ritu_hi_customer_warm" / f"{digest}.wav"
    assert path.exists()  # ASSETS_DIR/cache/<voice_key>/<sha1(tone|text)>.wav
    # a brand new process: empty memory cache, same disk
    second, client2 = cached_tts(tmp_path)
    again, rate2 = second.synth("जी, कोई जल्दी नहीं.", "calm")
    assert client2.calls == [] and client2.clone_calls == [] and second.disk_hits == 1
    assert np.array_equal(audio, again) and rate2 == rate == 24000 and again.dtype == np.int16


def test_tone_and_text_and_voice_each_get_their_own_file(tmp_path):
    tts, client = cached_tts(tmp_path)
    tts.synth("x", "warm")
    tts.synth("x", "calm")
    tts.synth("y", "warm")
    assert len(list((tmp_path / "cache" / "ritu_hi_customer_warm").glob("*.wav"))) == 3
    other = Tts(Settings(sarvam_api_key="x", tts_speaker="neha_hi_customer_warm"), client=FakeClient(),
                cache_root=tmp_path / "cache")
    other.synth("x", "warm")
    assert len(list((tmp_path / "cache" / "neha_hi_customer_warm").glob("*.wav"))) == 1  # another voice: its own folder
    assert len(client.calls) == 3


def test_text_with_the_leads_name_is_never_written_to_disk(tmp_path):
    tts, client = cached_tts(tmp_path)
    tts.add_private_terms("Pankaj Kumar")
    tts.synth("नमस्ते Pankaj जी,", "warm")
    tts.synth("pankaj kumar जी से बात हो रही है?", "warm")   # case-insensitive, full name
    tts.synth("जी Kumar साहब", "warm")                        # any word of the name
    tts.synth("EMI के options भी हैं.", "warm")
    files = list((tmp_path / "cache" / "ritu_hi_customer_warm").glob("*.wav"))
    assert len(files) == 1 and tts.disk_writes == 1  # only the text without the name
    assert len(client.calls) == 4
    tts.synth("नमस्ते Pankaj जी,", "warm")  # still fine within the call (memory), just not on disk
    assert len(client.calls) == 4
    for f in files:  # and no file name or content gives the name away
        assert "pankaj" not in f.name.lower() and b"Pankaj" not in f.read_bytes()


def test_short_name_words_do_not_block_ordinary_text(tmp_path):
    tts, _ = cached_tts(tmp_path)
    tts.add_private_terms("Jo Li")  # words under 3 letters are not terms on their own
    tts.synth("जी, ठीक है", "warm")
    assert tts.disk_writes == 1
    assert tts.private_terms == {"jo li"}
    tts.add_private_terms(None)
    tts.add_private_terms("")
    assert tts.private_terms == {"jo li"}


def test_the_cache_is_capped_by_file_count_and_evicts_the_least_recently_used(tmp_path):
    tts, client = cached_tts(tmp_path, cache_max_files=3)
    directory = tmp_path / "cache" / "ritu_hi_customer_warm"
    for i in range(3):
        tts.synth(f"text {i}", "warm")
        time.sleep(0.02)
    # use "text 0" again from a fresh instance so its file becomes the most recently used
    fresh, _ = cached_tts(tmp_path, cache_max_files=3)
    fresh.synth("text 0", "warm")
    time.sleep(0.02)
    fresh.synth("text 3", "warm")  # a fourth file: one must go, and it is "text 1" (the least recently used)
    names = {f.name for f in directory.glob("*.wav")}
    digest = lambda t: hashlib.sha1(f"warm|{t}".encode()).hexdigest() + ".wav"  # noqa: E731
    assert len(names) == 3
    assert digest("text 1") not in names and {digest("text 0"), digest("text 2"), digest("text 3")} == names
    for i in range(10):
        fresh.synth(f"more {i}", "warm")
    assert len(list(directory.glob("*.wav"))) == 3  # the cap holds however many are written
    assert not list(directory.glob(".tmp-*"))  # no leftover temp files


def test_the_default_cap_is_two_thousand_and_the_env_can_change_it(monkeypatch):
    from voice_agent.speech.tts import DEFAULT_CACHE_MAX_FILES

    monkeypatch.delenv("TTS_CACHE_MAX", raising=False)
    assert DEFAULT_CACHE_MAX_FILES == 2000 and Tts(Settings(sarvam_api_key="x"), client=FakeClient()).cache_max_files == 2000
    monkeypatch.setenv("TTS_CACHE_MAX", "50")
    assert Tts(Settings(sarvam_api_key="x"), client=FakeClient()).cache_max_files == 50


def test_a_corrupt_cache_file_is_regenerated_and_a_broken_disk_never_breaks_synthesis(tmp_path):
    tts, client = cached_tts(tmp_path)
    tts.synth("hello", "warm")
    (path,) = list((tmp_path / "cache" / "ritu_hi_customer_warm").glob("*.wav"))
    path.write_bytes(b"not a wav at all")
    fresh, client2 = cached_tts(tmp_path)
    audio, rate = fresh.synth("hello", "warm")
    assert len(client2.calls) == 1 and len(audio) == 2400 and rate == 24000  # regenerated from Sarvam
    fresh2, client3 = cached_tts(tmp_path)
    fresh2.synth("hello", "warm")
    assert client3.calls == []  # and the rewritten file is good

    blocked = tmp_path / "blocked"
    blocked.write_text("a file where the cache folder should be")
    tts3 = Tts(Settings(sarvam_api_key="x"), client=FakeClient(), cache_root=blocked)
    audio, rate = tts3.synth("hello", "warm")  # the write fails, the audio still comes back
    assert len(audio) == 2400 and tts3.disk_writes == 0


def test_no_disk_cache_by_default_or_when_turned_off(tmp_path, monkeypatch):
    tts = Tts(Settings(sarvam_api_key="x"), client=FakeClient())
    assert tts._dir is None
    tts.synth("a")
    monkeypatch.setenv("TTS_CACHE", "off")
    off = Tts(Settings(sarvam_api_key="x"), client=FakeClient(), cache_root=tmp_path / "cache")
    off.synth("a")
    assert off._dir is None and not (tmp_path / "cache").exists()


def test_cloned_voice_audio_is_cached_under_the_clones_own_folder(tmp_path):
    client = FakeClient()
    tts = Tts(Settings(sarvam_api_key="x", voice_id="v123"), client=client, cache_root=tmp_path / "cache")
    tts.synth("नमस्ते", "warm")
    assert (tmp_path / "cache" / "v123").is_dir() and len(client.clone_calls) == 1
    again = Tts(Settings(sarvam_api_key="x", voice_id="v123"), client=FakeClient(), cache_root=tmp_path / "cache")
    again.synth("नमस्ते", "warm")
    assert again.disk_hits == 1


def test_the_default_cache_root_follows_assets_dir(monkeypatch, tmp_path):
    from voice_agent.speech.tts import default_cache_root

    monkeypatch.setenv("ASSETS_DIR", str(tmp_path / "pvc" / "assets" / "lines"))
    assert default_cache_root() == tmp_path / "pvc" / "assets" / "lines" / "cache"


def test_a_generated_line_name_cannot_clash_with_the_cache_folder(tmp_path):
    # lines live in assets/<voice_key>/..., the cache in assets/cache/<voice_key>/...: "cache" is not a voice key
    from voice_agent.speech.tts import default_cache_root

    assert default_cache_root().name == "cache"


async def test_synth_async_uses_the_disk_cache_too(tmp_path):
    first, _ = cached_tts(tmp_path)
    await first.synth_async("async text", "warm")
    second, client = cached_tts(tmp_path)
    await second.synth_async("async text", "warm")
    assert client.calls == [] and second.disk_hits == 1


# ---- how the voice reads words -------------------------------------------------------------------------------

def test_latin_bill_is_spoken_as_devanagari_but_solar_is_left_alone():
    from voice_agent.speech.tts import localize_for_tts

    assert localize_for_tts("आपका महीने का bill कितना आता है?") == "आपका महीने का बिल कितना आता है?"
    assert localize_for_tts("Bill और bills और BILL") == "बिल और बिल और बिल"
    assert localize_for_tts("बिजली का बिल") == "बिजली का बिल"  # idempotent
    assert localize_for_tts("solar के बारे में") == "solar के बारे में"  # Ashwin: solar sounds right in Latin
    assert localize_for_tts("billion, billing, ask_bill") == "billion, billing, ask_bill"  # whole words only


def test_synth_sends_the_localised_text_and_shares_the_cache_between_spellings(tmp_path):
    tts, client = cached_tts(tmp_path)
    tts.synth("आपका bill कितना आता है?", "warm")
    assert client.calls[0]["text"] == "आपका बिल कितना आता है?"
    again, client2 = cached_tts(tmp_path)
    again.synth("आपका बिल कितना आता है?", "warm")  # written the other way: the same audio, from disk
    assert client2.calls == [] and again.disk_hits == 1


def test_a_pronunciation_dictionary_id_is_passed_on_and_changes_the_cache_key(tmp_path, monkeypatch):
    monkeypatch.delenv("TTS_DICT_ID", raising=False)
    plain, plain_client = cached_tts(tmp_path)
    plain.synth("solar", "warm")
    assert "dict_id" not in plain_client.calls[0]  # nothing sent without a dictionary

    monkeypatch.setenv("TTS_DICT_ID", "dict-123")
    with_dict, client = cached_tts(tmp_path)
    with_dict.synth("solar", "warm")
    assert client.calls[0]["dict_id"] == "dict-123"  # not served from the no-dictionary file on disk
    assert len(list((tmp_path / "cache" / "ritu_hi_customer_warm").glob("*.wav"))) == 2
    settings_dict = Tts(Settings(sarvam_api_key="x", ), client=FakeClient())
    assert settings_dict.dict_id == "dict-123"  # picked up from the environment


def test_the_dictionary_script_builds_the_documented_payload():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "scripts" / "make_pron_dict.py"
    spec = importlib.util.spec_from_file_location("make_pron_dict", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.build_payload(["solar", "bill"], ["सोलर", "बिल"]) == {"pronunciations": {"hi-IN": {"solar": "सोलर", "bill": "बिल"}}}
    import pytest

    with pytest.raises(SystemExit):
        mod.build_payload(["solar"], [])


# ---- audio made before the call exists (the opening line)

def test_prewarmed_audio_is_used_once_by_a_later_instance_and_makes_no_api_call():
    from voice_agent.speech import tts as tts_mod

    tts_mod._PREWARM.clear()
    warm_client, call_client = FakeClient(), FakeClient()
    warm = Tts(Settings(sarvam_api_key="x"), client=warm_client)
    warm.add_private_terms("Ashwin")
    assert warm.prewarm("नमस्ते Ashwin जी, क्या बात हो सकती है?", "warm") == len("नमस्ते Ashwin जी, क्या बात हो सकती है?") and len(warm_client.calls) == 1
    assert warm.prewarm("नमस्ते Ashwin जी, क्या बात हो सकती है?", "warm") == 0 and len(warm_client.calls) == 1  # already waiting
    call = Tts(Settings(sarvam_api_key="x"), client=call_client)  # the call's own Tts, a different instance
    pcm, rate = call.synth("नमस्ते Ashwin जी, क्या बात हो सकती है?", "warm")
    assert len(call_client.calls) == 0 and rate == 24000 and len(pcm) == 2400
    call2 = Tts(Settings(sarvam_api_key="x"), client=call_client)  # used once: the next call synthesises for itself
    call2.synth("नमस्ते Ashwin जी, क्या बात हो सकती है?", "warm")
    assert len(call_client.calls) == 1


def test_prewarmed_audio_expires_is_tone_specific_and_never_reaches_the_disk(tmp_path, monkeypatch):
    from voice_agent.speech import tts as tts_mod

    tts_mod._PREWARM.clear()
    client = FakeClient()
    warm = Tts(Settings(sarvam_api_key="x"), client=client, cache_root=tmp_path)
    warm.add_private_terms("Ashwin")
    warm.prewarm("हेलो Ashwin जी", "warm")
    assert not list(tmp_path.rglob("*.wav"))  # the lead's name is private: memory only
    other = Tts(Settings(sarvam_api_key="x"), client=FakeClient())
    other.synth("हेलो Ashwin जी", "brisk")  # another tone is another audio: not served from the warm one
    assert len(other.client.calls) == 1
    monkeypatch.setattr(tts_mod, "PREWARM_TTL_S", -1.0)  # everything is stale
    stale = Tts(Settings(sarvam_api_key="x"), client=FakeClient())
    stale.synth("हेलो Ashwin जी", "warm")
    assert len(stale.client.calls) == 1


def test_the_agents_name_is_spoken_in_devanagari_and_stale_audio_of_the_old_spelling_is_rejected():
    from voice_agent.lines import audio_key
    from voice_agent.speech.tts import localize_for_tts

    assert localize_for_tts("मैं Pari बोल रही हूँ") == "मैं परी बोल रही हूँ" and localize_for_tts("Paris Pariwar") == "Paris Pariwar"
    assert audio_key("warm", "मैं Pari बोल रही हूँ") == audio_key("warm", "मैं परी बोल रही हूँ")  # same spoken text, same key
    assert audio_key("warm", "मैं Pari बोल रही हूँ") != __import__("hashlib").sha1("warm|मैं Pari बोल रही हूँ".encode()).hexdigest()[:16]  # the old recording's key no longer matches


def test_rohit_is_spoken_in_devanagari_too_and_the_audio_key_follows():
    from voice_agent.lines import audio_key
    from voice_agent.speech.tts import localize_for_tts

    assert localize_for_tts("मैं Rohit बोल रहा हूँ") == "मैं रोहित बोल रहा हूँ" and localize_for_tts("Rohith") == "Rohith"
    assert audio_key("warm", "मैं Rohit बोल रहा हूँ") == audio_key("warm", "मैं रोहित बोल रहा हूँ")
