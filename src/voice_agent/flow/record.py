import logging
from dataclasses import asdict, dataclass, field, fields
from enum import StrEnum
from typing import Any, Literal

log = logging.getLogger(__name__)


class Outcome(StrEnum):
    QUALIFIED = "qualified"
    NOT_QUALIFIED = "not_qualified"
    CALLBACK = "callback"
    WRONG_NUMBER = "wrong_number"
    DO_NOT_CALL = "do_not_call"
    HANDOVER = "handover"
    CALL_NOT_CONNECTED = "call_not_connected"


def _known(cls, data: dict[str, Any]) -> dict[str, Any]:
    names = {f.name for f in fields(cls)}
    extra = sorted(set(data) - names)
    if extra:
        log.debug("%s: ignoring unknown keys %s", cls.__name__, extra)
    return {k: v for k, v in data.items() if k in names}


@dataclass
class Turn:
    speaker: Literal["bot", "customer"]
    text: str
    at: float
    line_id: str | None = None
    sentiment: str | None = None
    interrupted: bool = False
    latency_ms: int | None = None
    listener: str | None = None  # customer turns: which listener heard it ("sarvam" | "suno")
    stt_corrections: list | None = None  # customer turns heard by Suno: keyterm corrections made to the text [{from, to, score, kind}]
    stt_fallback: dict | None = None  # customer turns heard by Sarvam although the call's listener is Suno: {text, reason (low_confidence | language), suno_text, suno_confidence, audio_s, ms}
    stt_confidence: dict | None = None  # customer turns heard by Suno: {mean, min, tokens} (CTC probabilities)
    stt_ms: int | None = None  # customer turns: from the end of the speech (the endpointer's speech-ended) to the final transcript
    writer: dict | None = None  # Samvaad writes replies: {source: written|fallback, reason, example_ids, ms, label} for the turn the writer was asked about
    generated: bool = False  # Natural mode: the responder wrote this bot turn's text
    fallback: bool = False  # Natural mode: the responder fell back to the scripted line for this turn
    intent: str | None = None  # customer turns: what the controller took this for (answer, objection, question, dont_know, other...)
    detected: str | None = None  # ... the objection type or the question id behind it
    source: str | None = None  # ... "parser" or "llm"
    candidates: list[str] | None = None  # bot turns: the approved line ids the controller could have said (Reply.candidates), for the reply chooser
    branch: str | None = None  # bot turns: the kind of move (Reply.branch)
    decided_by: str | None = None  # bot turns: "samvad" if the reply chooser's pick was said, else "script"
    sensitive: bool = False  # customer turns: operational data was said here (an owner's name or number): the text is masked, the value is in the fields
    stage: str | None = None  # customer turns: the call stage when they spoke
    topic: str | None = None  # ... what the call was about: the Q&A topic just answered, else the stage (controller.current_topic)
    chooser: dict | None = None  # customer turns: the reply chooser's shadow reading of the reply to this turn (Track B): {candidates, controller_pick, ranked, agree, ...}
    guess: dict | None = None  # customer turns, experimental speed: the next-line guess made on the partials {guess_hit, label, line_id, kind, partials, prewarm_ms, ms_saved}
    shadow: dict | None = None  # the shadow classifier's reading of this customer turn ({label, ...}), compared with the live one after the call


@dataclass
class CallRecord:
    call_id: str
    lead_name: str
    started_at: float
    stage: str = "opening"
    fields: dict[str, Any] = field(default_factory=dict)
    flags: list[str] = field(default_factory=list)
    attempts: dict[str, int] = field(default_factory=dict)
    turns: list[Turn] = field(default_factory=list)
    outcome: Outcome | None = None
    sub_outcome: str | None = None
    ended_at: float | None = None
    lead_score: int | None = None
    summary: str | None = None
    cost_inr: float = 0.0
    mode: str = "script"  # "script" or "natural": how the bot words its lines, set per call
    generated_turns: int = 0  # Natural mode: bot turns the responder worded
    fallback_turns: int = 0  # Natural mode: bot turns that fell back to the scripted line
    script: dict[str, str] | None = None  # which script ran: {version, hash, questions_hash, objections_hash}
    writer_cost_inr: float = 0.0  # Samvaad writes replies: what the writer's chat calls cost on this call (also part of cost_inr)
    writer_turns: int = 0  # ... and how many bot turns the writer was asked about
    writer_used: dict[str, int] = field(default_factory=dict)  # ... and who said them: {"samvad": n, "sarvam": n, "script": n} (the call summary's shares)
    samvad: dict | None = None  # Samvaad-led: {choices, applied, share}: the turns with a real choice and how many of them Samvaad decided
    persona: str | None = None  # who spoke on this call (a persona id) and the name it went by
    persona_version: str | None = None  # the Bots-tab version of the persona that spoke ("yaml": the file in content/personas/)
    agent_name: str | None = None
    listener: dict[str, Any] | None = None  # which listener heard this call: {requested, used: "sarvam"|"suno", reason} (reason when Suno was asked for and Sarvam's STT was used instead)
    models: dict[str, Any] | None = None  # the Samvaad models this call ran with: {bundle, intent, chooser} versions (Track B)
    turn_taking: dict[str, Any] | None = None  # {stt_silence_ms, backchannel}: how this call took turns (Track B), for comparing settings
    app_settings: dict[str, Any] | None = None  # the effective Settings-page values this call ran with (the defaults, with what the call chose on top)
    speculative: dict[str, Any] | None = None  # TTS made ahead of need, in characters and ₹ (all of it is in cost_inr): {chars, cost_inr, guess_chars, guess_cost_inr, wasted_guess_*}
    hold: dict[str, Any] | None = None  # {"stage", "since"}: the customer asked for a moment ("ek minute, dekh ke batata hoon")

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["outcome"] = self.outcome.value if self.outcome else None
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "CallRecord":
        """Tolerant of records written by other versions: keys this version does not know are ignored (and logged at debug)."""
        d = _known(cls, dict(d))
        d["turns"] = [Turn(**_known(Turn, dict(t))) for t in d.get("turns", [])]
        d["outcome"] = Outcome(d["outcome"]) if d.get("outcome") else None
        return cls(**d)
