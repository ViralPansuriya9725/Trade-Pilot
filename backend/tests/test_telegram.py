"""Telegram bot: pairing, private chat, alert messages, /buy parsing, signal buttons, trade commands, paper only."""
import asyncio
from datetime import datetime
from types import SimpleNamespace

import pytest
import pytz

from app.core.config import Settings
from app.notify import telegram as tg
from app.paper_trading import events
from app.paper_trading.engine import PaperTradingEngine

IST = pytz.timezone("Asia/Kolkata")
ME, STRANGER = 111, 999


def msg(chat, text):
    return {"message": {"chat": {"id": chat}, "text": text}}


def bot(tmp_path, paired=True):
    b = tg.TelegramBot(data_dir=tmp_path)
    b.sent_msgs = []
    b.send = lambda text, buttons=None, chat_id=None: b.sent_msgs.append(
        {"text": text, "buttons": buttons, "chat": chat_id or b.state["chat_id"]})
    b.settings = Settings(_env_file=None)
    if paired:
        b.state["chat_id"] = ME
    return b


def engine(tmp_path):
    e = PaperTradingEngine(initial_capital=1_000_000, history_path=tmp_path / "h" / "trade_history.jsonl")
    e.name = "Manual Trading"
    return e


def run(c):
    return asyncio.run(c)


def test_pairing_needs_the_dashboard_code_and_then_ignores_strangers(tmp_path):
    b = bot(tmp_path, paired=False)
    run(b.handle(msg(ME, "/positions")))
    assert "private TradePilot bot" in b.sent_msgs[-1]["text"]
    run(b.handle(msg(ME, "/pair 000000" if b.pair_code != "000000" else "/pair 111111")))
    assert not b.paired and "Wrong code" in b.sent_msgs[-1]["text"]
    run(b.handle(msg(ME, f"/pair {b.pair_code}")))
    assert b.state["chat_id"] == ME and "Paired" in b.sent_msgs[-1]["text"]
    assert tg.TelegramBot(data_dir=tmp_path).state["chat_id"] == ME          # survives a restart
    n = len(b.sent_msgs)
    run(b.handle(msg(STRANGER, f"/pair {b.pair_code}")))
    run(b.handle(msg(STRANGER, "/buy NIFTY ATM CE")))
    assert len(b.sent_msgs) == n                                              # strangers get nothing


def test_parse_buy():
    assert tg.parse_buy("NIFTY 25650 CE 2".split()) == {"symbol": "NIFTY", "strike": 25650.0, "kind": "CE", "lots": 2,
                                                        "sl": None, "tgt": None, "expiry": None}
    b = tg.parse_buy("goldm atm put 3 lots sl 25 tgt 40 exp 2026-12-29".split())
    assert (b["symbol"], b["strike"], b["kind"], b["lots"], b["sl"], b["tgt"], b["expiry"]) == \
        ("GOLDM", None, "PE", 3, 25.0, 40.0, "2026-12-29")
    assert tg.parse_buy("NIFTY PE".split())["strike"] is None and tg.parse_buy("NIFTY PE".split())["lots"] == 1
    for bad in ("NIFTY 25650", "NIFTY 25650 CE 0", "NIFTY CE banana", "NIFTY CE sl 150"):
        with pytest.raises(ValueError):
            tg.parse_buy(bad.split())


def test_alert_messages():
    pos = {"symbol": "NIFTY 22DEC 25650 CE", "side": "LONG", "quantity": 650, "entry_price": 170.9, "stop_loss": 119.63,
           "target_1": 1e12, "label": "Telegram · my trade"}
    t = tg.fmt_event("open", {"account": "Manual Trading", "pos": pos})
    assert "BUY</b> NIFTY 22DEC 25650 CE" in t and "₹170.90" in t and "Target —" in t and "Telegram · my trade" in t
    t = tg.fmt_event("exit", {"account": "NIFTY EMA/SMA Cross", "pos": pos, "qty": 650, "price": 158.35,
                              "reason": "EOD_CLOSE", "pnl": -8158.0, "partial": False})
    assert "🔴" in t and "end-of-day square-off" in t and "−₹8,158" in t
    t = tg.fmt_event("exit", {"account": "x", "pos": {**pos, "usd": True}, "qty": 1, "price": 27423.75,
                              "reason": "TRAIL_STOP", "pnl": 2236.5, "partial": False})
    assert "✅" in t and "+$2,236" in t and "trailing stop hit" in t
    t = tg.fmt_event("signal", {"strategy": "NIFTY EMA/SMA Cross", "symbol": "NIFTY", "side": "CE", "price": 25640.7,
                                "at": IST.localize(datetime(2026, 12, 17, 12, 5)), "action": "bought NIFTY 22DEC 25650 CE",
                                "detail": "EMA 9 crossed above SMA 50"})
    assert "BUY CALL signal" in t and "12:05" in t and "Panel: bought" in t
    assert "&lt;b&gt;" in tg.fmt_event("system", {"text": "<b>"})              # escaped


def test_alert_switches_and_own_trades_always_confirmed(tmp_path):
    b = bot(tmp_path)
    b.set_alert("trades", False)
    pos = {"symbol": "X", "side": "LONG", "quantity": 1, "entry_price": 1, "stop_loss": 0.5}
    b.on_event("open", {"account": "A", "pos": pos})
    assert b.sent_msgs == []
    b.on_event("open", {"account": "A", "pos": {**pos, "source": "telegram"}})
    assert len(b.sent_msgs) == 1
    assert tg.TelegramBot(data_dir=tmp_path).state["alerts"]["trades"] is False


def test_signal_button_buys_the_atm_option_once(tmp_path, monkeypatch):
    b = bot(tmp_path)
    bought = []

    async def fake_buy(underlying, strike, kind, lots, label, *a, **k):
        bought.append((underlying, strike, kind, lots, label))
    monkeypatch.setattr(b, "buy", fake_buy)
    b.on_event("signal", {"strategy": "NIFTY EMA/SMA Cross", "symbol": "NIFTY", "underlying": "NIFTY", "side": "PE",
                          "price": 25600.0, "at": None, "action": "bought", "detail": ""})
    data = b.sent_msgs[-1]["buttons"][0][1]["callback_data"]                 # 2 lots
    run(b.on_button(data, ME))
    assert bought == [("NIFTY", None, "PE", 2, "Telegram · NIFTY EMA/SMA Cross signal")]
    run(b.on_button(data, ME))                                                # a second tap does nothing more
    assert len(bought) == 1 and "older than 15 minutes" in b.sent_msgs[-1]["text"]
    b.on_event("signal", {"strategy": "USD Index · Gold", "symbol": "XAUUSD", "underlying": None, "side": "BUY",
                          "price": 1.0, "at": None, "action": "", "detail": ""})
    assert b.sent_msgs[-1]["buttons"] is None                                  # nothing to buy for USD signals


def test_buy_exit_sl_target_on_your_trades(tmp_path, monkeypatch):
    b = bot(tmp_path)
    e = engine(tmp_path)
    monkeypatch.setattr(b, "_manual", lambda: e)
    seen = []
    events.subscribe(lambda k, d: seen.append((k, d)))
    try:
        ok, _, pid = e.execute_signal_entry(symbol="NIFTY 22DEC 25650 CE", side="BUY", price=100.0, stop_loss=70.0,
                                            target_1=e.NO_TARGET, target_2=e.NO_TARGET, target_3=e.NO_TARGET,
                                            lot_size=65, is_option=True, strategy="MANUAL", fixed_lots=2,
                                            book_full_at_target=True,
                                            extra={"label": "Telegram · my trade", "source": "telegram", "paper_only": True})
        assert ok and seen[-1][0] == "open" and seen[-1][1]["pos"]["label"] == "Telegram · my trade"
        e.update_price_tick("NIFTY 22DEC 25650 CE", 110.0, 110.0, 110.0)
        out = run(b.command("positions", []))
        assert "1. NIFTY 22DEC 25650 CE" in out and "Telegram · my trade" in out
        assert run(b.command("sl", ["1", "95"])) is None and e.positions[pid]["stop_loss"] == 95.0
        assert seen[-1][0] == "stop" and seen[-1][1]["why"] == "changed by hand"
        assert run(b.command("target", ["1", "150"])) is None and e.positions[pid]["target_1"] == 150.0
        assert "already hit" in run(b.command("sl", ["1", "120"]))
        with pytest.raises(ValueError):
            run(b.command("exit", ["7"]))
        assert run(b.command("exit", ["1", "half"])) is None and e.positions[pid]["quantity"] == 65
        assert run(b.command("exit", ["1"])) is None and e.positions[pid]["status"] == "CLOSED"
        exits = [d for k, d in seen if k == "exit"]
        assert [x["partial"] for x in exits] == [True, False] and exits[-1]["pos"]["label"] == "Telegram · my trade"
        assert e.closed_trades[-1]["label"] == "Telegram · my trade"
        assert "No open manual trades" in run(b.command("positions", []))
        assert "Don't know" in run(b.command("frobnicate", []))
    finally:
        events._listeners.clear()


def test_telegram_trades_never_go_live():
    from app.brokers.live import LiveTrader
    lt = LiveTrader(store=SimpleNamespace(setting=lambda k, d=None: True), log_path=None)
    assert lt.wanted({"strategy": "MANUAL"}) and not lt.wanted({"strategy": "MANUAL", "paper_only": True})


def test_off_without_a_token(tmp_path):
    b = tg.TelegramBot(data_dir=tmp_path)

    async def go():
        b.start(Settings(_env_file=None, TELEGRAM_BOT_TOKEN=""), lambda: None)
    run(go())
    assert b.tasks == [] and b.status()["configured"] is False and b.status()["pair_code"]


FAKE_TOKEN = "123456789:" + "A" * 35


def test_token_from_the_dashboard_is_checked_saved_and_starts_the_bot(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("UPSTOX_API_KEY=keep\nTELEGRAM_BOT_TOKEN=old\n")
    b = tg.TelegramBot(data_dir=tmp_path)
    started = []
    monkeypatch.setattr(b, "start", lambda s, p, token=None: started.append(token))
    answer = {"ok": True}

    class FakeClient:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, **k): return SimpleNamespace(json=lambda: answer)
    monkeypatch.setattr(tg.httpx, "AsyncClient", FakeClient)

    with pytest.raises(ValueError, match="doesn't look like"):
        run(b.set_token("hello", env))
    answer["ok"] = False
    with pytest.raises(ValueError, match="did not accept"):
        run(b.set_token(FAKE_TOKEN, env))
    assert "old" in env.read_text() and started == []
    answer["ok"] = True
    run(b.set_token(f"  {FAKE_TOKEN} ", env))
    assert env.read_text() == f"UPSTOX_API_KEY=keep\nTELEGRAM_BOT_TOKEN={FAKE_TOKEN}\n"
    assert started == [FAKE_TOKEN] and (env.stat().st_mode & 0o077) == 0
    assert FAKE_TOKEN not in str(b.status())


def test_every_alert_starts_with_the_system_it_is_from():
    pos = {"symbol": "GOLDM FEB 135000 CE", "side": "LONG", "quantity": 10, "entry_price": 900.0, "stop_loss": 630.0}
    first = lambda kind, d: tg.fmt_event(kind, d).split("\n")[0]
    assert first("open", {"account": "MCX EMA Cross", "pos": pos}) == "<b>[MCX EMA Cross]</b>"
    assert first("exit", {"account": "NIFTY EMA/SMA Cross", "pos": pos, "qty": 10, "price": 1.0, "reason": "CROSS",
                          "pnl": 1.0}) == "<b>[NIFTY EMA/SMA Cross]</b>"
    assert first("stop", {"account": "USD Index · Gold", "pos": {**pos, "usd": True}, "stop": 1.0,
                          "why": "trailing"}) == "<b>[USD Index · Gold]</b>"
    assert first("open", {"account": "Paper Trading Terminal", "pos": {**pos, "strategy": "HV_ORB"}}) == \
        "<b>[Paper Trading Terminal · HV_ORB]</b>"
    assert first("signal", {"strategy": "NIFTY Break", "symbol": "NIFTY", "side": "PE", "price": 1.0,
                            "at": None}) == "<b>[NIFTY Break]</b>"
    assert first("system", {"text": "x"}) == "<b>[TradePilot]</b>"


def test_parse_quick():
    q = lambda s: tg.parse_quick("CE", s.split())
    assert (q("")["symbol"], q("")["strike"], q("")["lots"]) == ("NIFTY", None, 1)
    assert q("2")["lots"] == 2 and q("2")["strike"] is None
    assert (q("goldm")["symbol"], q("goldm")["lots"]) == ("GOLDM", 1)
    assert (q("25700")["strike"], q("25700")["lots"]) == (25700.0, 1)
    x = q("2 SILVERM 98000 sl 25 tgt 40")
    assert (x["symbol"], x["strike"], x["lots"], x["sl"], x["tgt"]) == ("SILVERM", 98000.0, 2, 25.0, 40.0)
    for bad in ("2 3", "25700 25800", "sl", "sl abc", "0", "sl 150", "!!"):
        with pytest.raises(ValueError):
            q(bad)


def test_ce_asks_to_confirm_then_buys_once(tmp_path, monkeypatch):
    b = bot(tmp_path)
    bought = []

    async def fake_resolve(symbol, strike, kind, expiry=None):
        return {"expiry": "2026-12-22", "strike": strike or 25700.0, "ltp": 170.5, "lot_size": 65}

    async def fake_buy(*a, **k):
        bought.append(a)
    monkeypatch.setattr(b, "resolve", fake_resolve)
    monkeypatch.setattr(b, "buy", fake_buy)
    assert run(b.command("ce", ["2"])) is None
    m = b.sent_msgs[-1]
    assert "NIFTY 25700 CE" in m["text"] and "130 qty" in m["text"] and "₹22,165" in m["text"] and bought == []
    ok, no = (x["callback_data"] for x in m["buttons"][0])
    run(b.on_button(ok, ME))
    assert bought == [("NIFTY", 25700.0, "CE", 2, "Telegram · my trade", None, None, "2026-12-22")]
    run(b.on_button(ok, ME))
    assert len(bought) == 1                                                 # a second tap buys nothing more
    run(b.command("pe", ["goldm"]))
    ok2, no2 = (x["callback_data"] for x in b.sent_msgs[-1]["buttons"][0])
    run(b.on_button(no2, ME))
    assert "Cancelled" in b.sent_msgs[-1]["text"]
    run(b.on_button(ok2, ME))
    assert len(bought) == 1                                                 # cancelled stays cancelled
    run(b.command("pe", []))
    ok3 = b.sent_msgs[-1]["buttons"][0][0]["callback_data"]
    b.pending[ok3.split(":")[1]]["t"] -= tg.CONFIRM_TTL + 1
    run(b.on_button(ok3, ME))
    assert len(bought) == 1 and "within 2 minutes" in b.sent_msgs[-1]["text"]


def test_parse_limit_and_trigger():
    q = lambda s, k="CE": tg.parse_quick(k, s.split())
    assert q("2 @150")["limit"] == 150.0 and q("2 @150")["lots"] == 2
    assert q("@ 95.5 25700")["limit"] == 95.5 and q("@ 95.5 25700")["strike"] == 25700.0
    x = q("if nifty > 25750")
    assert x["trigger"] == {"symbol": "NIFTY", "op": ">", "level": 25750.0} and x["limit"] is None
    x = q("if < 25600 @120 2", "PE")
    assert x["trigger"]["op"] == "<" and x["limit"] == 120.0 and x["lots"] == 2
    assert q("goldm if above 135000")["trigger"]["symbol"] == "GOLDM"
    for bad in ("if nifty", "@", "@abc", "goldm if nifty > 25750", "25700 if > 25750"):
        with pytest.raises(ValueError):
            q(bad)


def test_session_end():
    fri = IST.localize(datetime(2026, 12, 18, 16, 0))
    assert tg.session_end("NIFTY", fri).strftime("%a %H:%M") == "Mon 15:30"
    assert tg.session_end("GOLDM", fri).strftime("%a %H:%M") == "Fri 23:30"
    assert tg.session_end("NIFTY", IST.localize(datetime(2026, 12, 21, 10, 0))).strftime("%a %d %H:%M") == "Mon 21 15:30"


def test_waiting_orders_trigger_limit_fill_and_lapse(tmp_path, monkeypatch):
    from app.paper_trading import manual, mcx
    b = bot(tmp_path)
    b.provider_getter = lambda: None
    market = {"spot": 25700.0, "atm": 25700.0, "ltp": 160.0}

    async def board(provider, symbol, expiry=None, around=8):
        return {"spot": market["spot"], "atm": market["atm"], "expiry": "2026-12-22",
                "strikes": [{"strike": k, "ce": {"ltp": market["ltp"]}, "pe": {"ltp": market["ltp"]}}
                            for k in (25650.0, 25700.0, 25750.0, 25800.0)]}
    monkeypatch.setattr(manual, "option_board", board)
    bought = []

    async def fake_buy(symbol, strike, kind, lots, label, sl=None, tgt=None, expiry=None, max_premium=None):
        if max_premium is not None and market["ltp"] > max_premium:
            raise mcx.AboveLimit("above")
        bought.append((symbol, strike, kind, lots, label, max_premium))
    monkeypatch.setattr(b, "buy", fake_buy)
    now = IST.localize(datetime(2026, 12, 21, 10, 0))                        # Monday, market open

    class Clock(datetime):                                                   # saved orders are reloaded by this clock
        @classmethod
        def now(cls, tz=None):
            return now
    monkeypatch.setattr(tg, "datetime", Clock)
    base = {"symbol": "NIFTY", "kind": "CE", "lots": 2, "sl": None, "tgt": None, "expiry": "2026-12-22"}

    b.place_order({**base, "strike": 25700.0, "limit": 150.0, "trigger": None}, now)          # 1: limit
    b.place_order({**base, "strike": None, "limit": None,
                   "trigger": {"symbol": "NIFTY", "op": ">", "level": 25750.0}}, now)       # 2: trigger
    b.place_order({**base, "strike": None, "limit": 120.0,
                   "trigger": {"symbol": "NIFTY", "op": ">", "level": 25750.0}}, now)       # 3: trigger then limit
    assert [o["no"] for o in tg.TelegramBot(data_dir=tmp_path).orders] == [1, 2, 3]       # saved
    run(b.check_orders(now))
    assert bought == [] and len(b.orders) == 3                                # nothing yet

    market.update(spot=25760.0, atm=25750.0)                                  # trigger hit
    run(b.check_orders(now))
    assert bought == [("NIFTY", 25750.0, "CE", 2, "Telegram · my order", None)]
    o3 = next(o for o in b.orders if o["no"] == 3)
    assert o3["triggered"] and o3["strike"] == 25750.0 and "trigger hit" in b.sent_msgs[-1]["text"]

    market["ltp"] = 140.0                                                     # 1 fills (≤150), 3 still waits (>120)
    run(b.check_orders(now))
    assert bought[-1] == ("NIFTY", 25700.0, "CE", 2, "Telegram · my order", 150.0)
    assert [o["no"] for o in b.orders] == [3]
    assert "Order filled" in b.sent_msgs[-1]["text"]

    run(b.check_orders(IST.localize(datetime(2026, 12, 21, 15, 31))))        # lapses at the close
    assert b.orders == [] and "not filled by the close" in b.sent_msgs[-1]["text"] and len(bought) == 2
    assert tg.TelegramBot(data_dir=tmp_path).orders == []


def test_orders_and_cancel_commands(tmp_path):
    b = bot(tmp_path)
    now = IST.localize(datetime(2026, 12, 21, 10, 0))
    base = {"symbol": "NIFTY", "kind": "PE", "lots": 1, "sl": None, "tgt": None, "expiry": "2026-12-22", "strike": None}
    b.place_order({**base, "limit": 120.0, "trigger": {"symbol": "NIFTY", "op": "<", "level": 25600.0}}, now)
    b.place_order({**base, "strike": 25600.0, "limit": 90.0, "trigger": None}, now)
    out = run(b.command("orders", []))
    assert "1. NIFTY ATM PE" in out and "&lt; 25,600.00" in out and "2. NIFTY 25600 PE" in out
    assert "Cancelled" in run(b.command("cancel", ["1"])) and [o["no"] for o in b.orders] == [2]
    with pytest.raises(ValueError):
        run(b.command("cancel", ["5"]))
    assert "1 waiting order" in run(b.command("cancel", ["all"])) and b.orders == []


def test_ce_with_limit_or_trigger_places_an_order_on_confirm(tmp_path, monkeypatch):
    b = bot(tmp_path)

    async def fake_resolve(symbol, strike, kind, expiry=None):
        return {"expiry": "2026-12-22", "strike": strike or 25700.0, "ltp": 162.0, "lot_size": 65, "spot": 25690.0}
    monkeypatch.setattr(b, "resolve", fake_resolve)
    run(b.command("ce", ["2", "@150"]))
    m = b.sent_msgs[-1]
    assert "₹150.00 or lower" in m["text"] and "now ₹162.00" in m["text"] and m["buttons"][0][0]["text"] == "✅ Place order"
    run(b.on_button(m["buttons"][0][0]["callback_data"], ME))
    assert len(b.orders) == 1 and b.orders[0]["strike"] == 25700.0 and "Order placed" in b.sent_msgs[-1]["text"]
    run(b.command("ce", "if nifty > 25750".split()))
    m = b.sent_msgs[-1]
    assert "NIFTY &gt; 25,750.00" in m["text"] and "now 25,690.00" in m["text"]
    run(b.on_button(m["buttons"][0][0]["callback_data"], ME))
    assert len(b.orders) == 2 and b.orders[1]["strike"] is None
    with pytest.raises(ValueError, match="already above"):
        run(b.command("ce", "if nifty > 25600".split()))


def test_quiet_defaults_and_panel_switches(tmp_path):
    b = bot(tmp_path)
    pos = {"symbol": "X", "side": "LONG", "quantity": 1, "entry_price": 1, "stop_loss": 0.5}
    b.on_event("open", {"account": "Reverse Skips", "pos": pos})
    b.on_event("open", {"account": "Paper Trading Terminal", "pos": {**pos, "strategy": "HV_ORB"}})
    b.on_event("signal", {"strategy": "NIFTY Break", "symbol": "NIFTY", "side": "CE", "price": 1.0, "at": None})
    b.on_event("stop", {"account": "NIFTY EMA/SMA Cross", "pos": pos, "stop": 1.0, "why": "moved to break-even (half booked)"})
    assert b.sent_msgs == []                                                  # all quiet by default
    b.on_event("open", {"account": "NIFTY EMA/SMA Cross", "pos": pos})
    b.on_event("exit", {"account": "USD Index · Gold", "pos": pos, "qty": 1, "price": 1, "reason": "CROSS", "pnl": 1})
    b.on_event("signal", {"strategy": "MCX EMA Cross", "symbol": "GOLDM", "side": "CE", "price": 1.0, "at": None})
    b.on_event("stop", {"account": "Manual Trading", "pos": pos, "stop": 1.0, "why": "changed by hand"})
    b.on_event("open", {"account": "Reverse Skips", "pos": {**pos, "source": "telegram"}})
    b.on_event("system", {"text": "Upstox is not logged in"})
    assert len(b.sent_msgs) == 6
    out = run(b.command("alerts", ["reverse", "on"]))
    assert "✅ reverse · Reverse Skips" in out
    b.on_event("open", {"account": "Reverse Skips", "pos": pos})
    assert len(b.sent_msgs) == 7
    run(b.command("alerts", ["usd", "off"]))
    b.on_event("open", {"account": "USD Index · Bitcoin", "pos": pos})
    assert len(b.sent_msgs) == 7
    with pytest.raises(ValueError):
        run(b.command("alerts", ["banana", "on"]))
    again = tg.TelegramBot(data_dir=tmp_path)                                 # kept after a restart
    assert again.state["panels"]["reverse"] is True and again.state["panels"]["usd"] is False
    assert again.state["alerts"]["auto_stops"] is False


def test_day_summary_includes_muted_panels(tmp_path, monkeypatch):
    b = bot(tmp_path)
    e1, e2 = engine(tmp_path / "a"), engine(tmp_path / "b")
    e1.name, e2.name = "Reverse Skips", "NIFTY EMA/SMA Cross"
    for e, exit_px in ((e1, 120.0), (e2, 90.0)):
        ok, _, pid = e.execute_signal_entry(symbol="NIFTY 22DEC 25650 CE", side="BUY", price=100.0, stop_loss=70.0,
                                            target_1=e.NO_TARGET, target_2=e.NO_TARGET, target_3=e.NO_TARGET,
                                            lot_size=65, is_option=True, strategy="X", fixed_lots=1,
                                            book_full_at_target=True)
        e.update_price_tick("NIFTY 22DEC 25650 CE", exit_px, exit_px, exit_px)
        e.manual_exit(pid, "ALL")
    monkeypatch.setattr(tg.TelegramBot, "engines", staticmethod(lambda: [(e.name, e) for e in (e1, e2)]))
    monkeypatch.setattr(tg.TelegramBot, "usd", staticmethod(lambda: []))
    out = b.summary(datetime.now(IST))
    assert "Day summary" in out and "Reverse Skips: <b>+₹" in out and "NIFTY EMA/SMA Cross: <b>−₹" in out
    assert "2 closed, 1 won" in out
    empty = tg.TelegramBot(data_dir=tmp_path / "z")
    monkeypatch.setattr(tg.TelegramBot, "engines", staticmethod(lambda: []))
    assert "No trades today" in empty.summary(datetime.now(IST))


def test_messages_are_valid_telegram_html(tmp_path):
    import re
    bad = re.compile(r"&(?!lt;|gt;|amp;|quot;)|<(?!/?(b|i|code)>)")
    b = bot(tmp_path)
    pos = {"symbol": "X", "side": "LONG", "quantity": 1, "entry_price": 1, "stop_loss": 0.5, "label": "Telegram · x"}
    msgs = [tg.HELP, run(b.command("alerts", [])), b.summary(datetime.now(IST)),
            tg.fmt_event("exit", {"account": "A", "pos": pos, "qty": 1, "price": 1, "reason": "CROSS", "pnl": 1})]
    for m in msgs:
        assert not bad.search(m), m
    for cmd in ("/ce", "/pe", "/summary", "/orders", "/cancel", "/positions", "/exit", "/sl", "/target", "/pnl",
                "/open", "/status", "/alerts", "/buy", "/help", "/unpair", "/exitall", "/call", "/put"):
        assert cmd in tg.HELP, cmd


def test_summary_and_login_warning_once_a_day_even_after_a_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(tg.TelegramBot, "engines", staticmethod(lambda: []))
    monkeypatch.setattr(tg.TelegramBot, "usd", staticmethod(lambda: []))
    seen = []
    events.subscribe(lambda k, d: seen.append((k, d)))
    try:
        b = bot(tmp_path)
        b.tick(IST.localize(datetime(2026, 12, 21, 9, 10)), token=False)
        b.tick(IST.localize(datetime(2026, 12, 21, 9, 11)), token=False)
        assert [d["text"][:24] for k, d in seen] == ["Upstox is not logged in:"]
        b.tick(IST.localize(datetime(2026, 12, 21, 9, 12)), token=True)
        assert "Upstox logged in" in seen[-1][1]["text"]
        b.tick(IST.localize(datetime(2026, 12, 21, 15, 34)), token=True)
        assert not any("Day summary" in m["text"] for m in b.sent_msgs)
        b.tick(IST.localize(datetime(2026, 12, 21, 15, 35)), token=True)
        b.tick(IST.localize(datetime(2026, 12, 21, 15, 36)), token=True)
        assert sum("Day summary" in m["text"] for m in b.sent_msgs) == 1

        again = bot(tmp_path)                                                 # restarted the same evening
        again.tick(IST.localize(datetime(2026, 12, 21, 18, 0)), token=False)
        assert not any("Day summary" in m["text"] for m in again.sent_msgs)
        n = len(seen)
        again.tick(IST.localize(datetime(2026, 12, 21, 10, 0)), token=False)  # and during the day: no 2nd warning
        assert len(seen) == n
        again.tick(IST.localize(datetime(2026, 12, 22, 15, 40)), token=True)  # next day: sent again
        assert sum("Day summary" in m["text"] for m in again.sent_msgs) == 1
    finally:
        events._listeners.clear()


def test_long_messages_are_split_at_line_breaks(tmp_path):
    lines = [f"<b>{n}.</b> NIFTY 22DEC 25650 CE · +₹1,234 · SL 120.00" for n in range(200)]
    text = "\n".join(lines)
    parts = tg.chunks(text)
    assert len(text) > 4096 and len(parts) > 1
    assert all(len(p) <= tg.MAX_CHARS for p in parts) and "\n".join(parts) == text
    assert tg.chunks("short") == ["short"]
    assert all(len(p) <= tg.MAX_CHARS for p in tg.chunks("x" * 9000))

    b = tg.TelegramBot(data_dir=tmp_path)
    b.state["chat_id"] = ME

    async def go():
        b.loop, b.queue = asyncio.get_running_loop(), asyncio.Queue()
        b.send(text, buttons=[[{"text": "ok", "callback_data": "x"}]])
        return [b.queue.get_nowait() for _ in range(b.queue.qsize())]
    items = run(go())
    assert len(items) == len(parts) and "reply_markup" in items[-1]
    assert not any("reply_markup" in i for i in items[:-1])
