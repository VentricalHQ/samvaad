"""What the console may choose for a test call: which script version (any STABLE one, not only the live one: a call never uses a draft or a candidate) and, from Track B, which model.
One place for GET /api/call/options, so the console reads every selector from one answer.

A selector is a provider: a function returning a dict that is merged into the answer. The script selector is built in; another track adds its own
with `options.add(provider)` (for example one returning {"models": [...], "default_model": "v2"}) and checks a chosen value in `check`."""
from collections.abc import Callable

from voice_agent.script_store import ScriptStore


def agent_options(llm_ok: Callable[[], bool], suno_up: Callable[[], bool]):
    """The instruction-led mode for CallOptions.add: whether this machine can run one (Sarvam's language model and Suno), and the default instruction."""
    def provider() -> dict:
        from voice_agent.agent import DEFAULT_INSTRUCTION

        return {"agent": {"available": bool(llm_ok()), "suno_up": bool(suno_up()), "default_instruction": DEFAULT_INSTRUCTION}}
    return provider


def samvad_led_options(chooser_available: Callable[[], bool], threshold: Callable[[], float]):
    """The Samvaad-led switch for CallOptions.add: {"samvad_led": bool, "samvad_threshold": float} where samvad_led says whether this machine has a reply chooser to
    lead with; a call that asks for it without one is refused before it starts."""
    def provider() -> dict:
        return {"samvad_led": bool(chooser_available()), "default_samvad_led": True, "samvad_threshold": threshold()}  # (the call bar shows the switch ON by default; no chooser, no lead)

    def check(chosen: dict) -> str | None:
        return "Samvaad-led needs a Chuno (reply chooser) model, and this machine has none" if chosen.get("samvad_led") and not chooser_available() else None

    return provider, check


def samvad_writes_options(available: Callable[[], bool], samvad_up: Callable[[], bool] | None = None, default_backend: Callable[[], str] | None = None,
                          versions: Callable[[], list[str]] | None = None):
    """The "Samvaad writes replies" switch for CallOptions.add: {"samvad_writes": bool (the writer's data files are there), "default_samvad_writes": the same}: on by default when it
    can run, off when its data files are missing. A call that asks for it without them is refused before it starts."""
    def provider() -> dict:
        ok = bool(available())
        return {"samvad_writes": ok, "default_samvad_writes": ok,
                "writer_backends": ["samvad", "sarvam"],  # "Reply writer: Samvaad | Sarvam": samvad = Samvaad's own model with Sarvam as its backup per turn, sarvam = Sarvam alone (both then the script line)
                "default_writer_backend": (default_backend() if default_backend else "sarvam"), "samvad_server_up": bool(samvad_up()) if samvad_up else None,
                **({"writer_versions": list(versions()) if ok else []} if versions else {})}  # the Samvaad writer adapter versions whose server answers now ("Writer version" dropdown, only when Samvaad writes); a call may name one (writer_version) or leave the default

    def check(chosen: dict) -> str | None:
        return "Samvaad writes replies needs its data files (DATA_DIR/reply_writer/train.jsonl and curated.jsonl), and this machine has none" if chosen.get("samvad_writes") and not available() else None

    return provider, check


def listener_options(suno_up: Callable[[], bool] | None = None, default_listener: Callable[[], str] | None = None):
    """The listener switch for CallOptions.add: {"listeners": ["sarvam", "suno"], "default_listener", "suno_server_up"}. A call that asks for Suno while it is down still starts: it uses
    Sarvam's STT and its record says why (listener.reason)."""
    def provider() -> dict:
        return {"listeners": ["sarvam", "suno"], "default_listener": (default_listener() if default_listener else "sarvam"), "suno_server_up": bool(suno_up()) if suno_up else None}

    def check(chosen: dict) -> str | None:
        return f"listener must be sarvam or suno, got {chosen['listener']!r}" if chosen.get("listener") not in (None, "sarvam", "suno") else None

    return provider, check


def speed_options():
    """The "experimental speed" switches for CallOptions.add: {"speed_switches": [...], "default_speed": []}. All OFF unless a call lists them (POST /api/calls "speed": ["cache", ...])."""
    from voice_agent.samvad_writer import SPEED_FLAGS

    def provider() -> dict:
        return {"speed_switches": list(SPEED_FLAGS), "default_speed": []}

    def check(chosen: dict) -> str | None:
        bad = [f for f in (chosen.get("speed") or []) if f not in SPEED_FLAGS]
        return f"unknown speed switch {bad}: choose from {list(SPEED_FLAGS)}" if bad else None

    return provider, check


class CallOptions:
    def __init__(self, store: ScriptStore | None = None):
        self.store = store
        self._providers: list[Callable[[], dict]] = [self._scripts]
        self._checks: list[Callable[[dict], str | None]] = [self._check_script]

    def add(self, provider: Callable[[], dict], check: Callable[[dict], str | None] | None = None) -> None:
        """Another selector. `provider()` -> a dict merged into the options. `check(chosen)` -> a reason the chosen values are wrong, or None;
        `chosen` is what the call-start request carried (script_version, model_version, ...)."""
        self._providers.append(provider)
        if check:
            self._checks.append(check)

    def as_dict(self) -> dict:
        out: dict = {}
        for provider in self._providers:
            out.update(provider())
        return out

    def problem(self, chosen: dict) -> str | None:
        """Why the chosen values cannot be used (an unknown version), or None."""
        return next((reason for check in self._checks if (reason := check(chosen))), None)

    # the script selector
    def _scripts(self) -> dict:
        if self.store is None:
            return {"scripts": [], "default_script": None}
        from voice_agent.personas import DEFAULT, list_personas  # noqa: PLC0415

        versions = self.store.versions()  # newest first
        live = {}
        for p in list_personas():  # a persona's default is its live script in the "own" family, else the other family's (the same rule as store.live and /api/personas; a slotted script serves every persona)
            try:
                live[p.id] = self.store.live(p.id)["version"]
            except KeyError:
                pass
        return {"scripts": [{"version": v["version"], "is_live": v["is_live"], "note": v.get("note", ""), "bump_reason": v.get("bump_reason", ""), "languages": v.get("languages") or {},
                             "status": v["status"], "persona": v["persona"], "family": v["family"]}
                            for v in versions if v.get("status") == "stable"],
                "default_script": live.get(DEFAULT),  # (the default persona's live script: what a call without a persona uses)
                "personas": [{"id": p.id, "name": p.name, "gender": p.gender, "default_script": live.get(p.id), "scripts": self.store.live_scripts(p.id)} for p in list_personas()],  # scripts: the live one of each family [{family, version, label}]
                "default_persona": DEFAULT}

    def _check_script(self, chosen: dict) -> str | None:
        from voice_agent.gender_slots import ANY  # noqa: PLC0415
        from voice_agent.personas import DEFAULT, load_persona  # noqa: PLC0415

        version, persona = chosen.get("script_version"), chosen.get("persona")
        if persona is not None and self.store is not None:
            try:
                load_persona(persona)
            except KeyError:
                return f"unknown persona {persona!r}"
            if version is None:
                try:
                    self.store.live(persona)
                except KeyError:
                    return f"persona {persona} has no live script yet"
        if version is None or self.store is None:
            return None
        try:
            who = next(v["persona"] for v in self.store.versions() if v["version"] == version)
        except StopIteration:
            who = None
        if who is not None and who not in (persona or DEFAULT, ANY):  # (a slotted script, persona any, serves every persona)
            return f"script {version} is written for {who}, not {persona or DEFAULT}"
        try:
            status = self.store.get(version).get("status")
        except KeyError:
            return f"unknown script version {version!r}"
        if status != "stable":
            return f"script {version} is {status}: a call can only use a stable script"
        return None
