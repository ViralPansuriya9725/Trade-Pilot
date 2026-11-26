"""
Order side of the Upstox API, used only when Live Trading is ON with broker = Upstox.
TradePilot's positions already carry Upstox instrument keys, so no contract lookup is needed.
"""

from typing import Optional

import httpx

from app.brokers.base import BrokerError, SessionExpired

HFT = "https://api-hft.upstox.com/v2"
API = "https://api.upstox.com/v2"

# Upstox reports these lower-case; mapped to the same words Kite uses
STATUS = {"complete": "COMPLETE", "rejected": "REJECTED", "cancelled": "CANCELLED"}


class UpstoxOrders:
    def __init__(self, token_getter, name: str = "upstox"):
        self._token = token_getter
        self.name = name                      # "upstox" (main account) or "upstox2" (2nd account)

    @property
    def connected(self) -> bool:
        return bool(self._token())

    def _headers(self) -> dict:
        tok = self._token()
        if not tok:
            raise SessionExpired("Upstox is not logged in")
        return {"Authorization": f"Bearer {tok}", "Accept": "application/json", "Content-Type": "application/json"}

    @staticmethod
    def _check(resp: httpx.Response) -> dict:
        if resp.status_code == 401:
            raise SessionExpired("Upstox login expired")
        try:
            data = resp.json()
        except ValueError:
            raise BrokerError(f"Upstox HTTP {resp.status_code}")
        if resp.status_code >= 400 or data.get("status") == "error":
            errs = data.get("errors") or []
            msg = errs[0].get("message") if errs and isinstance(errs[0], dict) else data.get("message")
            raise BrokerError(f"Upstox: {msg or resp.status_code}")
        return data

    async def find(self, pos: dict) -> dict:
        key = pos.get("instrument_key")
        if not key:
            raise BrokerError("position has no Upstox instrument key")
        if pos.get("exchange") == "MCX" or key.startswith("MCX"):
            from app.paper_trading.mcx import mcx_master
            await mcx_master.ensure()
            row = mcx_master.by_key.get(key)
            if not row:
                raise BrokerError(f"{pos['symbol']} not in the MCX contract list")
            tick = row.get("tick") or 0.05
            # MCX: order quantity = lots x the contract's lot_size (Upstox's own unit)
            return {"symbol": key, "exchange": "MCX", "tick": tick, "per_lot": int(row.get("lot_size") or 1)}
        return {"symbol": key, "exchange": "NFO", "tick": 0.05, "per_lot": None}

    async def place(self, symbol: str, exchange: str, side: str, quantity: int, price: float,
                    intraday: bool = False) -> str:
        body = {"quantity": int(quantity), "product": "I" if intraday else "D", "validity": "DAY", "price": round(price, 2),
                "tag": "TradePilot", "instrument_token": symbol, "order_type": "LIMIT",
                "transaction_type": side, "disclosed_quantity": 0, "trigger_price": 0, "is_amo": False}
        async with httpx.AsyncClient(timeout=15) as c:
            resp = await c.post(f"{HFT}/order/place", headers=self._headers(), json=body)
        data = self._check(resp).get("data") or {}
        oid = data.get("order_id") or (data.get("order_ids") or [None])[0]
        if not oid:
            raise BrokerError("Upstox returned no order id")
        return str(oid)

    async def status(self, order_id: str) -> dict:
        async with httpx.AsyncClient(timeout=10) as c:
            resp = await c.get(f"{API}/order/details", headers=self._headers(), params={"order_id": order_id})
        d = self._check(resp).get("data") or {}
        raw = str(d.get("status") or "").lower()
        return {"status": STATUS.get(raw, raw.upper() or "UNKNOWN"), "filled": int(d.get("filled_quantity") or 0),
                "avg_price": float(d.get("average_price") or 0), "message": d.get("status_message") or ""}

    async def cancel(self, order_id: str) -> None:
        async with httpx.AsyncClient(timeout=10) as c:
            resp = await c.delete(f"{HFT}/order/cancel", headers=self._headers(), params={"order_id": order_id})
        self._check(resp)


def upstox_orders(account: str = "upstox") -> UpstoxOrders:
    if account == "upstox2":
        from app.brokers.hub import broker_hub
        return UpstoxOrders(lambda: (broker_hub.store.session("upstox2") or {}).get("access_token"), name="upstox2")
    from app.core.config import settings
    return UpstoxOrders(settings.get_upstox_token)
