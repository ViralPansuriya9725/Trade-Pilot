"""
TradePilot Backend Application Entrypoint.
Institutional-Grade Indian Financial Market Intelligence & Paper Trading Platform.
"""

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, time as dt_time
from typing import AsyncGenerator, Dict, List, Optional, Tuple
import asyncio
import logging
import pytz
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.core.database import init_db
from app.scheduler.market_scheduler import MarketScheduler
from app.providers.factory import get_market_data_provider

from app.api.v1.market import router as market_router
from app.api.v1.swifttrend import router as swifttrend_router, _st_engine, _signal_engine
from app.api.v1.options import router as options_router
from app.api.v1.usd_index import router as usd_index_router
from app.api.v1.telegram import router as telegram_router
from app.api.v1.arjun import router as arjun_router
from app.api.v1.paper_trading import router as paper_router, paper_engine, mcx_ce_engine, mcx_rb_engine, nifty_bk_engine, \
    nifty_xo_engine, mcx_xo_engine, skip_rev_engine, hv_engine, manual_engine, hv_panel, cap_test
from app.api.v1.charts import router as charts_router
from app.api.v1.backtest import router as backtest_router
from app.api.v1.system import router as system_router
from app.api.v1.news import router as news_router
from app.api.v1.brokers import router as brokers_router
from app.news.feed import news_feed
from app.core.keep_awake import keep_awake
from app.paper_trading.backup import daily_backup
from app.api.websocket_router import router as ws_router, ws_hub
from app.strategies.pdh_breakout import PDHBreakoutDetector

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


IST = pytz.timezone("Asia/Kolkata")


def _hhmm(value: str) -> dt_time:
    h, m = value.split(":")
    return dt_time(int(h), int(m))


def entry_window_open(now_ist: datetime) -> bool:
    """Automatic entries (every strategy) only between ENTRY_START and ENTRY_CUTOFF IST."""
    return _hhmm(settings.ENTRY_START) <= now_ist.time() <= _hhmm(settings.ENTRY_CUTOFF)


from app.paper_trading.trade_history import DEFAULT_HISTORY_FILE
from app.paper_trading.sizing import sizing as trade_sizing
from app.strategies.pdh_filters import record_skip as _record_skip, relative_volume, load_skips
from app.strategies.volume_leaders import volume_leaders
from app.strategies.hv_orb import hv_orb, opening_range, LAST_SIGNAL

pdh_detector = PDHBreakoutDetector(
    entry_start=_hhmm(settings.ENTRY_START),
    entry_cutoff=_hhmm(settings.ENTRY_CUTOFF),
    trade_pdl_breakdown=settings.PDH_TRADE_PDL_BREAKDOWN,
    state_path=DEFAULT_HISTORY_FILE.parent / "pdh_fired_today.json" if DEFAULT_HISTORY_FILE else None,
)


load_skips(DEFAULT_HISTORY_FILE.parent / "pdh_skips_today.json" if DEFAULT_HISTORY_FILE else None)

def _seed_skip_log() -> None:
    """First start of the combined skip list today: bring in today's PDH/PDL skips already saved."""
    from app.paper_trading.skip_log import skip_log
    from app.strategies.pdh_filters import todays_skips
    if skip_log.today():
        return
    today = datetime.now(IST).date()
    for x in reversed(todays_skips()):          # oldest first
        try:
            h, m, sec = (int(v) for v in x["time"].split(":"))
        except (KeyError, ValueError):
            continue
        is_pdl = x["reason"].startswith("PDL: ")
        skip_log.record("PDL_BREAKDOWN" if is_pdl else "PDH_BREAKOUT", x["symbol"],
                        x["reason"][5:] if is_pdl else x["reason"],
                        now=IST.localize(datetime.combine(today, dt_time(h, m, sec))))


# A breakout before the first 5-min bar closes can't have its volume measured yet, so it is held
# and checked once that bar is in (like the backtest, which judged each break at its bar's close).
FIRST_BAR_READY = dt_time(9, 20, 15)
_pending_open_breakouts: Dict[str, tuple] = {}   # symbol -> (day, event)


async def _process_pending_breakouts(provider, now_ist: datetime, quotes: dict) -> None:
    if not _pending_open_breakouts or now_ist.time() < FIRST_BAR_READY:
        return
    for sym, (day, event) in list(_pending_open_breakouts.items()):
        _pending_open_breakouts.pop(sym, None)
        if day != now_ist.date():
            continue
        lv = pdh_detector.levels(sym)
        q = quotes.get(sym) or (await provider.get_quotes([sym])).get(sym)
        if lv is None or q is None or not q.ltp:
            continue
        still_past = q.ltp > lv.prev_high if event == "PDH_BREAKOUT" else q.ltp < lv.prev_low
        if not still_past:
            why = (f"opening break faded: {q.ltp:.2f} back below PDH {lv.prev_high:.2f} by the 09:20 check"
                   if event == "PDH_BREAKOUT" else
                   f"opening break faded: {q.ltp:.2f} back above PDL {lv.prev_low:.2f} by the 09:20 check")
            logger.info("%s %s skipped: %s", event, sym, why)
            _record_skip(sym, f"PDL: {why}" if event == "PDL_BREAKDOWN" else why)
            continue
        logger.info("%s %s: opening breakout re-checked at %s", event, sym, now_ist.strftime("%H:%M:%S"))
        await _enter_breakout_option(provider, sym, event, q.ltp)


_hv_range_loader = None           # background task loading 09:15-09:30 ranges from candles
_hv_range_tried: Dict[str, float] = {}   # symbol -> monotonic time of its last range load
HV_RANGE_READY = dt_time(9, 30, 30)      # 09:25 bar is final and any older cached candles have expired
HV_RANGE_RETRY_SECONDS = 60.0
HV_RANGE_PRELOAD = 2 / 3                 # load ranges from this share of the volume limit, so they are ready in time


async def _hv_load_ranges(provider, symbols: List[str], day) -> None:
    for sym in symbols:
        if getattr(getattr(provider, "historical", None), "rate_limited", False):
            return
        _hv_range_tried[sym] = asyncio.get_running_loop().time()
        try:
            rng = opening_range(await provider.get_historical_candles(sym, timeframe="5m", limit=75), day)
            if rng:
                hv_orb.set_range(sym, day, *rng)
        except Exception:
            logger.exception("HV_ORB opening range load failed for %s", sym)
        await asyncio.sleep(PDH_LOAD_PAUSE_SECONDS)


def _hv_ensure_ranges(provider, now_ist: datetime, quotes: dict) -> None:
    """Load the real 09:15-09:30 range (from 5-min candles) of stocks near or past the volume limit."""
    global _hv_range_loader
    if not (HV_RANGE_READY <= now_ist.time() <= LAST_SIGNAL):
        return
    if _hv_range_loader is not None and not _hv_range_loader.done():
        return
    day, t = now_ist.date(), asyncio.get_running_loop().time()
    todo = [(rv, s) for s in quotes
            if not hv_orb.range_for(s, day) and t - _hv_range_tried.get(s, -1e9) >= HV_RANGE_RETRY_SECONDS
            and (rv := volume_leaders.rvol(s, now_ist)) is not None
            and rv >= settings.HV_ORB_MIN_RVOL * HV_RANGE_PRELOAD]
    if todo:
        todo.sort(reverse=True)              # highest volume first
        _hv_range_loader = asyncio.create_task(_hv_load_ranges(provider, [s for _, s in todo], day))


async def _hv_orb_check(provider, now_ist: datetime, quotes: dict) -> None:
    """At each 5-min bar close: buy the ATM option of 3x-volume stocks breaking their opening range."""
    _hv_ensure_ranges(provider, now_ist, quotes)
    if hv_orb.due(now_ist) is None:
        return
    day = now_ist.date()
    hot = [s for s in quotes if (rv := volume_leaders.rvol(s, now_ist)) is not None and rv >= settings.HV_ORB_MIN_RVOL]
    if not hot:
        return
    nq = (await provider.get_quotes(["NIFTY"])).get("NIFTY")
    nifty_side = 0 if not nq or not nq.open else (1 if nq.ltp > nq.open else -1 if nq.ltp < nq.open else 0)
    hot.sort(key=lambda s: volume_leaders.rvol(s, now_ist) or 0, reverse=True)     # highest volume first
    cap = settings.HV_ORB_MAX_PER_BAR
    hv_count = lambda: sum(1 for p in hv_engine.positions.values() if p.get("strategy") == "HV_ORB")
    bought = 0
    for sym in hot:
        q = quotes.get(sym)
        if q is None or q.is_demo or q.freshness == "STALE":
            continue
        side = hv_orb.signal(sym, day, q.ltp, q.change_pct or 0.0, volume_leaders.rvol(sym, now_ist), nifty_side,
                             settings.HV_ORB_MIN_RVOL, settings.HV_ORB_NIFTY_CALLS, settings.HV_ORB_NIFTY_PUTS)
        if not side:
            continue
        hi, lo = hv_orb.range_for(sym, day)
        rm = hv_engine.risk_manager       # its own account; the main PAUSE TRADING switch still covers it
        blocked = (None if settings.ENABLE_AUTO_PAPER_TRADING and paper_engine.risk_manager.is_trading_allowed
                   and rm.is_trading_allowed else
                   "auto paper trading is off" if not settings.ENABLE_AUTO_PAPER_TRADING else
                   "daily loss limit reached" if rm._circuit_tripped else "auto trading paused")
        if blocked:
            # not marked as traded: it can still buy later today once trading is allowed again
            _skip("HV_ORB", sym, f"broke opening range {lo:.2f}-{hi:.2f} on {settings.HV_ORB_MIN_RVOL:g}x+ volume, "
                  f"but {blocked}", side)
            continue
        if cap and bought >= cap:
            # one bet per candle: a cluster of signals in the same minute is mostly one market move
            hv_orb.mark_traded(sym, day)
            _skip("HV_ORB", sym, f"broke opening range {lo:.2f}-{hi:.2f}, but {bought} bought already this candle "
                  f"(limit {cap} a candle)", side)
            continue
        hv_orb.mark_traded(sym, day)
        logger.info("HV_ORB %s: %.2f broke opening range %.2f-%.2f on %.1fx volume, NIFTY %s -> buy %s",
                    sym, q.ltp, lo, hi, volume_leaders.rvol(sym, now_ist) or 0, "up" if nifty_side > 0 else "down", side)
        stale: list = []
        before = hv_count()
        await _enter_options(provider, sym, side, "HV_ORB", {"underlying": sym, "range_high": hi, "range_low": lo},
                             min_premium=settings.HV_ORB_MIN_PREMIUM, target_pct=settings.HV_ORB_TARGET_PCT,
                             sl_pct=settings.HV_ORB_SL_PCT, trail=False, stale=stale, engine=hv_engine)
        if stale:
            hv_orb.unmark_traded(sym)        # only the option's price was old: look again at the next bar
        bought += hv_count() > before


PDH_LOAD_PAUSE_SECONDS = 0.3      # pause between daily-candle requests (Upstox rate-limits bursts)
PDH_LOAD_MAX_FAILURES = 5         # stop a load after this many failures in a row and retry later
_pdh_loader = None                # background task loading previous-day levels
_pdh_loader_started = 0.0         # monotonic time of the last load, so failed loads aren't retried in a tight loop
PDH_LOAD_RETRY_SECONDS = 120.0


async def _refresh_pdh_levels(provider, instruments, today) -> None:
    """Load previous-session high/low for F&O stocks (once per day per symbol)."""
    todo = [i for i in instruments
            if i.segment == "EQUITY" and i.is_fno_eligible and not pdh_detector.has_levels_for(i.symbol, today)]
    if not todo:
        return
    # One stock at a time with a short pause: bursts get this connection rate-limited by
    # Upstox (HTTP 429), which then blocks every candle request for minutes.
    failures = 0
    for inst in todo:
        try:
            daily = await provider.get_historical_candles(inst.symbol, timeframe="1d", limit=5)
            prev = [c for c in daily if c.timestamp.astimezone(IST).date() < today]
            if prev:
                pdh_detector.set_levels(inst.symbol, today, prev[-1].high, prev[-1].low)
                failures = 0
            else:
                failures += 1
        except Exception:
            failures += 1
            logger.exception("PDH level load failed for %s", inst.symbol)
        if failures >= PDH_LOAD_MAX_FAILURES:
            logger.warning("PDH levels: %d fetches in a row failed (Upstox rate limit?); retrying later", failures)
            break
        await asyncio.sleep(PDH_LOAD_PAUSE_SECONDS)

    ready = sum(1 for i in instruments if pdh_detector.has_levels_for(i.symbol, today))
    logger.info("PDH levels ready for %d/%d F&O stocks", ready, len(instruments))


async def _pdh_universe(provider, watchlist):
    """Stocks scanned for previous-day-high breakouts: every F&O stock, or just the watchlist."""
    if settings.PDH_UNIVERSE.upper() == "FNO" and hasattr(provider, "get_fno_universe"):
        universe = await provider.get_fno_universe()
        if universe:
            return universe
    return watchlist


def _ensure_pdh_levels(provider, instruments, today) -> None:
    """Load missing levels in the background so the 2-second worker loop never stalls."""
    global _pdh_loader, _pdh_loader_started
    if _pdh_loader is not None and not _pdh_loader.done():
        return
    now = asyncio.get_running_loop().time()
    if _pdh_loader is not None and now - _pdh_loader_started < PDH_LOAD_RETRY_SECONDS:
        return  # last load just finished with some missing (e.g. Upstox rate limit): wait before retrying
    if any(i.segment == "EQUITY" and i.is_fno_eligible and not pdh_detector.has_levels_for(i.symbol, today)
           for i in instruments):
        _pdh_loader_started = now
        _pdh_loader = asyncio.create_task(_refresh_pdh_levels(provider, instruments, today))


def pos_entry_price(pos_id: str, engine=None) -> Optional[float]:
    p = (engine or paper_engine).positions.get(pos_id)
    return p["entry_price"] if p else None


def _skip(strategy: str, symbol: str, reason: str, option_type: Optional[str] = None) -> None:
    """An auto trade not taken: PDH/PDL also go to the Breakout Filters list; all go to the
    combined Skipped Trades box."""
    if strategy in ("PDH_BREAKOUT", "PDL_BREAKDOWN"):
        _record_skip(symbol, f"PDL: {reason}" if strategy == "PDL_BREAKDOWN" else reason)
    else:
        from app.paper_trading.skip_log import skip_log
        skip_log.record(strategy, symbol, reason, side={"CE": "CALL", "PE": "PUT"}.get(option_type or ""))


async def _stale_price(provider, instrument_key: str, max_age: int) -> Tuple[Optional[float], Optional[str]]:
    """(fresh last price, None), or (None, why this option's price is too old to buy on)."""
    get_last = getattr(provider, "get_last_trade", None)
    if get_last is None or max_age <= 0:
        return None, None
    price, age = await get_last(instrument_key)
    if price is None or age is None:
        return None, "could not confirm when it last traded"
    if age > max_age:
        ago = f"{age / 60:.0f} min ago" if age < 5400 else "not in the last 90 min"
        return None, f"old price: last trade {ago} (limit {max_age // 60} min)"
    return price, None


async def _enter_options(provider, underlying: str, option_type: str, strategy: str, context: dict,
                         min_premium: float = 0.0, target_pct: Optional[float] = None,
                         spot_stop: Optional[float] = None, sl_pct: Optional[float] = None,
                         trail: bool = True, stale: Optional[list] = None, engine=None) -> int:
    """
    Paper-buy the configured strikes (e.g. ATM + OTM1) of `underlying`, nearest expiry.
    The per-trade risk budget is split equally across the strikes. Returns positions opened.
    `engine`: the paper account to buy in (default: the main one; High Volume has its own).
    """
    engine = engine or paper_engine
    get_option = getattr(provider, "get_option", None)
    if get_option is None:
        return 0  # demo provider: no real option chain to trade
    now_ist = datetime.now(IST)
    if not entry_window_open(now_ist):
        logger.info("%s %s %s signal at %s ignored: outside entry window %s-%s", strategy, underlying,
                    option_type, now_ist.strftime("%H:%M"), settings.ENTRY_START, settings.ENTRY_CUTOFF)
        _skip(strategy, underlying, f"outside entry window {settings.ENTRY_START}-{settings.ENTRY_CUTOFF}", option_type)
        return 0
    steps = settings.strike_steps_for(option_type)
    opened = 0
    for otm in steps:
        opt = await get_option(underlying, option_type, otm_steps=otm)
        if not opt:
            logger.info("%s %s: no tradable %s %s found", strategy, underlying,
                        "ATM" if otm == 0 else f"OTM{otm}", option_type)
            _skip(strategy, underlying, f"no tradable {'ATM' if otm == 0 else f'OTM{otm}'} option found", option_type)
            continue
        fresh, why = await _stale_price(provider, opt["instrument_key"], settings.OPTION_MAX_PRICE_AGE)
        if why:
            logger.info("%s %s: %s skipped, %s", strategy, underlying, opt["name"], why)
            _skip(strategy, underlying, f"{opt['name']}: {why}", option_type)
            if stale is not None:
                stale.append(opt["name"])
            continue
        premium = fresh or opt["premium"]
        if min_premium and premium < min_premium:
            logger.info("%s %s: %s premium %.2f below minimum %.2f, skipped", strategy, underlying,
                        opt["name"], premium, min_premium)
            _skip(strategy, underlying, f"{opt['name']}: premium ₹{premium:.2f} < ₹{min_premium:g}", option_type)
            continue
        # Every buy: stop OPTION_SL_PCT below entry (or the stock-based stop), book the whole position at target
        sl = 0.0 if spot_stop else round(premium * (1 - (settings.OPTION_SL_PCT if sl_pct is None else sl_pct) / 100.0), 2)
        tp = settings.OPTION_TARGET_PCT if target_pct is None else target_pct
        target = round(premium * (1 + tp / 100.0), 2)
        t1 = t2 = t3 = target
        ok, msg, pos_id = engine.execute_signal_entry(
            symbol=opt["name"], side="BUY", price=premium, stop_loss=sl,
            target_1=t1, target_2=t2, target_3=t3,
            lot_size=opt["lot_size"], is_option=True, strategy=strategy,
            instrument_key=opt["instrument_key"], risk_fraction=1.0 / len(steps),
            book_full_at_target=True,
            **trade_sizing.entry_kwargs(len(steps)),
        )
        logger.info("%s %s -> paper BUY %s (%s) @ %.2f: %s", strategy, underlying, opt["name"],
                    opt["moneyness"], premium, msg)
        if engine is paper_engine:           # the same signal, price and exits in both Capital Test accounts
            fields = {"expiry": opt.get("expiry"), "underlying": underlying, "entry_spot": opt.get("spot"), "entry_no": 1}
            if spot_stop:
                fields["spot_stop"] = spot_stop
            if trail and settings.OPTION_TRAIL_SL_PCT > 0:
                fields.update(trail_pct=settings.OPTION_TRAIL_SL_PCT, trail_start_pct=settings.OPTION_TRAIL_START_PCT)
            try:
                cap_test.offer(strategy=strategy, underlying=underlying, opt=opt, premium=premium, stop_loss=sl,
                               target=target, fields=fields, n_strikes=len(steps), now=now_ist)
            except Exception:
                logger.exception("Capital Test: %s signal failed", opt["name"])
        if not ok:
            _skip(strategy, underlying, f"{opt['name']}: {msg}", option_type)
        if ok:
            opened += 1
            extra = {"spot_stop": spot_stop, "underlying": underlying} if spot_stop else {"underlying": underlying}
            if strategy == "HV_ORB":
                from app.paper_trading.runner import entry_fields
                p = engine.positions[pos_id]
                extra.update(entry_fields(p["quantity"], p.get("lot_size", 1), opt.get("expiry"),
                                          now_ist.date().isoformat(), settings))
            extra["entry_spot"] = opt.get("spot")      # stock price at the buy, for the position's stock chart
            extra["entry_no"] = max(1, pdh_detector.entries_today(underlying, now_ist.date())) if strategy in ("PDH_BREAKOUT", "PDL_BREAKDOWN") else 1
            if trail and settings.OPTION_TRAIL_SL_PCT > 0:
                extra.update(trail_pct=settings.OPTION_TRAIL_SL_PCT, trail_start_pct=settings.OPTION_TRAIL_START_PCT,
                             peak_price=pos_entry_price(pos_id, engine))
            engine.set_position_fields(pos_id, expiry=opt.get("expiry"), **extra)
            pos = engine.positions.get(pos_id, {})
            await ws_hub.broadcast_channel("paper_trades", {
                "action": "ORDER_FILLED", "symbol": opt["name"], "side": "BUY", "price": premium,
                "quantity": pos.get("quantity"), "position_id": pos_id, "stop_loss": sl, "target_1": t1,
                "strategy": strategy, "moneyness": opt["moneyness"], **context,
            })
    return opened


async def _pdh_filters_pass(provider, symbol: str, now_ist: datetime, event: str = "PDH_BREAKOUT") -> bool:
    """Volume and market filters for a PDH breakout / PDL breakdown. Records the reason when one fails."""
    is_pdl = event == "PDL_BREAKDOWN"
    tag = "PDL" if is_pdl else "PDH"
    min_rvol = settings.PDL_MIN_RVOL if is_pdl else settings.PDH_MIN_RVOL
    if is_pdl and settings.PDL_REQUIRE_NIFTY_DOWN:
        nq = (await provider.get_quotes(["NIFTY"])).get("NIFTY")
        if not nq or not nq.open or nq.ltp >= nq.open:
            why = f"NIFTY {nq.ltp:.1f} not below open {nq.open:.1f}" if nq and nq.open else "NIFTY price unavailable"
            logger.info("PDL %s skipped: %s", symbol, why)
            _record_skip(symbol, f"PDL: {why}")
            return False
    if not is_pdl and settings.PDH_REQUIRE_NIFTY_UP:
        nq = (await provider.get_quotes(["NIFTY"])).get("NIFTY")
        if not nq or not nq.open or nq.ltp <= nq.open:
            why = f"NIFTY {nq.ltp:.1f} not above open {nq.open:.1f}" if nq and nq.open else "NIFTY price unavailable"
            logger.info("PDH %s skipped: %s", symbol, why)
            _record_skip(symbol, why)
            return False
    if min_rvol > 0:
        candles = await provider.get_historical_candles(symbol, timeframe="5m", limit=12 * 75)
        rvol = relative_volume(candles, now_ist)
        if rvol is None or rvol < min_rvol:
            why = ("volume not measurable yet (needs a completed 5-min bar and 5 past sessions)" if rvol is None
                   else f"volume {rvol:.2f}x normal < {min_rvol:g}x")
            logger.info("%s %s skipped: %s", tag, symbol, why)
            _record_skip(symbol, f"PDL: {why}" if is_pdl else why)
            return False
        logger.info("%s %s volume %.2fx normal: OK", tag, symbol, rvol)
    return True


async def _enter_breakout_option(provider, symbol: str, event: str, spot: float) -> None:
    lv = pdh_detector.levels(symbol)
    level = lv.prev_high if event == "PDH_BREAKOUT" else lv.prev_low
    option_type = "CE" if event == "PDH_BREAKOUT" else "PE"
    logger.info("%s %s @ %.2f crossed previous-day level %.2f", event, symbol, spot, level)
    now_ist = datetime.now(IST)
    if not entry_window_open(now_ist):
        _skip(event, symbol, f"outside entry window {settings.ENTRY_START}-{settings.ENTRY_CUTOFF}")
        return
    if not (settings.ENABLE_AUTO_PAPER_TRADING and paper_engine.risk_manager.is_trading_allowed):
        why = "daily loss limit reached" if paper_engine.risk_manager._circuit_tripped else "auto trading paused"
        logger.info("%s %s skipped: %s", event, symbol, why)
        _record_skip(symbol, f"PDL: {why}" if event == "PDL_BREAKDOWN" else why)
        return
    min_rvol = settings.PDL_MIN_RVOL if event == "PDL_BREAKDOWN" else settings.PDH_MIN_RVOL
    if min_rvol > 0 and now_ist.time() < FIRST_BAR_READY:
        _pending_open_breakouts[symbol] = (now_ist.date(), event)
        logger.info("%s %s: before the first 5-min bar closes; volume checked at %s",
                    event, symbol, FIRST_BAR_READY.strftime("%H:%M:%S"))
        return
    if not await _pdh_filters_pass(provider, symbol, now_ist, event):
        return
    filters = {"min_premium": settings.PDH_MIN_PREMIUM, "target_pct": settings.PDH_TARGET_PCT}
    if event == "PDH_BREAKOUT" and settings.PDH_STOP_MODE.upper() == "SPOT":
        filters["spot_stop"] = round(level * (1 - settings.PDH_SPOT_STOP_PCT / 100.0), 2)
    await ws_hub.broadcast_channel("signals", {
        "symbol": symbol, "timeframe": "LIVE", "signal": "BUY" if option_type == "CE" else "SELL",
        "strategy": event, "price": spot, "level": level,
    })
    await _enter_options(provider, symbol, option_type, event, {"underlying": symbol, "level": level}, **filters)


BREAKOUT_STRATEGIES = ("PDH_BREAKOUT", "PDL_BREAKDOWN", "PDH_BREAKOUT_STOCK", "PDL_BREAKDOWN_STOCK")


async def _enter_breakout_stock(symbol: str, event: str, ltp: float) -> None:
    """Paper-trade the shares on the same breakout: long above PDH, short below PDL."""
    if not entry_window_open(datetime.now(IST)):
        return
    lv = pdh_detector.levels(symbol)
    is_long = event == "PDH_BREAKOUT"
    buffer = settings.PDH_STOCK_SL_PCT / 100.0
    sl = round(lv.prev_high * (1 - buffer), 2) if is_long else round(lv.prev_low * (1 + buffer), 2)
    risk = abs(ltp - sl)
    if risk <= 0 or (is_long and sl >= ltp) or ((not is_long) and sl <= ltp):
        logger.info("%s %s stock entry skipped: price %.2f already past stop %.2f", event, symbol, ltp, sl)
        return
    sign = 1 if is_long else -1
    t1, t2, t3 = (round(ltp + sign * n * risk, 2) for n in (1, 2, 3))
    strategy = event + "_STOCK"
    ok, msg, pos_id = paper_engine.execute_signal_entry(
        symbol=symbol, side="BUY" if is_long else "SELL", price=ltp, stop_loss=sl,
        target_1=t1, target_2=t2, target_3=t3, strategy=strategy,
    )
    logger.info("%s -> paper %s %s shares @ %.2f (SL %.2f): %s", event, "BUY" if is_long else "SELL",
                symbol, ltp, sl, msg)
    if ok:
        pos = paper_engine.positions.get(pos_id, {})
        await ws_hub.broadcast_channel("paper_trades", {
            "action": "ORDER_FILLED", "symbol": symbol, "side": "BUY" if is_long else "SELL",
            "price": ltp, "quantity": pos.get("quantity"), "position_id": pos_id,
            "stop_loss": sl, "target_1": t1, "strategy": strategy,
        })


_nse_session: dict = {"day": None, "open": False, "checked": -1e9}


async def _nse_session_today(provider, now_ist: datetime) -> bool:
    """True once NSE is confirmed to be trading today (a weekday can still be an exchange holiday)."""
    from app.paper_trading.manual import market_open as nse_open
    if not nse_open(now_ist):
        return False
    day, t = now_ist.date(), asyncio.get_running_loop().time()
    if _nse_session["day"] != day:
        _nse_session.update(day=day, open=False, checked=-1e9)
    if not _nse_session["open"] and t - _nse_session["checked"] >= 60:
        _nse_session["checked"] = t
        get_status = getattr(provider, "get_market_status", None)
        _nse_session["open"] = True if get_status is None else (await get_status()).status == "OPEN"
    return _nse_session["open"]


async def _manage_option_positions(provider, now_ist: datetime, engine=None) -> None:
    """Mark open option positions to their live premium; square off breakout trades at EOD.
    `engine`: the paper account to manage (default: the main one)."""
    engine = engine or paper_engine
    get_ltp = getattr(provider, "get_ltp_by_key", None)
    for pos in list(engine.positions.values()):
        if pos["status"] != "OPEN" or not pos.get("instrument_key") or get_ltp is None:
            continue
        ltp = await get_ltp(pos["instrument_key"])
        if ltp:
            engine.update_price_tick(pos["symbol"], ltp, ltp, ltp)
        get_cp = getattr(provider, "get_prev_close_by_key", None)
        cp = get_cp(pos["instrument_key"]) if get_cp else None
        if cp:
            pos["prev_close"] = cp
            pos["prev_close_day"] = now_ist.date().isoformat()
    # Stock-based stop: exit the option when its stock falls back below the breakout level
    spot_pos = [p for p in engine.positions.values()
                if p["status"] == "OPEN" and p.get("spot_stop") and p.get("underlying")]
    if spot_pos:
        uq = await provider.get_quotes(sorted({p["underlying"] for p in spot_pos}))
        for p in spot_pos:
            q = uq.get(p["underlying"])
            if q and not q.is_demo and q.freshness != "STALE" and q.ltp and q.ltp <= p["spot_stop"]:
                logger.info("SPOT_STOP %s: %s %.2f <= %.2f", p["symbol"], p["underlying"], q.ltp, p["spot_stop"])
                engine.close_positions_where(lambda x, pid=p["id"]: x["id"] == pid, "SPOT_STOP")
    today = now_ist.date().isoformat()
    # An option past its expiry (e.g. TradePilot was off on expiry day) is closed straight away
    expired = engine.close_positions_where(
        lambda p: p.get("is_option") and p.get("expiry") and p["expiry"] < today, "EXPIRED")
    if expired:
        logger.info("Closed %d option position(s) past expiry", expired)
    from app.paper_trading import runner
    from app.paper_trading.engine import opened_before
    nse = lambda p: p.get("exchange") != "MCX"     # MCX trades until 23:30, so it has its own close time
    if not settings.CARRY_FORWARD:
        # Intraday only: anything still open from an earlier day (e.g. TradePilot was off at the
        # square-off time) is closed as soon as its market is open again
        from app.paper_trading.manual import market_open as nse_open
        from app.paper_trading.mcx import market_open as mcx_open

        # A carried runner is held through the next session and closed at its square-off time
        waiting = [p for p in engine.positions.values() if p["status"] == "OPEN" and p.get("runner_active")
                   and not p.get("runner_exit_day") and opened_before(p, today)]
        if waiting and await _nse_session_today(provider, now_ist):
            for p in waiting:
                engine.set_position_fields(p["id"], runner_exit_day=today)

        def carried_mcx_rb(p):
            # MCX range break commodities in MCX_RB_CARRY_SYMBOLS carry overnight; their expiry close still applies
            # and so do MCX EMA cross trades while MCX_XO_CARRY is on
            from app.strategies.mcx_cross import McxCross
            from app.strategies.mcx_range import McxRange
            return McxRange.carried(p, settings) or McxCross.carried(p, settings)

        def leftover(p):
            if not opened_before(p, today) or carried_mcx_rb(p):
                return False
            if runner.keep_overnight(p, today, settings):
                return False
            if p.get("runner_active") and p.get("carry_ok") and p.get("runner_exit_day") == today:
                return False         # its exit session: sold by its stop or at the square-off below
            return mcx_open(now_ist) if p.get("exchange") == "MCX" else nse_open(now_ist)

        closed = engine.close_positions_where(leftover, "NOT_CARRIED")
        if closed:
            logger.info("Intraday only: closed %d position(s) left over from an earlier day", closed)
        if now_ist.time() >= _hhmm(settings.MCX_EOD_EXIT):
            closed = engine.close_positions_where(lambda p: p.get("exchange") == "MCX" and not carried_mcx_rb(p), "EOD_CLOSE")
            if closed:
                logger.info("MCX intraday square-off: closed %d position(s)", closed)
    if now_ist.time() >= _hhmm(settings.OPTION_EOD_EXIT):
        if settings.CARRY_FORWARD:
            # Carry forward: hold overnight; only options expiring today are squared off
            closed = engine.close_positions_where(
                lambda p: nse(p) and p.get("is_option") and (not p.get("expiry") or p["expiry"] <= today), "EXPIRY_CLOSE")
        else:
            # Intraday only: every NSE trade (auto and manual, options and stocks) is closed
            # except High Volume runners, which may be carried to the next session
            closed = engine.close_positions_where(
                lambda p: nse(p) and not runner.keep_overnight(p, today, settings), "EOD_CLOSE")
        if closed:
            logger.info("EOD square-off: closed %d position(s)", closed)
    if now_ist.time() >= _hhmm(settings.MCX_EXPIRY_EXIT):
        closed = engine.close_positions_where(
            lambda p: p.get("exchange") == "MCX" and p.get("expiry") and p["expiry"] <= today, "EXPIRY_CLOSE")
        if closed:
            logger.info("MCX expiry square-off: closed %d position(s)", closed)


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
            now_ist = datetime.now(IST)

            if settings.PDH_BREAKOUT_ENABLED:
                universe = await _pdh_universe(provider, instruments)
                _ensure_pdh_levels(provider, universe, now_ist.date())
                scan_syms = [i.symbol for i in universe if pdh_detector.has_levels_for(i.symbol, now_ist.date())]
                extra = [s for s in scan_syms if s not in quotes]
                scan_quotes = {**quotes, **(await provider.get_quotes(extra) if extra else {})}
                volume_leaders.update_quotes(scan_quotes)
                # Checked every loop (not only when the dashboard asks) so each stock's time is when it first qualified
                volume_leaders.leaders(now_ist, settings.HIGH_VOLUME_MIN_RVOL, 0, levels=pdh_detector.levels)
                if volume_leaders.missing_cross and not getattr(getattr(provider, "historical", None), "rate_limited", False):
                    volume_leaders.ensure_cross_times(provider, volume_leaders.missing_cross, now_ist.date())
                if scan_syms and (_pdh_loader is None or _pdh_loader.done()):
                    # Display-only list loads after the trading levels, never at the same time (Upstox rate limits)
                    volume_leaders.ensure_baselines(provider, scan_syms, now_ist.date())
                for sym in scan_syms:
                    q = scan_quotes.get(sym)
                    if q is None:
                        continue
                    if q.is_demo or q.freshness == "STALE":
                        continue
                    event = pdh_detector.check(sym, q.ltp, now_ist)
                    if event:
                        volume_leaders.record_cross(sym, "PDH" if event == "PDH_BREAKOUT" else "PDL", now_ist)
                        await _enter_breakout_option(provider, sym, event, q.ltp)
                        if settings.PDH_BUY_STOCK and not settings.OPTIONS_ONLY:
                            await _enter_breakout_stock(sym, event, q.ltp)
                await _process_pending_breakouts(provider, now_ist, scan_quotes)
                if settings.HV_ORB_ENABLED and hv_panel.active:      # off after the panel's Close
                    await _hv_orb_check(provider, now_ist, scan_quotes)
            await _manage_option_positions(provider, now_ist)
            await _manage_option_positions(provider, now_ist, mcx_ce_engine)   # MCX Chandelier's own account
            await _manage_option_positions(provider, now_ist, mcx_rb_engine)   # MCX range break's own account (paper only)
            await _manage_option_positions(provider, now_ist, nifty_bk_engine)   # NIFTY break's own account (paper only)
            await _manage_option_positions(provider, now_ist, nifty_xo_engine)   # NIFTY EMA/SMA cross's own account (paper only)
            await _manage_option_positions(provider, now_ist, mcx_xo_engine)   # MCX EMA cross's own account (paper only)
            await _manage_option_positions(provider, now_ist, skip_rev_engine)   # Reverse Skips' own account (paper only)
            await _manage_option_positions(provider, now_ist, hv_engine)   # High Volume BTST's own account
            await _manage_option_positions(provider, now_ist, manual_engine)   # Manual Trading's own account
            for v in cap_test.versions:
                await _manage_option_positions(provider, now_ist, v.engine)   # Capital Test's two accounts (paper only)
            if getattr(provider, "historical", None) is not None:
                from app.strategies.mcx_chandelier import mcx_chandelier
                from app.strategies.mcx_range import mcx_range
                from app.strategies.nifty_break import nifty_break
                await mcx_chandelier.tick(provider, mcx_ce_engine, settings, now_ist)
                await mcx_range.tick(provider, mcx_rb_engine, settings, now_ist)
                await nifty_break.tick(provider, nifty_bk_engine, settings, now_ist)
                from app.strategies.nifty_cross import nifty_cross
                await nifty_cross.tick(provider, nifty_xo_engine, settings, now_ist)
                from app.strategies.mcx_cross import mcx_cross
                await mcx_cross.tick(provider, mcx_xo_engine, settings, now_ist)
                from app.strategies.skip_reverse import skip_reverse
                await skip_reverse.tick(provider, skip_rev_engine, settings, now_ist)

            if loop.time() - last_refresh >= SIGNAL_REFRESH_SECONDS:
                await _refresh_signal_timeframe(provider, symbols)
                last_refresh = loop.time()

            for sym, q in quotes.items():
                # 1. Update open paper positions with live tick prices (Trailing SL & Target checks)
                # Use the live price for SL/target checks. q.high/q.low are the whole session's
                # range, which would stop out a trade opened after an earlier dip.
                paper_engine.update_price_tick(
                    symbol=sym,
                    current_price=q.ltp,
                    high=q.ltp,
                    low=q.ltp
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

                if not settings.SWIFTTREND_AUTO_TRADE:
                    pass  # SwiftTrend is display-only: the signal below is broadcast, no trade
                elif (settings.ENABLE_AUTO_PAPER_TRADING and settings.OPTIONS_ONLY
                        and paper_engine.risk_manager.is_trading_allowed):
                    # BUY flip -> buy calls, SELL flip -> buy puts (ATM/OTM per OPTION_STRIKES)
                    await _enter_options(provider, sym, "CE" if st_res.is_uptrend else "PE", "SWIFTTREND",
                                         {"underlying": sym, "timeframe": SIGNAL_TIMEFRAME})
                elif (settings.ENABLE_AUTO_PAPER_TRADING and paper_engine.risk_manager.is_trading_allowed
                        and entry_window_open(datetime.now(IST))):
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


STOP_EXITS = ("STOP_LOSS", "TRAIL_STOP", "SPOT_STOP")


def _won(t: dict) -> bool:
    """Half booked at +10%: a winner, like a target hit (no re-entry), however the rest then closed."""
    return bool(t.get("half_booked")) or any(x.get("reason") == "HALF_BOOKED" for x in t.get("exits") or [])


def _underlying_of(t: dict) -> str:
    return t.get("underlying") or (t.get("symbol") or "").split(" ")[0]


def _on_position_closed(pos: dict, reason: str) -> None:
    """Re-arm a PDH/PDL stock after its option is stopped out, so a fresh break buys again."""
    if (not settings.PDH_REENTER_AFTER_SL or pos.get("strategy") not in ("PDH_BREAKOUT", "PDL_BREAKDOWN")
            or reason not in STOP_EXITS or _won(pos)):
        return
    sym = _underlying_of(pos)
    today = datetime.now(IST).date()
    if pdh_detector.rearm(sym, today, settings.PDH_MAX_ENTRIES_PER_DAY):
        logger.info("PDH %s re-armed after %s (%d/%d buys today): will buy again on a fresh break",
                    sym, reason, pdh_detector.entries_today(sym, today), settings.PDH_MAX_ENTRIES_PER_DAY)


paper_engine.on_close = _on_position_closed

# LIVE TRADING: mirror paper buys/exits to Zerodha when switched on (Brokers tab). Off until you turn it on.
from app.brokers.live import live_trader
from app.news.feed import _desktop_notify
live_trader.notify = _desktop_notify
live_trader.attach(paper_engine)
live_trader.attach(hv_engine)          # High Volume BTST's own account: live like the main one when switched on
live_trader.attach(manual_engine)      # Manual Trading's own account: live when the Brokers tab's "manual" switch allows
live_trader.attach(mcx_ce_engine)
live_trader.attach(nifty_xo_engine)    # NIFTY EMA/SMA Cross: live only when its own switch on the Brokers tab is on
# mcx_rb, nifty_bk, mcx_xo, skip_rev and Capital Test engines are never attached: paper only


def _seed_fired_from_todays_trades(now_ist: datetime) -> int:
    """Rebuild today's per-stock breakout state from today's trades, so a restart neither
    buys a stock again too early nor forgets a stock that was stopped out and re-armed."""
    today = now_ist.date()
    by_stock: Dict[str, list] = {}
    for t in list(paper_engine.closed_trades) + list(paper_engine.positions.values()):
        if t.get("strategy") not in ("PDH_BREAKOUT", "PDL_BREAKDOWN"):
            continue
        if paper_engine.opened_on_ist(t) == today and _underlying_of(t):
            by_stock.setdefault(_underlying_of(t), []).append(t)
    for sym, trades in by_stock.items():
        is_open = any(t.get("status") == "OPEN" for t in trades)
        last = max(trades, key=lambda t: str(t.get("closed_at") or "9999"))
        armed = (settings.PDH_REENTER_AFTER_SL and not is_open
                 and last.get("exit_reason") in STOP_EXITS and not _won(last) and len(trades) < settings.PDH_MAX_ENTRIES_PER_DAY)
        pdh_detector.set_state(sym, today, entries=len(trades), armed=armed)
    only_test = cap_test.traded_today(today) - set(by_stock)       # e.g. bought while the terminal was closed or full
    for sym in only_test:
        pdh_detector.set_state(sym, today, entries=1, armed=False)
    return len(by_stock) + len(only_test)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    # 1. Initialize Database Tables
    await init_db()
    seeded = _seed_fired_from_todays_trades(datetime.now(IST))
    if seeded:
        logger.info("PDH: %d stock(s) already traded today, won't re-enter", seeded)

    # 2. Connect Market Data Provider
    provider = get_market_data_provider()
    connected = await provider.connect()
    logger.info("Market data provider: %s (connected=%s)", type(provider).__name__, connected)

    from app.paper_trading import runner_settings  # noqa: F401  (applies the saved High Volume BTST settings)

    # 3. Start Market Scheduler
    scheduler.start()

    # 4. Start Live WebSocket Broadcast Background Worker
    global stream_task
    _seed_skip_log()
    stream_task = asyncio.create_task(live_broadcast_worker())

    # 5. Live news (NSE filings + market headlines), display only
    if settings.NEWS_ENABLED:
        news_feed.desktop_alerts = settings.BLOCK_DEAL_DESKTOP_ALERTS
        news_feed.start(get_market_data_provider)

    # 6. Daily OneDrive backup of the data folder
    if settings.ONEDRIVE_BACKUP_ENABLED:
        daily_backup.start(settings)

    # 7. USD EMA cross on Nasdaq, Bitcoin, Ether and gold: each its own loop and USD paper account (Yahoo prices, not Upstox)
    from app.strategies.usd_index import MARKETS
    for m in MARKETS.values():
        m.start(settings)

    # 8. No idle sleep in market hours
    if settings.KEEP_MAC_AWAKE:
        keep_awake.start(settings)

    # 9. Telegram bot: updates out, paper trades in (needs TELEGRAM_BOT_TOKEN in .env)
    from app.notify.telegram import telegram_bot
    telegram_bot.start(settings, get_market_data_provider)

    yield

    # Teardown
    telegram_bot.stop()
    keep_awake.stop()
    for m in MARKETS.values():
        m.stop()
    if stream_task:
        stream_task.cancel()
    news_feed.stop()
    daily_backup.stop()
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
app.include_router(news_router, prefix="/api/v1")
app.include_router(brokers_router, prefix="/api/v1")
app.include_router(usd_index_router, prefix="/api/v1")
app.include_router(telegram_router, prefix="/api/v1")
app.include_router(arjun_router, prefix="/api/v1")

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
