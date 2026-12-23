"""
Primary Upstox Market Data Provider Adapter.

- Live prices: Market Data Feed V3 WebSocket (protobuf) -> in-memory tick cache.
- Quote fallback: REST /v2/market-quote/quotes for symbols with no tick yet
  (e.g. right after start-up, or outside market hours).
- Candles: v3 historical + intraday endpoints, all 9 TradePilot timeframes.
- Option chain: /v2/option/chain with Upstox-provided greeks, PCR and Max Pain.

The access token is re-read on every request (see Settings.get_upstox_token), so
refreshing the token file in the morning does not need a TradePilot restart.
"""

import asyncio
import base64
import json
import logging
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import httpx
import pytz

from app.core.config import settings
from app.options.option_chain_engine import OptionChainEngine
from app.providers.base import MarketDataProvider
from app.schemas.market import (
    InstrumentSchema,
    MarketStatusSchema,
    OptionChainResponse,
    OptionStrikeData,
    QuoteSchema,
)
from app.strategies.swifttrend.models import CandleBar
from .authentication import UpstoxAuthenticator
from .historical_data import UpstoxHistoricalData
from .instruments import DISPLAY_INDICES, INDEX_KEYS, UpstoxInstruments
from .market_status import UpstoxMarketStatus
from .options import UpstoxOptions
from .websocket import UpstoxWebSocketClient

logger = logging.getLogger(__name__)

IST = pytz.timezone("Asia/Kolkata")
UPSTOX_V2_URL = "https://api.upstox.com/v2"
TICK_STALE_SECONDS = 30.0
REST_QUOTE_TTL_SECONDS = 5.0
STOCK_LIST_RETRY_SECONDS = 15.0        # stock list missing at start (no internet)
CHAIN_STRIKES_EACH_SIDE = 20
DAY_FIELDS = ("open", "high", "low", "volume", "atp")      # tick fields that restart each session


def _token_expiry(token: Optional[str]) -> Optional[datetime]:
    try:
        payload = token.split(".")[1]  # type: ignore[union-attr]
        payload += "=" * (-len(payload) % 4)
        exp = json.loads(base64.urlsafe_b64decode(payload)).get("exp")
        return datetime.fromtimestamp(exp, IST) if exp else None
    except Exception:
        return None


class UpstoxProvider(MarketDataProvider):
    def __init__(self):
        self.auth = UpstoxAuthenticator()
        token_getter = self.auth.get_token
        self.instruments = UpstoxInstruments()
        self.historical = UpstoxHistoricalData(token_getter)
        self.options = UpstoxOptions(token_getter)
        self.status = UpstoxMarketStatus(token_getter)
        self.ws = UpstoxWebSocketClient(token_getter)
        self.ws.register_callback(self._on_feed)

        self._ticks: Dict[str, Dict[str, Any]] = {}      # instrument_key -> merged tick fields
        self._tick_seen_at: Dict[str, float] = {}        # instrument_key -> wall-clock receive time
        self._rest_quotes: Dict[str, QuoteSchema] = {}
        self._rest_fetched_at: Dict[str, float] = {}     # instrument_key -> last REST fetch (monotonic)
        self._last_rest_error: Optional[str] = None
        self._recovery: Optional[asyncio.Task] = None

    # ------------------------------------------------------------------ lifecycle
    async def _subscribe_all(self) -> int:
        """Stream the watchlist, the Overview indices and every F&O stock. Safe to repeat: only new keys are sent."""
        instruments = await self.instruments.sync_instruments()
        await self.ws.subscribe([i.id for i in instruments])
        await self.ws.subscribe([str(INDEX_KEYS[s]["key"]) for s in DISPLAY_INDICES])   # Overview index charts
        if settings.PDH_UNIVERSE.upper() == "FNO":
            universe = await self.instruments.fno_stocks()
            # full mode: price-only ("ltpc") carries no volume or day high/low, so every
            # volume-based rule (HV_ORB, High Volume list) would see nothing while the feed is up
            await self.ws.subscribe([i.id for i in universe], mode="full")
        return len(instruments)

    async def _recover_stock_list(self) -> None:
        """The stock list could not be downloaded at start: keep trying, then stream the stocks without a restart."""
        while True:
            await asyncio.sleep(STOCK_LIST_RETRY_SECONDS)
            try:
                await self._subscribe_all()
                if self.instruments.loaded:
                    logger.info("Upstox stock list downloaded: %d instruments now streaming", len(self.ws.active_subscriptions))
                    return
            except Exception:
                logger.exception("Upstox stock list: retry failed")

    async def connect(self) -> bool:
        # Start even without a token: the feed loop waits and connects as soon as you log in.
        count = await self._subscribe_all()
        if not self.instruments.loaded:
            logger.warning("Upstox stock list not downloaded (no internet?); trying again every %.0fs", STOCK_LIST_RETRY_SECONDS)
            self._recovery = asyncio.create_task(self._recover_stock_list(), name="upstox-stock-list")
        self.ws.start()
        logged_in = self.auth.is_authenticated()
        logger.info("Upstox provider started: %d instruments; logged in=%s", count, logged_in)
        return logged_in

    def on_login(self) -> None:
        """Called right after a successful Connect Upstox login."""
        self.historical.last_error = None
        self.options.last_error = None
        self._last_rest_error = None
        self.ws.last_error = None
        self._rest_fetched_at.clear()
        self.ws.wake()

    async def disconnect(self) -> None:
        if self._recovery is not None:
            self._recovery.cancel()
        await self.ws.disconnect()

    async def authenticate(self) -> bool:
        return self.auth.is_authenticated()

    # ------------------------------------------------------------------ live feed
    def _on_feed(self, decoded: Dict[str, Any]) -> None:
        now = time.time()
        for key, tick in decoded.get("ticks", {}).items():
            merged = self._ticks.setdefault(key, {})
            if self._is_new_day(merged.get("ltt"), tick.get("ltt")):
                for field in DAY_FIELDS:         # yesterday's volume / OHLC must not carry into today
                    merged.pop(field, None)
            merged.update(tick)
            self._tick_seen_at[key] = now

    @staticmethod
    def _is_new_day(old_ltt, new_ltt) -> bool:
        if not old_ltt or not new_ltt:
            return False
        return datetime.fromtimestamp(new_ltt / 1000.0, IST).date() > datetime.fromtimestamp(old_ltt / 1000.0, IST).date()

    def _quote_from_tick(self, symbol: str, key: str) -> Optional[QuoteSchema]:
        tick = self._ticks.get(key)
        if not tick or not tick.get("ltp"):
            return None
        ltp = float(tick["ltp"])
        prev_close = float(tick.get("cp") or 0.0)
        change_pct = round((ltp - prev_close) / prev_close * 100.0, 2) if prev_close else 0.0
        ltt = tick.get("ltt")
        ts = datetime.fromtimestamp(ltt / 1000.0, IST) if ltt else datetime.now(IST)
        age = time.time() - self._tick_seen_at.get(key, 0.0)
        return QuoteSchema(
            symbol=symbol,
            exchange="NSE",
            ltp=ltp,
            open=float(tick.get("open") or ltp),
            high=float(tick.get("high") or ltp),
            low=float(tick.get("low") or ltp),
            close=prev_close or ltp,
            volume=int(tick.get("volume") or 0),
            vwap=float(tick.get("atp") or ltp),
            change_pct=change_pct,
            bid=tick.get("bid"),
            ask=tick.get("ask"),
            timestamp=ts,
            data_source="UPSTOX",
            is_demo=False,
            freshness="LIVE" if (self.ws.is_connected and age < TICK_STALE_SECONDS) else "STALE",
        )

    async def _refresh_rest_quotes(self, keys: List[str]) -> None:
        now_m = time.monotonic()
        keys = [k for k in keys
                if k not in self._rest_fetched_at or now_m - self._rest_fetched_at[k] >= REST_QUOTE_TTL_SECONDS]
        if not keys:
            return
        token = self.auth.get_token()
        if not token:
            return
        for k in keys:
            self._rest_fetched_at[k] = now_m
        headers = {"Accept": "application/json", "Authorization": f"Bearer {token}"}
        try:
            items: List[Dict[str, Any]] = []
            async with httpx.AsyncClient(timeout=10.0) as client:
                for i in range(0, len(keys), 100):   # keep each request URL a sensible size
                    resp = await client.get(f"{UPSTOX_V2_URL}/market-quote/quotes",
                                            params={"instrument_key": ",".join(keys[i:i + 100])}, headers=headers)
                    if resp.status_code != 200:
                        self._last_rest_error = f"market-quote HTTP {resp.status_code}: {resp.text[:200]}"
                        logger.warning("Upstox %s", self._last_rest_error)
                        return
                    items.extend(resp.json().get("data", {}).values())
            self._last_rest_error = None
            for item in items:
                key = item.get("instrument_token")
                symbol = self.instruments.get_symbol(key) if key else None
                if not symbol or not item.get("last_price"):
                    continue
                ltp = float(item["last_price"])
                net_change = float(item.get("net_change") or 0.0)
                prev_close = ltp - net_change
                ohlc = item.get("ohlc") or {}
                depth = item.get("depth") or {}
                buy = (depth.get("buy") or [{}])[0]
                sell = (depth.get("sell") or [{}])[0]
                ts_raw = item.get("timestamp")
                try:
                    ts = datetime.fromisoformat(ts_raw) if ts_raw else datetime.now(IST)
                except ValueError:
                    ts = datetime.now(IST)
                self._rest_quotes[symbol] = QuoteSchema(
                    symbol=symbol,
                    exchange="NSE",
                    ltp=ltp,
                    open=float(ohlc.get("open") or ltp),
                    high=float(ohlc.get("high") or ltp),
                    low=float(ohlc.get("low") or ltp),
                    close=prev_close,
                    volume=int(item.get("volume") or 0),
                    vwap=float(item.get("average_price") or ltp),
                    change_pct=round(net_change / prev_close * 100.0, 2) if prev_close else 0.0,
                    bid=buy.get("price") or None,
                    ask=sell.get("price") or None,
                    timestamp=ts,
                    data_source="UPSTOX",
                    is_demo=False,
                    freshness="DELAYED",
                )
        except Exception as exc:
            self._last_rest_error = f"market-quote failed: {exc}"
            logger.warning("Upstox %s", self._last_rest_error)

    # ------------------------------------------------------------------ provider API
    async def get_instruments(self) -> List[InstrumentSchema]:
        return await self.instruments.sync_instruments()

    async def get_fno_universe(self) -> List[InstrumentSchema]:
        return await self.instruments.fno_stocks()

    async def get_quotes(self, symbols: List[str]) -> Dict[str, QuoteSchema]:
        """Live quotes: Upstox's feed, or another connected broker per the dashboard's price-source choice."""
        from app.brokers.hub import broker_hub, to_quote_schema
        alt = broker_hub.quote_broker(upstox_live=bool(self.auth.get_token()) and self.ws.is_connected)
        if alt is None:
            broker_hub.last_source = "upstox"
            return await self._upstox_quotes(symbols)
        got = await broker_hub.quotes(alt, list(symbols))
        quotes = {s: to_quote_schema(q, alt.id) for s, q in got.items()}
        missing = [s for s in symbols if s not in quotes]
        if missing and self.auth.get_token():
            quotes.update(await self._upstox_quotes(missing))    # gaps (e.g. a symbol the broker lacks)
        return quotes

    async def _upstox_quotes(self, symbols: List[str]) -> Dict[str, QuoteSchema]:
        await self.instruments.sync_instruments()
        if settings.PDH_UNIVERSE.upper() == "FNO":
            await self.instruments.fno_stocks()   # keys for universe symbols
        quotes: Dict[str, QuoteSchema] = {}
        missing_keys: List[str] = []
        for sym in symbols:
            key = self.instruments.get_instrument_key(sym)
            if not key:
                continue
            q = self._quote_from_tick(sym, key)
            if q is not None and q.freshness == "LIVE":
                quotes[sym] = q
            else:
                missing_keys.append(key)
                if q is not None:
                    quotes[sym] = q  # stale tick is still better than nothing

        if missing_keys:
            await self._refresh_rest_quotes(missing_keys)
            for key in missing_keys:
                sym = self.instruments.get_symbol(key)
                if sym and sym in self._rest_quotes and sym in symbols:
                    rest_q = self._rest_quotes[sym]
                    if sym not in quotes or rest_q.timestamp >= quotes[sym].timestamp:
                        quotes[sym] = rest_q
        return quotes

    async def subscribe_ticks(self, symbols: List[str]) -> bool:
        await self.instruments.sync_instruments()
        keys = [k for k in (self.instruments.get_instrument_key(s) for s in symbols) if k]
        return await self.ws.subscribe(keys)

    async def unsubscribe_ticks(self, symbols: List[str]) -> bool:
        keys = [k for k in (self.instruments.get_instrument_key(s) for s in symbols) if k]
        return await self.ws.unsubscribe(keys)

    async def get_historical_candles(
        self,
        symbol: str,
        timeframe: str,
        limit: int = 300,
        to_date: Optional[datetime] = None,
    ) -> List[CandleBar]:
        await self.instruments.sync_instruments()
        key = self.instruments.get_instrument_key(symbol)
        if not key:
            logger.warning("Upstox candles: unknown symbol %s", symbol)
            return []
        return await self.historical.get_candles(key, timeframe=timeframe, limit=limit, to_date=to_date)

    async def get_option_chain(
        self,
        underlying_symbol: str,
        expiry_date: Optional[str] = None,
    ) -> OptionChainResponse:
        await self.instruments.sync_instruments()
        sym = underlying_symbol.upper()
        key = INDEX_KEYS[sym]["key"] if sym in INDEX_KEYS else self.instruments.get_instrument_key(sym)
        expiries = await self.options.get_expiries(str(key)) if key else []
        today = datetime.now(IST).strftime("%Y-%m-%d")
        upcoming = [e for e in expiries if e >= today]
        chosen = expiry_date if expiry_date in expiries else (upcoming[0] if upcoming else "")

        rows = await self.options.get_option_chain(str(key), chosen) if key and chosen else []
        spot = float(rows[0].get("underlying_spot_price") or 0.0) if rows else 0.0
        if not spot:
            q = (await self.get_quotes([sym])).get(sym)
            spot = q.ltp if q else 0.0

        rows = sorted(rows, key=lambda r: r.get("strike_price") or 0)
        if rows and spot:
            atm_idx = min(range(len(rows)), key=lambda i: abs(float(rows[i]["strike_price"]) - spot))
            rows = rows[max(0, atm_idx - CHAIN_STRIKES_EACH_SIDE): atm_idx + CHAIN_STRIKES_EACH_SIDE + 1]

        strikes: List[OptionStrikeData] = []
        for r in rows:
            strike = float(r.get("strike_price") or 0.0)
            ce = self._leg(r.get("call_options") or {})
            pe = self._leg(r.get("put_options") or {})
            strikes.append(OptionStrikeData(
                strike_price=strike,
                ce_ltp=ce["ltp"], ce_change_pct=ce["chg"], ce_volume=ce["vol"], ce_oi=ce["oi"],
                ce_oi_change=ce["oi_chg"], ce_iv=ce["iv"], ce_delta=ce["delta"], ce_gamma=ce["gamma"],
                ce_theta=ce["theta"], ce_vega=ce["vega"],
                ce_intrinsic=round(max(0.0, spot - strike), 2),
                ce_time_value=round(max(0.0, ce["ltp"] - max(0.0, spot - strike)), 2),
                pe_ltp=pe["ltp"], pe_change_pct=pe["chg"], pe_volume=pe["vol"], pe_oi=pe["oi"],
                pe_oi_change=pe["oi_chg"], pe_iv=pe["iv"], pe_delta=pe["delta"], pe_gamma=pe["gamma"],
                pe_theta=pe["theta"], pe_vega=pe["vega"],
                pe_intrinsic=round(max(0.0, strike - spot), 2),
                pe_time_value=round(max(0.0, pe["ltp"] - max(0.0, strike - spot)), 2),
            ))

        if strikes:
            pcr_oi, pcr_vol = OptionChainEngine.calculate_pcr(strikes)
            max_pain = OptionChainEngine.calculate_max_pain(strikes)
            atm = OptionChainEngine.identify_atm_strike(spot, [s.strike_price for s in strikes])
        else:
            pcr_oi = pcr_vol = 0.0
            max_pain = atm = 0.0

        return OptionChainResponse(
            underlying_symbol=sym,
            underlying_price=round(spot, 2),
            expiry_date=chosen,
            available_expiries=upcoming[:8],
            atm_strike=atm,
            pcr_oi=pcr_oi,
            pcr_volume=pcr_vol,
            max_pain=max_pain,
            strikes=strikes,
            data_source="UPSTOX",
            is_demo=False,
        )

    @staticmethod
    def _leg(opt: Dict[str, Any]) -> Dict[str, float]:
        md = opt.get("market_data") or {}
        gk = opt.get("option_greeks") or {}
        ltp = float(md.get("ltp") or 0.0)
        close = float(md.get("close_price") or 0.0)
        oi = int(md.get("oi") or 0)
        return {
            "ltp": round(ltp, 2),
            "chg": round((ltp - close) / close * 100.0, 2) if close else 0.0,
            "vol": int(md.get("volume") or 0),
            "oi": oi,
            "oi_chg": oi - int(md.get("prev_oi") or 0),
            "iv": round(float(gk.get("iv") or 0.0), 2),
            "delta": round(float(gk.get("delta") or 0.0), 4),
            "gamma": round(float(gk.get("gamma") or 0.0), 6),
            "theta": round(float(gk.get("theta") or 0.0), 4),
            "vega": round(float(gk.get("vega") or 0.0), 4),
        }

    # ------------------------------------------------------------------ stock options (paper trades)
    async def get_atm_option(self, symbol: str, option_type: str = "CE") -> Optional[Dict[str, Any]]:
        return await self.get_option(symbol, option_type, otm_steps=0)

    async def get_option(self, symbol: str, option_type: str = "CE", otm_steps: int = 0) -> Optional[Dict[str, Any]]:
        """
        Nearest-expiry option: ATM when otm_steps=0, else that many strikes out of the money
        (higher strikes for CE, lower for PE). Returns key, strike, expiry, premium and lot size.
        On expiry day the next expiry is used (an expiring option is not bought).
        """
        inst = await self.instruments.find(symbol)
        if inst is None or not inst.is_fno_eligible:
            return None
        expiries = await self.options.get_expiries(inst.id)
        today = datetime.now(IST).strftime("%Y-%m-%d")
        upcoming = [e for e in expiries if e > today]
        if not upcoming:
            return None
        expiry = upcoming[0]
        rows = await self.options.get_option_chain(inst.id, expiry)
        if not rows:
            return None
        spot = float(rows[0].get("underlying_spot_price") or 0.0)
        if not spot:
            return None
        rows = sorted(rows, key=lambda r: float(r.get("strike_price") or 0.0))
        atm_idx = min(range(len(rows)), key=lambda i: abs(float(rows[i].get("strike_price") or 0.0) - spot))
        idx = atm_idx + otm_steps if option_type == "CE" else atm_idx - otm_steps
        if not 0 <= idx < len(rows):
            return None
        row = rows[idx]
        leg = row.get("call_options" if option_type == "CE" else "put_options") or {}
        key = leg.get("instrument_key")
        premium = float((leg.get("market_data") or {}).get("ltp") or 0.0)
        if not key or premium <= 0:
            return None
        strike = float(row["strike_price"])
        exp_label = datetime.strptime(expiry, "%Y-%m-%d").strftime("%d%b").upper()
        strike_label = int(strike) if strike.is_integer() else strike
        await self.ws.subscribe([key], mode="full")  # stream the premium for SL/target tracking
        return {
            "name": f"{inst.symbol} {exp_label} {strike_label} {option_type}",
            "underlying": inst.symbol,
            "instrument_key": key,
            "strike": strike,
            "expiry": expiry,
            "option_type": option_type,
            "premium": premium,
            "lot_size": inst.lot_size,
            "spot": spot,
            "moneyness": "ATM" if otm_steps == 0 else f"OTM{otm_steps}",
        }

    def get_prev_close_by_key(self, instrument_key: str) -> Optional[float]:
        """Previous day's close from the live feed ('cp'), if the feed has sent it."""
        tick = self._ticks.get(instrument_key) or {}
        cp = tick.get("cp")
        return float(cp) if cp else None

    async def get_last_trade(self, instrument_key: str) -> Tuple[Optional[float], Optional[float]]:
        """(last traded price, seconds since that trade) from Upstox now; (None, None) if unknown."""
        token = self.auth.get_token()
        if not token:
            return None, None
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.get(f"{UPSTOX_V2_URL}/market-quote/quotes",
                                        params={"instrument_key": instrument_key},
                                        headers={"Accept": "application/json", "Authorization": f"Bearer {token}"})
            if resp.status_code != 200:
                logger.warning("Upstox last trade for %s: HTTP %s", instrument_key, resp.status_code)
                return None, None
            for item in resp.json().get("data", {}).values():
                price, ltt = float(item.get("last_price") or 0), float(item.get("last_trade_time") or 0)
                if price > 0 and ltt > 0:
                    return price, max(0.0, time.time() - ltt / 1000.0)
        except Exception as exc:
            logger.warning("Upstox last trade for %s failed: %s", instrument_key, exc)
        return None, None

    async def get_ltp_by_key(self, instrument_key: str) -> Optional[float]:
        """Live LTP for any instrument key (option premium): feed tick if fresh, else REST."""
        tick = self._ticks.get(instrument_key)
        age = time.time() - self._tick_seen_at.get(instrument_key, 0.0)
        if tick and tick.get("ltp") and self.ws.is_connected and age < TICK_STALE_SECONDS:
            return float(tick["ltp"])
        token = self.auth.get_token()
        if not token:
            return float(tick["ltp"]) if tick and tick.get("ltp") else None
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.get(f"{UPSTOX_V2_URL}/market-quote/ltp",
                                        params={"instrument_key": instrument_key},
                                        headers={"Accept": "application/json", "Authorization": f"Bearer {token}"})
            if resp.status_code == 200:
                for item in resp.json().get("data", {}).values():
                    if item.get("last_price"):
                        return float(item["last_price"])
        except Exception as exc:
            logger.warning("Upstox LTP for %s failed: %s", instrument_key, exc)
        return float(tick["ltp"]) if tick and tick.get("ltp") else None

    async def get_market_status(self) -> MarketStatusSchema:
        return await self.status.get_status(
            provider_connected=self.ws.is_connected,
            subscriptions=len(self.ws.active_subscriptions),
        )

    async def health_check(self) -> Dict[str, Any]:
        token = self.auth.get_token()
        expiry = _token_expiry(token)
        expired = bool(expiry and expiry <= datetime.now(IST))
        last_tick_age = None
        if self._tick_seen_at:
            last_tick_age = round(time.time() - max(self._tick_seen_at.values()), 1)
        if not token:
            status = "LOGIN_REQUIRED"
        elif expired:
            status = "TOKEN_EXPIRED"
        elif any("HTTP 401" in (e or "") for e in (self.ws.last_error, self.historical.last_error,
                                                     self._last_rest_error, self.options.last_error)):
            status = "TOKEN_INVALID"  # Upstox rejected it: generate a fresh access token
        elif self.ws.is_connected:
            status = "HEALTHY"
        else:
            status = "FEED_DISCONNECTED"
        return {
            "provider": "UPSTOX_V3",
            "authenticated": bool(token) and not expired,
            "token_expires_at": expiry.isoformat() if expiry else None,
            "feed_connected": self.ws.is_connected,
            "subscribed_instruments": len(self.ws.active_subscriptions),
            "instruments_with_ticks": len(self._ticks),
            "seconds_since_last_tick": last_tick_age,
            "last_errors": {
                "feed": self.ws.last_error,
                "candles": self.historical.last_error,
                "quotes": self._last_rest_error,
                "options": self.options.last_error,
            },
            "status": status,
        }
