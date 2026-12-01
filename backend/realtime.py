"""
Real-Time WebSocket Communication Hub (backend/realtime.py)
Manages active WebSocket connections on `/ws/telemetry`:
- Validates optional JWT `?token=<jwt>` query parameter (closes with 1008 on invalid/expired token)
- Broadcasts live supervisor telemetry and `chat_completed` events to connected clients
- Handles ping/pong heartbeats and clean disconnect cleanup
"""

import asyncio
from typing import Any, Dict, Optional, Set
from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
import jwt

from database import now_iso
from security import decode_access_token

router = APIRouter()


class ConnectionManager:
    def __init__(self) -> None:
        self._connections: Set[WebSocket] = set()

    @property
    def active_count(self) -> int:
        return len(self._connections)

    async def connect(self, websocket: WebSocket, user_id: Optional[str] = None) -> None:
        await websocket.accept()
        self._connections.add(websocket)
        await websocket.send_json(
            {
                "type": "connected",
                "message": "Omniscient AI live telemetry stream connected.",
                "authenticated": bool(user_id),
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
async def websocket_telemetry(
    websocket: WebSocket,
    token: Optional[str] = Query(default=None),
) -> None:
    user_id: Optional[str] = None
    if token:
        try:
            user_id = decode_access_token(token.strip())
        except jwt.PyJWTError:
            await websocket.close(code=1008, reason="Invalid or expired authentication token")
            return

    await ws_manager.connect(websocket, user_id=user_id)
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
