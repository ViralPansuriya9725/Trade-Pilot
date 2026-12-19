"""
Trade and signal events from every paper account and strategy, for anything that wants to hear about
them (the Telegram bot). emit() never raises: a listener that fails is logged and the trade goes on.

Kinds and their fields:
  open    account, pos                      a trade was bought / sold short
  exit    account, pos, qty, price, reason, pnl, partial
  stop    account, pos, stop, why           the stop loss moved (break-even, trailing, by hand)
  target  account, pos, target              the target changed by hand
  signal  strategy, symbol, side, price, at, action, underlying (option strategies: the buy-able underlying)
  system  text                              something you should know (no login, Mac asleep, ...)
"""

import logging
from typing import Callable, List

logger = logging.getLogger("tradepilot")

_listeners: List[Callable[[str, dict], None]] = []


def subscribe(fn: Callable[[str, dict], None]) -> None:
    if fn not in _listeners:
        _listeners.append(fn)


def unsubscribe(fn: Callable[[str, dict], None]) -> None:
    if fn in _listeners:
        _listeners.remove(fn)


def emit(kind: str, **data) -> None:
    for fn in list(_listeners):
        try:
            fn(kind, data)
        except Exception:
            logger.exception("event listener failed for %s", kind)
