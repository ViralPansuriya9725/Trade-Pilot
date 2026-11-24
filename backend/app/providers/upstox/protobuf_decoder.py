"""
Upstox Market Data Feed V3 Protobuf Binary Decoder.

Every binary WebSocket frame from Upstox is a `FeedResponse` message
(official schema: https://assets.upstox.com/feed/market-data-feed/v3/MarketDataFeed.proto,
compiled into MarketDataFeedV3_pb2.py). This module turns it into plain dicts:

    {
        "type": "live_feed" | "initial_feed" | "market_info",
        "current_ts": 1763368426000,
        "market_info": {"NSE_EQ": "NORMAL_OPEN", ...},     # only on market_info frames
        "ticks": {
            "NSE_EQ|INE002A01018": {
                "ltp": 1520.4, "ltt": 1763368425000, "ltq": 10, "cp": 1510.0,
                "open": ..., "high": ..., "low": ...,        # today's session OHLC ("1d" bar)
                "volume": 1234567, "atp": 1515.2, "oi": 0.0,
                "bid": 1520.3, "ask": 1520.5,
            },
            ...
        },
    }
"""

import logging
from typing import Any, Dict, Optional

from . import MarketDataFeedV3_pb2 as pb

logger = logging.getLogger(__name__)

_TYPE_NAMES = {0: "initial_feed", 1: "live_feed", 2: "market_info"}


def _apply_ohlc(tick: Dict[str, Any], ohlc_list) -> None:
    """Pick the daily ("1d") bar out of marketOHLC for session open/high/low/volume."""
    for bar in ohlc_list:
        if bar.interval == "1d":
            if bar.open:
                tick["open"] = bar.open
            if bar.high:
                tick["high"] = bar.high
            if bar.low:
                tick["low"] = bar.low
            if bar.vol and "volume" not in tick:
                tick["volume"] = int(bar.vol)
            return


def _apply_ltpc(tick: Dict[str, Any], ltpc) -> None:
    if ltpc.ltp:
        tick["ltp"] = ltpc.ltp
    if ltpc.ltt:
        tick["ltt"] = int(ltpc.ltt)
    if ltpc.ltq:
        tick["ltq"] = int(ltpc.ltq)
    if ltpc.cp:
        tick["cp"] = ltpc.cp


def _decode_one(feed) -> Optional[Dict[str, Any]]:
    tick: Dict[str, Any] = {}
    which = feed.WhichOneof("FeedUnion")

    if which == "ltpc":
        _apply_ltpc(tick, feed.ltpc)

    elif which == "fullFeed":
        full_which = feed.fullFeed.WhichOneof("FullFeedUnion")
        if full_which == "marketFF":
            ff = feed.fullFeed.marketFF
            _apply_ltpc(tick, ff.ltpc)
            if ff.vtt:
                tick["volume"] = int(ff.vtt)
            if ff.atp:
                tick["atp"] = ff.atp
            if ff.oi:
                tick["oi"] = ff.oi
            if ff.tbq or ff.tsq:
                tick["tbq"], tick["tsq"] = float(ff.tbq), float(ff.tsq)   # pending buy / sell qty
            if ff.marketLevel.bidAskQuote:
                best = ff.marketLevel.bidAskQuote[0]
                if best.bidP:
                    tick["bid"] = best.bidP
                if best.askP:
                    tick["ask"] = best.askP
            _apply_ohlc(tick, ff.marketOHLC.ohlc)
        elif full_which == "indexFF":
            ff = feed.fullFeed.indexFF
            _apply_ltpc(tick, ff.ltpc)
            _apply_ohlc(tick, ff.marketOHLC.ohlc)

    elif which == "firstLevelWithGreeks":
        flg = feed.firstLevelWithGreeks
        _apply_ltpc(tick, flg.ltpc)
        if flg.vtt:
            tick["volume"] = int(flg.vtt)
        if flg.oi:
            tick["oi"] = flg.oi
        if flg.firstDepth.bidP:
            tick["bid"] = flg.firstDepth.bidP
        if flg.firstDepth.askP:
            tick["ask"] = flg.firstDepth.askP

    return tick or None


class UpstoxProtobufDecoder:
    """Decodes binary frames streamed from Upstox Market Data Feed V3."""

    @staticmethod
    def decode_feed(binary_data: bytes) -> Optional[Dict[str, Any]]:
        if not binary_data:
            return None
        try:
            fr = pb.FeedResponse()
            fr.ParseFromString(binary_data)
        except Exception as exc:  # malformed frame: drop it, keep the stream alive
            logger.warning("Upstox feed: could not decode %d-byte frame: %s", len(binary_data), exc)
            return None

        result: Dict[str, Any] = {
            "type": _TYPE_NAMES.get(fr.type, str(fr.type)),
            "current_ts": int(fr.currentTs) if fr.currentTs else None,
            "ticks": {},
        }

        if fr.HasField("marketInfo"):
            result["market_info"] = {
                seg: pb.MarketStatus.Name(status) for seg, status in fr.marketInfo.segmentStatus.items()
            }

        for instrument_key, feed in fr.feeds.items():
            tick = _decode_one(feed)
            if tick:
                result["ticks"][instrument_key] = tick

        return result
