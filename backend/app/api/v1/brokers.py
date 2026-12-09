"""
Broker connections: Upstox (main data) plus Zerodha, Fyers, Dhan and Angel One for live prices.
Paper trading only: nothing here places orders.
"""

from typing import Dict, List, Optional
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel

from app.brokers.base import BrokerError
from app.brokers.hub import SOURCES, broker_hub, to_quote_schema
from app.core.config import settings
from app.providers.factory import get_market_data_provider

router = APIRouter(prefix="/brokers", tags=["Brokers"])


def _broker(broker_id: str):
    b = broker_hub.get(broker_id)
    if b is None:
        raise HTTPException(status_code=404, detail=f"Unknown broker {broker_id}")
    return b


def _upstox_live() -> bool:
    p = get_market_data_provider()
    auth, ws = getattr(p, "auth", None), getattr(p, "ws", None)
    return bool(auth and auth.get_token() and ws and ws.is_connected)


@router.get("")
async def list_brokers():
    from app.providers.upstox import session_store
    s = session_store.load_valid()
    out = broker_hub.status(_upstox_live())
    out["upstox"] = {"id": "upstox", "name": broker_hub.display_name("upstox"), "default_name": "Upstox",
                     "connected": bool(settings.get_upstox_token()),
                     "feed_connected": _upstox_live(), "user_name": (s or {}).get("user_name"),
                     "expires_at": (s or {}).get("expires_at"), "login_path": "/api/v1/system/upstox/login"}
    out["sources"] = list(SOURCES)
    out["last_used"] = broker_hub.last_source
    return out


class RenameBody(BaseModel):
    name: str = ""          # empty: back to the default name


@router.post("/{broker_id}/name")
async def rename_broker(broker_id: str, body: RenameBody):
    """Give a broker your own name (shown on the Brokers tab, in Live Trading and the header)."""
    try:
        return {"id": broker_id, "name": broker_hub.rename(broker_id, body.name)}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


class AppDetails(BaseModel):
    fields: Dict[str, Optional[str]]


@router.post("/{broker_id}/app")
async def save_app(broker_id: str, body: AppDetails):
    """Save the broker's API app details (API key, secret, client id). Kept in a private local file."""
    b = _broker(broker_id)
    allowed = {f["key"] for f in b.app_fields}
    unknown = set(body.fields) - allowed
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown field(s): {', '.join(sorted(unknown))}")
    broker_hub.store.save_app(broker_id, body.fields)
    return b.status()


@router.delete("/{broker_id}/app")
async def remove_broker(broker_id: str):
    _broker(broker_id)
    broker_hub.store.clear_session(broker_id)
    broker_hub.store.clear_app(broker_id)
    return {"removed": broker_id}


@router.get("/{broker_id}/login")
async def start_login(broker_id: str):
    """OAuth brokers (Zerodha, Fyers): sends the browser to the broker's login page."""
    b = _broker(broker_id)
    url = b.login_url() if b.configured else ""
    if not url:
        return HTMLResponse(f"<h3>{b.name}: add your API details on the TradePilot dashboard first.</h3>", status_code=400)
    return RedirectResponse(url, status_code=302)


@router.get("/{broker_id}/callback")
async def oauth_callback(broker_id: str, request: Request):
    """The broker's login page sends you back here; the session is saved and you return to the dashboard."""
    b = _broker(broker_id)
    try:
        res = await b.complete_login(dict(request.query_params))
        q = {"broker": broker_id, "result": "connected", "user": res.get("user_name") or ""}
    except BrokerError as exc:
        q = {"broker": broker_id, "result": "error", "reason": str(exc)[:200]}
    except Exception as exc:
        q = {"broker": broker_id, "result": "error", "reason": type(exc).__name__}
    return RedirectResponse(f"{settings.FRONTEND_URL}/?{urlencode(q)}", status_code=302)


class LoginBody(BaseModel):
    access_token: Optional[str] = None      # Dhan
    mpin: Optional[str] = None              # Angel One (sent to Angel once, never stored)
    totp: Optional[str] = None              # Angel One


@router.post("/{broker_id}/login")
async def login_with_form(broker_id: str, body: LoginBody):
    """Dhan (paste access token) and Angel One (MPIN + TOTP) log in from the dashboard form."""
    b = _broker(broker_id)
    if b.login_kind == "oauth":
        raise HTTPException(status_code=400, detail=f"{b.name} logs in through its own login page")
    if not b.configured:
        raise HTTPException(status_code=400, detail=f"Add your {b.name} API details first")
    try:
        res = await b.complete_login(body.model_dump())
    except BrokerError as exc:
        raise HTTPException(status_code=400, detail=f"{b.name}: {exc}")
    return dict(b.status(), message=f"{b.name} connected" + (f" as {res.get('user_name')}" if res.get("user_name") else ""))


@router.post("/{broker_id}/logout")
async def logout(broker_id: str):
    _broker(broker_id)
    broker_hub.store.clear_session(broker_id)
    return {"logged_out": broker_id}


@router.get("/{broker_id}/test")
async def test_quotes(broker_id: str):
    """Fetch NIFTY + a few stocks from this broker to check its live prices."""
    b = _broker(broker_id)
    if not b.connected:
        raise HTTPException(status_code=400, detail=f"{b.name} is not logged in")
    syms = ["NIFTY", "BANKNIFTY", "RELIANCE", "HDFCBANK", "INFY"]
    got = await b.quotes(syms)
    if not got:
        raise HTTPException(status_code=502, detail=b.last_error or "no quotes returned")
    return {"broker": broker_id, "quotes": [to_quote_schema(q, broker_id).model_dump() for q in got.values()]}


class SourceBody(BaseModel):
    source: str


@router.post("/price-source")
async def set_price_source(body: SourceBody):
    try:
        broker_hub.set_source(body.source)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return broker_hub.status(_upstox_live())


# ---------------------------------------------------------------- LIVE TRADING (real orders on Zerodha)

class LiveSettings(BaseModel):
    enabled: Optional[bool] = None
    max_order_value: Optional[float] = None
    manual: Optional[bool] = None
    auto: Optional[bool] = None
    mcx: Optional[bool] = None              # MCX Chandelier panel
    niftyxo: Optional[bool] = None          # NIFTY EMA/SMA Cross panel
    broker: Optional[str] = None            # one account: zerodha, zerodha2, upstox or upstox2
    brokers: Optional[List[str]] = None     # several accounts at once (every trade goes to each)


@router.get("/live")
async def get_live():
    from app.brokers.live import BROKERS, live_trader
    from app.providers.upstox import session_store
    z = broker_hub.get("zerodha")
    up = session_store.load_valid()
    accounts = []
    for b in BROKERS:
        if b == "upstox":
            ok, user = bool(settings.get_upstox_token()), (up or {}).get("user_name")
        else:
            c = broker_hub.get(b)
            ok, user = c.connected, (c.session() or {}).get("user_name")
        accounts.append({"id": b, "name": broker_hub.display_name(b), "connected": ok, "user": user})
    return {"settings": live_trader.settings(), "accounts": accounts, "zerodha_connected": z.connected,
            "zerodha_user": (z.session() or {}).get("user_name"),
            "upstox_connected": bool(settings.get_upstox_token()), "upstox_user": (up or {}).get("user_name"),
            "upstox2_connected": broker_hub.get("upstox2").connected,
            "upstox2_user": (broker_hub.get("upstox2").session() or {}).get("user_name"),
            "names": broker_hub.names(),
            "orders": live_trader.recent(100),
            "carry_forward": settings.CARRY_FORWARD,
            "carry_runners": settings.HV_RUNNER_ENABLED and settings.HV_CARRY_RUNNERS, "eod_exit": settings.OPTION_EOD_EXIT,
            "mcx_eod_exit": settings.MCX_EOD_EXIT}


@router.post("/live")
async def set_live(body: LiveSettings):
    """Switch real-money trading on/off and set its limits."""
    from app.brokers.live import live_trader
    try:
        live_trader.update(body.enabled, body.max_order_value, body.manual, body.auto, body.broker, body.mcx,
                           body.brokers, body.niftyxo)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return await get_live()
