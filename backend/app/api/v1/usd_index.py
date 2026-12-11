"""USD EMA cross on Nasdaq, Bitcoin, Ether and gold (?instrument=nq|btc|eth|xau), each its own US-dollar paper account.
Paper only, never live."""

from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core.config import settings
from datetime import datetime, timezone

from app.strategies.usd_index import (CHART_SECONDS, LIVE_CHART_SECONDS, LIVE_PROXY, MARKETS, TIMEFRAMES, UsdIndex,
                                      chart_bars, chart_lines, live_fill, proxy_read)

router = APIRouter(prefix="/usd-index", tags=["USD Index"])


class UsdIndexSettings(BaseModel):
    timeframe: Optional[str] = None
    contracts: Optional[int] = None
    sl_points: Optional[float] = None
    target_points: Optional[float] = None
    trail_start_points: Optional[float] = None
    trail_points: Optional[float] = None
    capital: Optional[float] = None


def _market(instrument: str) -> UsdIndex:
    m = MARKETS.get((instrument or "nq").lower())
    if m is None:
        raise HTTPException(status_code=400, detail=f"instrument must be one of {', '.join(MARKETS)}")
    return m


@router.get("")
async def get_usd_index(instrument: str = "nq"):
    return _market(instrument).snapshot(settings)


@router.get("/chart")
async def usd_index_chart(tf: Optional[str] = None, limit: int = 300, instrument: str = "nq"):
    """Candles (the forming one included), the EMA lines and their crosses, and the open trades' levels."""
    usd_index = _market(instrument)
    tf = tf or usd_index.prefs.get("timeframe") or settings.USD_IX_TIMEFRAME
    if tf not in TIMEFRAMES:
        raise HTTPException(status_code=400, detail=f"timeframe must be one of {', '.join(TIMEFRAMES)}")
    try:
        live = usd_index.inst.hours == "24x7"                     # crypto: real-time prices, refreshed every 3 s
        data = await chart_bars(tf, yahoo=usd_index.inst.yahoo, ttl=LIVE_CHART_SECONDS if live else CHART_SECONDS)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Yahoo {usd_index.inst.symbol} prices unavailable: {str(exc)[:150]}")
    live_source, basis = ("Yahoo " + usd_index.inst.yahoo) if live else None, None
    proxy = LIVE_PROXY.get(usd_index.inst.key)
    if proxy:                                                     # Nasdaq: live from ^NDX while the cash market is open
        try:
            filled = live_fill(data["bars"], data["price"], data["data_time"], await proxy_read(proxy), tf,
                               datetime.now(timezone.utc))
        except Exception:
            filled = None
        if filled:
            data, live, live_source, basis = filled, True, f"Nasdaq-100 index ({proxy}) + futures premium", filled["basis"]
    fast_len, slow_len, slow_kind = usd_index.inst.lines(settings)
    lines = chart_lines(data["bars"], tf, fast_len, slow_len, slow_kind)
    limit = max(50, min(limit, 1000))
    bars = data["bars"][-limit:]
    first = int(bars[0].timestamp.timestamp()) if bars else 0
    keep = lambda rows: [r for r in rows if r["time"] >= first]
    return {
        "tf": tf, "live": live, "live_source": live_source, "basis": basis, "fast_len": fast_len, "slow_len": slow_len, "slow_kind": slow_kind,
        "price": data["price"], "data_time": data["data_time"].isoformat(),
        "bars": [{"time": int(b.timestamp.timestamp()), "open": b.open, "high": b.high, "low": b.low, "close": b.close}
                 for b in bars],
        "fast": keep(lines["fast"]), "slow": keep(lines["slow"]), "crosses": keep(lines["crosses"]),
        "positions": [{"side": p["side"], "entry": p["entry_price"], "stop_loss": p.get("stop_loss"),
                       "target": p.get("target"), "contracts": p["contracts"]} for p in usd_index.positions],
    }


@router.post("/settings")
async def set_usd_index_settings(body: UsdIndexSettings, instrument: str = "nq"):
    usd_index = _market(instrument)
    try:
        p = usd_index.set_prefs(**body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    sl = f"stop loss {p['sl_points']:g} pts" if p["sl_points"] else "no stop loss"
    tgt = f"target {p['target_points']:g} pts" if p["target_points"] else "no target"
    tgt += (f", trailing {p['trail_points']:g} pts after +{p['trail_start_points']:g}" if p.get("trail_points")
            else ", no trailing stop")
    return {"status": "SUCCESS", "message": f"Saved {usd_index.inst.symbol}: {p['timeframe']} candles, {p['contracts']} contract(s), {sl}, {tgt}, "
                                            f"capital ${p['capital']:,.0f}."}


@router.post("/close")
async def close_usd_market(instrument: str = "nq"):
    """Close this market's open trades and take no new ones (the panel's Close button)."""
    try:
        return {"status": "SUCCESS", "message": _market(instrument).halt()}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/resume")
async def resume_usd_market(instrument: str = "nq"):
    return {"status": "SUCCESS", "message": _market(instrument).resume()}


@router.post("/positions/{position_id}/exit")
async def exit_usd_index(position_id: str, instrument: str = "nq"):
    usd_index = _market(instrument)
    try:
        return {"status": "SUCCESS", "message": usd_index.manual_exit(position_id)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
