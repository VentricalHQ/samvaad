"""Gender slots (TECH-90): one script serves every persona. A first-person form that depends on the speaker's gender is written as {g:FEMININE|MASCULINE},
e.g. "समझ {g:सकती|सकता} हूँ". The slot is rendered by the persona's gender when a script or a library row is loaded, before {name}/{agent} are filled, so
everything spoken (lines, library rebuttals, closes) and everything recorded (keyed by the rendered text) is already in the persona's own grammar.
`persona: any` in a script's yaml says it is slotted and serves every persona."""
import re
from typing import Any

from voice_agent.reply_writer.gender import first_person_gender

ANY = "any"  # the persona value of a slotted script
SLOT = re.compile(r"\{g:([^{}|]*)\|([^{}|]*)\}")
# first-person forms the reply writer's detector does not cover (it is reused as it is for the rest): past forms with हूँ and the usual verbs of the scripts
_EXTRA = re.compile(r"ऊँगा|ऊंगा|ऊँगी|ऊंगी|(?<![ऀ-ॣ०-ॿ\w])(?:गई|गयी|गया)\s+(?:हूँ|हूं)|(?<![ऀ-ॣ०-ॿ\w])मैं\s+(?:\S+\s+)?(?:समझी|समझा|सुनी|सुना)(?![ऀ-ॣ०-ॿ\w])")
_EXTRA_F = re.compile(r"ऊँगी|ऊंगी|गई\s+(?:हूँ|हूं)|गयी\s+(?:हूँ|हूं)|समझी|सुनी")


def has_slots(text: str) -> bool:
    return bool(SLOT.search(text))


def render_slots(text: str, gender: str) -> str:
    """`text` with every {g:F|M} replaced by the form of `gender` ("female" takes F, "male" takes M)."""
    if gender not in ("female", "male"):
        raise ValueError(gender)
    return SLOT.sub(lambda m: m.group(1 if gender == "female" else 2), text)


def render_data(data: Any, gender: str) -> Any:
    """A copy of any parsed yaml/json structure with the slots of all its strings rendered."""
    if isinstance(data, str):
        return render_slots(data, gender) if "{g:" in data else data
    if isinstance(data, list):
        return [render_data(x, gender) for x in data]
    if isinstance(data, dict):
        return {k: render_data(v, gender) for k, v in data.items()}
    return data


def _gender_of(text: str) -> str | None:
    got = first_person_gender(text)
    if got:
        return got
    if _EXTRA.search(text):
        return "female" if _EXTRA_F.search(text) else "male"
    return None


def slot_problems(text: str) -> list[str]:
    """What is wrong with the slots of one line, and with the gendered forms outside them (empty = fine). A first-person gendered form outside a slot is an
    error; so is a slot whose feminine half is masculine (or the other way round), and a '{g:' that is not a well-formed slot."""
    problems = []
    bare = SLOT.sub(" \u2039slot\u203a ", text)  # (a mark, not a blank: "बता {g:देती|देता} हूँ" must not read as the bare "बता हूँ")
    if "{g:" in bare:
        problems.append("a {g:...} slot must be {g:FEMININE|MASCULINE}")
    if got := _gender_of(bare):
        problems.append(f"a {'feminine' if got == 'female' else 'masculine' if got == 'male' else 'mixed'} first-person form outside a {{g:F|M}} slot: write it as a slot")
    for female, male in SLOT.findall(text):
        if _gender_of(f"{female} हूँ") == "male" or _gender_of(f"{female} हूँ") == "mixed":
            problems.append(f"the feminine half of {{g:{female}|{male}}} is masculine")
        if _gender_of(f"{male} हूँ") == "female" or _gender_of(f"{male} हूँ") == "mixed":
            problems.append(f"the masculine half of {{g:{female}|{male}}} is feminine")
    return problems


def content_problems(content: dict) -> list[dict]:
    """The slot problems of a whole script, as [{line_id, reasons}] (the shape import_content raises)."""
    out = []
    for entry in (content.get("lines") or []) + (content.get("faq") or []):
        reasons = []
        for mood, variants in (entry.get("text") or {}).items():
            for i, text in enumerate(variants):
                reasons += [f"{mood}[{i}]: {p}" for p in slot_problems(text)]
        if reasons:
            out.append({"line_id": entry.get("id", "?"), "reasons": reasons})
    return out
