from pathlib import Path

from voice_agent.flow.controller import Controller, Utterance
from voice_agent.flow.record import CallRecord
from voice_agent.objections import ObjectionLibrary


class AudioLines:
    def line(self, line_id, mood="normal", **values):
        return Utterance(line_id, line_id, "warm", None)

    def static_variant(self, line_id, text):
        return Utterance(line_id, text, "warm", Path("/a.wav")) if text == "हम समझते हैं" else None


async def test_library_text_that_matches_a_pregenerated_variant_uses_its_audio(tmp_path):
    lib = ObjectionLibrary(tmp_path)
    entry = lib.add("price", "rebuttal", "हम समझते हैं")
    c = Controller(CallRecord("c", "P", 0.0), AudioLines(), None, objections=lib)
    u = c._rebuttal_line("price")
    assert u.audio_path == Path("/a.wav") and u.text == "हम समझते हैं"  # unchanged text: the recorded audio
    lib.update(entry["id"], text="हम बिल्कुल समझते हैं")
    u = c._rebuttal_line("price")
    assert u.audio_path is None and u.text == "हम बिल्कुल समझते हैं"  # edited: live


async def test_a_library_without_static_variants_still_speaks_live():
    class Plain:
        def line(self, *a, **k):
            return Utterance("x", "x", "warm", None)

    import tempfile

    lib = ObjectionLibrary(tempfile.mkdtemp())
    lib.add("price", "rebuttal", "कुछ भी")
    c = Controller(CallRecord("c", "P", 0.0), Plain(), None, objections=lib)
    assert c._rebuttal_line("price").audio_path is None
