import asyncio
import hashlib
import json
from datetime import datetime, timedelta

import httpx
import pytest

import app.brokers.angel as angel_mod
import app.brokers.dhan as dhan_mod
import app.brokers.fyers as fyers_mod
import app.brokers.zerodha as zerodha_mod
from app.brokers.base import IST
from app.brokers.hub import BrokerHub
from app.brokers.store import BrokerStore, next_boundary

REAL_CLIENT = httpx.AsyncClient


def mock(monkeypatch, module, handler):
    seen = []

    def wrapped(request):
        seen.append(request)
        return handler(request)

    monkeypatch.setattr(module.httpx, "AsyncClient",
                        lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(wrapped), **kw))
    return seen


def hub(tmp_path):
    return BrokerHub(BrokerStore(tmp_path / "apps.json", tmp_path / "sessions.json"))


def run(coro):
    return asyncio.run(coro)


def test_store_keeps_secrets_private_and_expires_sessions(tmp_path):
    st = BrokerStore(tmp_path / "apps.json", tmp_path / "sessions.json")
    st.save_app("zerodha", {"api_key": "k", "api_secret": "s"})
    assert (tmp_path / "apps.json").stat().st_mode & 0o777 == 0o600
    st.save_session("zerodha", "tok", datetime.now(IST) + timedelta(hours=1))
    assert st.session("zerodha")["access_token"] == "tok"
    st.save_session("zerodha", "old", datetime.now(IST) - timedelta(minutes=1))
    assert st.session("zerodha") is None
    assert next_boundary(IST.localize(datetime(2026, 11, 23, 10, 0)), 6) == IST.localize(datetime(2026, 11, 24, 6, 0))


def test_zerodha_login_and_quotes(tmp_path, monkeypatch):
    h = hub(tmp_path)
    z = h.get("zerodha")
    h.store.save_app("zerodha", {"api_key": "KEY", "api_secret": "SECRET"})
    assert "api_key=KEY" in z.login_url()

    def handler(req):
        if req.url.path == "/session/token":
            form = dict(x.split("=") for x in req.content.decode().split("&"))
            assert form["checksum"] == hashlib.sha256(b"KEYreqtokSECRET").hexdigest()
            return httpx.Response(200, json={"data": {"access_token": "AT", "user_name": "Asha", "user_id": "AB1"}})
        assert req.headers["Authorization"] == "token KEY:AT"
        return httpx.Response(200, json={"data": {
            "NSE:RELIANCE": {"last_price": 1400.0, "volume": 1000, "average_price": 1395.0,
                             "ohlc": {"open": 1390, "high": 1405, "low": 1385, "close": 1380}},
            "NSE:NIFTY 50": {"last_price": 26000.0, "ohlc": {"open": 25900, "high": 26050, "low": 25880, "close": 25950}}}})
    mock(monkeypatch, zerodha_mod, handler)
    run(z.complete_login({"request_token": "reqtok", "status": "success"}))
    assert z.connected and z.session()["user_name"] == "Asha"
    q = run(z.quotes(["RELIANCE", "NIFTY"]))
    assert q["RELIANCE"].ltp == 1400.0 and q["RELIANCE"].change_pct == round((1400 / 1380 - 1) * 100, 2)
    assert q["NIFTY"].close == 25950


def test_expired_session_is_dropped(tmp_path, monkeypatch):
    h = hub(tmp_path)
    z = h.get("zerodha")
    h.store.save_app("zerodha", {"api_key": "KEY", "api_secret": "S"})
    h.store.save_session("zerodha", "AT", datetime.now(IST) + timedelta(hours=1))
    mock(monkeypatch, zerodha_mod, lambda req: httpx.Response(403, json={"message": "Token expired"}))
    assert run(z.quotes(["RELIANCE"])) == {}
    assert not z.connected and "expired" in z.last_error


def test_fyers_login_and_quotes(tmp_path, monkeypatch):
    h = hub(tmp_path)
    f = h.get("fyers")
    h.store.save_app("fyers", {"app_id": "APP-100", "secret_key": "SEC"})
    assert "client_id=APP-100" in f.login_url() and "fyers%2Fcallback" in f.login_url()

    def handler(req):
        if req.url.path.endswith("validate-authcode"):
            body = json.loads(req.content)
            assert body["appIdHash"] == hashlib.sha256(b"APP-100:SEC").hexdigest() and body["code"] == "AC"
            return httpx.Response(200, json={"s": "ok", "access_token": "FT"})
        if req.url.path.endswith("profile"):
            return httpx.Response(200, json={"s": "ok", "data": {"name": "Ravi", "fy_id": "XR1"}})
        assert req.headers["Authorization"] == "APP-100:FT"
        assert req.url.params["symbols"] == "NSE:SBIN-EQ,NSE:NIFTY50-INDEX"
        return httpx.Response(200, json={"s": "ok", "d": [
            {"n": "NSE:SBIN-EQ", "s": "ok", "v": {"lp": 800.0, "prev_close_price": 790.0, "open_price": 792,
                                                  "high_price": 805, "low_price": 788, "volume": 5, "chp": 1.27}},
            {"n": "NSE:NIFTY50-INDEX", "s": "ok", "v": {"lp": 26000.0, "prev_close_price": 25950.0}}]})
    mock(monkeypatch, fyers_mod, handler)
    run(f.complete_login({"auth_code": "AC", "s": "ok"}))
    assert f.session()["user_name"] == "Ravi"
    q = run(f.quotes(["SBIN", "NIFTY"]))
    assert q["SBIN"].change_pct == 1.27 and q["NIFTY"].ltp == 26000.0


def test_dhan_token_login_and_quotes(tmp_path, monkeypatch):
    h = hub(tmp_path)
    d = h.get("dhan")
    h.store.save_app("dhan", {"client_id": "110"})
    csv = ("SEM_EXM_EXCH_ID,SEM_SEGMENT,SEM_SMST_SECURITY_ID,SEM_TRADING_SYMBOL,SEM_SERIES\n"
           "NSE,E,1333,HDFCBANK,EQ\nBSE,E,500180,HDFCBANK,A\n")

    def handler(req):
        if req.url.host == "images.dhan.co":
            return httpx.Response(200, text=csv)
        assert req.headers["access-token"] == "DT" and req.headers["client-id"] == "110"
        if req.url.path.endswith("profile"):
            return httpx.Response(200, json={"dhanClientId": "110"})
        assert json.loads(req.content) == {"NSE_EQ": [1333], "IDX_I": [13]}
        return httpx.Response(200, json={"status": "success", "data": {
            "NSE_EQ": {"1333": {"last_price": 850.0, "volume": 9, "ohlc": {"open": 845, "close": 840, "high": 852, "low": 844}}},
            "IDX_I": {"13": {"last_price": 26000.0, "ohlc": {"close": 25950}}}}})
    mock(monkeypatch, dhan_mod, handler)
    run(d.complete_login({"access_token": "DT"}))
    q = run(d.quotes(["HDFCBANK", "NIFTY", "UNKNOWN"]))
    assert q["HDFCBANK"].ltp == 850.0 and q["NIFTY"].ltp == 26000.0 and "UNKNOWN" not in q


def test_angel_login_never_stores_mpin_or_totp(tmp_path, monkeypatch):
    h = hub(tmp_path)
    a = h.get("angel")
    h.store.save_app("angel", {"api_key": "AK", "client_code": "C1"})

    def handler(req):
        if req.url.path.endswith("loginByPassword"):
            assert json.loads(req.content) == {"clientcode": "C1", "password": "1234", "totp": "654321"}
            return httpx.Response(200, json={"status": True, "data": {"jwtToken": "Bearer JWT"}})
        if req.url.host == "margincalculator.angelone.in":          # public file, no login header
            return httpx.Response(200, json=[{"token": "3045", "symbol": "SBIN-EQ", "exch_seg": "NSE"}])
        assert req.headers["Authorization"] == "Bearer JWT" and req.headers["X-PrivateKey"] == "AK"
        if req.url.path.endswith("getProfile"):
            return httpx.Response(200, json={"status": True, "data": {"name": "Meera", "clientcode": "C1"}})
        return httpx.Response(200, json={"status": True, "data": {"fetched": [
            {"symbolToken": "3045", "ltp": 801.0, "close": 790.0, "tradeVolume": 7, "percentChange": 1.39}]}})
    mock(monkeypatch, angel_mod, handler)
    run(a.complete_login({"mpin": "1234", "totp": "654321"}))
    saved = (tmp_path / "sessions.json").read_text() + (tmp_path / "apps.json").read_text()
    assert "1234" not in saved and "654321" not in saved and "JWT" in saved
    assert run(a.quotes(["SBIN"]))["SBIN"].change_pct == 1.39


def test_price_source_choice(tmp_path):
    h = hub(tmp_path)
    assert h.quote_broker(upstox_live=False) is None                  # nothing connected
    h.store.save_session("dhan", "DT", datetime.now(IST) + timedelta(hours=1))
    assert h.quote_broker(upstox_live=True) is None                   # auto: Upstox while its feed is live
    assert h.quote_broker(upstox_live=False).id == "dhan"             # auto: fall back to a connected broker
    h.set_source("upstox")
    assert h.quote_broker(upstox_live=False) is None
    h.set_source("dhan")
    assert h.quote_broker(upstox_live=True).id == "dhan"
    h.set_source("zerodha")                                           # chosen but not logged in -> Upstox
    assert h.quote_broker(upstox_live=True) is None
    with pytest.raises(ValueError):
        h.set_source("nope")


def test_upstox_second_account_login(tmp_path, monkeypatch):
    import app.brokers.upstox2 as up2
    h = hub(tmp_path)
    u = h.get("upstox2")
    h.store.save_app("upstox2", {"api_key": "K2", "api_secret": "S2"})
    assert "client_id=K2" in u.login_url() and "upstox2%2Fcallback" in u.login_url()

    def handler(req):
        assert req.url.path.endswith("/login/authorization/token")
        form = dict(x.split("=") for x in req.content.decode().split("&"))
        assert form["client_id"] == "K2" and form["client_secret"] == "S2" and form["code"] == "C"
        return httpx.Response(200, json={"access_token": "T2", "user_name": "Second", "user_id": "XY9"})
    mock(monkeypatch, up2, handler)
    run(u.complete_login({"code": "C"}))
    s = u.session()
    assert s["access_token"] == "T2" and s["user_id"] == "XY9"
    exp = datetime.fromisoformat(s["expires_at"])
    assert (exp.hour, exp.minute) == (3, 30)


def test_upstox_second_account_login_error_shows_upstox_reason(tmp_path, monkeypatch):
    import app.brokers.upstox2 as up2
    from app.brokers.base import BrokerError
    h = hub(tmp_path)
    h.store.save_app("upstox2", {"api_key": "K2", "api_secret": "S2"})
    mock(monkeypatch, up2, lambda req: httpx.Response(401, json={"status": "error", "errors": [
        {"errorCode": "UDAPI100016", "message": "Invalid Credentials"}]}))
    with pytest.raises(BrokerError, match="Invalid Credentials.*UDAPI100016"):
        run(h.get("upstox2").complete_login({"code": "C"}))


def test_rename_broker_and_reset(tmp_path):
    h = hub(tmp_path)
    assert h.display_name("upstox2") == "Upstox (2nd account)" and h.display_name("upstox") == "Upstox"
    assert h.rename("upstox2", "  Dad's   Upstox ") == "Dad's Upstox"
    assert h.rename("upstox", "Main") == "Main"
    assert [b["name"] for b in h.status(False)["brokers"] if b["id"] == "upstox2"] == ["Dad's Upstox"]
    assert BrokerStore(tmp_path / "apps.json", tmp_path / "sessions.json").setting("broker_names")["upstox2"] == "Dad's Upstox"
    assert h.rename("upstox2", "") == "Upstox (2nd account)"            # empty -> default again
    with pytest.raises(ValueError):
        h.rename("nope", "x")
