"""EventBus: in-process pub/sub that feeds the operator console over SSE.

Every event is {"type": str, "data": dict}. publish() is synchronous and must be
called from the event loop thread (CallSession already runs there). Late
subscribers first receive the last 500 events; a new `call.started` clears that
history so a console opened mid-session only replays the current call.

Event types and their `data` payloads:

  call.started  {call_id: str, lead_name: str, mode?: "script"|"natural"}
  stage         {stage: str, status: "pending"|"passed"|"failed"|"skipped"}
                (stage is one of controller.STAGES; the console treats the
                 stage that was last published as "pending" as the current one)
  partial       {text: str}                  customer speech in progress
  turn          {index: int, speaker: "bot"|"customer", text: str, at: float,
                 sentiment: str|None, interrupted: bool, latency_ms: int|None,
                 line_id: str|None, generated?: bool, fallback?: bool}
                (generated: Natural mode wrote this bot line; fallback: Natural mode fell back to the script)
                (index = position in record.turns; re-publishing the same index
                 replaces that turn, e.g. to mark it interrupted or add latency)
  fields        {fields: dict, flags: list[str]}   full snapshot each time
  sentiment     {sentiment: str}             latest customer sentiment
  latency       {turn_index: int, ms: int}
  outcome       {outcome: str, sub_outcome: str|None, lead_score: int|None,
                 summary: str|None, cost_inr: float, generated_turns?: int, fallback_turns?: int,
                 callback_label?: str|None, callback_at?: str|None}
                (callback_at is an ISO-8601 timestamp; callback_label is the customer's own words)
  handover      {}
  call.ended    {call_id: str}
  error         {message: str}
  human_call    {id: str, status: "queued"|"transcribing"|"analysing"|"done"|"failed", suggestions?: int}
                (an uploaded human call moving through its stages; suggestions = count of new library entries once done)
  learning      {call_id: str, lead_name?: str, suggestions: int}
                (published after call.ended once the call has been reviewed for objections worth learning;
                 suggestions = COUNT of new suggested library entries, which the console loads from /api/objections;
                 0 is fine, the console only announces it when it is above 0)
"""
import asyncio
from collections import deque
from collections.abc import AsyncIterator

EVENT_TYPES = frozenset({
    "call.started", "stage", "partial", "turn", "fields", "sentiment",
    "latency", "outcome", "handover", "call.ended", "error", "learning", "human_call",
})
HISTORY_SIZE = 500


class EventBus:
    def __init__(self) -> None:
        self._history: deque[dict] = deque(maxlen=HISTORY_SIZE)
        self._subs: set[asyncio.Queue] = set()

    def publish(self, type: str, data: dict) -> None:
        if type not in EVENT_TYPES:
            raise ValueError(f"unknown event type: {type}")
        event = {"type": type, "data": data}
        if type == "call.started":
            self._history.clear()
        self._history.append(event)
        for q in self._subs:
            q.put_nowait(event)

    async def subscribe(self) -> AsyncIterator[dict]:
        q: asyncio.Queue = asyncio.Queue()
        for event in self._history:
            q.put_nowait(event)
        self._subs.add(q)
        try:
            while True:
                yield await q.get()
        finally:
            self._subs.discard(q)
