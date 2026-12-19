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
