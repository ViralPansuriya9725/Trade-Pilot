"""
Angel One SmartAPI. Login needs your client code, MPIN and the 6-digit TOTP from your
authenticator app: you type them on the dashboard each day; TradePilot sends them to
Angel One once and stores only the session token it gets back (never the MPIN or TOTP).
Quotes use Angel symbol tokens from Angel's public scrip master (downloaded once a day).
"""

import time
from datetime import datetime
from typing import Dict, List

import httpx

from app.brokers.base import IST, BrokerConnector, BrokerError, BrokerQuote, SessionExpired, pct
from app.brokers.store import jwt_expiry, next_boundary

API = "https://apiconnect.angelone.in"
SCRIP_MASTER = "https://margincalculator.angelone.in/OpenAPI_File/files/OpenAPIScripMaster.json"
INDEX_TOKENS = {"NIFTY": "99926000", "BANKNIFTY": "99926009", "FINNIFTY": "99926037"}


class AngelConnector(BrokerConnector):
    id = "angel"
    name = "Angel One"
    login_kind = "credentials"
    app_fields = [{"key": "api_key", "label": "SmartAPI key", "secret": True},
                  {"key": "client_code", "label": "Client code", "secret": False}]
    docs_url = "https://smartapi.angelone.in/"
    batch_size = 50
    min_interval = 1.0

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._tokens: Dict[str, str] = {}
        self._tokens_loaded = 0.0

    def _headers(self, auth: bool = True) -> dict:
        h = {"Content-Type": "application/json", "Accept": "application/json", "X-UserType": "USER",
             "X-SourceID": "WEB", "X-ClientLocalIP": "127.0.0.1", "X-ClientPublicIP": "127.0.0.1",
             "X-MACAddress": "00:00:00:00:00:00", "X-PrivateKey": self.app().get("api_key", "")}
        if auth:
            h["Authorization"] = f"Bearer {(self.session() or {}).get('access_token', '')}"
        return h

    async def complete_login(self, params: Dict[str, str]) -> dict:
        mpin, totp = (params.get("mpin") or "").strip(), (params.get("totp") or "").strip()
        if not mpin or not totp:
            raise BrokerError("enter your MPIN and the current TOTP code")
        body = {"clientcode": self.app().get("client_code", ""), "password": mpin, "totp": totp}
        async with httpx.AsyncClient(timeout=15) as c:
            resp = await c.post(f"{API}/rest/auth/angelbroking/user/v1/loginByPassword",
                                headers=self._headers(auth=False), json=body)
        del body, mpin, totp          # not kept anywhere
        data = self.check(resp)
        jwt = ((data.get("data") or {}).get("jwtToken") or "").replace("Bearer ", "")
        if not data.get("status") or not jwt:
            raise BrokerError(data.get("message") or "Angel One login failed")
        expires = jwt_expiry(jwt) or next_boundary(datetime.now(IST), 5)
        self.store.save_session(self.id, jwt, expires)
        prof = await self.profile()
        self.store.save_session(self.id, jwt, expires, **prof)
        return prof

    async def profile(self) -> dict:
        async with httpx.AsyncClient(timeout=10) as c:
            resp = await c.get(f"{API}/rest/secure/angelbroking/user/v1/getProfile", headers=self._headers())
        data = self.check(resp)
        if not data.get("status"):
            if str(data.get("errorcode", "")).startswith("AG80"):      # invalid / expired token
                raise SessionExpired(data.get("message") or "token rejected")
            raise BrokerError(data.get("message") or "profile error")
        d = data.get("data") or {}
        return {"user_name": d.get("name"), "user_id": d.get("clientcode")}

    async def _load_tokens(self) -> None:
        if self._tokens and time.monotonic() - self._tokens_loaded < 12 * 3600:
            return
        async with httpx.AsyncClient(timeout=120) as c:
            resp = await c.get(SCRIP_MASTER)
        resp.raise_for_status()
        tokens = {}
        for row in resp.json():
            sym = row.get("symbol") or ""
            if row.get("exch_seg") == "NSE" and sym.endswith("-EQ"):
                tokens[sym[:-3].upper()] = str(row.get("token"))
        if tokens:
            self._tokens, self._tokens_loaded = tokens, time.monotonic()

    async def _fetch(self, symbols: List[str]) -> Dict[str, BrokerQuote]:
        await self._load_tokens()
        names = {}
        for s in symbols:
            tok = INDEX_TOKENS.get(s) or self._tokens.get(s)
            if tok:
                names[tok] = s
        if not names:
            return {}
        async with httpx.AsyncClient(timeout=10) as c:
            resp = await c.post(f"{API}/rest/secure/angelbroking/market/v1/quote/", headers=self._headers(),
                                json={"mode": "FULL", "exchangeTokens": {"NSE": list(names)}})
        data = self.check(resp)
        if not data.get("status"):
            if str(data.get("errorcode", "")).startswith("AG80"):
                raise SessionExpired(data.get("message") or "token rejected")
            raise BrokerError(data.get("message") or "quote error")
        out = {}
        for q in (data.get("data") or {}).get("fetched") or []:
            sym = names.get(str(q.get("symbolToken")))
            if not sym or not q.get("ltp"):
                continue
            ltp, prev = float(q["ltp"]), float(q.get("close") or 0)
            out[sym] = BrokerQuote(sym, ltp, float(q.get("open") or 0), float(q.get("high") or 0),
                                   float(q.get("low") or 0), prev, int(q.get("tradeVolume") or 0),
                                   float(q.get("avgPrice") or 0), float(q.get("percentChange") or pct(ltp, prev)))
        return out
