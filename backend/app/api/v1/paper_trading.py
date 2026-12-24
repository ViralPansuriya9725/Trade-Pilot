"""
Paper Trading Management & Execution Endpoints.
"""

from typing import List, Optional
from pydantic import BaseModel
from fastapi import APIRouter, HTTPException

from app.paper_trading.engine import PaperTradingEngine
from app.schemas.trading import (
    PaperAccountSummary,
    PaperPositionSchema,
    PaperOrderCreate,
    PaperTradeAuditSchema,
)

router = APIRouter(prefix="/paper", tags=["Paper Trading"])


def _live_detail(p: dict) -> Optional[str]:
    """'Upstox: FILLED 1100 held · Upstox 2: FILLED 1100 held' for a position sent to live accounts."""
    from app.brokers.hub import broker_hub
    legs = (p.get("live") or {}).get("accounts") or {}
    if not legs:
        return None
    return " · ".join(f"{broker_hub.display_name(b)}: {l.get('status')}"
                      + (f" {int(l.get('filled', 0)) - int(l.get('sold', 0))} held" if l.get("filled") else "")
                      for b, l in legs.items())

# Global shared paper trading engine instance
from app.core.config import settings
from app.paper_trading.trade_history import DEFAULT_HISTORY_FILE

paper_engine = PaperTradingEngine(
    initial_capital=settings.INITIAL_VIRTUAL_CAPITAL,
    history_path=DEFAULT_HISTORY_FILE,
)
paper_engine.half_book = True      # Paper Trading Terminal: half at +10%, the rest at break-even
paper_engine.half_trail_rest = True   # Paper Trading Terminal: after the half, no target; the rest trails
from app.paper_trading.panel_switch import PanelSwitch
# The terminal's Close / Resume: while closed, the main account takes no new trade from any strategy
TERMINAL_CLOSED = "Paper Trading Terminal is closed from its panel"
paper_panel = PanelSwitch(DEFAULT_HISTORY_FILE.parent / "terminal_panel.json", "Paper Trading Terminal")
paper_engine.entries_blocked = None if paper_panel.active else TERMINAL_CLOSED

# MCX Chandelier Exit trades live in their own paper account: own capital, own open positions
# and own trade history (data/mcx_chandelier/), never mixed with the main auto trades.
MCX_CE_HISTORY_FILE = DEFAULT_HISTORY_FILE.parent / "mcx_chandelier" / "trade_history.jsonl"
from app.strategies.mcx_chandelier import McxSettings, mcx_chandelier as _mcx_ce

mcx_ce_settings = McxSettings(MCX_CE_HISTORY_FILE.parent / "settings.json", settings)
_mcx_ce.cfg = mcx_ce_settings
mcx_ce_engine = PaperTradingEngine(
    initial_capital=mcx_ce_settings.capital,
    history_path=MCX_CE_HISTORY_FILE,
)

# MCX evening range break: its own paper account too (data/mcx_range/). Paper only, never live.
MCX_RB_HISTORY_FILE = DEFAULT_HISTORY_FILE.parent / "mcx_range" / "trade_history.jsonl"
from app.strategies.mcx_range import default_settings as _rb_defaults, mcx_range as _mcx_rb

mcx_rb_settings = McxSettings(MCX_RB_HISTORY_FILE.parent / "settings.json", _rb_defaults(settings), "MCX Range Break")
_mcx_rb.cfg = mcx_rb_settings
mcx_rb_engine = PaperTradingEngine(
    initial_capital=mcx_rb_settings.capital,
    history_path=MCX_RB_HISTORY_FILE,
)

# NIFTY break: its own paper account (data/nifty_break/). Paper only, never live.
NIFTY_BK_HISTORY_FILE = DEFAULT_HISTORY_FILE.parent / "nifty_break" / "trade_history.jsonl"
from app.strategies.nifty_break import default_settings as _nb_defaults, nifty_break as _nifty_bk

nifty_bk_settings = McxSettings(NIFTY_BK_HISTORY_FILE.parent / "settings.json", _nb_defaults(settings), "NIFTY Break")
_nifty_bk.cfg = nifty_bk_settings
_nifty_bk.log_path = NIFTY_BK_HISTORY_FILE.parent / "oi_log.jsonl"
nifty_bk_engine = PaperTradingEngine(
    initial_capital=nifty_bk_settings.capital,
    history_path=NIFTY_BK_HISTORY_FILE,
)

# NIFTY EMA / SMA crossover: its own paper account too (data/nifty_cross/). Live only when you pick it on the
# Brokers tab (off by default) and Live Trading is on.
NIFTY_XO_HISTORY_FILE = DEFAULT_HISTORY_FILE.parent / "nifty_cross" / "trade_history.jsonl"
from app.strategies.nifty_cross import default_settings as _xo_defaults, nifty_cross as _nifty_xo

nifty_xo_settings = McxSettings(NIFTY_XO_HISTORY_FILE.parent / "settings.json", _xo_defaults(settings), "NIFTY EMA/SMA Cross")
_nifty_xo.cfg = nifty_xo_settings
NIFTY_XO_TIMEFRAME_FILE = NIFTY_XO_HISTORY_FILE.parent / "timeframe.json"
from app.strategies.nifty_cross import load_timeframe as _xo_load_tf
_xo_load_tf(settings, NIFTY_XO_TIMEFRAME_FILE)
NIFTY_XO_RULES_FILE = NIFTY_XO_HISTORY_FILE.parent / "rules.json"            # EMA / SMA lengths and times
from app.strategies.nifty_cross import load_rules as _xo_load_rules
_xo_load_rules(settings, NIFTY_XO_RULES_FILE)
_nifty_xo.load_active(NIFTY_XO_HISTORY_FILE.parent / "panel.json")          # the panel's Close / Resume
nifty_xo_engine = PaperTradingEngine(
    initial_capital=nifty_xo_settings.capital,
    history_path=NIFTY_XO_HISTORY_FILE,
)
nifty_xo_engine.half_book = False   # no half at +10% since 25 Dec 2026: it cost money on every setting, 2023 - 2026

# MCX EMA 9 / EMA 18 crossover in a price range: its own paper account (data/mcx_cross/). Paper only, never live.
MCX_XO_HISTORY_FILE = DEFAULT_HISTORY_FILE.parent / "mcx_cross" / "trade_history.jsonl"
from app.strategies.mcx_cross import default_settings as _mxo_defaults, mcx_cross as _mcx_xo

mcx_xo_settings = McxSettings(MCX_XO_HISTORY_FILE.parent / "settings.json", _mxo_defaults(settings), "MCX EMA Cross")
_mcx_xo.cfg = mcx_xo_settings
_mcx_xo.load_prefs(settings, MCX_XO_HISTORY_FILE.parent / "prefs.json")
mcx_xo_engine = PaperTradingEngine(
    initial_capital=mcx_xo_settings.capital,
    history_path=MCX_XO_HISTORY_FILE,
)

# Reverse Skips: each skipped main-account signal buys the opposite option, in its own paper account
# (data/skip_reverse/). Paper only, never live.
SKIP_REV_HISTORY_FILE = DEFAULT_HISTORY_FILE.parent / "skip_reverse" / "trade_history.jsonl"
skip_rev_engine = PaperTradingEngine(
    initial_capital=settings.SKIP_REV_CAPITAL,
    history_path=SKIP_REV_HISTORY_FILE,
)
# High Volume BTST: its own paper account (data/hv_btst/), apart from the Paper Trading Terminal.
# Same rules as before (part booking, runner, overnight carry, half at +10%); attached to Live Trading
# like the main account, so a live switch still covers it.
HV_BTST_HISTORY_FILE = DEFAULT_HISTORY_FILE.parent / "hv_btst" / "trade_history.jsonl"
hv_engine = PaperTradingEngine(
    initial_capital=settings.HV_BTST_CAPITAL,
    history_path=HV_BTST_HISTORY_FILE,
)
hv_engine.half_book = True
hv_panel = PanelSwitch(HV_BTST_HISTORY_FILE.parent / "panel.json", "High Volume BTST")   # the panel's Close / Resume
_is_hv = lambda p: p.get("strategy") == "HV_ORB"

# Manual Trading: the trades you place yourself, in their own paper account (data/manual/), shown only on the
# Manual Trading tab. Attached to Live Trading like before (the "manual" switch on the Brokers tab).
MANUAL_HISTORY_FILE = DEFAULT_HISTORY_FILE.parent / "manual" / "trade_history.jsonl"
manual_engine = PaperTradingEngine(
    initial_capital=settings.MANUAL_CAPITAL,
    history_path=MANUAL_HISTORY_FILE,
)

# Capital Test: the terminal's signals in two Rs 1.5 lakh accounts with different trade sizes (data/capital_test/).
# Paper only, never live. The accounts name themselves.
from app.paper_trading.capital_test import CapitalTest
cap_test = CapitalTest(DEFAULT_HISTORY_FILE.parent / "capital_test", settings)

# How each account is named in alerts (Telegram)
for _e, _n in ((paper_engine, "Paper Trading Terminal"), (mcx_ce_engine, "MCX Chandelier"), (mcx_rb_engine, "MCX Range Break"),
               (nifty_bk_engine, "NIFTY Break"), (nifty_xo_engine, "NIFTY EMA/SMA Cross"), (mcx_xo_engine, "MCX EMA Cross"),
               (skip_rev_engine, "Reverse Skips"), (hv_engine, "High Volume BTST"), (manual_engine, "Manual Trading")):
    _e.name = _n


def _engine(account: str = "main") -> PaperTradingEngine:
    """main: the Paper Trading Terminal's account; manual: your Manual Trading account."""
    return manual_engine if (account or "").lower() == "manual" else paper_engine

from app.paper_trading.skip_log import skip_log as _skip_log
from app.strategies.skip_reverse import skip_reverse as _skip_rev
_skip_log.listeners.append(_skip_rev.on_skip)


@router.get("/account", response_model=PaperAccountSummary)
async def get_paper_account(source: str = "all"):
    """source=auto: TradePilot's automatic trades only (manual trades have their own overview)."""
    return paper_engine.get_summary(auto_only=source.lower() == "auto")


@router.get("/positions", response_model=List[PaperPositionSchema])
async def get_paper_positions(account: str = "main"):
    from datetime import datetime
    import pytz
    paper_engine = _engine(account)

    today = datetime.now(pytz.timezone("Asia/Kolkata")).date()
    res: List[PaperPositionSchema] = []
    for p in paper_engine.positions.values():
        if p["status"] == "OPEN":
            opened_on = paper_engine.opened_on_ist(p)
            pnl_pct = ((p["current_price"] - p["entry_price"]) / p["entry_price"] * 100.0) if p["side"] == "LONG" else (
                (p["entry_price"] - p["current_price"]) / p["entry_price"] * 100.0
            )
            res.append(PaperPositionSchema(
                id=p["id"],
                symbol=p["symbol"],
                side=p["side"],
                quantity=p["quantity"],
                entry_price=round(p["entry_price"], 2),
                current_price=round(p["current_price"], 2),
                stop_loss=round(p["stop_loss"], 2),
                target_1=round(p["target_1"], 2),
                target_2=round(p["target_2"], 2),
                target_3=round(p["target_3"], 2),
                unrealized_pnl=round(p["unrealized_pnl"], 2),
                realized_pnl=round(p["realized_pnl"], 2),
                total_charges=round(p["total_charges"], 2),
                status=p["status"],
                opened_at=p["opened_at"],
                pnl_pct=round(pnl_pct, 2),
                invested_amount=round(paper_engine.invested_amount(p), 2),
                current_value=round(p["current_price"] * p["quantity"], 2),
                lot_size=p.get("lot_size", 1),
                lots=(p["quantity"] // p["lot_size"]) if p.get("lot_size", 1) > 1 else None,
                is_option=p.get("is_option", False),
                strategy=p.get("strategy"),
                label=p.get("label"),
                expiry=p.get("expiry"),
                opened_on=opened_on.isoformat() if opened_on else None,
                days_held=(today - opened_on).days if opened_on else 0,
                carried_forward=bool(opened_on and opened_on < today),
                has_target=p["target_1"] < paper_engine.NO_TARGET,
                manual_levels=bool(p.get("manual_levels")),
                spot_stop=p.get("spot_stop"),
                underlying=p.get("underlying"),
                trail_pct=p.get("trail_pct"),
                trail_start_pct=p.get("trail_start_pct"),
                trailing_active=bool(p.get("trailing_active")),
                peak_price=round(p["peak_price"], 2) if p.get("peak_price") else None,
                entry_no=int(p.get("entry_no") or 1),
                runner=bool(p.get("runner")),
                runner_active=bool(p.get("runner_active")),
                half_booked=bool(p.get("half_booked")),
                live_status=(p.get("live") or {}).get("status"),
                live_filled=int((p.get("live") or {}).get("filled", 0)) - int((p.get("live") or {}).get("sold", 0)),
                live_detail=_live_detail(p),
            ))
    # carried-forward (oldest) first
    res.sort(key=lambda r: (not r.carried_forward, r.opened_on or ""))
    return res


def is_manual(t: dict) -> bool:
    """Trades you placed yourself from the Manual Trade panel."""
    return (t.get("strategy") or "") == "MANUAL"


@router.get("/history")
async def get_trade_history(days: int = 0, source: str = "all", account: str = "main"):
    """Finished trades (newest first) with P&L, plus totals. days=0: all; 1: today; N: last N days.
    source: all, auto (TradePilot's own trades) or manual (your Manual Trade panel buys)."""
    from datetime import datetime, timedelta
    import pytz

    ist = pytz.timezone("Asia/Kolkata")
    paper_engine = _engine(account)

    def closed_day(t):
        ts = t.get("closed_at") or t.get("opened_at")
        ts = datetime.fromisoformat(ts) if isinstance(ts, str) else ts
        if ts.tzinfo is None:
            ts = pytz.utc.localize(ts)
        return ts.astimezone(ist).date()

    trades = list(paper_engine.closed_trades)
    if days > 0:
        start = (datetime.now(ist) - timedelta(days=days - 1)).date()
        trades = [t for t in trades if closed_day(t) >= start]
    trades.sort(key=lambda t: str(t.get("closed_at") or ""), reverse=True)

    # Manual vs automatic, side by side for the same period (open positions included)
    open_pos = [p for p in paper_engine.positions.values() if p["status"] == "OPEN"]
    by_source = {}
    for name, pick in (("auto", lambda t: not is_manual(t)), ("manual", is_manual)):
        part = [t for t in trades if pick(t)]
        opn = [p for p in open_pos if pick(p)]
        by_source[name] = dict(paper_engine.history_summary(part), open_count=len(opn),
                               open_pnl=round(sum(p["unrealized_pnl"] for p in opn), 2))
    # Each auto strategy split into calls and puts, for the same period (e.g. PDH calls vs PDL puts)
    names = {"PDH_BREAKOUT": "PDH", "PDL_BREAKDOWN": "PDL", "HV_ORB": "High Volume"}
    groups = {}
    for t in trades:
        if is_manual(t):
            continue
        sym = str(t.get("symbol") or "")
        side = "calls" if sym.endswith("CE") else "puts" if sym.endswith("PE") else "stock"
        strat = t.get("strategy") or "OTHER"
        groups.setdefault((strat, side), []).append(t)
    by_strategy = sorted(
        ({"strategy": strat, "side": side, "label": f"{names.get(strat, strat)} {side}",
          **paper_engine.history_summary(part)} for (strat, side), part in groups.items()),
        key=lambda r: -r["trades"])
    source = (source or "all").lower()
    if source == "manual":
        trades = [t for t in trades if is_manual(t)]
    elif source == "auto":
        trades = [t for t in trades if not is_manual(t)]

    # Day-wise P&L (by IST close date), with a running total oldest -> newest
    by_day = {}
    for t in trades:
        d = by_day.setdefault(closed_day(t), {"trades": 0, "wins": 0, "losses": 0, "net_pnl": 0.0,
                                              "charges": 0.0, "invested": 0.0})
        d["trades"] += 1
        d["wins"] += t["net_pnl"] > 0
        d["losses"] += t["net_pnl"] < 0
        d["net_pnl"] += t["net_pnl"]
        d["charges"] += t.get("charges", 0.0)
        d["invested"] += t.get("invested", 0.0)
    daily, running = [], 0.0
    for day in sorted(by_day):
        d = by_day[day]
        running += d["net_pnl"]
        daily.append({"date": day.isoformat(), "trades": d["trades"], "wins": d["wins"], "losses": d["losses"],
                      "net_pnl": round(d["net_pnl"], 2), "charges": round(d["charges"], 2),
                      "invested": round(d["invested"], 2), "cumulative": round(running, 2)})
    daily.reverse()

    unrealized = sum(p["unrealized_pnl"] for p in paper_engine.positions.values() if p["status"] == "OPEN")
    account = {
        "open_pnl": round(unrealized, 2),
        "open_count": paper_engine.open_position_count(),
        "account_pnl": round(paper_engine.get_current_equity() - paper_engine.initial_capital, 2),
        "initial_capital": paper_engine.initial_capital,
        **paper_engine.today_pnl(),
    }
    return {"summary": paper_engine.history_summary(trades), "trades": trades, "daily": daily, "account": account,
            "by_source": by_source, "by_strategy": by_strategy, "source": source}


@router.get("/trades", response_model=List[PaperTradeAuditSchema])
async def get_paper_trade_audit():
    res: List[PaperTradeAuditSchema] = []
    for t in paper_engine.audit_log:
        res.append(PaperTradeAuditSchema(
            id=t["id"],
            position_id=t["position_id"],
            symbol=t["symbol"],
            side=t["side"],
            price=round(t["price"], 2),
            quantity=t["quantity"],
            brokerage=20.0,
            stt=0.0,
            exchange_charges=0.0,
            gst=0.0,
            sebi_charges=0.0,
            stamp_duty=0.0,
            total_charges=round(t["total_charges"], 2),
            net_realized_pnl=round(t["net_realized_pnl"], 2),
            exit_reason=t.get("exit_reason"),
            executed_at=t["executed_at"],
        ))
    return res


@router.post("/orders")
async def place_paper_order(order: PaperOrderCreate):
    fill_price = order.price or 1000.0
    sl = order.stop_loss or (fill_price * 0.99 if order.side == "BUY" else fill_price * 1.01)
    t1 = order.target_1 or (fill_price * 1.01 if order.side == "BUY" else fill_price * 0.99)
    t2 = order.target_2 or (fill_price * 1.02 if order.side == "BUY" else fill_price * 0.98)
    t3 = order.target_3 or (fill_price * 1.03 if order.side == "BUY" else fill_price * 0.97)

    success, msg, pos_id = paper_engine.execute_signal_entry(
        symbol=order.symbol.upper(),
        side=order.side.upper(),
        price=fill_price,
        stop_loss=sl,
        target_1=t1,
        target_2=t2,
        target_3=t3,
    )
    if not success:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "FILLED", "message": msg, "position_id": pos_id}


@router.post("/pause")
async def toggle_paper_trading_pause():
    if paper_engine.risk_manager._is_paused:
        paper_engine.risk_manager.resume_trading()
        return {"is_paused": False, "message": "Paper trading resumed."}
    else:
        paper_engine.risk_manager.pause_trading()
        return {"is_paused": True, "message": "Paper trading PAUSED."}


@router.post("/close-all")
async def emergency_close_all():
    closed_count = paper_engine.close_all_positions() + hv_engine.close_all_positions() + manual_engine.close_all_positions()
    return {"status": "SUCCESS", "closed_positions_count": closed_count}


@router.post("/positions/{position_id}/exit")
async def manual_exit_position(position_id: str, portion: str = "all", account: str = "main"):
    """Manually exit one position: portion=all (full) or half (50%, whole lots)."""
    ok, msg = _engine(account).manual_exit(position_id, portion)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "SUCCESS", "message": msg}


@router.post("/exit-group")
async def manual_exit_group(which: str = "all"):
    """Manually exit a group of positions: all, profit, loss, carried or today."""
    try:
        n = paper_engine.manual_exit_group(which)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "SUCCESS", "closed_positions_count": n}


class ExitLevels(BaseModel):
    target: Optional[float] = None
    stop_loss: Optional[float] = None
    no_target: bool = False


@router.post("/positions/{position_id}/levels")
async def set_position_levels(position_id: str, body: ExitLevels, account: str = "main"):
    """Set this trade's own target / stop loss (or remove the target)."""
    ok, msg = _engine(account).set_exit_levels(position_id, body.target, body.stop_loss, body.no_target)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "SUCCESS", "message": msg}


@router.get("/pdh-filters")
async def get_pdh_filters():
    """Current PDH entry filters and the breakouts they turned down today."""
    from app.strategies.pdh_filters import todays_skips
    return {
        "min_rvol": settings.PDH_MIN_RVOL,
        "min_premium": settings.PDH_MIN_PREMIUM,
        "require_nifty_up": settings.PDH_REQUIRE_NIFTY_UP,
        "stop_mode": settings.PDH_STOP_MODE.upper(),
        "spot_stop_pct": settings.PDH_SPOT_STOP_PCT,
        "target_pct": settings.PDH_TARGET_PCT,
        "sl_pct": settings.OPTION_SL_PCT,
        "trail_pct": settings.OPTION_TRAIL_SL_PCT,
        "trail_start_pct": settings.OPTION_TRAIL_START_PCT,
        "reenter_after_sl": settings.PDH_REENTER_AFTER_SL,
        "max_entries_per_day": settings.PDH_MAX_ENTRIES_PER_DAY,
        "pdl_enabled": settings.PDH_TRADE_PDL_BREAKDOWN,
        "pdl_min_rvol": settings.PDL_MIN_RVOL,
        "pdl_require_nifty_down": settings.PDL_REQUIRE_NIFTY_DOWN,
        "skipped_today": todays_skips(),
    }


@router.get("/positions/{position_id}/chart")
async def get_position_chart(position_id: str, view: str = "option", timeframe: str = "5m", limit: int = 200,
                             account: str = "main"):
    """Candles for an open position (the option itself, or its stock) with buy / SL / target levels and % from entry."""
    from app.paper_trading.position_chart import (option_levels, parse_option_symbol, spot_at, stock_levels,
                                                  _as_dt)
    from app.providers.factory import get_market_data_provider
    from app.strategies.hv_orb import IST
    engine = {"mcx": mcx_ce_engine, "mcxrb": mcx_rb_engine, "nifty": nifty_bk_engine,
              "niftyxo": nifty_xo_engine, "mcxxo": mcx_xo_engine,
              "skiprev": skip_rev_engine, "hvbtst": hv_engine, "manual": manual_engine,
              **{f"cap{v.key}": v.engine for v in cap_test.versions}}.get(account, paper_engine)
    pos = engine.positions.get(position_id)
    if not pos or pos.get("status") != "OPEN":
        raise HTTPException(status_code=404, detail="Position not open")
    pos = dict(pos, has_target=pos["target_1"] < engine.NO_TARGET)
    provider = get_market_data_provider()
    opt = parse_option_symbol(pos["symbol"])
    underlying = (pos.get("underlying") or (opt[0] if opt else pos["symbol"].split(" ")[0])).upper()
    opened = _as_dt(pos.get("opened_at"))
    limit = max(50, min(limit, 500))

    if view == "option" and pos.get("is_option"):
        hist = getattr(provider, "historical", None)
        key = pos.get("instrument_key")
        candles = await hist.get_candles(key, timeframe=timeframe, limit=limit) if hist and key else []
        levels = option_levels(pos)
        title = pos["symbol"]
    elif pos.get("exchange") == "MCX" or str(pos.get("instrument_key") or "").startswith("MCX"):
        # MCX option: its underlying is a futures contract, charted and priced by its own key
        from app.paper_trading.mcx import fetch_quotes, mcx_master
        view = "stock"
        await mcx_master.ensure()
        fut_key = (mcx_master.by_key.get(pos.get("instrument_key")) or {}).get("underlying_key")
        hist = getattr(provider, "historical", None)
        candles = await hist.get_candles(fut_key, timeframe=timeframe, limit=limit) if hist and fut_key else []
        q = await fetch_quotes(provider.auth.get_token(), [fut_key]) if fut_key else {}
        spot_ltp = (q.get(fut_key) or {}).get("ltp") or (float(candles[-1].close) if candles else None)
        levels = stock_levels(pos, pos.get("entry_spot"), spot_ltp)
        title = f"{underlying} future"
    else:
        view = "stock"
        candles = await provider.get_historical_candles(underlying, timeframe=timeframe, limit=limit)
        entry_spot = pos.get("entry_spot")
        if not entry_spot:
            # older positions: stock price from the 1-minute candle when the option was bought
            m1 = await provider.get_historical_candles(underlying, timeframe="1m", limit=400)
            entry_spot = spot_at(m1, opened.astimezone(IST) if opened else None) or spot_at(candles, opened)
        quotes = await provider.get_quotes([underlying])
        q = quotes.get(underlying)
        spot_ltp = float(q.ltp) if q else (float(candles[-1].close) if candles else None)
        levels = stock_levels(pos, entry_spot, spot_ltp)
        title = underlying
    bars = [{"time": int(c.timestamp.timestamp()), "open": c.open, "high": c.high, "low": c.low, "close": c.close,
             "volume": int(c.volume or 0)} for c in candles]
    return {
        "view": view, "title": title, "symbol": pos["symbol"], "underlying": underlying, "timeframe": timeframe,
        "entry_time": int(opened.timestamp()) if opened else None, "candles": bars, "levels": levels,
        "note": ("Option stop loss / target converted to underlying prices with the option's delta at entry (approximate)."
                 if view == "stock" and pos.get("is_option") else ""),
    }


# ---------------- Manual option trades (paper) ----------------

@router.get("/manual/search")
async def manual_search(q: str, limit: int = 8):
    """Stocks / indices with options matching what you type, with their live price."""
    from app.paper_trading.manual import search
    from app.providers.factory import get_market_data_provider
    return {"results": await search(get_market_data_provider(), q, max(1, min(limit, 20)))}


@router.get("/manual/options/{symbol}")
async def manual_option_board(symbol: str, expiry: Optional[str] = None, around: int = 8):
    """Expiries plus call/put premiums for the strikes around the money."""
    from app.paper_trading.manual import option_board
    from app.providers.factory import get_market_data_provider
    try:
        board = await option_board(get_market_data_provider(), symbol, expiry, max(2, min(around, 20)))
        board["defaults"] = {"sl_pct": settings.OPTION_SL_PCT, "target_pct": settings.OPTION_TARGET_PCT,
                             "trail_pct": settings.OPTION_TRAIL_SL_PCT}
        return board
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class ManualOptionBuy(BaseModel):
    symbol: str
    expiry: str
    strike: float
    option_type: str                 # CE or PE
    lots: int = 1
    sl_pct: Optional[float] = None   # default: OPTION_SL_PCT
    target_pct: Optional[float] = None   # default: OPTION_TARGET_PCT; 0 = no target
    trail: bool = True


@router.post("/manual/buy")
async def manual_buy(body: ManualOptionBuy):
    """Paper-buy an option at its live premium (no real order)."""
    from app.paper_trading.manual import buy_option
    from app.providers.factory import get_market_data_provider
    tgt = settings.OPTION_TARGET_PCT if body.target_pct is None else body.target_pct
    try:
        return await buy_option(get_market_data_provider(), manual_engine, body.symbol, body.expiry, body.strike,
                                body.option_type, body.lots,
                                settings.OPTION_SL_PCT if body.sl_pct is None else body.sl_pct,
                                tgt if tgt and tgt > 0 else None, body.trail, settings)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/manual/overview")
async def manual_overview():
    """Your manual trades only, from their own account (never mixed with TradePilot's automatic trades)."""
    e = manual_engine
    manual = list(e.closed_trades)
    open_pos = [p for p in e.positions.values() if p["status"] == "OPEN"]
    invested = sum(e.invested_amount(p) for p in open_pos)
    worth = sum(p["current_price"] * p["quantity"] for p in open_pos)
    summary = e.history_summary(manual)
    open_pnl = sum(p["unrealized_pnl"] for p in open_pos)
    book = e.book("MANUAL")
    return {
        "capital": book["capital"],
        "equity": round(book["equity"], 2),
        "free_cash": round(book["free_cash"], 2),
        "used": round(book["used"], 2),
        "today": e.today_pnl(where=is_manual),
        "booked_total": summary["net_pnl"],
        "open_pnl": round(open_pnl, 2),
        "total_pnl": round(summary["net_pnl"] + open_pnl, 2),
        "open_count": len(open_pos),
        "invested_now": round(invested, 2),
        "worth_now": round(worth, 2),
        "summary": summary,
    }


def _mcx_account(e) -> dict:
    """An MCX strategy's paper account on its own: capital, cash, open P&L, today, all-time."""
    from datetime import datetime
    import pytz
    today = datetime.now(pytz.timezone("Asia/Kolkata")).date().isoformat()
    open_pos = [p for p in e.positions.values() if p["status"] == "OPEN"]
    invested = sum(p["entry_price"] * p["quantity"] for p in open_pos)
    open_pnl = sum(p.get("unrealized_pnl") or 0.0 for p in open_pos)
    closed_today = [t for t in e.closed_trades if (t.get("closed_at") or "")[:10] and
                    datetime.fromisoformat(t["closed_at"].replace("Z", "+00:00")).astimezone(
                        pytz.timezone("Asia/Kolkata")).date().isoformat() == today]
    booked_today = sum(t["net_pnl"] for t in closed_today)
    summary = e.history_summary()
    return {
        "capital": e.initial_capital,
        "cash": round(e.current_balance - invested, 2),
        "invested": round(invested, 2),
        "open_pnl": round(open_pnl, 2),
        "equity": round(e.get_current_equity(), 2),
        "today_pnl": round(booked_today + open_pnl, 2),
        "today_trades": len(closed_today),
        "total_pnl": round(e.get_current_equity() - e.initial_capital, 2),
        "summary": summary,
    }


def _mcx_ce_position(p: dict) -> dict:
    return {
        "id": p["id"], "symbol": p["symbol"], "underlying": p.get("underlying"), "expiry": p.get("expiry"),
        "quantity": p["quantity"], "strategy": p.get("strategy"), "label": p.get("label"),
        "lots": p["quantity"] // max(1, int(p.get("lot_size") or 1)), "entry": round(p["entry_price"], 2),
        "ltp": round(p.get("current_price") or 0.0, 2), "stop_loss": round(p.get("stop_loss") or 0.0, 2),
        "target": round(p["target_1"], 2) if p["target_1"] < paper_engine.NO_TARGET else None,
        "own_levels": bool(p.get("manual_levels")), "half_booked": bool(p.get("half_booked")),
        "invested": round(p["entry_price"] * p["quantity"], 2), "pnl": round(p.get("unrealized_pnl") or 0.0, 2),
        "opened_at": p["opened_at"].isoformat() if hasattr(p.get("opened_at"), "isoformat") else p.get("opened_at"),
        "live": (p.get("live") or {}).get("status"),
    }


def _set_levels(engine, position_id: str, body: ExitLevels) -> dict:
    ok, msg = engine.set_exit_levels(position_id, body.target, body.stop_loss, body.no_target)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "SUCCESS", "message": msg}


@router.post("/mcx-chandelier/positions/{position_id}/levels")
async def mcx_chandelier_levels(position_id: str, body: ExitLevels):
    """This open trade's own target / stop loss, in place of the account's percentages."""
    return _set_levels(mcx_ce_engine, position_id, body)


@router.post("/mcx-range/positions/{position_id}/levels")
async def mcx_range_levels(position_id: str, body: ExitLevels):
    return _set_levels(mcx_rb_engine, position_id, body)


@router.post("/nifty-break/positions/{position_id}/levels")
async def nifty_break_levels(position_id: str, body: ExitLevels):
    return _set_levels(nifty_bk_engine, position_id, body)


@router.post("/nifty-cross/positions/{position_id}/levels")
async def nifty_cross_levels(position_id: str, body: ExitLevels):
    return _set_levels(nifty_xo_engine, position_id, body)


@router.get("/mcx-chandelier")
async def get_mcx_chandelier():
    """MCX Chandelier Exit auto-trader in its own paper account: settings, each commodity's
    direction / stop and signals, the account, its open positions and its own trade record."""
    from app.strategies.mcx_chandelier import mcx_chandelier
    out = mcx_chandelier.snapshot(settings, mcx_ce_engine)
    out["account"] = _mcx_account(mcx_ce_engine)
    out["positions"] = [_mcx_ce_position(p) for p in mcx_ce_engine.positions.values() if p["status"] == "OPEN"]
    out["history"] = list(reversed(mcx_ce_engine.closed_trades))[:300]
    from app.brokers.live import live_trader
    ls = live_trader.settings()
    out["live"] = {"enabled": ls["enabled"], "picked": ls["mcx"], "real": ls["enabled"] and ls["mcx"]}
    return out


class McxCeSettingsUpdate(BaseModel):
    mode: Optional[str] = None          # LOTS or AMOUNT
    lots: Optional[int] = None
    amount: Optional[float] = None
    capital: Optional[float] = None
    sl_pct: Optional[float] = None
    target_pct: Optional[float] = None  # 0 = no target
    expiry_mode: Optional[str] = None   # AUTO (nearest N+ days away), NEAREST or NEXT
    min_days: Optional[int] = None      # AUTO: skip expiries closer than this


@router.post("/mcx-chandelier/settings")
async def set_mcx_chandelier_settings(body: McxCeSettingsUpdate):
    """Trade size, capital, stop loss and target for the MCX Chandelier account (new trades only;
    a new capital moves the account's cash by the difference)."""
    try:
        data = mcx_ce_settings.update(mcx_ce_engine, **body.model_dump() if hasattr(body, "model_dump") else body.dict())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "SUCCESS", "message": f"Saved: {mcx_ce_settings.describe()}, capital ₹{mcx_ce_settings.capital:,.0f}.",
            **data}


@router.post("/mcx-chandelier/positions/{position_id}/exit")
async def mcx_chandelier_exit(position_id: str, portion: str = "all"):
    """Exit one MCX Chandelier position by hand (all, or half in whole lots)."""
    ok, msg = mcx_ce_engine.manual_exit(position_id, portion)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "SUCCESS", "message": msg}


@router.get("/mcx-range")
async def get_mcx_range():
    """MCX evening range break (paper only): each commodity's range and breaks, its own account,
    open positions and trade record."""
    out = _mcx_rb.snapshot(settings, mcx_rb_engine)
    out["account"] = _mcx_account(mcx_rb_engine)
    out["positions"] = [_mcx_ce_position(p) for p in mcx_rb_engine.positions.values() if p["status"] == "OPEN"]
    out["history"] = list(reversed(mcx_rb_engine.closed_trades))[:300]
    return out


@router.post("/mcx-range/settings")
async def set_mcx_range_settings(body: McxCeSettingsUpdate):
    try:
        data = mcx_rb_settings.update(mcx_rb_engine, **body.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "SUCCESS", "message": f"Saved: {mcx_rb_settings.describe()}, capital ₹{mcx_rb_settings.capital:,.0f}.",
            **data}


@router.post("/mcx-range/positions/{position_id}/exit")
async def mcx_range_exit(position_id: str, portion: str = "all"):
    ok, msg = mcx_rb_engine.manual_exit(position_id, portion)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "SUCCESS", "message": msg}


@router.get("/nifty-break")
async def get_nifty_break():
    """NIFTY break (paper only): today's levels and breaks, the OI log, its own account,
    open positions and trade record."""
    out = _nifty_bk.snapshot(settings, nifty_bk_engine)
    out["account"] = _mcx_account(nifty_bk_engine)
    out["positions"] = [_mcx_ce_position(p) for p in nifty_bk_engine.positions.values() if p["status"] == "OPEN"]
    out["history"] = list(reversed(nifty_bk_engine.closed_trades))[:300]
    return out


@router.post("/nifty-break/settings")
async def set_nifty_break_settings(body: McxCeSettingsUpdate):
    try:
        data = nifty_bk_settings.update(nifty_bk_engine, **body.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "SUCCESS", "message": f"Saved: {nifty_bk_settings.describe()}, capital ₹{nifty_bk_settings.capital:,.0f}.",
            **data}


@router.post("/nifty-break/positions/{position_id}/exit")
async def nifty_break_exit(position_id: str, portion: str = "all"):
    ok, msg = nifty_bk_engine.manual_exit(position_id, portion)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "SUCCESS", "message": msg}


@router.get("/nifty-cross")
async def get_nifty_cross():
    """NIFTY EMA / SMA crossover (paper only): the lines, today's crosses, its own account, open positions
    and trade record."""
    out = _nifty_xo.snapshot(settings, nifty_xo_engine)
    out["account"] = _mcx_account(nifty_xo_engine)
    out["positions"] = [_mcx_ce_position(p) for p in nifty_xo_engine.positions.values() if p["status"] == "OPEN"]
    out["history"] = list(reversed(nifty_xo_engine.closed_trades))[:300]
    return out


@router.post("/nifty-cross/settings")
async def set_nifty_cross_settings(body: McxCeSettingsUpdate):
    try:
        data = nifty_xo_settings.update(nifty_xo_engine, **body.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "SUCCESS", "message": f"Saved: {nifty_xo_settings.describe()}, capital ₹{nifty_xo_settings.capital:,.0f}.",
            **data}


class TimeframeBody(BaseModel):
    timeframe: str


@router.post("/nifty-cross/timeframe")
async def set_nifty_cross_timeframe(body: TimeframeBody):
    """Candle size for the NIFTY EMA / SMA cross (3m, 5m, 15m, 30m or 1h), kept across restarts."""
    try:
        _nifty_xo.set_timeframe(settings, body.timeframe, NIFTY_XO_TIMEFRAME_FILE)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "SUCCESS", "message": f"NIFTY cross now on {body.timeframe} candles.", "timeframe": body.timeframe}


class NiftyCrossRules(BaseModel):
    fast: Optional[int] = None            # EMA length
    slow: Optional[int] = None            # SMA length
    first_entry: Optional[str] = None     # "10:00"
    last_entry: Optional[str] = None
    exit: Optional[str] = None


@router.post("/nifty-cross/rules")
async def set_nifty_cross_rules(body: NiftyCrossRules):
    """EMA / SMA lengths, buying times and square-off of the NIFTY cross, kept across restarts."""
    try:
        r = _nifty_xo.set_rules(settings, body.model_dump(), NIFTY_XO_RULES_FILE)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "SUCCESS", "message": f"Saved: EMA {r['fast']} / SMA {r['slow']}, buys {r['first_entry']}–{r['last_entry']}, "
                                            f"squared off {r['exit']}.", **r}


@router.get("/skip-reverse")
async def skip_reverse_status():
    """Reverse Skips: rules, today's skips and what this account did, its account, positions and history."""
    out = _skip_rev.snapshot(settings)
    out["account"] = _mcx_account(skip_rev_engine)
    out["positions"] = [_mcx_ce_position(p) for p in skip_rev_engine.positions.values() if p["status"] == "OPEN"]
    out["history"] = list(reversed(skip_rev_engine.closed_trades))[:300]
    return out


@router.post("/skip-reverse/positions/{position_id}/levels")
async def skip_reverse_levels(position_id: str, body: ExitLevels):
    return _set_levels(skip_rev_engine, position_id, body)


@router.post("/skip-reverse/positions/{position_id}/exit")
async def skip_reverse_exit(position_id: str, portion: str = "all"):
    ok, msg = skip_rev_engine.manual_exit(position_id, portion)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "SUCCESS", "message": msg}


@router.get("/capital-test")
async def capital_test_status():
    """Capital Test: both versions' accounts, trades and signals, and the week / month comparison."""
    from datetime import datetime
    from app.strategies.nifty_cross import market_open
    from app.paper_trading.capital_test import IST
    return {
        "enabled": settings.CAPITAL_TEST_ENABLED, "market_open": market_open(datetime.now(IST)),
        "capital": cap_test.capital, "entry_start": settings.ENTRY_START, "entry_cutoff": settings.ENTRY_CUTOFF,
        "exit": settings.OPTION_EOD_EXIT, "sl_pct": settings.OPTION_SL_PCT, "paused": not paper_engine.risk_manager.is_trading_allowed,
        **cap_test.compare(), "signals": cap_test.signal_rows(),
        "versions": [{"key": v.key, "name": v.name, "amount": v.amount, "max_open": v.max_open,
                      "account": _mcx_account(v.engine),
                      "positions": [_mcx_ce_position(p) for p in v.engine.positions.values() if p["status"] == "OPEN"],
                      "history": list(reversed(v.engine.closed_trades))[:300]} for v in cap_test.versions],
    }


def _cap_engine(version: str) -> PaperTradingEngine:
    v = cap_test.get(version)
    if v is None:
        raise HTTPException(status_code=404, detail="No such Capital Test version")
    return v.engine


@router.post("/capital-test/{version}/positions/{position_id}/levels")
async def capital_test_levels(version: str, position_id: str, body: ExitLevels):
    return _set_levels(_cap_engine(version), position_id, body)


@router.post("/capital-test/{version}/positions/{position_id}/exit")
async def capital_test_exit(version: str, position_id: str, portion: str = "all"):
    ok, msg = _cap_engine(version).manual_exit(position_id, portion)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "SUCCESS", "message": msg}


@router.post("/nifty-cross/close")
async def nifty_cross_close():
    """The panel's Close: exit every open NIFTY cross trade now (a live one gets its exit order too) and take no
    new trades until Resume."""
    return {"status": "SUCCESS", "message": _nifty_xo.halt(nifty_xo_engine)}


@router.post("/nifty-cross/resume")
async def nifty_cross_resume():
    return {"status": "SUCCESS", "message": _nifty_xo.resume()}


@router.post("/nifty-cross/positions/{position_id}/exit")
async def nifty_cross_exit(position_id: str, portion: str = "all"):
    ok, msg = nifty_xo_engine.manual_exit(position_id, portion)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "SUCCESS", "message": msg}


class McxXoRange(BaseModel):
    symbol: str
    low: Optional[float] = None         # blank / 0 = no lower limit
    high: Optional[float] = None        # blank / 0 = no upper limit


@router.get("/mcx-cross")
async def get_mcx_cross():
    """MCX EMA / EMA crossover in a price range (paper only): lines, crosses and range per commodity, its own
    account, open positions and trade record."""
    out = _mcx_xo.snapshot(settings, mcx_xo_engine)
    out["account"] = _mcx_account(mcx_xo_engine)
    out["positions"] = [_mcx_ce_position(p) for p in mcx_xo_engine.positions.values() if p["status"] == "OPEN"]
    out["history"] = list(reversed(mcx_xo_engine.closed_trades))[:300]
    return out


@router.post("/mcx-cross/settings")
async def set_mcx_cross_settings(body: McxCeSettingsUpdate):
    try:
        data = mcx_xo_settings.update(mcx_xo_engine, **body.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "SUCCESS", "message": f"Saved: {mcx_xo_settings.describe()}, capital ₹{mcx_xo_settings.capital:,.0f}.",
            **data}


@router.post("/mcx-cross/timeframe")
async def set_mcx_cross_timeframe(body: TimeframeBody):
    try:
        _mcx_xo.set_timeframe(settings, body.timeframe)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "SUCCESS", "message": f"MCX cross now on {body.timeframe} candles.", "timeframe": body.timeframe}


@router.post("/mcx-cross/range")
async def set_mcx_cross_range(body: McxXoRange):
    """Buy only while the commodity's future is inside low-high (either may be blank). New trades only."""
    try:
        rng = _mcx_xo.set_range(settings, body.symbol, body.low, body.high)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    lo, hi = rng.get("low"), rng.get("high")
    text = "no range: every cross trades" if lo is None and hi is None else \
        f"{lo if lo is not None else 'any'} to {hi if hi is not None else 'any'}"
    return {"status": "SUCCESS", "message": f"{body.symbol.upper()}: {text}.", "range": rng}


@router.post("/mcx-cross/close")
async def mcx_cross_close():
    """The panel's Close: exit every open MCX cross trade now and take no new trades until Resume."""
    return {"status": "SUCCESS", "message": _mcx_xo.halt(settings, mcx_xo_engine)}


@router.post("/mcx-cross/resume")
async def mcx_cross_resume():
    return {"status": "SUCCESS", "message": _mcx_xo.resume(settings)}


@router.post("/mcx-cross/positions/{position_id}/exit")
async def mcx_cross_exit(position_id: str, portion: str = "all"):
    ok, msg = mcx_xo_engine.manual_exit(position_id, portion)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "SUCCESS", "message": msg}


@router.post("/mcx-cross/positions/{position_id}/levels")
async def mcx_cross_levels(position_id: str, body: ExitLevels):
    return _set_levels(mcx_xo_engine, position_id, body)


@router.get("/skipped")
async def get_skipped_trades():
    """Today's auto-trade signals that were not bought (PDH, PDL, High Volume), newest first, with the reason."""
    from app.paper_trading.skip_log import skip_log
    rows = skip_log.today()
    counts: dict = {}
    for r in rows:
        counts[r["strategy"]] = counts.get(r["strategy"], 0) + 1
    return {"day": skip_log.day, "total": len(rows), "by_strategy": counts, "rows": rows}


@router.get("/skipped/replay")
async def get_skipped_replay(refresh: bool = False):
    """What today's skipped trades would have made, replayed on real 1-minute option prices. Works out
    in the background (every few minutes, or now with refresh=true) and returns the latest result."""
    import asyncio
    from app.paper_trading.skip_log import skip_log
    from app.paper_trading.skip_replay import skip_replay
    from app.providers.factory import get_market_data_provider
    rows = skip_log.today()
    if refresh or skip_replay.due():
        charges = lambda side, price, qty: paper_engine.calculate_charges(side, price, qty, True)["total_charges"]
        asyncio.create_task(skip_replay.refresh(get_market_data_provider(), rows, settings, charges))
        await asyncio.sleep(0)
    return skip_replay.report(rows)


@router.get("/high-volume")
async def get_high_volume():
    """F&O stocks trading well above normal volume now: calls side (stock up), puts side (stock down)."""
    from datetime import datetime
    import pytz
    from app.strategies.volume_leaders import volume_leaders
    from app.main import pdh_detector
    from app.strategies.hv_orb import hv_orb
    now = datetime.now(pytz.timezone("Asia/Kolkata"))
    out = volume_leaders.leaders(now, settings.HIGH_VOLUME_MIN_RVOL, settings.HIGH_VOLUME_LIST_SIZE,
                                 levels=pdh_detector.levels)
    for row in out["calls"] + out["puts"]:
        row["traded"] = hv_orb.traded_today(row["symbol"], now.date())
    out["auto_trade"] = {
        "enabled": settings.HV_ORB_ENABLED and hv_panel.active, "min_rvol": settings.HV_ORB_MIN_RVOL,
        "require_nifty": settings.HV_ORB_NIFTY_CALLS or settings.HV_ORB_NIFTY_PUTS,
        "nifty_calls": settings.HV_ORB_NIFTY_CALLS, "nifty_puts": settings.HV_ORB_NIFTY_PUTS, "sl_pct": settings.HV_ORB_SL_PCT,
        "target_pct": settings.HV_ORB_TARGET_PCT, "min_premium": settings.HV_ORB_MIN_PREMIUM,
        "runner": {"book_pct": settings.HV_RUNNER_BOOK_PCT, "sl_pct": settings.HV_RUNNER_SL_PCT,
                   "trail_pct": settings.HV_RUNNER_TRAIL_PCT, "carry": settings.HV_CARRY_RUNNERS}
        if settings.HV_RUNNER_ENABLED else None,
    }
    return out


class SizingUpdate(BaseModel):
    mode: Optional[str] = None      # AMOUNT or LOTS
    amount: Optional[float] = None  # ₹ per trade (AMOUNT mode)
    lots: Optional[int] = None      # lots per trade (LOTS mode)


@router.get("/sizing")
async def get_sizing():
    from app.paper_trading.sizing import sizing
    return sizing.as_dict()


@router.post("/sizing")
async def set_sizing(body: SizingUpdate):
    """Change the size of new automatic trades. Open trades are not touched."""
    from app.paper_trading.sizing import sizing
    try:
        data = sizing.update(body.mode, body.amount, body.lots)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "SUCCESS", "message": f"New trades: {sizing.describe()}.", **data}


# ---------- High Volume BTST panel: part booking, trailing and overnight carry of HV_ORB trades
class HvBtstUpdate(BaseModel):
    runner: Optional[bool] = None
    carry: Optional[bool] = None
    sl_pct: Optional[float] = None
    target_pct: Optional[float] = None
    book_pct: Optional[float] = None
    runner_sl_pct: Optional[float] = None
    trail_pct: Optional[float] = None
    min_days: Optional[int] = None


@router.get("/hv-btst")
async def get_hv_btst():
    """High Volume trades only: settings, open positions by stage, and their own P&L and record.
    They have their own paper account (hv_engine), apart from the Paper Trading Terminal."""
    from datetime import datetime
    import pytz
    from app.paper_trading.manual import market_open
    from app.paper_trading.runner import days_to_expiry, keep_overnight, lots_to_book
    from app.paper_trading.runner_settings import runner_settings
    is_hv = lambda t: t.get("strategy") == "HV_ORB"
    now = datetime.now(pytz.timezone("Asia/Kolkata"))
    today = now.date().isoformat()
    rows = []
    for p in hv_engine.positions.values():
        if p["status"] != "OPEN" or not is_hv(p):
            continue
        lot = p.get("lot_size", 1) or 1
        carried = hv_engine.is_carried_forward(p, now.date())
        runner = p.get("runner")
        if p.get("runner_active"):
            stage = "CARRIED" if carried else "RUNNER"
        else:
            stage = "FULL" if runner else "NO_SPLIT"
        left = days_to_expiry(p.get("expiry"), today)
        entry = p["entry_price"]
        rows.append({
            "id": p["id"], "symbol": p["symbol"], "stage": stage, "quantity": p["quantity"],
            "initial_quantity": p.get("initial_quantity", p["quantity"]), "lots": p["quantity"] // lot,
            "book_lots": lots_to_book(p["quantity"] // lot, runner["book_pct"]) if runner and stage == "FULL" else 0,
            "entry": round(entry, 2), "ltp": round(p["current_price"], 2),
            "change_pct": round((p["current_price"] / entry - 1) * 100, 2) if entry else 0.0,
            "stop_loss": round(p["stop_loss"], 2),
            "target": round(p["target_1"], 2) if p["target_1"] < hv_engine.NO_TARGET else None,
            "peak": round(p["peak_price"], 2) if p.get("peak_price") else None,
            "trail_pct": p.get("trail_pct"), "expiry": p.get("expiry"), "days_to_expiry": left,
            "carry_tonight": keep_overnight(p, today, settings), "carry_ok": bool(p.get("carry_ok")),
            "exit_day": p.get("runner_exit_day"), "opened_at": p["opened_at"],
            "booked": round(sum(x["net_realized_pnl"] for x in p.get("partial_exits") or []), 2),
            "open_pnl": round(p["unrealized_pnl"], 2), "live": (p.get("live") or {}).get("status"),
        })
    closed = sorted((t for t in hv_engine.closed_trades if is_hv(t)),
                    key=lambda t: str(t.get("closed_at") or ""), reverse=True)
    return {
        "enabled": settings.HV_ORB_ENABLED, "active": hv_panel.active, "min_rvol": settings.HV_ORB_MIN_RVOL,
        "require_nifty": settings.HV_ORB_NIFTY_CALLS or settings.HV_ORB_NIFTY_PUTS,
        "nifty_calls": settings.HV_ORB_NIFTY_CALLS, "nifty_puts": settings.HV_ORB_NIFTY_PUTS, "eod_exit": settings.OPTION_EOD_EXIT,
        "market_open": market_open(now), "settings": runner_settings.as_dict(),
        "today": hv_engine.today_pnl(where=is_hv), "summary": hv_engine.history_summary(closed),
        "invested": round(sum(r["entry"] * r["quantity"] for r in rows), 2),
        "open_pnl": round(sum(r["open_pnl"] for r in rows), 2),
        "booked_open": round(sum(r["booked"] for r in rows), 2),
        "positions": sorted(rows, key=lambda r: ("CARRIED", "RUNNER", "FULL", "NO_SPLIT").index(r["stage"])),
        "history": closed[:100],
        "account": _mcx_account(hv_engine),
    }


@router.get("/terminal/panel")
async def terminal_panel():
    """Whether the Paper Trading Terminal is closed from its panel, and how many trades it has open."""
    return {"active": paper_panel.active,
            "open": sum(1 for p in paper_engine.positions.values() if p["status"] == "OPEN")}


@router.post("/terminal/close")
async def terminal_close():
    """The terminal's Close: exit every open trade in the main account now (live ones get exit orders too) and
    take no new trade from any strategy until Resume."""
    msg = paper_panel.halt(paper_engine, lambda p: True)
    paper_engine.entries_blocked = TERMINAL_CLOSED
    return {"status": "SUCCESS", "message": msg}


@router.post("/terminal/resume")
async def terminal_resume():
    paper_engine.entries_blocked = None
    return {"status": "SUCCESS", "message": paper_panel.resume()}


@router.post("/hv-btst/close")
async def hv_btst_close():
    """The panel's Close: exit every open High Volume trade now (a live one gets its exit order too) and buy no
    new ones until Resume."""
    return {"status": "SUCCESS", "message": hv_panel.halt(hv_engine, _is_hv)}


@router.post("/hv-btst/resume")
async def hv_btst_resume():
    return {"status": "SUCCESS", "message": hv_panel.resume()}


@router.post("/hv-btst/positions/{position_id}/exit")
async def hv_btst_exit(position_id: str, portion: str = "all"):
    ok, msg = hv_engine.manual_exit(position_id, portion)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "SUCCESS", "message": msg}


@router.post("/hv-btst/settings")
async def set_hv_btst(body: HvBtstUpdate):
    """Change the plan for new High Volume trades. Open trades keep the plan they were bought with."""
    from app.paper_trading.runner_settings import runner_settings
    try:
        data = runner_settings.update(body.dict(exclude_none=True))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "SUCCESS", "message": "Saved. Applies to new High Volume trades.", **data}
