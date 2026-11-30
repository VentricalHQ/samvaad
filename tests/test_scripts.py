import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "clone_voice.py"


def load_script(monkeypatch, calls):
    spec = importlib.util.spec_from_file_location("clone_voice_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    class FakeClient:
        def __init__(self, **kw):
            self.voice_cloning = SimpleNamespace(create_voice=self._create)

        def _create(self, **kw):
            calls.append(kw)
            return SimpleNamespace(data=SimpleNamespace(voice_id="vid-123"))

    monkeypatch.setattr(mod, "SarvamAI", FakeClient)
    monkeypatch.setattr(mod, "load_settings", lambda: SimpleNamespace(sarvam_api_key="x"))
    return mod


def test_clone_voice_defaults_to_hindi_and_accepts_marathi(tmp_path, monkeypatch, capsys):
    clip = tmp_path / "clip.wav"
    clip.write_bytes(b"RIFF")
    calls = []
    mod = load_script(monkeypatch, calls)
    mod.main([str(clip), "--name", "Pari"])
    mod.main([str(clip), "--name", "Pari-mr", "--language", "mr-IN"])
    assert [c["language"] for c in calls] == ["hi-IN", "mr-IN"]
    assert [c["name"] for c in calls] == ["Pari", "Pari-mr"]
    assert capsys.readouterr().out.count("VOICE_ID=vid-123") == 2


def test_clone_voice_rejects_an_unsupported_language(tmp_path, monkeypatch):
    clip = tmp_path / "clip.wav"
    clip.write_bytes(b"RIFF")
    mod = load_script(monkeypatch, [])
    with pytest.raises(SystemExit):
        mod.main([str(clip), "--name", "x", "--language", "fr-FR"])
