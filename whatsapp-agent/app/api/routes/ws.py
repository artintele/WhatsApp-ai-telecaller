"""WebSocket live updates for the operator dashboard.

Authenticates the same session cookie as the REST API (closes 4401 if absent),
then streams events published by mutation endpoints.

Phase: 4.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder

from app.api.deps import SESSION_COOKIE, get_hub
from app.core.config import Settings, get_settings
from app.core.security import verify_session

router = APIRouter()


@router.websocket("/ws")
async def ws_updates(websocket: WebSocket, settings: Settings = Depends(get_settings), hub=Depends(get_hub)):
    if not verify_session(websocket.cookies.get(SESSION_COOKIE), secret=settings.secret_key):
        await websocket.close(code=4401)
        return

    await websocket.accept()
    queue = hub.subscribe()
    try:
        await websocket.send_json({"type": "connected", "payload": {}})
        while True:
            event = await queue.get()
            await websocket.send_json(jsonable_encoder(event))
    except WebSocketDisconnect:
        pass
    finally:
        hub.unsubscribe(queue)
