"""Live streaming simulator controls and one-click 5-typology attack injector."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException

from cyberfin.api.schemas import SimulatorStartRequest
from cyberfin.api.state import get_platform_state
from cyberfin.api.ws_manager import ws_manager
from cyberfin.simulator.live_stream import SUPPORTED_TYPOLOGIES, LiveStreamRunner, inject_attack

router = APIRouter(prefix="/api/v1/simulator", tags=["simulator"])

_runner: Optional[LiveStreamRunner] = None


def get_runner() -> LiveStreamRunner:
    global _runner
    if _runner is None:
        _runner = LiveStreamRunner(get_platform_state(), ws_manager.broadcast)
    return _runner


@router.post("/start")
async def start_simulator(req: Optional[SimulatorStartRequest] = None):
    interval = req.interval_seconds if req else 2.0
    runner = get_runner()
    runner.state = get_platform_state()
    return await runner.start(interval_seconds=interval)


@router.post("/stop")
async def stop_simulator():
    return await get_runner().stop()


@router.get("/status")
def simulator_status():
    return {**get_runner().status(), "supported_typologies": list(SUPPORTED_TYPOLOGIES)}


@router.post("/inject/{typology}")
async def inject_live_attack(typology: str):
    if typology.strip().lower() not in SUPPORTED_TYPOLOGIES:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown typology '{typology}'. Valid options: {list(SUPPORTED_TYPOLOGIES)}",
        )
    state = get_platform_state()
    return await inject_attack(typology, state, ws_manager.broadcast)
