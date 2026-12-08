"""US Dollar Index (DXY) EMA cross: its own US-dollar paper account. Paper only, never live."""

from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core.config import settings
from app.strategies.usd_index import usd_index

router = APIRouter(prefix="/usd-index", tags=["USD Index"])


class UsdIndexSettings(BaseModel):
    timeframe: Optional[str] = None
    contracts: Optional[int] = None
    sl_points: Optional[float] = None
    target_points: Optional[float] = None
    capital: Optional[float] = None


@router.get("")
async def get_usd_index():
    return usd_index.snapshot(settings)


@router.post("/settings")
async def set_usd_index_settings(body: UsdIndexSettings):
    try:
        p = usd_index.set_prefs(**body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    sl = f"stop loss {p['sl_points']:g} pts" if p["sl_points"] else "no stop loss"
    tgt = f"target {p['target_points']:g} pts" if p["target_points"] else "no target"
    return {"status": "SUCCESS", "message": f"Saved: {p['timeframe']} candles, {p['contracts']} contract(s), {sl}, {tgt}, "
                                            f"capital ${p['capital']:,.0f}."}


@router.post("/positions/{position_id}/exit")
async def exit_usd_index(position_id: str):
    try:
        return {"status": "SUCCESS", "message": usd_index.manual_exit(position_id)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
