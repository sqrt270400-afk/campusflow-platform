import asyncio
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState

from .database import fetch_all, fetch_one
from .security import SESSION_COOKIE, resolve_token
from .utils import AppError, current_correlation_id, json_value, row_dict, utc_now


class ConnectionManager:
    def __init__(self) -> None:
        self.connections: set[WebSocket] = set()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self.connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self.connections.discard(websocket)

    @property
    def active_count(self) -> int:
        return len(self.connections)

    async def close_all(self) -> int:
        connections = list(self.connections)
        for websocket in connections:
            try:
                await websocket.close(code=1012, reason="演示清理，停止实时消费")
            except (RuntimeError, ConnectionError):
                pass
            self.disconnect(websocket)
        return len(connections)


manager = ConnectionManager()


async def websocket_events(websocket: WebSocket, token: str | None = None) -> None:
    token = token or websocket.cookies.get(SESSION_COOKIE)
    if not token:
        await websocket.close(code=4401, reason="缺少有效会话")
        return
    try:
        actor = resolve_token(token)
    except AppError:
        await websocket.close(code=4401, reason="会话无效或已过期")
        return
    await manager.connect(websocket)
    row = fetch_one("SELECT COALESCE(MAX(id),0) AS value FROM outbox")
    last_id = row["value"] if row else 0
    heartbeat = 0
    await websocket.send_json({"event_type": "connection.status", "status": "CONNECTED", "authenticated": True, "event_replay_from": last_id, "at": utc_now(), "correlation_id": current_correlation_id()})
    try:
        while websocket.client_state == WebSocketState.CONNECTED:
            rows = fetch_all("SELECT * FROM outbox WHERE id>? ORDER BY id LIMIT 100", (last_id,))
            for row in rows:
                item = row_dict(row)
                item["payload"] = json_value(item.pop("payload_json"), {})
                item["outbox_id"] = item["id"]
                last_id = item["id"]
                payload = item["payload"]
                if actor["role"] == "RO" and item["event_type"] in {"observation.created", "observation.calibrated", "simulation.event", "simulation.completed"}:
                    continue
                if actor["role"] == "OPS":
                    if item["event_type"] in {"observation.created", "observation.calibrated"}:
                        continue
                    if item["event_type"] == "workorder.changed" and actor["id"] not in {payload.get("assigned_to"), payload.get("executor_id")}:
                        continue
                await websocket.send_json(item)
            heartbeat += 1
            if heartbeat >= 5:
                await websocket.send_json({"event_type": "connection.heartbeat", "status": "CONNECTED", "authenticated": True, "last_outbox_id": last_id, "at": utc_now()})
                heartbeat = 0
            await asyncio.sleep(1)
    except (WebSocketDisconnect, RuntimeError, ConnectionError):
        manager.disconnect(websocket)
    finally:
        manager.disconnect(websocket)