"""
DhanHQ v2: you create an access token in the Dhan web app (My Profile -> DhanHQ Trading APIs)
and paste it on the dashboard together with your Dhan client ID. Quotes use Dhan security IDs,
mapped from Dhan's public scrip master (downloaded once a day).
"""

import csv
import io
import time
from datetime import datetime, timedelta
from typing import Dict, List

import httpx

from app.brokers.base import IST, BrokerConnector, BrokerError, BrokerQuote, pct
from app.brokers.store import jwt_expiry

API = "https://api.dhan.co/v2"
SCRIP_MASTER = "https://images.dhan.co/api-data/api-scrip-master.csv"
INDEX_IDS = {"NIFTY": "13", "BANKNIFTY": "25", "FINNIFTY": "27"}


class DhanConnector(BrokerConnector):
    id = "dhan"
    name = "Dhan"
    login_kind = "token"
    app_fields = [{"key": "client_id", "label": "Dhan client ID", "secret": False}]
    docs_url = "https://web.dhan.co"
    batch_size = 1000
    min_interval = 1.1

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._ids: Dict[str, str] = {}
        self._ids_loaded = 0.0

    def _headers(self) -> dict:
        s = self.session() or {}
        return {"access-token": s.get("access_token", ""), "client-id": self.app().get("client_id", ""),
                "Content-Type": "application/json", "Accept": "application/json"}

    async def complete_login(self, params: Dict[str, str]) -> dict:
        token = (params.get("access_token") or "").strip()
        if not token:
            raise BrokerError("paste the access token from the Dhan web app")
        expires = jwt_expiry(token) or (datetime.now(IST) + timedelta(hours=24))
        self.store.save_session(self.id, token, expires)
        try:
            prof = await self.profile()
        except BrokerError:
            self.store.clear_session(self.id)
            raise
        self.store.save_session(self.id, token, expires, **prof)
        return prof

    async def profile(self) -> dict:
        async with httpx.AsyncClient(timeout=10) as c:
            resp = await c.get(f"{API}/profile", headers=self._headers())
        d = self.check(resp)
        return {"user_name": d.get("dhanClientId"), "user_id": d.get("dhanClientId")}

    async def _load_ids(self) -> None:
        if self._ids and time.monotonic() - self._ids_loaded < 12 * 3600:
            return
        async with httpx.AsyncClient(timeout=60) as c:
            resp = await c.get(SCRIP_MASTER)
        resp.raise_for_status()
        ids = {}
        for row in csv.DictReader(io.StringIO(resp.text)):
            if row.get("SEM_EXM_EXCH_ID") == "NSE" and row.get("SEM_SEGMENT") == "E" \
                    and row.get("SEM_SERIES") == "EQ":
                ids[row["SEM_TRADING_SYMBOL"].upper()] = row["SEM_SMST_SECURITY_ID"]
        if ids:
            self._ids, self._ids_loaded = ids, time.monotonic()

    async def _fetch(self, symbols: List[str]) -> Dict[str, BrokerQuote]:
        await self._load_ids()
        eq = {self._ids[s]: s for s in symbols if s not in INDEX_IDS and s in self._ids}
        idx = {INDEX_IDS[s]: s for s in symbols if s in INDEX_IDS}
        body = {}
        if eq:
            body["NSE_EQ"] = [int(i) for i in eq]
        if idx:
            body["IDX_I"] = [int(i) for i in idx]
        if not body:
            return {}
        async with httpx.AsyncClient(timeout=10) as c:
            resp = await c.post(f"{API}/marketfeed/quote", headers=self._headers(), json=body)
        data = self.check(resp)
        if data.get("status") not in (None, "success"):
            raise BrokerError(str(data.get("remarks") or data)[:150])
        out = {}
        for seg, names in (("NSE_EQ", eq), ("IDX_I", idx)):
            for sid, q in ((data.get("data") or {}).get(seg) or {}).items():
                sym = names.get(str(sid))
                if not sym or not q.get("last_price"):
                    continue
                ohlc = q.get("ohlc") or {}
                ltp, prev = float(q["last_price"]), float(ohlc.get("close") or 0)
                out[sym] = BrokerQuote(sym, ltp, float(ohlc.get("open") or 0), float(ohlc.get("high") or 0),
                                       float(ohlc.get("low") or 0), prev, int(q.get("volume") or 0),
                                       float(q.get("average_price") or 0), pct(ltp, prev))
        return out
