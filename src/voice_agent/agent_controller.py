"""The instruction-led agent as a call's controller (ITT-112): the live call session asks it what to say, exactly as it asks the scripted Controller, and gets a Reply back.
It wraps an AgentSession (agent.py), keeps the call record up to date (what the customer told us, the stage, the outcome) and never speaks by itself: how the words
reach the customer is the call's Voice (voice.py).

The language model is a blocking call, so it runs in a thread; one turn at a time (a lock), and a turn that takes too long is answered with a safe line.
"""
import asyncio
import threading

from voice_agent.agent import SAFE_REPLY, AgentSession, AgentTurn
from voice_agent.flow.controller import Reply, Utterance
from voice_agent.flow.record import Outcome

TURN_TIMEOUT_S = 10.0
REASK = "माफ़ कीजिए, मुझे ठीक से सुनाई नहीं दिया। क्या आप दोबारा बोल सकते हैं?"
GOODBYE_SILENT = "लगता है अभी बात करना ठीक नहीं है। मैं बाद में संपर्क करूँगी। धन्यवाद।"

# The furthest the customer has told us, in the order a lead-qualification call asks. It drives the console's stage display; nothing else reads it.
PROGRESS = (("slot", "slot"), ("timeline", "timeline"), ("roof_area_sqft", "roof_area"), ("roof_type", "roof_type"), ("noc_ok", "noc"),
            ("property_type", "property"), ("meter_status", "meter"), ("bill_amount", "bill"))


def stage_of(fields: dict, ended: bool, turns: int) -> str:
    if ended:
        return "ended"
    for key, stage in PROGRESS:
        if key in fields:
            return stage
    return "interest" if turns else "identity"


def outcome_of(agent: AgentSession, turn: AgentTurn | None) -> tuple[Outcome, str] | None:
    """How the call ended, from what the agent learned and the code's own gate verdict. None when there is nothing to say (the call's default applies)."""
    f, gate = agent.fields, agent.gate
    if turn is not None and "do_not_call" in turn.policy:
        return Outcome.DO_NOT_CALL, "Do Not Call"
    if gate["status"] == "not_qualified":
        return Outcome.NOT_QUALIFIED, gate["reason"] or "Not Qualified"
    if gate["status"] == "future_follow_up":
        return Outcome.CALLBACK, "Future Follow Up"
    if gate["status"] == "routed":
        return Outcome.CALLBACK, "Routed - Society/Commercial"
    if f.get("callback_time"):
        return Outcome.CALLBACK, "Call Back - Interested"
    if gate["status"] == "qualified" and f.get("slot"):
        return Outcome.QUALIFIED, "Meeting Scheduled"
    if f.get("interested") is False:
        return Outcome.NOT_QUALIFIED, "Not Interested"
    if gate["status"] == "qualified":
        return Outcome.CALLBACK, "Qualified - slot pending"
    return None


class AgentController:
    def __init__(self, agent: AgentSession, record, timeout_s: float = TURN_TIMEOUT_S):
        self.agent, self.record, self.timeout_s = agent, record, timeout_s
        self._lock = threading.Lock()
        self._said = 0
        self._silences = 0

    # ---- what the session calls ----
    def start(self) -> Reply:
        raise RuntimeError("an instruction-led call starts with astart(): the model's opening is a blocking call")

    async def astart(self) -> Reply:
        return self._reply(await self._ask(self.agent.opening))

    async def on_customer(self, text: str) -> Reply:
        self._silences = 0
        turn = await self._ask(self.agent.turn, text)
        customer = next((t for t in reversed(self.record.turns) if t.speaker == "customer"), None)
        if customer is not None:
            customer.intent, customer.source = turn.intent, "agent"
        return self._reply(turn)

    def on_silence(self) -> Reply:
        """Nothing was heard (or it was not clear enough to trust): ask once more, then end the call kindly."""
        self._silences += 1
        if self._silences < 2:
            return self._speak(REASK)
        self.record.outcome, self.record.sub_outcome = Outcome.CALLBACK, "No response"
        self.record.stage = "ended"
        return self._speak(GOODBYE_SILENT, end=True)

    def extra_cost_inr(self) -> float:
        return float(self.agent.spent_inr)

    # ---- inside ----
    async def _ask(self, fn, *args) -> AgentTurn:
        def call():
            with self._lock:  # a turn that timed out may still be running in its thread: the next one waits for it
                return fn(*args)

        try:
            return await asyncio.wait_for(asyncio.to_thread(call), self.timeout_s)
        except asyncio.TimeoutError:
            if "agent_timeout" not in self.record.flags:
                self.record.flags.append("agent_timeout")
            return AgentTurn(SAFE_REPLY, "fallback", policy=["timeout"], gate=dict(self.agent.gate))

    def _speak(self, text: str, end: bool = False) -> Reply:
        self._said += 1
        return Reply([Utterance(f"agent:{self._said}", text, "warm", None)], end_call=end, branch="agent", decided_by="agent")

    def _reply(self, turn: AgentTurn) -> Reply:
        agent, record = self.agent, self.record
        record.fields.update({k: v for k, v in agent.fields.items()})
        if agent.fields.get("slot"):
            record.fields.setdefault("slot_label", agent.fields["slot"])
        if agent.fields.get("callback_time"):
            record.fields.setdefault("callback_label", agent.fields["callback_time"])
        ended = bool(turn.end_call) or agent.ended
        record.stage = stage_of(agent.fields, ended, sum(1 for t in record.turns if t.speaker == "customer"))
        if ended:
            record.stage = "ended"
            result = outcome_of(agent, turn)
            if result is not None:
                record.outcome, record.sub_outcome = result
        return self._speak(turn.reply, end=ended)
