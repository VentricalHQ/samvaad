import importlib.util
import json
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from voice_agent import audit
from voice_agent.audit import AuditResult, check, collect_targets, estimate

ROOT = Path(__file__).resolve().parents[1]


def write(path: Path, seconds: float = 3.0, rate: int = 24000):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(np.zeros(int(seconds * rate), dtype=np.int16).tobytes())
    return path


# ---- the checks --------------------------------------------------------------------------------------------------

GOOD_TEXT = "आपने solar के लिए enquiry की थी ना, उसी बारे में दो मिनट बात करनी थी।"


def test_a_clean_transcript_passes():
    problems, coverage = check(GOOD_TEXT, "आपने solar के लिए enquiry की थी ना उसी बारे में दो मिनट बात करनी थी", 5.0)
    assert problems == [] and coverage == 1.0
    # English words may come back in Devanagari, and small spelling differences are tolerated
    problems, _ = check(GOOD_TEXT, "आपने सोलर के लिए इन्क्वायरी की थी ना उसी बारे मे दो मिनट बात करनी थी", 5.0)
    assert problems == []


def test_solar_heard_as_sixteen_is_flagged_as_a_clipped_word():
    problems, _ = check(GOOD_TEXT, "आपने 16 के लिए enquiry की थी ना उसी बारे में दो मिनट बात करनी थी", 5.0)
    assert problems == ["keyword:solar (heard as sixteen)"]
    problems, _ = check("मैं Pari, SolarSquare से, आपकी solar enquiry पर।", "मैं Pari 16 Square से आपकी 16 inquiry पर", 4.0)
    assert "keyword:solar (heard as sixteen)" in problems and "keyword:solarsquare" in problems
    # "SolarSquare" does not count as the word "solar"
    problems, _ = check("मैं SolarSquare से बात कर रही हूँ।", "मैं Solar Square से बात कर रही हूँ", 3.0)
    assert problems == []


def test_a_clipped_ending_and_low_coverage_and_a_too_short_clip_are_flagged():
    problems, coverage = check(GOOD_TEXT, "आपने solar के लिए enquiry की थी ना उसी बारे में", 5.0)
    assert "ending:missing" in problems and coverage < 1.0  # the last words never arrived
    problems, coverage = check(GOOD_TEXT, "कुछ और ही सुनाई दिया", 5.0)
    assert any(p.startswith("coverage:") for p in problems) and coverage < 0.6
    problems, _ = check(GOOD_TEXT, "आपने solar के लिए enquiry की थी ना उसी बारे में दो मिनट बात करनी थी", 0.8)
    assert any(p.startswith("short:") for p in problems)


def test_other_key_terms_are_checked_in_either_script():
    for expected, good, bad in [("EMI के options भी हैं", "ईएमआई के options भी हैं", "के options भी हैं"),
                                ("society से NOC लेना होगा", "society से एनओसी लेना होगा", "society से लेना होगा"),
                                ("आपका बिल कितना आता है", "आपका bill कितना आता है", "आपका कितना आता है"),
                                ("meter किसके नाम पर है", "मीटर किसके नाम पर है", "किसके नाम पर है")]:
        assert not any(p.startswith("keyword") for p in check(expected, good, 4.0)[0]), expected
        assert any(p.startswith("keyword") for p in check(expected, bad, 4.0)[0]), expected


# ---- collecting and estimating -----------------------------------------------------------------------------------

class Library:
    def __init__(self, rows):
        self.rows = rows

    def all_static(self):
        return self.rows


def test_targets_are_the_static_variants_whose_wav_exists(tmp_path):
    lib = Library([("ask_open", "normal", 0, "warm", "a?"), ("ask_open", "normal", 1, "warm", "b?"),
                   ("intro", "normal", 0, "warm", "c?")])
    write(tmp_path / "v" / "ask_open__normal__0.wav", 2.0)
    write(tmp_path / "v" / "intro__normal__0.wav", 4.0)
    targets = collect_targets(lib, tmp_path, "v")
    assert [t[1][0] for t in targets] == ["ask_open", "intro"]  # the missing wav is skipped
    assert [t[1][0] for t in collect_targets(lib, tmp_path, "v", only={"intro"})] == ["intro"]
    est = estimate(targets, attempts=3)
    assert est["files"] == 2 and est["audio_minutes"] == 0.1 and est["stt_calls"] == 2
    assert est["inr"] == 0.05 and est["worst_case_inr_with_regeneration"] == 0.2  # 1 + 3 attempts


def test_an_stt_failure_is_reported_not_raised(tmp_path):
    path = write(tmp_path / "x.wav")

    def boom(p):
        raise RuntimeError("rate limited")

    result = audit.audit_file(path, ("x", "normal", 0, "warm", GOOD_TEXT), boom)
    assert result.flagged and result.problems == ["stt_error:RuntimeError"]


# ---- regeneration ------------------------------------------------------------------------------------------------

class FakeTts:
    def __init__(self, good_after):
        self.good_after, self.calls = good_after, []

    def synth(self, text, tone="warm", temperature=None):
        self.calls.append((text, tone, temperature))
        return np.zeros(24000 * 5, dtype=np.int16), 24000


def write_wav(path, pcm, rate):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(pcm.tobytes())


def test_a_flagged_line_is_redrawn_until_one_passes_and_the_good_sample_replaces_the_file(tmp_path):
    path = write(tmp_path / "ask_open__normal__0.wav", 5.0)
    bad = AuditResult(str(path), "ask_open", "normal", 0, GOOD_TEXT, "calm", heard="16", problems=["keyword:solar"])
    tts = FakeTts(good_after=2)
    heard = iter(["आपने 16 के लिए enquiry की थी ना उसी बारे में दो मिनट बात करनी थी",   # attempt 1: still clipped
                  "आपने solar के लिए enquiry की थी ना उसी बारे में दो मिनट बात करनी थी"])  # attempt 2: good
    ok, best = audit.regenerate(bad, tts, lambda p: next(heard), write_wav, attempts=3)
    assert ok is True and not best.flagged and best.path == str(path)
    assert len(tts.calls) == 2  # stopped at the first good sample
    temps = [c[2] for c in tts.calls]
    assert len(set(temps)) == 2 and all(t is not None and t != 0.7 for t in temps)  # a different request each time
    assert all(c[1] == "calm" for c in tts.calls)  # the line's own tone
    assert path.exists() and not list(tmp_path.glob("*.candidate.wav"))  # no leftover candidate files


def test_if_no_sample_passes_the_original_file_is_left_alone(tmp_path):
    path = write(tmp_path / "x__normal__0.wav", 5.0)
    before = path.read_bytes()
    bad = AuditResult(str(path), "x", "normal", 0, GOOD_TEXT, "warm", problems=["keyword:solar", "ending:missing"])
    ok, best = audit.regenerate(bad, FakeTts(9), lambda p: "कुछ और ही", write_wav, attempts=2)
    assert ok is False and path.read_bytes() == before and not list(tmp_path.glob("*.candidate.wav"))


# ---- the script --------------------------------------------------------------------------------------------------

def load_script():
    spec = importlib.util.spec_from_file_location("audit_lines", ROOT / "scripts" / "audit_lines.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakeStt:
    def __init__(self, transcripts):
        self.transcripts, self.calls = transcripts, []
        self.speech_to_text = SimpleNamespace(transcribe=self._transcribe)

    def _transcribe(self, **kw):
        self.calls.append(kw["file"][0])
        return SimpleNamespace(transcript=self.transcripts.get(kw["file"][0], ""))


@pytest.fixture
def pod(tmp_path, monkeypatch):
    """A fake ASSETS_DIR holding wavs for the real library's lines."""
    monkeypatch.setenv("SARVAM_API_KEY", "x")
    monkeypatch.setenv("TTS_SPEAKER", "ritu_hi_customer_warm")
    monkeypatch.setenv("ASSETS_DIR", str(tmp_path / "assets" / "lines"))
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / "assets" / "lines" / "ritu_hi_customer_warm"
    write(folder / "goodbye__normal__0.wav", 3.0)
    write(folder / "ask_open__normal__0.wav", 6.0)
    return folder


def test_without_run_the_script_only_estimates_and_makes_no_api_call(pod, capsys):
    mod = load_script()
    client = FakeStt({})
    est = mod.main([], client=client)
    out = capsys.readouterr().out
    assert est["files"] == 2 and client.calls == [] and "estimate only" in out and "Rs" in out


def test_regenerate_without_run_is_refused(pod):
    with pytest.raises(SystemExit):
        load_script().main(["--regenerate"], client=FakeStt({}))


def test_run_transcribes_every_wav_flags_the_bad_ones_and_writes_a_report(pod, tmp_path, capsys):
    mod = load_script()
    from voice_agent.lines import LineLibrary, assets_dir, content_path

    lib = LineLibrary.load(content_path(), "ritu_hi_customer_warm", assets_dir())
    texts = {f"{r[0]}__{r[1]}__{r[2]}.wav": r[4] for r in lib.all_static()}
    client = FakeStt({"goodbye__normal__0.wav": texts["goodbye__normal__0.wav"],      # heard in full: passes
                      "ask_open__normal__0.wav": "तो बताइए 16"})                       # clipped: flagged
    result = mod.main(["--run", "--report", str(tmp_path / "r.json")], client=client)
    assert sorted(client.calls) == ["ask_open__normal__0.wav", "goodbye__normal__0.wav"]
    assert [r.line_id for r in result["flagged"]] == ["ask_open"]
    report = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
    assert report["flagged"][0]["line_id"] == "ask_open" and report["estimate"]["files"] == 2
    assert "FLAG ask_open" in capsys.readouterr().out


def test_only_limits_the_audit_to_the_named_lines(pod):
    client = FakeStt({})
    load_script().main(["--run", "--only", "goodbye", "--report", "r.json"], client=client)
    assert client.calls == ["goodbye__normal__0.wav"]


def test_tts_synth_accepts_a_temperature_override_and_never_caches_that_sample_on_disk(tmp_path):
    from voice_agent.config import Settings
    from voice_agent.speech.tts import Tts

    class Client:
        def __init__(self):
            self.calls = []
            self.text_to_speech = SimpleNamespace(convert=self._convert)

        def _convert(self, **kw):
            import base64
            import io
            self.calls.append(kw)
            buf = io.BytesIO()
            with wave.open(buf, "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(b"\x00\x00" * 2400)
            return SimpleNamespace(audios=[base64.b64encode(buf.getvalue()).decode()])

    client = Client()
    tts = Tts(Settings(sarvam_api_key="x"), client=client, cache_root=tmp_path / "cache")
    tts.synth("solar", "warm")
    tts.synth("solar", "warm", temperature=0.73)
    assert client.calls[0]["temperature"] == 0.7 and client.calls[1]["temperature"] == 0.73
    assert len(list((tmp_path / "cache" / "ritu_hi_customer_warm").glob("*.wav"))) == 1  # only the normal sample is kept
