"""Keep tests away from the real paper account files (trade history and carried positions)."""

import pytest


@pytest.fixture(autouse=True)
def _no_real_account_files(monkeypatch):
    from app.api.v1.paper_trading import paper_engine
    monkeypatch.setattr(paper_engine, "open_path", None)
    monkeypatch.setattr(paper_engine.history, "path", None)
    from app.main import pdh_detector
    monkeypatch.setattr(pdh_detector, "state_path", None)
    from app.main import crude_state
    monkeypatch.setattr(crude_state, "path", None)
    monkeypatch.setattr(crude_state, "data", {"traded_day": None, "status": "", "contract": None})
    from app.paper_trading.sizing import sizing
    monkeypatch.setattr(sizing, "path", None)
    monkeypatch.setattr(sizing, "mode", "AMOUNT")
    monkeypatch.setattr(sizing, "amount", 50000.0)
    monkeypatch.setattr(sizing, "lots", 1)
    yield
