"""
Chandelier Exit (Alex Orekhov / everget, GPL-3.0), ported line for line from the Pine v6 script:

    atr       = mult * ta.atr(length)                      (Wilder's RMA of the true range)
    longStop  = highest(close or high, length) - atr       ratchets up while close[1] > previous longStop
    shortStop = lowest(close or low, length) + atr         ratchets down while close[1] < previous shortStop
    dir       = close > shortStopPrev ? 1 : close < longStopPrev ? -1 : dir     (starts at 1)
    buy       = dir flips -1 -> 1,   sell = dir flips 1 -> -1

Only completed bars are passed in, matching "Await Bar Confirmation" = on.
"""

from dataclasses import dataclass
from typing import List, Optional, Sequence


@dataclass
class CEPoint:
    dir: int
    long_stop: Optional[float]
    short_stop: Optional[float]
    buy: bool = False
    sell: bool = False


def _rma_atr(highs, lows, closes, length: int) -> List[Optional[float]]:
    """Pine ta.atr: true range smoothed with RMA, seeded with the SMA of the first `length` values."""
    out: List[Optional[float]] = []
    trs: List[float] = []
    atr: Optional[float] = None
    for i in range(len(closes)):
        tr = highs[i] - lows[i] if i == 0 else max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]),
                                                   abs(lows[i] - closes[i - 1]))
        trs.append(tr)
        if atr is None:
            if len(trs) >= length:
                atr = sum(trs[-length:]) / length
        else:
            atr = (atr * (length - 1) + tr) / length
        out.append(atr)
    return out


def chandelier(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float],
               length: int = 22, mult: float = 3.0, use_close: bool = True) -> List[CEPoint]:
    n = len(closes)
    atrs = _rma_atr(highs, lows, closes, length)
    out: List[CEPoint] = []
    prev_long: Optional[float] = None
    prev_short: Optional[float] = None
    d = 1
    for i in range(n):
        if atrs[i] is None or i + 1 < length:
            out.append(CEPoint(d, None, None))
            continue
        a = mult * atrs[i]
        win_hi = closes[i - length + 1:i + 1] if use_close else highs[i - length + 1:i + 1]
        win_lo = closes[i - length + 1:i + 1] if use_close else lows[i - length + 1:i + 1]
        long_stop = max(win_hi) - a
        short_stop = min(win_lo) + a
        long_prev = prev_long if prev_long is not None else long_stop
        short_prev = prev_short if prev_short is not None else short_stop
        if closes[i - 1] > long_prev:
            long_stop = max(long_stop, long_prev)
        if closes[i - 1] < short_prev:
            short_stop = min(short_stop, short_prev)
        last = d
        d = 1 if closes[i] > short_prev else -1 if closes[i] < long_prev else d
        out.append(CEPoint(d, long_stop, short_stop, buy=(d == 1 and last == -1), sell=(d == -1 and last == 1)))
        prev_long, prev_short = long_stop, short_stop
    return out
