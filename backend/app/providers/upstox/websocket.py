"""
Upstox Market Data Feed V3 WebSocket Streaming Client.

1. GET /v3/feed/market-data-feed/authorize  -> one-time wss:// URL
2. Connect, send a binary JSON subscribe message ({"method": "sub", "mode": "full", ...})
3. Every frame is a protobuf FeedResponse -> UpstoxProtobufDecoder -> callbacks

The dashboard watchlist, option legs and the F&O stock universe (~220 stocks; the scans need
their volume and day high/low) stream in "full" mode. "ltpc" (price only) is the fallback past
the full-mode limit. Upstox V3 per-user limits: full 1500 / ltpc 2000 when combined.
Reconnects with backoff.
"""

import asyncio
import json
import logging
import uuid
from typing import Any, Callable, Dict, List, Optional, Set

import httpx
import websockets

from .protobuf_decoder import UpstoxProtobufDecoder

logger = logging.getLogger(__name__)

UPSTOX_FEED_AUTH_URL = "https://api.upstox.com/v3/feed/market-data-feed/authorize"
MAX_FULL_KEYS = 1500
MAX_KEYS_PER_CONNECTION = 2000


class UpstoxWebSocketClient:
    def __init__(self, token_getter: Callable[[], Optional[str]]):
        self._token_getter = token_getter
        self.is_running: bool = False
        self.is_connected: bool = False
        self.last_error: Optional[str] = None
        self.last_message_at: Optional[float] = None
        self.active_subscriptions: Set[str] = set()
        self._modes: Dict[str, str] = {}   # instrument_key -> "full" | "ltpc"
        self._callbacks: List[Callable[[Dict[str, Any]], None]] = []
        self._ws = None
        self._task: Optional[asyncio.Task] = None
        self._wake: Optional[asyncio.Event] = None

    def register_callback(self, callback: Callable[[Dict[str, Any]], None]) -> None:
        self._callbacks.append(callback)

    async def get_authorized_url(self) -> Optional[str]:
        token = self._token_getter()
        if not token:
            self.last_error = "No Upstox access token configured"
            return None
        headers = {"Accept": "application/json", "Authorization": f"Bearer {token}"}
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(UPSTOX_FEED_AUTH_URL, headers=headers)
        if resp.status_code != 200:
            self.last_error = f"Feed authorize failed: HTTP {resp.status_code} {resp.text[:200]}"
            return None
        data = resp.json().get("data", {})
        # v3 returns snake_case; accept camelCase too in case of SDK-style responses
        return data.get("authorized_redirect_uri") or data.get("authorizedRedirectUri")

    def start(self) -> None:
        """Start the background connect/listen loop (idempotent)."""
        if self._task is None or self._task.done():
            self.is_running = True
            self._wake = asyncio.Event()  # created inside the running loop (Python 3.9 safe)
            self._task = asyncio.create_task(self._connect_and_listen(), name="upstox-feed")

    def wake(self) -> None:
        """Retry immediately (e.g. right after a fresh Upstox login) instead of waiting out the backoff."""
        if self._wake is not None:
            self._wake.set()

    async def _sleep(self, seconds: float) -> None:
        if self._wake is None:
            await asyncio.sleep(seconds)
            return
        try:
            await asyncio.wait_for(self._wake.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass
        self._wake.clear()

    async def _connect_and_listen(self) -> None:
        backoff = 2.0
        while self.is_running:
            try:
                auth_url = await self.get_authorized_url()
                if not auth_url:
                    logger.warning("Upstox feed: %s; retrying in %.0fs", self.last_error, backoff)
                    await self._sleep(backoff)
                    backoff = min(backoff * 2, 60.0)
                    continue

                async with websockets.connect(auth_url, max_size=None, ping_interval=20) as ws:
                    self._ws = ws
                    self.is_connected = True
                    self.last_error = None
                    backoff = 2.0
                    logger.info("Upstox feed connected (%d instruments)", len(self.active_subscriptions))
                    for mode in ("full", "ltpc"):
                        keys = sorted(k for k in self.active_subscriptions if self._modes.get(k, "full") == mode)
                        if keys:
                            await self._send_sub(keys, mode=mode)

                    async for message in ws:
                        if not isinstance(message, (bytes, bytearray)):
                            continue
                        decoded = UpstoxProtobufDecoder.decode_feed(bytes(message))
                        if not decoded:
                            continue
                        self.last_message_at = asyncio.get_running_loop().time()
                        for cb in self._callbacks:
                            try:
                                cb(decoded)
                            except Exception:
                                logger.exception("Upstox feed callback failed")
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.last_error = f"{type(exc).__name__}: {exc}"
                logger.warning("Upstox feed dropped (%s); reconnecting in %.0fs", self.last_error, backoff)
            finally:
                self.is_connected = False
                self._ws = None
            if self.is_running:
                await self._sleep(backoff)
                backoff = min(backoff * 2, 60.0)

    async def _send_sub(self, instrument_keys: List[str], method: str = "sub", mode: str = "full") -> bool:
        if self._ws is None:
            return False
        data: Dict[str, Any] = {"instrumentKeys": instrument_keys}
        if method != "unsub":
            data["mode"] = mode
        payload = {"guid": uuid.uuid4().hex[:20], "method": method, "data": data}
        try:
            # Upstox requires the subscription request to be sent as a binary frame
            await self._ws.send(json.dumps(payload).encode("utf-8"))
            return True
        except Exception as exc:
            logger.warning("Upstox feed: %s failed: %s", method, exc)
            return False

    async def subscribe(self, instrument_keys: List[str], mode: str = "full") -> bool:
        """Subscribe keys in `mode`. A key already streaming in "ltpc" is upgraded to "full";
        a "full" key is never downgraded."""
        new_keys = []
        for k in dict.fromkeys(instrument_keys):
            if k not in self.active_subscriptions:
                new_keys.append(k)
            elif mode == "full" and self._modes.get(k) == "ltpc":
                new_keys.append(k)   # upgrade
        fresh = [k for k in new_keys if k not in self.active_subscriptions]
        room = MAX_KEYS_PER_CONNECTION - len(self.active_subscriptions)
        if len(fresh) > room:
            logger.warning("Upstox feed: %d keys over the %d-instrument limit dropped", len(fresh) - room, MAX_KEYS_PER_CONNECTION)
            dropped = set(fresh[max(room, 0):])
            new_keys = [k for k in new_keys if k not in dropped]
        if mode == "full":
            full_now = sum(1 for k in self.active_subscriptions if self._modes.get(k, "full") == "full")
            upgrades = [k for k in new_keys if k not in self.active_subscriptions or self._modes.get(k) == "ltpc"]
            if full_now + len(upgrades) > MAX_FULL_KEYS:
                logger.warning("Upstox feed: full-mode limit %d reached; extra keys use ltpc", MAX_FULL_KEYS)
                mode = "ltpc"
        if not new_keys:
            return True
        self.active_subscriptions.update(new_keys)
        for k in new_keys:
            self._modes[k] = mode
        if self._ws is not None:
            return await self._send_sub(new_keys, mode=mode)
        return True  # will be sent on (re)connect

    async def unsubscribe(self, instrument_keys: List[str]) -> bool:
        keys = [k for k in instrument_keys if k in self.active_subscriptions]
        self.active_subscriptions.difference_update(keys)
        for k in keys:
            self._modes.pop(k, None)
        if keys and self._ws is not None:
            return await self._send_sub(keys, method="unsub")
        return True

    async def disconnect(self) -> None:
        self.is_running = False
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                pass
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None
