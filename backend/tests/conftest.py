"""Keep tests away from the real paper account files (trade history and carried positions)."""

import pytest


@pytest.fixture(autouse=True)
def _no_real_account_files(monkeypatch):
    from app.api.v1.paper_trading import paper_engine
    monkeypatch.setattr(paper_engine, "open_path", None)
    monkeypatch.setattr(paper_engine.history, "path", None)
    yield
