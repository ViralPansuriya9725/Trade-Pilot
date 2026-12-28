"""Keep tests away from the real paper account files (trade history, carried positions, skip lists, MCX account)."""

import pytest


@pytest.fixture(autouse=True)
def _no_real_account_files(monkeypatch):
    from app.api.v1.paper_trading import paper_engine
    monkeypatch.setattr(paper_engine, "open_path", None)
    monkeypatch.setattr(paper_engine.history, "path", None)
    from app.core.config import settings
    monkeypatch.setattr(settings, "KEEP_MAC_AWAKE", False)
    monkeypatch.setattr(settings, "OPTION_MAX_PRICE_AGE", 0)      # no network: tested in test_stale_price_keep_awake
    from app.main import pdh_detector
    monkeypatch.setattr(pdh_detector, "state_path", None)
    import app.strategies.pdh_filters as pdh_filters
    monkeypatch.setattr(pdh_filters, "SKIPS_PATH", None)
    from app.strategies.volume_leaders import volume_leaders
    monkeypatch.setattr(volume_leaders, "cache_path", None)
    from app.strategies.hv_orb import hv_orb
    monkeypatch.setattr(hv_orb, "state_path", None)
    from app.brokers.hub import broker_hub
    monkeypatch.setattr(broker_hub.store, "apps_path", None)
    monkeypatch.setattr(broker_hub.store, "sessions_path", None)
    # tests never see your real broker logins or live-trading settings
    monkeypatch.setattr(broker_hub.store, "_sessions", {})
    monkeypatch.setattr(broker_hub.store, "_apps", {})
    from app.brokers.live import live_trader
    monkeypatch.setattr(live_trader, "log_path", None)
    monkeypatch.setattr(live_trader, "notify", None)
    from app.paper_trading.sizing import sizing
    monkeypatch.setattr(sizing, "path", None)
    monkeypatch.setattr(sizing, "mode", "AMOUNT")
    monkeypatch.setattr(sizing, "amount", 50000.0)
    monkeypatch.setattr(sizing, "lots", 1)
    from app.paper_trading.runner_settings import FIELDS, runner_settings
    monkeypatch.setattr(runner_settings, "path", None)
    defaults = type(settings).model_fields
    for name, *_ in FIELDS.values():
        monkeypatch.setattr(settings, name, defaults[name].default)
    import app.main as app_main
    monkeypatch.setitem(app_main._nse_session, "day", None)
    from app.paper_trading.skip_log import skip_log
    monkeypatch.setattr(skip_log, "path", None)
    monkeypatch.setattr(skip_log, "rows", {})
    from app.api.v1.paper_trading import mcx_ce_engine, mcx_ce_settings
    monkeypatch.setattr(mcx_ce_engine, "open_path", None)
    monkeypatch.setattr(mcx_ce_engine.history, "path", None)
    monkeypatch.setattr(mcx_ce_settings, "path", None)
    from app.api.v1.paper_trading import mcx_rb_engine, mcx_rb_settings
    monkeypatch.setattr(mcx_rb_engine, "open_path", None)
    monkeypatch.setattr(mcx_rb_engine.history, "path", None)
    monkeypatch.setattr(mcx_rb_settings, "path", None)
    from app.api.v1.paper_trading import nifty_bk_engine, nifty_bk_settings
    from app.strategies.nifty_break import nifty_break
    monkeypatch.setattr(nifty_bk_engine, "open_path", None)
    monkeypatch.setattr(nifty_bk_engine.history, "path", None)
    monkeypatch.setattr(nifty_bk_settings, "path", None)
    monkeypatch.setattr(nifty_break, "log_path", None)
    from app.api.v1.paper_trading import hv_engine, manual_engine, mcx_xo_engine, nifty_xo_engine, skip_rev_engine
    for e in (hv_engine, skip_rev_engine, nifty_xo_engine, mcx_xo_engine, manual_engine):
        monkeypatch.setattr(e, "open_path", None)
        monkeypatch.setattr(e.history, "path", None)
    from app.api.v1.paper_trading import cap_test
    monkeypatch.setattr(cap_test, "folder", None)
    monkeypatch.setattr(cap_test, "signals", [])
    for v in cap_test.versions:
        monkeypatch.setattr(v.engine, "open_path", None)
        monkeypatch.setattr(v.engine.history, "path", None)
        monkeypatch.setattr(v.engine, "closed_trades", [])
        monkeypatch.setattr(v.engine, "positions", {})
        monkeypatch.setattr(v.engine, "current_balance", cap_test.capital)
        monkeypatch.setattr(v.engine.risk_manager, "_active_symbols", set())
    from app.strategies.skip_reverse import skip_reverse
    monkeypatch.setattr(skip_reverse, "path", None)
    monkeypatch.setattr(skip_reverse, "queue", [])
    from app.paper_trading.arjun_calls import arjun_calls
    from app.paper_trading.bib_calls import bib_calls
    for calls in (arjun_calls, bib_calls):
        monkeypatch.setattr(calls, "path", None)
        monkeypatch.setattr(calls, "messages", [])
        monkeypatch.setattr(calls.prices, "folder", None)
    yield
