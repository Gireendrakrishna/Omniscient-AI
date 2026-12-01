"""
Real-Time WebSocket Communication Hub (backend/realtime.py)
Manages active WebSocket connections and broadcasts live supervisor telemetry,
agent execution events, and system job updates to connected clients on `/ws/telemetry`.
"""

import asyncio
from typing import Any, Dict, Set
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from database import now_iso

router = APIRouter()


class ConnectionManager:
    def __init__(self) -> None:
        self._connections: Set[WebSocket] = set()

    @property
    def active_count(self) -> int:
        return len(self._connections)

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._connections.add(websocket)
        await websocket.send_json(
            {
                "type": "connected",
                "message": "Omniscient AI live telemetry stream connected.",
                "active_clients": self.active_count,
                "timestamp": now_iso(),
            }
        )

    def disconnect(self, websocket: WebSocket) -> None:
        self._connections.discard(websocket)

    async def broadcast(self, event_type: str, payload: Dict[str, Any]) -> None:
        if not self._connections:
            return
        message = {"type": event_type, "payload": payload, "timestamp": now_iso()}
        stale = []
        for ws in list(self._connections):
            try:
                await ws.send_json(message)
            except Exception:
                stale.append(ws)
        for ws in stale:
            self._connections.discard(ws)


ws_manager = ConnectionManager()


@router.websocket("/ws/telemetry")
async def websocket_telemetry(websocket: WebSocket) -> None:
    await ws_manager.connect(websocket)
    try:
        while True:
            raw = await websocket.receive_text()
            if raw.strip().lower() == "ping":
                await websocket.send_json({"type": "pong", "timestamp": now_iso()})
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
    except Exception:
        ws_manager.disconnect(websocket)


def schedule_broadcast(event_type: str, payload: Dict[str, Any]) -> None:
    """Fire-and-forget broadcast safe to call from async route handlers."""
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(ws_manager.broadcast(event_type, payload))
    except RuntimeError:
        pass
