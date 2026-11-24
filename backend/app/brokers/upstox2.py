"""
A second Upstox account (another client ID), with its own API app and one-click login.

Each Upstox API app belongs to one account, so the 2nd account needs its own app
(created while logged in to that account) with this Redirect URL:
    http://127.0.0.1:8000/api/v1/brokers/upstox2/callback
Its session lasts until 03:30 IST like the main Upstox login. Used for live orders and,
if chosen, live stock prices; charts and option chains stay on the main Upstox account.
"""

from datetime import datetime
from typing import Dict, List
from urllib.parse import urlencode

import httpx

from app.brokers.base import IST, BrokerConnector, BrokerError, BrokerQuote, SessionExpired, pct
from app.brokers.store import next_boundary

AUTH = "https://api.upstox.com/v2/login/authorization/dialog"
TOKEN = "https://api.upstox.com/v2/login/authorization/token"
API = "https://api.upstox.com/v2"


def _upstox_error(resp: httpx.Response) -> str:
    """'UDAPI100016 Invalid Credentials' style message from an Upstox error reply."""
    try:
        errs = resp.json().get("errors") or []
    except ValueError:
        errs = []
    if errs and isinstance(errs[0], dict):
        e = errs[0]
        return f"Upstox {resp.status_code}: {e.get('message') or ''} ({e.get('errorCode') or e.get('error_code') or ''})".strip()
    return f"Upstox HTTP {resp.status_code}"


class Upstox2Connector(BrokerConnector):
    id = "upstox2"
    name = "Upstox (2nd account)"
    login_kind = "oauth"
    app_fields = [{"key": "api_key", "label": "API key", "secret": False},
                  {"key": "api_secret", "label": "API secret", "secret": True}]
    docs_url = "https://account.upstox.com/developer/apps"
    batch_size = 450
    min_interval = 1.0

    def _headers(self) -> dict:
        tok = (self.session() or {}).get("access_token")
        if not tok:
            raise SessionExpired("Upstox 2nd account is not logged in")
        return {"Authorization": f"Bearer {tok}", "Accept": "application/json"}

    def login_url(self) -> str:
        key = self.app().get("api_key")
        if not key:
            return ""
        return f"{AUTH}?" + urlencode({"response_type": "code", "client_id": key, "redirect_uri": self.redirect_uri})

    async def complete_login(self, params: Dict[str, str]) -> dict:
        code = params.get("code")
        if not code:
            raise BrokerError(f"login cancelled ({params.get('error') or 'no code'})")
        a = self.app()
        async with httpx.AsyncClient(timeout=15) as c:
            resp = await c.post(TOKEN, headers={"Accept": "application/json",
                                                "Content-Type": "application/x-www-form-urlencoded"},
                                data={"code": code, "client_id": a["api_key"], "client_secret": a["api_secret"],
                                      "redirect_uri": self.redirect_uri, "grant_type": "authorization_code"})
        if resp.status_code >= 400:
            raise BrokerError(_upstox_error(resp))      # Upstox's own reason (e.g. wrong secret, redirect URL, IP)
        data = self.check(resp)
        token = data.get("access_token")
        if not token:
            raise BrokerError(str(data.get("errors") or "no access token in Upstox's reply")[:150])
        # every Upstox token expires at 03:30 IST the next morning
        self.store.save_session(self.id, token, next_boundary(datetime.now(IST), 3, 30),
                                user_name=data.get("user_name"), user_id=data.get("user_id"))
        return {"user_name": data.get("user_name")}

    async def profile(self) -> dict:
        async with httpx.AsyncClient(timeout=10) as c:
            resp = await c.get(f"{API}/user/profile", headers=self._headers())
        d = self.check(resp).get("data") or {}
        return {"user_name": d.get("user_name"), "user_id": d.get("user_id")}

    async def _fetch(self, symbols: List[str]) -> Dict[str, BrokerQuote]:
        from app.providers.factory import get_market_data_provider
        inst = getattr(get_market_data_provider(), "instruments", None)
        keys = {inst.get_instrument_key(s): s for s in symbols} if inst else {}
        keys.pop(None, None)
        if not keys:
            return {}
        async with httpx.AsyncClient(timeout=10) as c:
            resp = await c.get(f"{API}/market-quote/quotes", headers=self._headers(),
                               params={"instrument_key": ",".join(keys)})
        out = {}
        for item in (self.check(resp).get("data") or {}).values():
            sym = keys.get(item.get("instrument_token"))
            ltp = float(item.get("last_price") or 0)
            if not sym or not ltp:
                continue
            ohlc = item.get("ohlc") or {}
            prev = ltp - float(item.get("net_change") or 0) if item.get("net_change") is not None else float(ohlc.get("close") or 0)
            out[sym] = BrokerQuote(sym, ltp, float(ohlc.get("open") or 0), float(ohlc.get("high") or 0),
                                   float(ohlc.get("low") or 0), prev, int(item.get("volume") or 0),
                                   float(item.get("average_price") or 0), pct(ltp, prev))
        return out
