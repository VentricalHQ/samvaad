from pathlib import Path

import yaml

from voice_agent.lines import LineLibrary

REAL = Path(__file__).resolve().parents[1] / "content" / "lead_qualification.yaml"

SMALL = {
    "lines": [
        {"id": "ask_bill", "tone": "warm", "text": {
            "normal": ["a1?", "a2?"], "empathetic": ["e1?"]}},
        {"id": "opening", "tone": "warm", "text": {"normal": ["Hi {name}, I am {agent}."]}},
        {"id": "goodbye", "tone": "warm", "text": {"normal": ["Bye."]}},
    ],
    "faq": [{"id": "visit_free", "describe": "Is it free", "tone": "calm", "text": {"normal": ["Yes."]}}],
}


def small_lib(tmp_path, voice="v") -> LineLibrary:
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(SMALL, allow_unicode=True), encoding="utf-8")
    return LineLibrary.load(p, voice, tmp_path / "assets")


def test_placeholders_filled(tmp_path):
    lib = LineLibrary.load(REAL, "v", tmp_path)
    u = lib.line("greet_identity", name="Pankaj")
    assert "Pankaj" in u.text and "{" not in u.text and u.audio_path is None
    # the agent name is baked in at load time, so intro has no placeholder left
    assert "Pari" in lib.line("intro").text and "{" not in lib.line("intro").text
    riya = LineLibrary.load(REAL, "v", tmp_path, agent_name="Riya")
    assert "Riya" in riya.line("intro", name="x", agent="ignored").text


def test_missing_value_does_not_crash(tmp_path):
    u = small_lib(tmp_path).line("opening")
    assert "{" not in u.text


def test_mood_fallback_and_rotation(tmp_path):
    lib = small_lib(tmp_path)
    assert [lib.line("ask_bill").text for _ in range(3)] == ["a1?", "a2?", "a1?"]
    e = lib.line("ask_bill", "empathetic")
    assert e.text == "e1?" and e.tone == "empathetic"
    b = lib.line("ask_bill", "brisk")  # no brisk variant -> normal
    assert b.text in ("a1?", "a2?") and b.tone == "warm"


def test_audio_path_only_when_wav_exists_and_static(tmp_path):
    lib = small_lib(tmp_path)
    d = tmp_path / "assets" / "v"
    d.mkdir(parents=True)
    (d / "goodbye__normal__0.wav").write_bytes(b"x")
    (d / "opening__normal__0.wav").write_bytes(b"x")
    assert lib.line("goodbye").audio_path == d / "goodbye__normal__0.wav"
    assert lib.line("opening", name="A").audio_path is None
    assert lib.line("ask_bill").audio_path is None  # wav missing


def test_faq_lines_and_index(tmp_path):
    lib = small_lib(tmp_path)
    assert lib.line("faq_visit_free").text == "Yes."
    assert lib.faq_index() == {"visit_free": "Is it free"}


def test_all_static_skips_placeholder_lines(tmp_path):
    rows = small_lib(tmp_path).all_static()
    ids = {r[0] for r in rows}
    assert "opening" not in ids and {"ask_bill", "goodbye", "faq_visit_free"} <= ids
    assert ("ask_bill", "empathetic", 0, "empathetic", "e1?") in rows


def test_intro_and_slot_recaps_are_pregenerated_but_the_identity_greeting_is_live(tmp_path):
    lib = LineLibrary.load(REAL, "v", tmp_path)
    static = {(r[0], r[1]) for r in lib.all_static()}
    for line_id in ["intro", "recording_note", "close_offer", "close_recap_1", "close_recap_2", "close_recap_3"]:
        assert (line_id, "normal") in static, line_id
    assert ("intro", "empathetic") in static
    for live in ["greet_identity", "identity_again", "close_offer_day", "offer_slots_day", "ask_pending_prefix"]:
        assert (live, "normal") not in static, live  # they have placeholders
    d = tmp_path / "v"
    d.mkdir()
    (d / "intro__normal__0.wav").write_bytes(b"x")
    assert lib.line("intro", name="Pankaj").audio_path == d / "intro__normal__0.wav"


def test_pool_returns_sorted_ids_with_prefix(tmp_path):
    lib = LineLibrary.load(REAL, "v", tmp_path)
    assert lib.pool("filler_") == ["filler_1", "filler_2", "filler_4", "filler_5"]
    assert lib.pool("bc_") == ["bc_1", "bc_2", "bc_3", "bc_4"]
    acks = lib.pool("ack_")
    assert acks == sorted(acks) and "ack_1" in acks and "ack_short_1" in acks
    assert lib.pool("nothing_") == []
    # live lines (with placeholders) are never in a pool, so a pooled ack can never need a city or amount
    assert "ack_city" not in acks and "ack_bill" not in acks and "ack_city" in lib._entries
    assert lib.line("faq_are_you_ai").text.count("AI") >= 1


def test_real_library_loads_every_line(tmp_path):
    lib = LineLibrary.load(REAL, "v", tmp_path)
    for row in lib.all_static():
        assert row[4].strip()
    assert set(lib.faq_index()) >= {"visit_free", "warranty_general"}


def test_env_overrides_for_content_and_assets(tmp_path, monkeypatch):
    from voice_agent.lines import REPO_ROOT, assets_dir, content_path

    monkeypatch.delenv("CONTENT_DIR", raising=False)
    monkeypatch.delenv("ASSETS_DIR", raising=False)
    assert content_path() == REPO_ROOT / "content" / "lead_qualification.yaml" and content_path().exists()
    assert assets_dir() == REPO_ROOT / "assets" / "lines"

    (tmp_path / "content").mkdir()
    (tmp_path / "content" / "lead_qualification.yaml").write_text(
        yaml.safe_dump(SMALL, allow_unicode=True), encoding="utf-8")
    monkeypatch.setenv("CONTENT_DIR", str(tmp_path / "content"))
    monkeypatch.setenv("ASSETS_DIR", str(tmp_path / "data" / "assets" / "lines"))
    assert content_path() == tmp_path / "content" / "lead_qualification.yaml"
    assert assets_dir() == tmp_path / "data" / "assets" / "lines"
    lib = LineLibrary.load(content_path(), "v", assets_dir())
    assert lib.line("goodbye").text == "Bye."


def test_generate_lines_creates_assets_dir_from_env(tmp_path, monkeypatch):
    """generate_lines.py needs only env config and creates ASSETS_DIR itself."""
    import importlib.util
    import sys
    from types import SimpleNamespace

    import numpy as np

    monkeypatch.setenv("SARVAM_API_KEY", "x")
    monkeypatch.setenv("TTS_SPEAKER", "ritu_hi_customer_warm")
    monkeypatch.setenv("ASSETS_DIR", str(tmp_path / "pvc" / "assets" / "lines"))
    monkeypatch.setenv("CONTENT_DIR", str(tmp_path))
    (tmp_path / "lead_qualification.yaml").write_text(yaml.safe_dump(SMALL, allow_unicode=True), encoding="utf-8")

    class FakeTts:
        voice_key = "ritu_hi_customer_warm"

        def __init__(self, settings):
            pass

        def synth(self, text, tone):
            return np.zeros(2400, dtype=np.int16), 24000

    spec = importlib.util.spec_from_file_location(
        "generate_lines", Path(__file__).resolve().parents[1] / "scripts" / "generate_lines.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "Tts", FakeTts)
    monkeypatch.setattr(sys, "argv", ["generate_lines.py", "--only", "goodbye,faq_visit_free"])
    mod.main()
    out = tmp_path / "pvc" / "assets" / "lines" / "ritu_hi_customer_warm"
    assert (out / "goodbye__normal__0.wav").exists()
    mtime = (out / "goodbye__normal__0.wav").stat().st_mtime_ns
    mod.main()  # second run skips existing files
    assert (out / "goodbye__normal__0.wav").stat().st_mtime_ns == mtime


def test_generate_lines_refuses_to_run_everything_without_all(tmp_path, monkeypatch):
    import importlib.util
    import sys

    import pytest

    monkeypatch.setenv("SARVAM_API_KEY", "x")
    spec = importlib.util.spec_from_file_location(
        "generate_lines2", Path(__file__).resolve().parents[1] / "scripts" / "generate_lines.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(sys, "argv", ["generate_lines.py"])
    with pytest.raises(SystemExit) as exc:
        mod.main()
    assert "--only" in str(exc.value)


def test_short_mood_is_the_shortest_normal_variant_deterministically(tmp_path):
    data = {"lines": [], "faq": [{"id": "f", "describe": "d", "tone": "calm", "text": {
        "normal": ["a long long answer", "short one", "tiny", "tiny!"], "empathetic": ["x"]}}]}
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    lib = LineLibrary.load(p, "v", tmp_path / "assets")
    for _ in range(4):  # never rotates
        u = lib.line("faq_f", "short")
        assert u.text == "tiny" and u.tone == "calm" and u.line_id == "faq_f"
    # the normal rotation is not disturbed by short calls
    assert [lib.line("faq_f").text for _ in range(2)] == ["a long long answer", "short one"]


def test_short_mood_ties_go_to_the_lowest_index_and_use_that_variants_wav(tmp_path):
    data = {"lines": [], "faq": [{"id": "f", "describe": "d", "tone": "calm", "text": {
        "normal": ["abcd", "efgh", "ab"], "brisk": ["z"]}}, {"id": "g", "describe": "d", "tone": "calm", "text": {
        "normal": ["xxxx", "yyyy"]}}]}
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    lib = LineLibrary.load(p, "v", tmp_path / "assets")
    d = tmp_path / "assets" / "v"
    d.mkdir(parents=True)
    (d / "faq_f__normal__2.wav").write_bytes(b"x")
    (d / "faq_g__normal__0.wav").write_bytes(b"x")
    assert lib.line("faq_f", "short").audio_path == d / "faq_f__normal__2.wav"
    u = lib.line("faq_g", "short")  # tie between index 0 and 1: index 0
    assert u.text == "xxxx" and u.audio_path == d / "faq_g__normal__0.wav"


def test_short_mood_works_for_every_real_faq_and_line(tmp_path):
    lib = LineLibrary.load(REAL, "v", tmp_path)
    for faq_id in lib.faq_index():
        u = lib.line(f"faq_{faq_id}", "short")
        variants = [r[4] for r in lib.all_static() if r[0] == f"faq_{faq_id}" and r[1] == "normal"]
        assert u.text == min(variants, key=lambda t: (len(t), variants.index(t)))


def test_continue_mood_uses_its_variant_with_the_lines_own_tone_and_wav(tmp_path):
    data = {"lines": [
        {"id": "ask_x", "tone": "warm", "text": {"normal": ["n1?", "n2?"], "continue": ["और c?"], "brisk": ["b?"]}},
        {"id": "ask_y", "tone": "calm", "text": {"normal": ["y?"]}}], "faq": []}
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    lib = LineLibrary.load(p, "v", tmp_path / "assets")
    d = tmp_path / "assets" / "v"
    d.mkdir(parents=True)
    (d / "ask_x__continue__0.wav").write_bytes(b"x")
    u = lib.line("ask_x", "continue")
    assert u.text == "और c?" and u.tone == "warm" and u.audio_path == d / "ask_x__continue__0.wav"  # not a TTS tone
    assert lib.line("ask_x", "brisk").tone == "brisk"  # real tone moods are unchanged
    y = lib.line("ask_y", "continue")  # no continue variant: falls back to normal
    assert y.text == "y?" and y.tone == "calm"
    assert ("ask_x", "continue", 0, "warm", "और c?") in lib.all_static()  # it gets generated like any variant


def test_every_continue_tone_exists_in_the_tts_tones(tmp_path):
    from voice_agent.speech.tts import TONES

    lib = LineLibrary.load(REAL, "v", tmp_path)
    for _, _, _, tone, _ in lib.all_static():
        assert tone in TONES, tone  # Tts.synth would raise KeyError on an unknown tone


def test_static_variant_finds_the_pregenerated_variant_with_exactly_this_text(tmp_path):
    lib = small_lib(tmp_path)
    wav = lib._wav("ask_bill", "normal", 1)
    wav.parent.mkdir(parents=True)
    wav.write_bytes(b"x")
    u = lib.static_variant("ask_bill", "a2?")
    assert u.text == "a2?" and u.audio_path == wav and u.line_id == "ask_bill"
    assert lib.static_variant("ask_bill", "edited a2?") is None and lib.static_variant("nope", "a2?") is None
    assert lib.static_variant("opening", "Hi {name}, I am Pari.") is None  # a live line has no audio


def test_peek_gives_the_text_the_next_line_call_will_say_without_taking_it(tmp_path):
    from pathlib import Path

    from voice_agent.lines import LineLibrary, content_path

    lib = LineLibrary.load(content_path(), "ritu_hi_customer_warm", tmp_path, agent_name="Pari")
    first = lib.peek("greet_identity", "normal", name="Ashwin")
    again = lib.peek("greet_identity", "normal", name="Ashwin")
    assert first.text == again.text and "Ashwin" in first.text  # nothing was taken
    taken = lib.line("greet_identity", "normal", name="Ashwin")
    assert taken.text == first.text  # the real call says exactly what was peeked
    assert lib.peek("greet_identity", "normal", name="Ashwin").text != taken.text or len({v for v in lib._entries["greet_identity"]["text"]["normal"]}) == 1  # and now the variant has moved on
    assert lib.peek("no_such_line") is None
