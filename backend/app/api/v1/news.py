"""Live market news: NSE company filings and market headlines, tagged with F&O stocks."""

from datetime import datetime
from typing import Optional

import pytz
from fastapi import APIRouter, Query

from app.news.feed import news_feed

router = APIRouter(prefix="/news", tags=["News"])
IST = pytz.timezone("Asia/Kolkata")


def _hot_symbols() -> dict:
    """Stocks you hold (open paper positions) and stocks on the high-volume list right now."""
    from app.api.v1.paper_trading import paper_engine
    from app.core.config import settings
    from app.strategies.volume_leaders import volume_leaders
    held = set()
    for p in paper_engine.positions.values():
        if p.get("status") == "OPEN":
            held.add((p.get("underlying") or (p.get("symbol") or "").split(" ")[0]).upper())
    hv = set()
    try:
        out = volume_leaders.leaders(datetime.now(IST), settings.HIGH_VOLUME_MIN_RVOL, settings.HIGH_VOLUME_LIST_SIZE)
        hv = {r["symbol"] for r in out["calls"] + out["puts"]}
    except Exception:
        pass
    return {"held": held, "high_volume": hv}


@router.get("")
async def get_news(limit: int = Query(100, ge=1, le=400),
                   kind: Optional[str] = Query(None, description="EXCHANGE or NEWS"),
                   mine: bool = Query(False, description="only news on stocks you hold or on the high-volume list"),
                   important: bool = Query(False, description="only price-moving exchange filings")):
    hot = _hot_symbols()
    watch = hot["held"] | hot["high_volume"]
    rows = news_feed.latest(limit=limit, kind=kind.upper() if kind else None,
                            symbols=watch if mine else None, important_only=important)
    items = []
    for r in rows:
        syms = r["symbols"]
        items.append(dict(r, held=[s for s in syms if s in hot["held"]],
                          high_volume=[s for s in syms if s in hot["high_volume"]]))
    return {"items": items, "sources": news_feed.status(), "now": datetime.now(IST).isoformat()}
