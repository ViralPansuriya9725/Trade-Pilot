"""
Capital Test (PAPER ONLY): two ways of using Rs 1.5 lakh on the Paper Trading Terminal's signals, side by side.

Every PDH call / PDL put that passes the terminal's filters is offered to each version at the same moment and
premium, with the same stop loss, target and exit rules. Only the money differs:
  25K Max 4   up to Rs 25,000 a trade, at most 4 trades open
  75K Max 2   up to Rs 75,000 a trade, at most 2 trades open
Each has its own Rs 1.5 lakh account (data/capital_test/<key>/), never sent to a broker. What each version did with
every signal is kept in signals.jsonl, so skipped signals can be compared too. Set up 21 Dec 2026 to be compared
after one week and one month.
"""

import json
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytz

from app.paper_trading.engine import PaperTradingEngine

logger = logging.getLogger("tradepilot")
IST = pytz.timezone("Asia/Kolkata")
STRATEGIES = ("PDH_BREAKOUT", "PDL_BREAKDOWN")
PLANS = (("25k", "25K Max 4", 25_000.0, 4), ("75k", "75K Max 2", 75_000.0, 2))
WORSE_FILL = 0.005            # "if fills were 0.5% worse" on each buy and sell


@dataclass
class Version:
    key: str
    name: str
    amount: float
    max_open: int
    engine: PaperTradingEngine


def ist_day(ts) -> Optional[date]:
    try:
        d = ts if isinstance(ts, datetime) else datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (d if d.tzinfo else pytz.utc.localize(d)).astimezone(IST).date()


def first_session(now: datetime, cutoff: str) -> date:
    """The first day the test can buy on: today before the entry cut-off, else the next weekday."""
    h, m = (int(x) for x in cutoff.split(":"))
    d = now.date()
    if (now.hour, now.minute) >= (h, m):
        d += timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def month_later(d: date) -> date:
    y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    for day in range(d.day, 27, -1):         # 31 Jan -> 28/29 Feb
        try:
            return date(y, m, day)
        except ValueError:
            continue
    return date(y, m, d.day)


def kind_of(msg: str) -> str:
    m = msg.lower()
    return ("max open" if "max simultaneous" in m else "lot too costly" if "over the fixed" in m
            else "no free cash" if "free cash" in m else "already held" if "duplicate" in m else "other")


class CapitalTest:
    def __init__(self, folder: Optional[Path], settings):
        self.folder, self.settings = folder, settings
        self.capital = settings.CAPITAL_TEST_CAPITAL
        self.versions: List[Version] = []
        for key, name, amount, max_open in PLANS:
            e = PaperTradingEngine(initial_capital=self.capital,
                                   history_path=folder / key / "trade_history.jsonl" if folder else None)
            e.name = f"Capital Test · {name}"
            e.half_book = e.half_trail_rest = True          # the terminal's exits: half at +10%, the rest trails
            e.risk_manager.max_positions = max_open
            self.versions.append(Version(key, name, amount, max_open, e))
        self.signals: List[dict] = self._load_signals()

    # ---- files
    @property
    def signals_path(self) -> Optional[Path]:
        return self.folder / "signals.jsonl" if self.folder else None

    def _load_signals(self) -> List[dict]:
        out = []
        try:
            lines = self.signals_path.read_text(encoding="utf-8").splitlines() if self.signals_path else []
        except OSError:
            return []
        for line in lines:
            try:
                out.append(json.loads(line))
            except ValueError:
                logger.warning("Capital Test: unreadable line in signals.jsonl skipped")
        return out

    def start_day(self, now: Optional[datetime] = None) -> date:
        """The test's first session, fixed the first time it is asked for (test.json)."""
        path = self.folder / "test.json" if self.folder else None
        try:
            return date.fromisoformat(json.loads(path.read_text())["start"]) if path else first_session(
                now or datetime.now(IST), self.settings.ENTRY_CUTOFF)
        except (OSError, ValueError, KeyError):
            start = first_session(now or datetime.now(IST), self.settings.ENTRY_CUTOFF)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"start": start.isoformat()}))
        except OSError:
            logger.exception("Capital Test: could not save the start day")
        return start

    def get(self, key: str) -> Optional[Version]:
        return next((v for v in self.versions if v.key == key), None)

    # ---- trading
    def offer(self, *, strategy: str, underlying: str, opt: dict, premium: float, stop_loss: float, target: float,
              fields: Dict[str, Any], n_strikes: int = 1, now: Optional[datetime] = None) -> Optional[dict]:
        """Offer one of the terminal's signals to every version. Returns the signal's record."""
        if not self.settings.CAPITAL_TEST_ENABLED or strategy not in STRATEGIES:
            return None
        row = {"at": (now or datetime.now(IST)).isoformat(), "symbol": opt["name"], "underlying": underlying,
               "strategy": strategy, "premium": round(premium, 2), "lot_size": opt["lot_size"], "results": {}}
        for v in self.versions:
            ok, msg, pid = v.engine.execute_signal_entry(
                symbol=opt["name"], side="BUY", price=premium, stop_loss=stop_loss, target_1=target, target_2=target,
                target_3=target, lot_size=opt["lot_size"], is_option=True, strategy=strategy,
                instrument_key=opt["instrument_key"], book_full_at_target=True,
                capital_per_trade=v.amount / max(1, n_strikes), extra={"label": v.name, "paper_only": True})
            if ok:
                p = v.engine.positions[pid]
                v.engine.set_position_fields(pid, **{**fields, **({"peak_price": p["entry_price"]} if fields.get("trail_pct") else {})})
                row["results"][v.key] = {"id": pid, "lots": p["quantity"] // max(1, p["lot_size"]),
                                         "invested": round(p["entry_price"] * p["quantity"], 2)}
            else:
                row["results"][v.key] = {"skipped": kind_of(msg or ""), "why": msg}
            logger.info("Capital Test %s: %s %s", v.name, opt["name"], "bought" if ok else f"skipped, {msg}")
        self.signals.append(row)
        if self.signals_path:
            try:
                self.signals_path.parent.mkdir(parents=True, exist_ok=True)
                with self.signals_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(row) + "\n")
            except OSError:
                logger.exception("Capital Test: could not save a signal")
        return row

    # ---- comparison
    def _stats(self, v: Version, start: date, end: date) -> dict:
        inside = lambda ts: (d := ist_day(ts)) is not None and start <= d <= end
        trades = sorted((t for t in v.engine.closed_trades if inside(t["opened_at"])), key=lambda t: t["closed_at"])
        s = v.engine.history_summary(trades)
        equity = peak = self.capital
        drop = drop_pct = 0.0
        days: Dict[date, float] = {}
        for t in trades:
            equity += t["net_pnl"]
            peak = max(peak, equity)
            if peak - equity > drop:
                drop = peak - equity
            drop_pct = max(drop_pct, (peak - equity) / peak * 100)
            d = ist_day(t["closed_at"])
            days[d] = days.get(d, 0.0) + t["net_pnl"]
        win = [t["net_pnl"] for t in trades if t["net_pnl"] > 0]
        loss = [t["net_pnl"] for t in trades if t["net_pnl"] < 0]
        open_pos = [p for p in v.engine.positions.values() if p["status"] == "OPEN" and inside(p["opened_at"])]
        # each open trade: today's move plus any half already booked, less its charges
        open_pnl = sum((p.get("unrealized_pnl") or 0.0) + (p.get("realized_pnl") or 0.0) - (p.get("entry_charges") or 0.0)
                       for p in open_pos)
        worse = sum(WORSE_FILL * (2 * t["invested"] + t["gross_pnl"]) for t in trades)
        rows = [r["results"].get(v.key) for r in self.signals if inside(r["at"])]
        skipped: Dict[str, int] = {}
        for r in rows:
            if r and r.get("skipped"):
                skipped[r["skipped"]] = skipped.get(r["skipped"], 0) + 1
        net = s["net_pnl"]
        r2 = lambda x: round(x, 2)
        return {**s, "return_pct": r2(net / self.capital * 100), "open_count": len(open_pos), "open_pnl": r2(open_pnl),
                "total_pnl": r2(net + open_pnl), "total_pct": r2((net + open_pnl) / self.capital * 100),
                "avg_win": r2(sum(win) / len(win)) if win else 0.0, "avg_loss": r2(sum(loss) / len(loss)) if loss else 0.0,
                "max_drop": r2(drop), "max_drop_pct": r2(drop_pct),
                "best_day": r2(max(days.values(), default=0.0)), "worst_day": r2(min(days.values(), default=0.0)),
                "green_days": sum(1 for x in days.values() if x > 0), "days": len(days),
                "net_worse_fills": r2(net - worse), "signals": len(rows), "taken": sum(1 for r in rows if r and r.get("id")),
                "skipped": skipped, "manual_exits": sum(1 for t in trades if str(t.get("exit_reason") or "").startswith("MANUAL"))}

    def compare(self, now: Optional[datetime] = None) -> dict:
        now = (now or datetime.now(IST)).astimezone(IST)
        today, start = now.date(), self.start_day(now)
        periods = []
        for key, label, first, last in (("today", "Today", today, today),
                                        ("week", "First week", start, start + timedelta(days=6)),
                                        ("month", "First month", start, month_later(start) - timedelta(days=1)),
                                        ("all", "Since the start", start, max(start, today))):
            over = today > last or (today == last and (now.hour, now.minute) >= (15, 30))
            periods.append({"key": key, "label": label, "from": first.isoformat(), "to": last.isoformat(),
                            "status": "running" if key in ("today", "all") and today >= start else
                            "not started" if today < start else "complete" if over else "running",
                            "versions": {v.key: self._stats(v, first, last) for v in self.versions}})
        return {"start": start.isoformat(), "periods": periods}

    def signal_rows(self, limit: int = 200) -> List[dict]:
        """Newest first: each signal with what every version did and its P&L so far."""
        pnl: Dict[str, dict] = {}
        for v in self.versions:
            for p in v.engine.positions.values():
                if p["status"] == "OPEN":
                    pnl[p["id"]] = {"pnl": round((p.get("unrealized_pnl") or 0.0) + (p.get("realized_pnl") or 0.0)
                                                 - (p.get("entry_charges") or 0.0), 2), "open": True}
            for t in v.engine.closed_trades:
                pnl[t["id"]] = {"pnl": t["net_pnl"], "open": False}
        return [{**r, "results": {k: {**x, **pnl.get(x.get("id"), {})} for k, x in r["results"].items()}}
                for r in reversed(self.signals[-limit:])]

    def traded_today(self, today: date) -> set:
        """Stocks any version has already bought today (so a restart does not buy them again)."""
        return {t.get("underlying") or str(t.get("symbol") or "").split(" ")[0]
                for v in self.versions for t in list(v.engine.closed_trades) + list(v.engine.positions.values())
                if ist_day(t["opened_at"]) == today}
