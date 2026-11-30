"""Human-likeness scorecards (Track B): GET /api/calls/{id}/scorecard and GET /api/scorecards?script=&samvad_led=  (see voice_agent.scorecard).
Read-only over the saved calls (a scan of DATA_DIR/calls) and the cached human benchmark (DATA_DIR/scorecards/benchmark.json, made locally with
python -m voice_agent.scorecard --benchmark and copied to the pod)."""
import json
from pathlib import Path

from fastapi import APIRouter, HTTPException

from voice_agent import scorecard
from voice_agent.store import CallStore


def create_router(store: CallStore, data_dir: str | Path = "data") -> APIRouter:
    router = APIRouter()
    bench_path = Path(data_dir) / "scorecards" / "benchmark.json"

    def benchmark() -> dict | None:
        try:
            return json.loads(bench_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    @router.get("/api/calls/{call_id}/scorecard")
    def call_card(call_id: str):
        try:
            record = store.load(call_id)
        except (FileNotFoundError, ValueError):
            raise HTTPException(404, "call not found")
        card = scorecard.call_scorecard(record)
        card.pop("latencies_ms")
        return {**card, "targets": scorecard.TARGETS, "definitions": scorecard.DEFINITIONS, "benchmark": benchmark()}

    @router.get("/api/scorecards")
    def aggregate(script: str | None = None, samvad_led: str | None = None):
        if samvad_led not in (None, "true", "false"):
            raise HTTPException(422, "samvad_led is true or false")
        cards = []
        for row in store.list():
            try:
                cards.append(scorecard.call_scorecard(store.load(row["id"])))
            except Exception:  # an unreadable record is skipped
                continue
        groups = [g for g in scorecard.aggregate(cards)
                  if (script is None or g["script_version"] == script) and (samvad_led is None or g["samvad_led"] == (samvad_led == "true"))]
        return {"groups": groups, "targets": scorecard.TARGETS, "definitions": scorecard.DEFINITIONS, "benchmark": benchmark()}

    return router
