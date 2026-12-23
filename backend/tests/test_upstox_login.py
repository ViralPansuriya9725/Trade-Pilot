import asyncio
import httpx
from app.providers.upstox import authentication as auth


def login(monkeypatch, outcomes):
    """Runs one login where each connection attempt raises or returns the next outcome."""
    calls, saved = [], []

    class Client:
        def __init__(self, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, *a, **kw):
            calls.append(1)
            out = outcomes[len(calls) - 1]
            if isinstance(out, Exception):
                raise out
            return out
    monkeypatch.setattr(auth.httpx, "AsyncClient", Client)
    monkeypatch.setattr(auth, "LOGIN_RETRY_SECONDS", 0)
    monkeypatch.setattr(auth.session_store, "save", lambda token, user=None: saved.append(token))
    a = auth.UpstoxAuthenticator()
    a.client_id, a.client_secret = "test-id", "test-value"
    return asyncio.run(a.exchange_code_for_token("test-code")), len(calls), saved


OK = httpx.Response(200, json={"access_token": "test-session", "user_name": "Test"})


def test_login_retries_when_the_internet_stalls(monkeypatch):
    result, calls, saved = login(monkeypatch, [httpx.ConnectTimeout(""), httpx.ConnectError("dns"), OK])
    assert result["success"] and calls == 3 and saved == ["test-session"]


def test_login_without_internet_gives_a_message_not_a_crash(monkeypatch):
    result, calls, saved = login(monkeypatch, [httpx.ConnectTimeout("")] * auth.LOGIN_TRIES)
    assert not result["success"] and "No internet" in result["error"] and calls == auth.LOGIN_TRIES and not saved


def test_login_code_is_never_sent_twice(monkeypatch):
    result, calls, saved = login(monkeypatch, [httpx.ReadTimeout("")])
    assert not result["success"] and calls == 1 and not saved
