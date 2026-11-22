from datetime import datetime

import pytz

import app.news.feed as feed_mod
from app.news.feed import NewsFeed, SymbolTagger, parse_block_csv, parse_feed

IST = pytz.timezone("Asia/Kolkata")
UNIVERSE = [("HDFCBANK", "HDFC BANK LTD"), ("TITAN", "TITAN COMPANY LIMITED"), ("FEDERALBNK", "FEDERAL BANK LTD"),
            ("ADANIENT", "ADANI ENTERPRISES LIMITED"), ("ADANIENSOL", "ADANI ENERGY SOLUTIONS LIMITED"),
            ("ITC", "ITC LTD"), ("RELIANCE", "RELIANCE INDUSTRIES LTD"), ("TITAN", "TITAN COMPANY LIMITED")]
NSE = ("nse", "NSE", "EXCHANGE", "u", 20)
ET = ("et", "ET Markets", "NEWS", "u", 60)


def rss(*items):
    body = "".join(f"<item><title><![CDATA[{t}]]></title><description><![CDATA[{d}]]></description>"
                   f"<link>{l}</link><pubDate>{p}</pubDate></item>" for t, d, l, p in items)
    return f"<?xml version='1.0'?><rss><channel><title>x</title>{body}</channel></rss>"


def test_tagger_matches_names_aliases_and_tickers_without_false_hits():
    t = SymbolTagger(UNIVERSE)
    assert t.tag("HDFC Bank shares rise after results") == ["HDFCBANK"]
    assert t.tag("Titan Q2 profit jumps") == ["TITAN"]                  # short name, single company
    assert t.tag("Fed rate-hike fears hit markets") == []                 # 'federal' alone is not Federal Bank
    assert t.tag("Adani Energy to supply 2,500 MW") == ["ADANIENSOL"]     # not Adani Enterprises
    assert t.tag("Adani group stocks fall") == []                         # 'adani' alone is ambiguous
    assert t.tag("ITC extends packaging") == ["ITC"]
    assert t.tag("RIL and HDFC Bank lead Nifty") == ["HDFCBANK", "RELIANCE"]


def test_nse_filing_gets_symbol_headline_and_flags():
    t = SymbolTagger(UNIVERSE)
    xml = rss(
        ("Adani Energy Solutions Limited",
         "Adani Energy Solutions Limited has informed the Exchange about acquiring 100% Equity Shares of X |SUBJECT: General Updates",
         "https://nsearchives.nseindia.com/corporate/ADANITRANS_22112026143840_x.pdf", "22-Nov-2026 14:39:18"),
        ("HDFC Bank Limited", "HDFC Bank Limited has informed the Exchange about Copy of Newspaper Publication |SUBJECT: Copy of Newspaper Publication",
         "https://nsearchives.nseindia.com/corporate/HDFCBANK_1_x.pdf", "22-Nov-2026 10:00:00"),
    )
    a, b = parse_feed(xml, NSE, t)
    assert a["symbols"] == ["ADANIENSOL"]          # matched by company name, not the old symbol in the link
    assert a["title"].startswith("Adani Energy Solutions Limited: Acquiring")
    assert a["important"] and not a["routine"]
    assert a["published"] == IST.localize(datetime(2026, 11, 22, 14, 39, 18)).isoformat()
    assert b["symbols"] == ["HDFCBANK"] and b["routine"] and not b["important"]


def test_feed_dedupes_and_filters():
    t = SymbolTagger(UNIVERSE)
    xml = rss(("Titan shares hit record", "d", "https://x/1", "Sun, 22 Nov 2026 12:03:45 +0530"),
              ("Gold prices fall", "d", "https://x/2", "Sun, 22 Nov 2026 13:03:45 +0530"))
    f = NewsFeed(sources=[])
    assert len(f.add(parse_feed(xml, ET, t))) == 2
    assert f.add(parse_feed(xml, ET, t)) == []                  # same items again: nothing new
    assert [r["title"] for r in f.latest()] == ["Gold prices fall", "Titan shares hit record"]   # newest first
    assert [r["title"] for r in f.latest(symbols={"TITAN"})] == ["Titan shares hit record"]
    assert f.latest(kind="EXCHANGE") == []


def test_bad_xml_is_ignored():
    assert parse_feed("<html>blocked</html", ET, SymbolTagger(UNIVERSE)) == []


BLOCK = ("nse_block", "NSE Block Deals", "BLOCK", "u", 60)
CSV = """Date,Symbol,Security Name,Client Name,Buy/Sell,Quantity Traded,Trade Price / Wght. Avg. Price
23-NOV-2026,HDFCBANK,HDFC Bank Limited,ABC FUND,BUY,1250000,850.50
20-NOV-2026,INDGN,Indegene Limited,RAJESH BHASKARAN NAIR,SELL,380750,657.00
"""


def test_block_csv_rows_become_alert_items():
    now = IST.localize(datetime(2026, 11, 23, 14, 12))
    a, b = parse_block_csv(CSV, BLOCK, now)
    assert a["kind"] == "BLOCK" and a["block_deal"] and a["important"] and a["symbols"] == ["HDFCBANK"]
    assert a["title"] == "HDFCBANK block deal: ABC FUND bought 12.50 L shares @ ₹850.50 (₹106.3 Cr)"
    assert a["deal"]["value_cr"] == 106.31 and a["time_known"] and a["published"] == now.isoformat()
    assert b["deal"]["side"] == "SELL" and not b["time_known"]          # older day: time not known
    assert parse_block_csv("<html>blocked</html>", BLOCK, now) == []


def test_block_deal_headline_is_flagged():
    xml = rss(("Indegene shares fall 4% as 2.1% equity changes hands in block deal", "d", "https://x/9",
               "Mon, 23 Nov 2026 09:20:00 +0530"),
              ("Gold prices fall", "d", "https://x/2", "Mon, 23 Nov 2026 09:21:00 +0530"))
    a, b = parse_feed(xml, ET, SymbolTagger(UNIVERSE))
    assert a["block_deal"] and a["important"] and not b["block_deal"]


def test_desktop_alert_only_for_new_deals_after_first_fetch(monkeypatch):
    sent = []
    monkeypatch.setattr(feed_mod, "_desktop_notify", lambda title, body: sent.append((title, body)))
    f = NewsFeed(sources=[])
    now = IST.localize(datetime(2026, 11, 23, 14, 12))
    first = f.add(parse_block_csv(CSV, BLOCK, now))
    assert len(first) == 2 and f.latest(kind="BLOCK") != []
    f._alert_block_deals(f.add(parse_block_csv(CSV, BLOCK, now)))      # same file again: nothing new, no alert
    assert sent == []
    more = CSV + "23-NOV-2026,ITC,ITC Limited,XYZ LLP,SELL,5000000,410.00\n"
    f._alert_block_deals(f.add(parse_block_csv(more, BLOCK, now)))
    assert sent == [("TradePilot: Block deal · ITC", "ITC block deal: XYZ LLP sold 50.00 L shares @ ₹410.00 (₹205.0 Cr)")]
