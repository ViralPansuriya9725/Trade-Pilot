"""
What today's skipped trades would have made. Each skipped PDH call, PDL put and High Volume signal is
replayed on the real 1-minute prices of the option it would have bought, with the live rules:

  option        ATM strike nearest the stock's last 1-minute close before the signal, nearest expiry
                (the next one on expiry day), bought at the open of the next minute
  refused       the option had not traded in the 3 minutes before, its premium was below the
                strategy's minimum, or one lot cost more than the amount per trade
  size          OPTION_CAPITAL_PER_TRADE in whole lots
  PDH / PDL     stop loss OPTION_SL_PCT, target OPTION_TARGET_PCT, trailing stop OPTION_TRAIL_SL_PCT
                below the high once up OPTION_TRAIL_START_PCT
  High Volume   stop loss HV_ORB_SL_PCT, target HV_ORB_TARGET_PCT (the whole trade at the target: the
                runner that is carried on is left out)
  square-off    OPTION_EOD_EXIT; until then a trade still running is valued at its last price ("OPEN")

Reversal: each skip is also replayed as the opposite option (a skipped call buys the ATM put, a put the
call) with the same strategy's rules, so both directions can be compared.

Charges as the paper engine works them out. A rough guide, not a fill: the live bot might have got a
slightly different price. Nothing here ever places or changes a trade.
"""

import asyncio
import logging
from datetime import datetime
from typing import Dict, List, Optional

import pytz

logger = logging.getLogger("tradepilot")
IST = pytz.timezone("Asia/Kolkata")

REFRESH_SECONDS = 300          # finished replays are kept; open ones are worked out again after this
CONCURRENCY = 2                # candle requests at a time (Upstox rate-limits bursts)
STALE_MINUTES = 3
STRATEGIES = ("PDH_BREAKOUT", "PDL_BREAKDOWN", "HV_ORB")


def mn(hm: str) -> int:
    return int(hm[:2]) * 60 + int(hm[3:5])


def reason_group(reason: str) -> str:
    r = reason.lower()
    return ("one per candle" if "this candle" in r else "NIFTY rule" if "nifty" in r else "opening break faded" if "faded" in r else "low volume" if "volume" in r
            else "old option price" if "old price" in r else "premium too low" if "premium" in r
            else "already holding" if "duplicate" in r else "other")


def wanted(row: dict) -> bool:
    """A real skip of an auto strategy (not a stock already held, which is no missed trade)."""
    return row.get("strategy") in STRATEGIES and reason_group(row.get("reason", "")) != "already holding"


def simulate(bars: List[tuple], hm: str, lot: int, rules: dict, amount: float, charges) -> dict:
    """bars: the option's 1-minute (HH:MM, open, high, low, close, volume), oldest first; hm: signal minute."""
    traded = [b for b in bars if b[5] > 0]
    prev, fut = [b for b in traded if b[0] <= hm], [b for b in traded if b[0] > hm]
    if not fut:
        return {"status": "NOT_TRADED", "note": "option did not trade after the signal"}
    if not prev or mn(hm) - mn(prev[-1][0]) > STALE_MINUTES:
        return {"status": "REFUSED", "note": "old option price"}
    raw = fut[0][1]
    if rules["min_premium"] and raw < rules["min_premium"]:
        return {"status": "REFUSED", "note": f"premium {raw:.2f} below {rules['min_premium']:g}"}
    lots = int(amount / (raw * lot)) if amount > 0 else 1
    if lots < 1:
        return {"status": "REFUSED", "note": "one lot costs more than the amount per trade"}
    qty = lots * lot
    sl, tp = round(raw * (1 - rules["sl"] / 100), 2), round(raw * (1 + rules["tgt"] / 100), 2)
    peak, trailing, out = raw, False, None
    for b in fut:
        if b[0] >= rules["exit"]:
            out = (b[1], "EOD", b[0]); break
        if b[3] <= sl:
            out = (sl if b is fut[0] else min(sl, max(b[1], b[3])), "TRAIL" if trailing else "SL", b[0]); break
        peak = max(peak, b[2])
        if b[2] >= tp:
            out = (tp, "TARGET", b[0]); break
        if rules["trail"] and peak >= raw * (1 + rules["trail_start"] / 100):
            new = round(peak * (1 - rules["trail"] / 100), 2)
            if new > sl:
                sl, trailing = new, True
    if out is None:
        out = (fut[-1][4], "OPEN", fut[-1][0])
    px, why, at = out
    pnl = (px - raw) * qty - charges("BUY", raw, qty) - charges("SELL", px, qty)
    return {"status": "DONE" if why != "OPEN" else "OPEN", "entry": round(raw, 2), "exit": round(px, 2),
            "exit_reason": why, "exit_time": at, "lots": lots, "quantity": qty, "invested": round(raw * qty, 2),
            "net_pnl": round(pnl, 2),
            "pnl_pct": round((px / raw - 1) * 100, 1)}


class SkipReplay:
    def __init__(self):
        self.day = ""
        self.results: Dict[str, dict] = {}       # skip row key -> replay
        self.updated: Optional[datetime] = None
        self.running = False
        self._chains: Dict[str, tuple] = {}      # symbol -> (expiry, chain rows)

    def rules(self, strategy: str, settings) -> dict:
        if strategy == "HV_ORB":
            return {"sl": settings.HV_ORB_SL_PCT, "tgt": settings.HV_ORB_TARGET_PCT, "trail": 0, "trail_start": 0,
                    "min_premium": settings.HV_ORB_MIN_PREMIUM, "exit": settings.OPTION_EOD_EXIT}
        return {"sl": settings.OPTION_SL_PCT, "tgt": settings.OPTION_TARGET_PCT, "trail": settings.OPTION_TRAIL_SL_PCT,
                "trail_start": settings.OPTION_TRAIL_START_PCT, "min_premium": settings.PDH_MIN_PREMIUM,
                "exit": settings.OPTION_EOD_EXIT}

    @staticmethod
    def _minute_bars(candles, day) -> List[tuple]:
        out = []
        for c in candles:
            t = c.timestamp.astimezone(IST)
            if t.date() == day:
                out.append((t.strftime("%H:%M"), c.open, c.high, c.low, c.close, c.volume))
        return sorted(out)

    async def _one(self, provider, row: dict, settings, charges, now: datetime, limit: int) -> dict:
        sym, side = row["symbol"], "CE" if row["side"] in ("CALL", "CE") else "PE"
        hm = row["first"][:5]
        inst = await provider.instruments.find(sym)
        if inst is None:
            return {"status": "NO_DATA", "note": "stock not found"}
        stock = self._minute_bars(await provider.historical.get_candles(inst.id, timeframe="1m", limit=limit), now.date())
        before = [b for b in stock if b[0] < hm]
        if not before:
            return {"status": "NO_DATA", "note": "no stock price before the signal"}
        spot = before[-1][4]
        if sym not in self._chains:
            today = now.date().isoformat()
            upcoming = [e for e in await provider.options.get_expiries(inst.id) if e > today]
            if not upcoming:
                return {"status": "NO_DATA", "note": "no option expiry"}
            self._chains[sym] = (upcoming[0], await provider.options.get_option_chain(inst.id, upcoming[0]))
        expiry, chain = self._chains[sym]
        lot, rules = inst.lot_size or 1, self.rules(row["strategy"], settings)

        async def leg(kind: str) -> dict:
            legs = [(float(r["strike_price"]), (r.get("call_options" if kind == "CE" else "put_options") or {}).get("instrument_key"))
                    for r in chain if r.get("strike_price")]
            legs = [x for x in legs if x[1]]
            if not legs:
                return {"status": "NO_DATA", "note": "no option chain"}
            strike, key = min(legs, key=lambda x: abs(x[0] - spot))
            opt = self._minute_bars(await provider.historical.get_candles(key, timeframe="1m", limit=limit), now.date())
            res = simulate(opt, hm, lot, rules, settings.OPTION_CAPITAL_PER_TRADE, charges)
            return {**res, "option": f"{sym} {expiry} {strike:g} {kind}"}

        res = await leg(side)
        try:
            rev = await leg("PE" if side == "CE" else "CE")
        except Exception as exc:                          # the reversal never hides the main result
            rev = {"status": "ERROR", "note": str(exc)[:120]}
        return {**res, "spot": round(spot, 2), "reverse": rev}

    async def refresh(self, provider, rows: List[dict], settings, charges, now: Optional[datetime] = None) -> None:
        """Replay rows not finished yet. Safe to call often: it does nothing while a refresh is running."""
        if self.running:
            return
        now = (now or datetime.now(IST)).astimezone(IST)
        if self.day != now.date().isoformat():
            self.day, self.results, self._chains = now.date().isoformat(), {}, {}
        again = (None, "OPEN", "NO_DATA", "ERROR")
        todo = [r for r in rows if wanted(r)
                and (self.results.get(r["key"], {}).get("status") in again
                     or (self.results[r["key"]].get("reverse") or {}).get("status") in again)]
        if not todo:
            self.updated = now
            return
        self.running = True
        # today's 1-minute bars only; Upstox adds bars after 15:30 (to ~15:40), so allow for those
        limit = max(1, min(420, now.hour * 60 + now.minute - (9 * 60 + 15)))
        sem = asyncio.Semaphore(CONCURRENCY)

        async def go(row):
            async with sem:
                try:
                    self.results[row["key"]] = await self._one(provider, row, settings, charges, now, limit)
                except Exception as exc:                  # one bad row never stops the rest
                    logger.warning("skip replay %s failed: %s", row.get("symbol"), exc)
                    self.results[row["key"]] = {"status": "ERROR", "note": str(exc)[:120]}
        try:
            await asyncio.gather(*(go(r) for r in todo))
        finally:
            self.running, self.updated = False, now

    def due(self, now: Optional[datetime] = None) -> bool:
        now = (now or datetime.now(IST)).astimezone(IST)
        return not self.running and (self.updated is None or self.day != now.date().isoformat()
                                     or (now - self.updated).total_seconds() >= REFRESH_SECONDS)

    def report(self, rows: List[dict]) -> dict:
        out, groups = [], {}
        for r in rows:
            if not wanted(r):
                continue
            res = self.results.get(r["key"])
            rev = (res or {}).get("reverse")
            group = f"{ {'PDH_BREAKOUT': 'PDH call', 'PDL_BREAKDOWN': 'PDL put', 'HV_ORB': 'High Volume'}[r['strategy']]} · {reason_group(r['reason'])}"
            out.append({**r, "group": group, "replay": res})
            for x, pre in ((res, ""), (rev, "rev_")):
                if x and x.get("net_pnl") is not None:
                    g = groups.setdefault(group, {"group": group, "trades": 0, "wins": 0, "net_pnl": 0.0, "open": 0,
                                                  "rev_trades": 0, "rev_wins": 0, "rev_net_pnl": 0.0, "rev_open": 0})
                    g[pre + "trades"] += 1
                    g[pre + "wins"] += x["net_pnl"] > 0
                    g[pre + "net_pnl"] = round(g[pre + "net_pnl"] + x["net_pnl"], 2)
                    g[pre + "open"] += x["status"] == "OPEN"
        priced = [x["replay"] for x in out if x["replay"] and x["replay"].get("net_pnl") is not None]
        rev = [x["replay"]["reverse"] for x in out if x["replay"] and (x["replay"].get("reverse") or {}).get("net_pnl") is not None]
        return {"day": self.day, "updated": self.updated.isoformat() if self.updated else None, "running": self.running,
                "total": {"signals": len(out), "priced": len(priced), "wins": sum(p["net_pnl"] > 0 for p in priced),
                          "net_pnl": round(sum(p["net_pnl"] for p in priced), 2),
                          "invested": round(sum(p.get("invested", 0) for p in priced), 2),
                          "open": sum(p["status"] == "OPEN" for p in priced),
                          "not_priced": len(out) - len(priced)},
                "reverse": {"priced": len(rev), "wins": sum(p["net_pnl"] > 0 for p in rev),
                            "net_pnl": round(sum(p["net_pnl"] for p in rev), 2),
                            "invested": round(sum(p.get("invested", 0) for p in rev), 2),
                            "open": sum(p["status"] == "OPEN" for p in rev)},
                "groups": sorted(groups.values(), key=lambda g: g["net_pnl"], reverse=True),
                "rows": sorted(out, key=lambda x: x["first"])}


skip_replay = SkipReplay()
