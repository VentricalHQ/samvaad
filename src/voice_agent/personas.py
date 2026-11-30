"""Who speaks on a call: a persona is a name, a gender, a voice and a style guide (content/personas/<id>.yaml). A script says which persona it is written for
(`persona: <id>` at the top of the yaml; none means pari). The persona is chosen per call; nothing here is a server-wide setting."""
from dataclasses import dataclass, field
from pathlib import Path

import yaml

DEFAULT = "pari"
GENDERS = ("female", "male")


@dataclass(frozen=True)
class Persona:
    id: str
    name: str
    gender: str = "female"
    tts_speaker: str | None = None
    voice_id: str | None = None
    style: dict = field(default_factory=dict)  # the whole file: the responder's style guide (Natural mode)
    version: str = "yaml"  # the live Bots-tab version this persona was read from ("yaml": the file in content/personas/)
    language: str = "hi-IN"
    pace: float = 1.0  # Sarvam voice: multiplies each tone's pace
    pitch: float = 0.0  # ... and shifts its pitch
    temperature: float | None = None  # ... and replaces its temperature when set (a stock voice only: a cloned voice takes none of these)

    @property
    def female(self) -> bool:
        return self.gender != "male"


def personas_dir() -> Path:
    from voice_agent.lines import content_file

    return Path(content_file("personas"))


def _read(path: Path) -> Persona:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    gender = data.get("gender") or "female"
    if gender not in GENDERS:
        raise ValueError(f"persona {path.stem}: gender must be female or male")
    return Persona(id=str(data.get("id") or path.stem), name=str(data.get("name") or path.stem.title()), gender=gender,
                   tts_speaker=data.get("tts_speaker") or None, voice_id=data.get("voice_id") or None, style=data)


_BOTS = None  # the Bots tab's store (voice_agent.bots.BotStore), set by the server: the live version of a bot is the persona a call speaks with


def set_bot_source(store) -> None:
    global _BOTS
    _BOTS = store


def from_bot(bot_id: str, row: dict) -> Persona:
    """The persona a live bot version stands for."""
    from voice_agent.bots import style_of  # noqa: PLC0415

    content, voice = row["content"], row["content"]["voice"]
    return Persona(id=bot_id, name=content["name"], gender=content["gender"], tts_speaker=voice.get("tts_speaker"), voice_id=voice.get("voice_id") or None,
                   style=style_of(bot_id, content), version=row["version"], language=content.get("language", "hi-IN"), pace=float(voice.get("pace", 1.0)),
                   pitch=float(voice.get("pitch", 0.0)), temperature=voice.get("temperature"))


def load_persona(persona_id: str | None = None, directory: Path | None = None) -> Persona:
    """The persona with this id (pari when none is given): the live Bots-tab version when there is one, else the yaml file. KeyError for an id nobody wrote."""
    if _BOTS is not None and directory is None and (row := _BOTS.live(persona_id or DEFAULT)) is not None:
        return from_bot(persona_id or DEFAULT, row)
    path = (directory or personas_dir()) / f"{persona_id or DEFAULT}.yaml"
    if not path.is_file():
        raise KeyError(persona_id)
    return _read(path)


def list_personas(directory: Path | None = None) -> list[Persona]:
    """Every persona, pari first."""
    found = [_read(p) for p in sorted((directory or personas_dir()).glob("*.yaml"))]
    if _BOTS is not None and directory is None:  # a bot with a live version replaces its file; a new bot (no file) is listed too
        by_id = {p.id: p for p in found}
        for bot_id in _BOTS.ids():
            if (row := _BOTS.live(bot_id)) is not None:
                by_id[bot_id] = from_bot(bot_id, row)
        found = list(by_id.values())
    return sorted(found, key=lambda p: (p.id != DEFAULT, p.id))


def script_persona(content: dict | None) -> str:
    """The persona a script (its parsed yaml) is written for."""
    return str((content or {}).get("persona") or DEFAULT)
