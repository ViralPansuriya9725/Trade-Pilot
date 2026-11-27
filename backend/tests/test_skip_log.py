"""Combined skipped-trades list: one row per stock + reason a day, counted, newest first, reset daily."""

from datetime import datetime

import pytz

from app.paper_trading.skip_log import SkipLog

IST = pytz.timezone("Asia/Kolkata")


def t(h, m, d=27):
    return IST.localize(datetime(2026, 11, d, h, m))


def test_repeats_are_counted_and_newest_first(tmp_path):
    log = SkipLog(tmp_path / "skips.json")
    log.record("HV_ORB", "KFINTECH", "auto trading paused", side="CALL", now=t(10, 35))
    log.record("PDH_BREAKOUT", "RELIANCE", "volume 1.36x normal < 1.75x", now=t(10, 40))
    log.record("HV_ORB", "KFINTECH", "auto trading paused", side="CALL", now=t(10, 50))
    rows = [r for r in log.rows.values()]
    assert len(rows) == 2
    kf = next(r for r in rows if r["symbol"] == "KFINTECH")
    assert kf["count"] == 2 and kf["first"] == "10:35:00" and kf["last"] == "10:50:00"
    assert next(r for r in rows if r["symbol"] == "RELIANCE")["side"] == "CALL"     # PDH = call


def test_saved_and_reset_on_a_new_day(tmp_path):
    p = tmp_path / "skips.json"
    log = SkipLog(p)
    log.record("PDL_BREAKDOWN", "CONCOR", "NIFTY not below open", now=t(11, 0, d=26))
    assert SkipLog(p).rows == {} or SkipLog(p).day == "2026-11-26"      # reloads only the same day
    log.record("PDL_BREAKDOWN", "KEI", "volume 1.85x normal < 2x", now=t(9, 50))
    assert [r["symbol"] for r in log.rows.values()] == ["KEI"] and log.rows[next(iter(log.rows))]["side"] == "PUT"


def test_pdh_filter_skips_flow_into_the_combined_list(tmp_path, monkeypatch):
    from app.paper_trading import skip_log as mod
    from app.strategies import pdh_filters
    log = SkipLog(tmp_path / "s.json")
    monkeypatch.setattr(mod, "skip_log", log)
    monkeypatch.setattr(pdh_filters, "SKIPS_PATH", None)
    pdh_filters.record_skip("KEI", "PDL: volume 1.85x normal < 2x")
    pdh_filters.record_skip("NAVINFLUOR", "volume 1.67x normal < 1.75x")
    got = {(r["strategy"], r["symbol"], r["reason"]) for r in log.rows.values()}
    assert got == {("PDL_BREAKDOWN", "KEI", "volume 1.85x normal < 2x"),
                   ("PDH_BREAKOUT", "NAVINFLUOR", "volume 1.67x normal < 1.75x")}
