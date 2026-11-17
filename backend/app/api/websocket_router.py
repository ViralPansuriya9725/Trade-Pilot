"""
WebSocket Connection Manager and Live Event Broadcast Hub.
Broadcasting real-time market ticks, SwiftTrend transitions, paper trades, and status.
"""

from typing import List, Dict, Set, Any
import json
import asyncio
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

router = APIRouter()


class WebSocketHub:
    def __init__(self):
        self.active_connections: List[WebSocket] = []
        self.channel_subscriptions: Dict[str, Set[WebSocket]] = {
            "ticks": set(),
            "signals": set(),
            "paper_trades": set(),
            "market_status": set(),
        }

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self.active_connections.append(websocket)
        # Default subscriptions to all channels
        for channel in self.channel_subscriptions.values():
            channel.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
        for channel in self.channel_subscriptions.values():
            channel.discard(websocket)

    async def broadcast_channel(self, channel_name: str, payload: Dict[str, Any]) -> None:
        clients = list(self.channel_subscriptions.get(channel_name, []))
        if not clients:
            return

        text = json.dumps({"channel": channel_name, "data": payload})
        for ws in clients:
            try:
                await ws.send_text(text)
            except Exception:
                pass


ws_hub = WebSocketHub()


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await ws_hub.connect(websocket)
    try:
        while True:
            data = await websocket.receive_text()
            try:
                msg = json.loads(data)
                action = msg.get("action")
                channel = msg.get("channel")
                if action == "ping":
                    await websocket.send_text(json.dumps({"type": "pong"}))
            except Exception:
                pass
    except WebSocketDisconnect:
        ws_hub.disconnect(websocket)
