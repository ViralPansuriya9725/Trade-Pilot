"""
Upstox OAuth2 one-click login.

Flow: /api/v1/system/upstox/login -> Upstox login page -> Upstox redirects to the
registered redirect URI (the TradePilot frontend's /callback) with ?code=... ->
frontend forwards to /api/v1/system/upstox/callback -> code is exchanged for an
access token, which is saved (session_store) and used until 03:30 IST next day.
"""

import asyncio
import logging
from typing import Any, Dict, Optional
from urllib.parse import urlencode

import httpx

from app.core.config import settings
from . import session_store

logger = logging.getLogger(__name__)

UPSTOX_AUTH_URL = "https://api.upstox.com/v2/login/authorization/dialog"
UPSTOX_TOKEN_URL = "https://api.upstox.com/v2/login/authorization/token"
LOGIN_TRIES, LOGIN_RETRY_SECONDS = 4, 2.0        # the internet can stall for a few seconds during a login


class UpstoxAuthenticator:
    def __init__(self):
        self.client_id, self.client_secret, self.redirect_uri = settings.get_upstox_app_credentials()

    def get_token(self) -> Optional[str]:
        return settings.get_upstox_token()

    @property
    def access_token(self) -> Optional[str]:
        return self.get_token()

    def get_login_url(self) -> str:
        if not self.client_id:
            return ""
        query = urlencode({"response_type": "code", "client_id": self.client_id, "redirect_uri": self.redirect_uri})
        return f"{UPSTOX_AUTH_URL}?{query}"

    async def exchange_code_for_token(self, code: str) -> Dict[str, Any]:
        if not (self.client_id and self.client_secret):
            return {"success": False, "error": "Upstox API key/secret not configured"}
        headers = {"accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"}
        data = {
            "code": code,
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "redirect_uri": self.redirect_uri,
            "grant_type": "authorization_code",
        }
        for attempt in range(1, LOGIN_TRIES + 1):
            try:
                async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=6.0)) as client:
                    resp = await client.post(UPSTOX_TOKEN_URL, data=data, headers=headers)
                break
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:      # never reached Upstox: the code is still unused
                logger.warning("Upstox login: could not connect (%s), try %d of %d", type(exc).__name__, attempt, LOGIN_TRIES)
                if attempt == LOGIN_TRIES:
                    return {"success": False, "error": "No internet connection to Upstox. Please connect again."}
                await asyncio.sleep(LOGIN_RETRY_SECONDS)
            except httpx.HTTPError as exc:                                 # may have reached Upstox: the code works only once
                logger.warning("Upstox login: connection lost (%s)", type(exc).__name__)
                return {"success": False, "error": "The connection to Upstox dropped. Please connect again."}
        try:
            res_data = resp.json()
        except ValueError:
            res_data = {}

        if resp.status_code == 200 and res_data.get("access_token"):
            session_store.save(res_data["access_token"], res_data.get("user_name"))
            return {"success": True, "user_name": res_data.get("user_name")}
        return {"success": False, "error": res_data.get("errors") or f"HTTP {resp.status_code}"}

    def is_authenticated(self) -> bool:
        return bool(self.get_token())
