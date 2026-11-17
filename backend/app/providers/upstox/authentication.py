"""
Upstox OAuth2 one-click login.

Flow: /api/v1/system/upstox/login -> Upstox login page -> Upstox redirects to the
registered redirect URI (the TradePilot frontend's /callback) with ?code=... ->
frontend forwards to /api/v1/system/upstox/callback -> code is exchanged for an
access token, which is saved (session_store) and used until 03:30 IST next day.
"""

from typing import Any, Dict, Optional
from urllib.parse import urlencode

import httpx

from app.core.config import settings
from . import session_store

UPSTOX_AUTH_URL = "https://api.upstox.com/v2/login/authorization/dialog"
UPSTOX_TOKEN_URL = "https://api.upstox.com/v2/login/authorization/token"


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
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(UPSTOX_TOKEN_URL, data=data, headers=headers)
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
