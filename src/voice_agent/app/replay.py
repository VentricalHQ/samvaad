"""Replays a saved call (record.json) onto the EventBus so the console can be built and
checked without a live call. Quacks like CallSession: run(), stop(), take_over()."""
import asyncio
import json
from pathlib import Path

from voice_agent.events import EventBus
from voice_agent.flow.controller import STAGES as CONTROLLER_STAGES

STAGES = list(CONTROLLER_STAGES)  # same order the live controller uses
MAX_GAP_S = 3.0


class ReplaySession:
    def __init__(self, bus: EventBus, path: Path, speed: float = 1.0):
        self.bus = bus
        self.rec = json.loads(Path(path).read_text())
        self.speed = speed
        self._stop = asyncio.Event()

    def stop(self) -> None:
        self._stop.set()

    def take_over(self) -> None:
        self.bus.publish("handover", {})
        self._stop.set()

    async def _sleep(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self._stop.wait(), min(seconds, MAX_GAP_S) / self.speed)
        except asyncio.TimeoutError:
            pass

    async def run(self) -> None:
        rec, bus = self.rec, self.bus
        bus.publish("call.started", {"call_id": rec["call_id"], "lead_name": rec["lead_name"], "mode": rec.get("mode", "script")})
        stage_idx = 0
        bus.publish("stage", {"stage": STAGES[0], "status": "pending"})
        fields = list(rec.get("fields", {}).items())
        shown: dict = {}
        per_turn = max(1, -(-len(fields) // max(1, sum(t["speaker"] == "customer" for t in rec["turns"]))))
        prev_at = rec["turns"][0]["at"] if rec["turns"] else 0.0
        for i, t in enumerate(rec["turns"]):
            if self._stop.is_set():
                break
            await self._sleep(t["at"] - prev_at)
            prev_at = t["at"]
            if t["speaker"] == "customer":
                words = t["text"].split()
                for n in (max(1, len(words) // 2), len(words)):
                    bus.publish("partial", {"text": " ".join(words[:n])})
                    await self._sleep(0.3)
            bus.publish("turn", {
                "index": i, "speaker": t["speaker"], "text": t["text"], "at": t["at"],
                "sentiment": t.get("sentiment"), "interrupted": t.get("interrupted", False),
                "latency_ms": t.get("latency_ms"), "line_id": t.get("line_id"),
                "generated": bool(t.get("generated", False)), "fallback": bool(t.get("fallback", False)),
            })
            if t.get("latency_ms") is not None:
                bus.publish("latency", {"turn_index": i, "ms": t["latency_ms"]})
            if t["speaker"] == "customer":
                if t.get("sentiment"):
                    bus.publish("sentiment", {"sentiment": t["sentiment"]})
                for k, v in fields[len(shown):len(shown) + per_turn]:
                    shown[k] = v
                bus.publish("fields", {"fields": dict(shown), "flags": []})
                # Original stage timing isn't stored, so walk the tracker one step per turn.
                last = STAGES.index(rec["stage"]) if rec.get("stage") in STAGES else 0
                if stage_idx < last:
                    bus.publish("stage", {"stage": STAGES[stage_idx], "status": "passed"})
                    stage_idx += 1
                    bus.publish("stage", {"stage": STAGES[stage_idx], "status": "pending"})
        if not self._stop.is_set():
            bus.publish("fields", {"fields": rec.get("fields", {}), "flags": rec.get("flags", [])})
            last = STAGES.index(rec["stage"]) if rec.get("stage") in STAGES else stage_idx
            for i in range(stage_idx, last):  # catch the tracker up to the saved final stage
                bus.publish("stage", {"stage": STAGES[i], "status": "passed"})
            failed = str(rec.get("outcome")) not in ("qualified", "callback")
            bus.publish("stage", {"stage": STAGES[max(last, stage_idx)], "status": "failed" if failed else "passed"})
            bus.publish("outcome", {
                "outcome": rec.get("outcome"), "sub_outcome": rec.get("sub_outcome"),
                "lead_score": rec.get("lead_score"), "summary": rec.get("summary"),
                "cost_inr": rec.get("cost_inr", 0.0),
                "generated_turns": rec.get("generated_turns", 0), "fallback_turns": rec.get("fallback_turns", 0),
                "callback_label": rec.get("callback_label"), "callback_at": rec.get("callback_at"),
            })
        bus.publish("call.ended", {"call_id": rec["call_id"]})
