import copy
import hashlib
import logging
import os
from collections import defaultdict
from pathlib import Path

import yaml

from voice_agent.flow.controller import Utterance

log = logging.getLogger(__name__)

MOODS = ("normal", "empathetic", "brisk")

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTENT_FILE = "lead_qualification.yaml"


def content_path() -> Path:
    """Line library YAML. CONTENT_DIR (env) overrides the repo's content/ directory."""
    return Path(os.environ.get("CONTENT_DIR") or REPO_ROOT / "content") / CONTENT_FILE


def content_file(name: str) -> Path:
    """Any file in the content directory (CONTENT_DIR overrides the repo's content/)."""
    return content_path().parent / name


def vocabulary_path() -> Path:
    """STT domain vocabulary YAML, next to the line library (CONTENT_DIR applies)."""
    return content_path().parent / "stt_vocabulary.yaml"


def assets_dir() -> Path:
    """Where pre-generated line wavs live. ASSETS_DIR (env) overrides the repo's assets/lines."""
    return Path(os.environ.get("ASSETS_DIR") or REPO_ROOT / "assets" / "lines")


def audio_key(tone: str, text: str) -> str:
    """What a pre-generated wav was made from. Written next to it (<wav>.key) by generate_lines; a wav whose key does not match the text
    now spoken is stale and never played."""
    from voice_agent.speech.tts import SPOKEN_NAMES  # a line that says an agent's name is made from its spoken spelling: audio made before that spelling is stale

    for pattern, spoken in SPOKEN_NAMES:
        text = pattern.sub(spoken, text)
    return hashlib.sha1(f"{tone}|{text}".encode("utf-8")).hexdigest()[:16]


class _Values(dict):
    def __missing__(self, key):
        log.warning("line placeholder {%s} has no value", key)
        return ""


def _has_placeholder(text: str) -> bool:
    return "{" in text


class LineLibrary:
    script: dict | None = None  # {version, hash} of the content it was loaded from
    _baseline: dict | None = None
    flow: dict = {}

    def __init__(self, entries: dict[str, dict], faq_desc: dict[str, str], voice_key: str,
                 assets_dir: Path, agent_name: str = "Pari"):
        self._entries = entries
        self._faq_desc = faq_desc
        self.voice_key = voice_key
        self.assets_dir = Path(assets_dir)
        self.agent_name = agent_name
        self._next: dict[tuple[str, str], int] = defaultdict(int)

    @classmethod
    def load(cls, path: Path, voice_key: str, assets_dir: Path, agent_name: str = "Pari", gender: str = "female") -> "LineLibrary":
        return cls.from_data(yaml.safe_load(Path(path).read_text(encoding="utf-8")), voice_key, assets_dir, agent_name, gender=gender)

    @classmethod
    def from_data(cls, data: dict, voice_key: str, assets_dir: Path, agent_name: str = "Pari", script: dict | None = None,
                  baseline: dict | None = None, gender: str = "female") -> "LineLibrary":
        """From the loaded content ({lines, faq}); `script` is its {version, hash} (computed when not given). `baseline` ({(id, mood, n):
        text} of the packaged yaml, which the pre-generated wavs were made from) is for a library that came from the script store: a wav
        without a .key file is played only where the text is still the packaged one. None: the content IS the packaged yaml. `gender`: the speaker's, which
        decides every {g:FEMININE|MASCULINE} slot (rendered here, before the agent name is filled)."""
        from voice_agent.gender_slots import render_data
        from voice_agent.script_version import script_info

        data = copy.deepcopy(data)  # the agent name is baked in below: never into the caller's copy
        script = script or script_info(data)  # before the agent name is baked in: the hash is of the content, whoever the agent is
        data = render_data(data, gender)  # the slots of the persona's gender: the text spoken, recorded and keyed is the rendered one
        # the agent name is fixed per deployment, so bake it in: such lines stay static (pre-generated)
        for entry in data["lines"] + data.get("faq", []):
            entry["text"] = {m: [v.replace("{agent}", agent_name) for v in vs] for m, vs in entry["text"].items()}
        entries = {e["id"]: e for e in data["lines"]}
        faq_desc = {}
        for e in data.get("faq", []):
            entries[f"faq_{e['id']}"] = e
            faq_desc[e["id"]] = e["describe"]
        library = cls(entries, faq_desc, voice_key, assets_dir, agent_name)
        library.script = script
        library.flow = dict(data.get("flow") or {})  # the script's `flow:` header: behaviours this script turns on (see controller.FLOW_FLAGS)
        library._baseline = baseline
        return library

    def _audio_ok(self, wav: Path, line_id: str, mood: str, n: int, tone: str, text: str) -> bool:
        """May the pre-generated wav be played for this text? Never a stale one: the .key beside it must match, and a wav from before keys
        existed counts only where the text is the packaged one."""
        if not wav.exists():
            return False
        key = wav.with_name(wav.name + ".key")
        if key.exists():
            return key.read_text(encoding="utf-8").strip() == audio_key(tone, text)
        return self._baseline is None or self._baseline.get((line_id, mood, n)) == text

    def has_line(self, line_id: str) -> bool:
        return line_id in self._entries

    def has_mood(self, line_id: str, mood: str) -> bool:
        """Does the line have its own wording for this mood (after_bill, return...)? `line()` falls back to normal when it does not."""
        entry = self._entries.get(line_id)
        return bool(entry) and mood in entry["text"]

    @staticmethod
    def _tone(entry: dict, mood: str) -> str:
        # empathetic and brisk are TTS tones; "normal" and "continue" use the line's own tone
        return mood if mood in ("empathetic", "brisk") else entry["tone"]

    def _wav(self, line_id: str, mood: str, n: int) -> Path:
        return self.assets_dir / self.voice_key / f"{line_id}__{mood}__{n}.wav"

    def line(self, line_id: str, mood: str = "normal", **values) -> Utterance:
        """The utterance for `line_id`. mood "short" is the shortest normal variant (shortest text, lowest
        index on a tie), always the same one, using that variant's normal wav; other moods rotate variants."""
        entry = self._entries[line_id]
        if mood == "short":
            mood = "normal"
            variants = entry["text"]["normal"]
            n = min(range(len(variants)), key=lambda i: (len(variants[i]), i))
        else:
            if mood not in entry["text"]:
                mood = "normal"
            variants = entry["text"][mood]
            key = (line_id, mood)
            n = self._next[key] % len(variants)
            self._next[key] += 1
        raw = variants[n]
        text = raw.format_map(_Values({"agent": self.agent_name, **values}))
        wav, tone = self._wav(line_id, mood, n), self._tone(entry, mood)
        audio = wav if not _has_placeholder(raw) and self._audio_ok(wav, line_id, mood, n, tone, raw) else None
        return Utterance(line_id, text, tone, audio)

    def peek(self, line_id: str, mood: str = "normal", **values) -> Utterance | None:
        """The utterance the NEXT `line(line_id, mood, ...)` call would give, without taking it: the variant rotation does not move.
        None for an unknown line. (Used to synthesise a line before it is needed: the text must be the one that will be said.)"""
        entry = self._entries.get(line_id)
        if entry is None:
            return None
        if mood not in entry["text"]:
            mood = "normal"
        variants = entry["text"][mood]
        n = self._next[(line_id, mood)] % len(variants)
        raw = variants[n]
        text = raw.format_map(_Values({"agent": self.agent_name, **values}))
        return Utterance(line_id, text, self._tone(entry, mood), None)

    def static_variant(self, line_id: str, text: str) -> Utterance | None:
        """The pre-generated variant of `line_id` whose text is exactly `text` (so an unedited library rebuttal keeps its
        recorded audio), else None. Live lines have no audio."""
        entry = self._entries.get(line_id)
        for mood, variants in (entry["text"].items() if entry else ()):
            for n, raw in enumerate(variants):
                if raw == text and not _has_placeholder(raw):
                    wav, tone = self._wav(line_id, mood, n), self._tone(entry, mood)
                    return Utterance(line_id, text, tone, wav if self._audio_ok(wav, line_id, mood, n, tone, raw) else None)
        return None

    def pool(self, prefix: str) -> list[str]:
        """Sorted ids of STATIC lines (no placeholders) that start with `prefix`, for example "ack_", "filler_",
        "bc_". Live lines such as ack_city have placeholders and are never picked from a pool."""
        return sorted(i for i, e in self._entries.items() if i.startswith(prefix)
                      and not any("{" in v for vs in e["text"].values() for v in vs))

    def faq_index(self) -> dict[str, str]:
        return dict(self._faq_desc)

    def all_static(self) -> list[tuple[str, str, int, str, str]]:
        """(line_id, mood, n, tone, text) for every line without placeholders."""
        rows = []
        for line_id, entry in self._entries.items():
            for mood, variants in entry["text"].items():
                for n, text in enumerate(variants):
                    if not _has_placeholder(text):
                        rows.append((line_id, mood, n, self._tone(entry, mood), text))
        return rows
