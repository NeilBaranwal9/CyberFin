"""Real-time ingestion endpoints, SSE stream, and WebSocket /ws/live-feed."""
from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse

from cyberfin.api.schemas import CyberEventIngestRequest, TransactionIngestRequest
from cyberfin.api.state import get_platform_state
from cyberfin.api.ws_manager import ws_manager

router = APIRouter()


@router.post("/api/v1/ingest/transaction")
async def ingest_transaction(req: TransactionIngestRequest):
    state = get_platform_state()
    result = state.ingest_transaction(req.model_dump())
    await ws_manager.broadcast({"kind": "transaction", **result})
    return result


@router.post("/api/v1/ingest/cyber")
async def ingest_cyber(req: CyberEventIngestRequest):
    state = get_platform_state()
    result = state.ingest_cyber_event(req.model_dump())
    await ws_manager.broadcast({"kind": "cyber_event", **result})
    return result


@router.get("/api/v1/feed/recent")
def recent_feed(limit: int = 40):
    state = get_platform_state()
    return {"events": list(state.recent_feed)[: max(1, min(limit, 100))]}


@router.get("/events")
async def sse_events():
    """Backwards-compatible SSE endpoint emitting recent scored events."""
    state = get_platform_state()

    async def event_gen():
        for item in list(state.recent_feed)[:20]:
            yield f"data: {json.dumps(item)}\n\n"
            await asyncio.sleep(0.01)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


@router.websocket("/ws/live-feed")
async def ws_live_feed(websocket: WebSocket):
    await ws_manager.connect(websocket)
    try:
        while True:
            raw = await websocket.receive_text()
            if raw.strip().lower() == "ping":
                await websocket.send_json({"kind": "pong"})
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
    except Exception:
        ws_manager.disconnect(websocket)
