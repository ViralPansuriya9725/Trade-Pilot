"""
TradePilot Backend Application Entrypoint.
Institutional-Grade Indian Financial Market Intelligence & Paper Trading Platform.
"""

from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from typing import AsyncGenerator, Dict
import asyncio
import logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.core.database import init_db
from app.scheduler.market_scheduler import MarketScheduler
from app.providers.factory import get_market_data_provider

from app.api.v1.market import router as market_router
from app.api.v1.swifttrend import router as swifttrend_router, _st_engine, _signal_engine
from app.api.v1.options import router as options_router
from app.api.v1.paper_trading import router as paper_router, paper_engine
from app.api.v1.charts import router as charts_router
from app.api.v1.backtest import router as backtest_router
from app.api.v1.system import router as system_router
from app.api.websocket_router import router as ws_router, ws_hub

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("tradepilot")

scheduler = MarketScheduler()
stream_task: asyncio.Task = None


SIGNAL_TIMEFRAME = "15m"
SIGNAL_TF_MINUTES = 15
SIGNAL_REFRESH_SECONDS = 60.0
_last_traded_bar: Dict[str, datetime] = {}


def _latest_confirmed(symbol: str):
    """Most recent CONFIRMED (closed-bar) SwiftTrend result; the forming bar is skipped."""
    history = _st_engine._history.get((symbol, SIGNAL_TIMEFRAME)) or []
    for res in reversed(history[-3:]):
        if not res.is_provisional:
            return res
    return None


async def _refresh_signal_timeframe(provider, symbols) -> None:
    for sym in symbols:
        try:
            candles = await provider.get_historical_candles(sym, timeframe=SIGNAL_TIMEFRAME, limit=300)
            if candles:
                _st_engine.load_historical_candles(sym, SIGNAL_TIMEFRAME, candles, allow_expanding_warmup=True)
        except Exception:
            logger.exception("SwiftTrend refresh failed for %s", sym)


async def live_broadcast_worker():
    """
    Automated Intelligence Worker:
    1. Streams real-time market quotes to WebSockets.
    2. Monitors open paper positions against SL and Targets (1R, 2R, 3R).
    3. Refreshes 15m SwiftTrend every minute and evaluates CONFIRMED (closed-bar) flips.
    4. Executes one simulated paper order per confirmed flip (never on a forming bar).
    """
    provider = get_market_data_provider()
    last_refresh = 0.0
    loop = asyncio.get_running_loop()
    while True:
        try:
            instruments = await provider.get_instruments()
            symbols = [i.symbol for i in instruments[:20]]
            quotes = await provider.get_quotes(symbols)

            if loop.time() - last_refresh >= SIGNAL_REFRESH_SECONDS:
                await _refresh_signal_timeframe(provider, symbols)
                last_refresh = loop.time()

            for sym, q in quotes.items():
                # 1. Update open paper positions with live tick prices (Trailing SL & Target checks)
                paper_engine.update_price_tick(
                    symbol=sym,
                    current_price=q.ltp,
                    high=q.high,
                    low=q.low
                )

                # 2. Broadcast tick data
                await ws_hub.broadcast_channel("ticks", {
                    "symbol": sym,
                    "ltp": q.ltp,
                    "change_pct": q.change_pct,
                    "volume": q.volume,
                    "vwap": q.vwap,
                    "timestamp": q.timestamp.isoformat(),
                    "data_source": q.data_source,
                    "is_demo": q.is_demo,
                    "freshness": q.freshness,
                })

                # 3. SwiftTrend flip on the last CLOSED bar, acted on once per bar
                st_res = _latest_confirmed(sym)
                if not st_res or not st_res.trend_changed:
                    continue
                bar_ts = st_res.timestamp
                if _last_traded_bar.get(sym) == bar_ts:
                    continue
                _last_traded_bar[sym] = bar_ts
                bar_end = bar_ts + timedelta(minutes=SIGNAL_TF_MINUTES)
                now = datetime.now(bar_ts.tzinfo) if bar_ts.tzinfo else datetime.now()
                if now - bar_end > timedelta(minutes=SIGNAL_TF_MINUTES):
                    continue  # old flip (e.g. at start-up or after hours): don't chase it

                signal_type = "BUY" if st_res.is_uptrend else "SELL"

                if settings.ENABLE_AUTO_PAPER_TRADING and paper_engine.risk_manager.is_trading_allowed:
                    sl = st_res.margin_line if st_res.margin_line else (q.ltp * 0.99 if st_res.is_uptrend else q.ltp * 1.01)
                    risk = abs(q.ltp - sl)
                    t1 = q.ltp + risk if st_res.is_uptrend else q.ltp - risk
                    t2 = q.ltp + 2.0 * risk if st_res.is_uptrend else q.ltp - 2.0 * risk
                    t3 = q.ltp + 3.0 * risk if st_res.is_uptrend else q.ltp - 3.0 * risk

                    success, msg, pos_id = paper_engine.execute_signal_entry(
                        symbol=sym,
                        side=signal_type,
                        price=q.ltp,
                        stop_loss=sl,
                        target_1=t1,
                        target_2=t2,
                        target_3=t3,
                    )

                    if success:
                        await ws_hub.broadcast_channel("paper_trades", {
                            "action": "ORDER_FILLED",
                            "symbol": sym,
                            "side": signal_type,
                            "price": q.ltp,
                            "position_id": pos_id,
                            "stop_loss": sl,
                            "target_1": t1,
                        })
                    else:
                        logger.info("Paper entry for %s %s rejected: %s", signal_type, sym, msg)

                await ws_hub.broadcast_channel("signals", {
                    "symbol": sym,
                    "timeframe": SIGNAL_TIMEFRAME,
                    "signal": signal_type,
                    "price": q.ltp,
                    "swifttrend_direction": "BULLISH" if st_res.is_uptrend else "BEARISH",
                })

        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Live broadcast worker iteration failed")
        await asyncio.sleep(2.0)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    # 1. Initialize Database Tables
    await init_db()

    # 2. Connect Market Data Provider
    provider = get_market_data_provider()
    connected = await provider.connect()
    logger.info("Market data provider: %s (connected=%s)", type(provider).__name__, connected)

    # 3. Start Market Scheduler
    scheduler.start()

    # 4. Start Live WebSocket Broadcast Background Worker
    global stream_task
    stream_task = asyncio.create_task(live_broadcast_worker())

    yield

    # Teardown
    if stream_task:
        stream_task.cancel()
    scheduler.stop()
    await provider.disconnect()


app = FastAPI(
    title=settings.APP_NAME,
    description="Automated Indian Stock Market Intelligence & Paper Trading Platform",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

# CORS Middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount REST API Routers
app.include_router(market_router, prefix="/api/v1")
app.include_router(swifttrend_router, prefix="/api/v1")
app.include_router(options_router, prefix="/api/v1")
app.include_router(paper_router, prefix="/api/v1")
app.include_router(charts_router, prefix="/api/v1")
app.include_router(backtest_router, prefix="/api/v1")
app.include_router(system_router, prefix="/api/v1")

# Mount WebSocket Router
app.include_router(ws_router)


@app.get("/")
async def root():
    return {
        "app": settings.APP_NAME,
        "status": "ONLINE",
        "demo_mode": not settings.use_live_data,
        "docs": "/docs",
        "websocket": "/ws",
    }
