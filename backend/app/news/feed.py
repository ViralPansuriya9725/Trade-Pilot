"""
Live market news for the dashboard (display only, never trades).

Sources (public RSS, polled politely):
  - NSE corporate announcements: the exchange's own RSS of company filings, the same filings
    terminal software shows. The NSE symbol is in each filing's link.
  - Economic Times (stocks), Business Standard (markets, companies), Livemint (markets).

Each item is tagged with the F&O stocks it mentions, so the dashboard can flag news on stocks
you hold or that are on the high-volume list.
"""

import asyncio
import csv
import io
import sys
import hashlib
import html
import logging
import re
import xml.etree.ElementTree as ET
from datetime import datetime, time
from email.utils import parsedate_to_datetime
from typing import Dict, Iterable, List, Optional, Tuple

import httpx
import pytz

IST = pytz.timezone("Asia/Kolkata")
logger = logging.getLogger("tradepilot")

USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

# (id, label, kind, url, poll seconds)
SOURCES: List[Tuple[str, str, str, str, int]] = [
    ("nse", "NSE", "EXCHANGE", "https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml", 20),
    ("nse_results", "NSE", "EXCHANGE", "https://nsearchives.nseindia.com/content/RSS/Financial_Results.xml", 60),
    ("et", "ET Markets", "NEWS", "https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms", 60),
    ("bs_markets", "Business Standard", "NEWS", "https://www.business-standard.com/rss/markets-106.rss", 60),
    ("bs_companies", "Business Standard", "NEWS", "https://www.business-standard.com/rss/companies-101.rss", 90),
    ("mint", "Livemint", "NEWS", "https://www.livemint.com/rss/markets", 90),
    ("nse_block", "NSE Block Deals", "BLOCK", "https://nsearchives.nseindia.com/content/equities/block.csv", 60),
]
OFF_HOURS_SECONDS = 900          # block-deal file outside 08:40-18:45 on weekdays: every 15 min

# Headlines about a block deal (often the first public word of one)
BLOCK_DEAL = re.compile(r"block deals?|equity changes? hands|shares? change hands|stake sale via block|"
                        r"block trade", re.I)
BLOCKED_BACKOFF_SECONDS = 300    # after a 403/429 leave that source alone for 5 minutes
MAX_ITEMS = 400

# Filings worth flagging (price-moving) vs routine paperwork
IMPORTANT = re.compile(
    r"result|order|contract|acqui|merger|amalgamat|demerger|dividend|bonus|split|buy ?back|"
    r"fund rais|preferential|qip|rights issue|allot.*warrant|credit rating|rating|resign|appoint.*(md|ceo|cfo)|"
    r"fraud|default|insolvency|nclt|sebi|penalty|raid|search|survey|fire|strike|shutdown|plant|capacity|"
    r"launch|approval|usfda|fda|licen|stake|joint venture|partnership|mou|guidance|monthly sales|"
    r"production|business update|outcome of board|bidder|\bl1\b|\bwins?\b|\bwon\b|bagg|"
    r"price (increase|hike|revision|cut)", re.I)
ROUTINE = re.compile(
    r"newspaper|trading window|loss of share|duplicate share|certificate under reg|regulation 74|"
    r"esop|esos|investor meet|analyst.*meet|schedule of|intimation of.*meet|closure of trading|"
    r"transcript|audio recording|record date|change in.*address|compliance certificate|"
    r"general updates?$|copy of|declaration of nav|\bnav\b|net asset value|mutual fund|etf\b", re.I)

_GENERIC_WORDS = {"limited", "ltd", "the", "india", "of", "and", "&", "co", "company", "corporation",
                  "industries", "enterprises", "bank", "finance", "financial", "services", "holdings",
                  "international", "global", "power", "energy", "national"}
# "Titan Company" may be written just "Titan"; "Federal Bank" must not match plain "federal"
_SHORT_NAME_TAILS = {"limited", "ltd", "company", "enterprises", "technologies", "laboratories",
                     "pharmaceuticals"}
_COMMON_SYMBOLS = {"LT", "IT", "PI", "MRF", "IDEA", "BEL", "GAIL", "OIL", "NHPC", "SAIL", "PEL", "ABB",
                   "DLF", "HAL", "BSE", "CDSL", "IEX", "MCX", "UPL", "INDIGO", "TITAN", "TRENT"}
ALIASES = {
    "RELIANCE": ["reliance industries", "ril"], "SBIN": ["sbi", "state bank"], "INFY": ["infosys"],
    "BHARTIARTL": ["airtel", "bharti"], "HINDUNILVR": ["hul", "hindustan unilever"], "LT": ["l&t", "larsen"],
    "M&M": ["m&m", "mahindra"], "TMPV": ["tata motors"], "BAJFINANCE": ["bajaj finance"],
    "ICICIBANK": ["icici bank"], "HDFCBANK": ["hdfc bank"], "KOTAKBANK": ["kotak"], "AXISBANK": ["axis bank"],
    "MARUTI": ["maruti"], "SUNPHARMA": ["sun pharma"], "TITAN": ["titan"], "INDIGO": ["indigo", "interglobe"],
    "ADANIENT": ["adani enterprises"], "ADANIPORTS": ["adani ports"], "ADANIENSOL": ["adani energy solutions", "adani energy"],
    "ADANIGREEN": ["adani green"], "ONGC": ["ongc"], "NTPC": ["ntpc"], "ITC": ["itc"], "TCS": ["tcs"],
    "HCLTECH": ["hcl tech", "hcltech"], "WIPRO": ["wipro"], "TECHM": ["tech mahindra"],
    "ULTRACEMCO": ["ultratech"], "ASIANPAINT": ["asian paints"], "COALINDIA": ["coal india"],
    "BAJAJ-AUTO": ["bajaj auto"], "EICHERMOT": ["eicher", "royal enfield"], "HEROMOTOCO": ["hero motocorp"],
    "DRREDDY": ["dr reddy"], "JSWSTEEL": ["jsw steel"], "TATASTEEL": ["tata steel"], "HINDALCO": ["hindalco"],
    "ZOMATO": ["zomato", "eternal"], "ETERNAL": ["zomato", "eternal"], "PAYTM": ["paytm"], "NYKAA": ["nykaa"],
}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9& ]", " ", text.lower())).strip()


def _strip_suffix(name: str) -> str:
    words = _norm(name).split()
    while words and words[-1] in ("limited", "ltd", "the"):
        words.pop()
    return " ".join(words)


class SymbolTagger:
    """Finds which universe stocks a headline mentions."""

    def __init__(self, universe: Iterable[Tuple[str, str]] = ()):
        self.set_universe(universe)

    def set_universe(self, universe: Iterable[Tuple[str, str]]) -> None:
        phrases: Dict[str, str] = {}
        symbols = set()
        universe = list({sym.upper(): name for sym, name in universe}.items())   # one row per stock
        first_words: Dict[str, int] = {}
        for _, name in universe:
            w = _strip_suffix(name or "").split()
            if w:
                first_words[w[0]] = first_words.get(w[0], 0) + 1
        for sym, name in universe:
            sym = sym.upper()
            symbols.add(sym)
            full = _strip_suffix(name or "")
            if full and len(full) >= 4:
                phrases[full] = sym
            # "Titan Company" -> "titan"; skip when the first word alone is too generic or short
            words = full.split()
            if len(words) >= 2 and words[0] not in _GENERIC_WORDS and len(words[0]) >= 5 \
                    and first_words.get(words[0], 0) == 1 \
                    and all(w in _SHORT_NAME_TAILS for w in words[1:]):
                phrases.setdefault(words[0], sym)
        for sym, names in ALIASES.items():
            if sym in symbols:
                for n in names:
                    phrases.setdefault(_norm(n), sym)
        self.symbols = symbols
        # longest phrases first so "tata steel" beats "tata"
        self._phrases = sorted(phrases.items(), key=lambda kv: -len(kv[0]))
        self._name_to_symbol = {k: v for k, v in phrases.items()}

    def by_company(self, company: str) -> Optional[str]:
        return self._name_to_symbol.get(_strip_suffix(company))

    def tag(self, text: str) -> List[str]:
        if not self.symbols:
            return []
        hay = f" {_norm(text)} "
        found: List[str] = []
        for phrase, sym in self._phrases:
            if sym not in found and f" {phrase} " in hay:
                found.append(sym)
                hay = hay.replace(f" {phrase} ", " | ")
        # bare tickers written in capitals, e.g. "ITC", "TCS", "HDFCBANK"
        for tok in re.findall(r"\b[A-Z][A-Z0-9&-]{2,}\b", text):
            if tok in self.symbols and tok not in found and tok not in _COMMON_SYMBOLS:
                found.append(tok)
        return found[:4]


def _block_hours(now: datetime) -> bool:
    """Weekdays 08:40-18:45 IST: block windows (08:45, 14:05) through NSE's evening file update."""
    return now.weekday() < 5 and time(8, 40) <= now.time() <= time(18, 45)


def _text(el: Optional[ET.Element]) -> str:
    return (el.text or "").strip() if el is not None else ""


def _clean(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", html.unescape(html.unescape(raw or "")))   # feeds sometimes double-escape
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def _parse_time(raw: str) -> Optional[datetime]:
    raw = (raw or "").strip()
    if not raw:
        return None
    for fmt in ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M"):
        try:
            return IST.localize(datetime.strptime(raw, fmt))
        except ValueError:
            pass
    try:
        dt = parsedate_to_datetime(raw)
        return (dt if dt.tzinfo else IST.localize(dt)).astimezone(IST)
    except (TypeError, ValueError):
        return None


def parse_feed(xml_text: str, source: Tuple[str, str, str, str, int], tagger: SymbolTagger,
               now: Optional[datetime] = None) -> List[dict]:
    src_id, label, kind, _, _ = source
    now = now or datetime.now(IST)
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    out = []
    for it in root.iter("item"):
        title = _clean(_text(it.find("title")))
        desc = _clean(_text(it.find("description")))
        link = _text(it.find("link"))
        if not title:
            continue
        published = _parse_time(_text(it.find("pubDate"))) or now
        subject = ""
        symbols: List[str] = []
        if kind == "EXCHANGE":
            company = title
            m = re.search(r"SUBJECT:\s*(.+)$", desc)
            subject = m.group(1).strip() if m else ""
            body = desc.split("|SUBJECT:")[0].strip()
            body = re.sub(rf"^{re.escape(company)}\s+has informed the Exchange (about|regarding|that)\s*", "",
                          body, flags=re.I)
            sym = tagger.by_company(company)
            if not sym:
                m = re.search(r"/corporate/([A-Z0-9&-]+)_", link)
                sym = m.group(1) if m and m.group(1) in tagger.symbols else None
            symbols = [sym] if sym else []
            headline = f"{company}: {body[:1].upper() + body[1:]}" if body else company
            if src_id == "nse_results":
                subject = subject or "Financial Results"
                headline = f"{company}: Financial results ({desc.split('|')[0].replace('RELATING TO:', '').strip()})"
            routine = bool(ROUTINE.search(f"{subject} {body} {company}"))
            important = not routine and bool(IMPORTANT.search(body) or IMPORTANT.search(subject))
            if src_id == "nse_results":
                important = True
            summary = ""
        else:
            headline = title
            summary = desc[:280]
            symbols = tagger.tag(title)
            important = routine = False
            if BLOCK_DEAL.search(title) or BLOCK_DEAL.search(desc[:300]):
                important = True
        uid = hashlib.sha1(f"{src_id}|{link}|{title}".encode()).hexdigest()[:16]
        out.append({
            "id": uid, "source": label, "kind": kind, "title": headline[:300], "subject": subject[:120],
            "summary": summary, "link": link, "symbols": symbols, "important": important, "routine": routine,
            "block_deal": bool(BLOCK_DEAL.search(title) or (kind == "NEWS" and BLOCK_DEAL.search(desc[:300]))),
            "published": published.isoformat(),
        })
    return out


def _crore(value: float) -> str:
    return f"{value / 1e7:,.1f}"


def _shares(qty: int) -> str:
    if qty >= 1e7:
        return f"{qty / 1e7:.2f} Cr"
    if qty >= 1e5:
        return f"{qty / 1e5:.2f} L"
    return f"{qty:,}"


def parse_block_csv(text: str, source: Tuple[str, str, str, str, int], now: Optional[datetime] = None) -> List[dict]:
    """NSE block.csv: Date,Symbol,Security Name,Client Name,Buy/Sell,Quantity Traded,Trade Price / Wght. Avg. Price"""
    src_id, label, kind, _, _ = source
    now = now or datetime.now(IST)
    out = []
    try:
        rows = list(csv.reader(io.StringIO(text.strip())))
    except csv.Error:
        return []
    if not rows or not rows[0] or not rows[0][0].strip().lower().startswith("date"):
        return []
    for r in rows[1:]:
        if len(r) < 7:
            continue
        day_s, sym, name, client, side, qty_s, price_s = (x.strip() for x in r[:7])
        try:
            day = datetime.strptime(day_s.title(), "%d-%b-%Y").date()
            qty = int(float(qty_s.replace(",", "")))
            price = float(price_s.replace(",", ""))
        except ValueError:
            continue
        value = qty * price
        side = side.upper()
        verb = "bought" if side == "BUY" else "sold"
        # time of the deal isn't in the file: today's rows get the time we first saw them
        published = now if day == now.date() else IST.localize(datetime.combine(day, time(0, 0)))
        uid = hashlib.sha1(f"{src_id}|{day_s}|{sym}|{client}|{side}|{qty}|{price}".encode()).hexdigest()[:16]
        out.append({
            "id": uid, "source": label, "kind": kind,
            "title": f"{sym} block deal: {client} {verb} {_shares(qty)} shares @ ₹{price:,.2f} (₹{_crore(value)} Cr)",
            "subject": name, "summary": "", "link": "https://www.nseindia.com/report-detail/display-bulk-and-block-deals",
            "symbols": [sym.upper()], "important": True, "routine": False, "block_deal": True,
            "published": published.isoformat(), "time_known": day == now.date(),
            "deal": {"symbol": sym.upper(), "client": client, "side": side, "quantity": qty, "price": price,
                     "value_cr": round(value / 1e7, 2), "date": day.isoformat()},
        })
    return out


def _desktop_notify(title: str, body: str) -> None:
    """macOS notification centre banner, so a block deal reaches you even with the browser closed."""
    if sys.platform != "darwin":
        return
    script = ['-e', 'on run argv', '-e',
              'display notification (item 1 of argv) with title (item 2 of argv) sound name "Glass"', '-e', 'end run']

    async def _run():
        try:
            proc = await asyncio.create_subprocess_exec("osascript", *script, body[:240], title[:80],
                                                        stdout=asyncio.subprocess.DEVNULL,
                                                        stderr=asyncio.subprocess.DEVNULL)
            await asyncio.wait_for(proc.wait(), timeout=10)
        except Exception as exc:
            logger.debug("Desktop notification failed: %s", exc)

    try:
        asyncio.get_running_loop().create_task(_run())
    except RuntimeError:
        pass


class NewsFeed:
    def __init__(self, sources=SOURCES):
        self.sources = list(sources)
        self.tagger = SymbolTagger()
        self._items: Dict[str, dict] = {}
        self._next_poll: Dict[str, float] = {}
        self._status: Dict[str, dict] = {}
        self._task: Optional[asyncio.Task] = None
        self._universe_loaded = 0.0
        self._primed: set = set()            # sources fetched once: their backlog never triggers alerts
        self.desktop_alerts = True

    # ---- data
    def add(self, items: Iterable[dict], seen_at: Optional[datetime] = None) -> List[dict]:
        """Store items; returns the ones not seen before."""
        seen_at = seen_at or datetime.now(IST)
        new: List[dict] = []
        for item in items:
            if item["id"] in self._items:
                old = self._items[item["id"]]
                if item["symbols"] and not old["symbols"]:
                    old["symbols"] = item["symbols"]
                continue
            item = dict(item, seen=seen_at.isoformat())
            self._items[item["id"]] = item
            new.append(item)
        if len(self._items) > MAX_ITEMS:
            keep = sorted(self._items.values(), key=lambda x: x["published"], reverse=True)[:MAX_ITEMS]
            self._items = {i["id"]: i for i in keep}
        return new

    def latest(self, limit: int = 100, kind: Optional[str] = None, symbols: Optional[set] = None,
               important_only: bool = False) -> List[dict]:
        rows = sorted(self._items.values(), key=lambda x: x["published"], reverse=True)
        if kind == "BLOCK":
            rows = [r for r in rows if r.get("block_deal")]
        elif kind:
            rows = [r for r in rows if r["kind"] == kind]
        if symbols is not None:
            rows = [r for r in rows if set(r["symbols"]) & symbols]
        if important_only:
            rows = [r for r in rows if r["important"]]
        return rows[:limit]

    def status(self) -> dict:
        return dict(self._status)

    # ---- polling
    async def _load_universe(self, provider) -> None:
        loop = asyncio.get_running_loop()
        if self.tagger.symbols and loop.time() - self._universe_loaded < 6 * 3600:
            return
        try:
            insts = []
            if hasattr(provider, "get_fno_universe"):
                insts = await provider.get_fno_universe() or []
            insts = list(insts) + list(await provider.get_instruments() or [])
            if insts:
                self.tagger.set_universe((i.symbol, i.name) for i in insts if i.segment != "INDEX")
                self._universe_loaded = loop.time()
                # tag items fetched before the universe arrived
                for it in self._items.values():
                    if not it["symbols"] and it["kind"] == "NEWS":
                        it["symbols"] = self.tagger.tag(it["title"])
        except Exception as exc:
            logger.debug("News: stock list not ready yet (%s)", exc)

    async def poll_once(self, client: httpx.AsyncClient) -> int:
        loop = asyncio.get_running_loop()
        total = 0
        for src in self.sources:
            src_id, label, kind, url, every = src
            if loop.time() < self._next_poll.get(src_id, 0):
                continue
            if kind == "BLOCK" and not _block_hours(datetime.now(IST)):
                every = OFF_HOURS_SECONDS
            self._next_poll[src_id] = loop.time() + every
            try:
                resp = await client.get(url)
                if resp.status_code in (403, 429):
                    self._next_poll[src_id] = loop.time() + BLOCKED_BACKOFF_SECONDS
                    self._status[src_id] = {"source": label, "ok": False, "error": f"HTTP {resp.status_code}"}
                    continue
                resp.raise_for_status()
                parsed = parse_block_csv(resp.text, src) if kind == "BLOCK" else parse_feed(resp.text, src, self.tagger)
                new = self.add(parsed)
                total += len(new)
                if src_id in self._primed:
                    self._alert_block_deals(new)
                self._primed.add(src_id)
                self._status[src_id] = {"source": label, "ok": True, "at": datetime.now(IST).isoformat()}
            except Exception as exc:
                self._status[src_id] = {"source": label, "ok": False, "error": type(exc).__name__}
        return total

    def _alert_block_deals(self, items: List[dict]) -> None:
        deals = [i for i in items if i.get("block_deal")]
        for it in deals:
            logger.info("BLOCK DEAL: %s", it["title"])
        if not deals or not self.desktop_alerts:
            return
        if len(deals) <= 3:
            for it in deals:
                head = "Block deal" + (f" · {', '.join(it['symbols'])}" if it["symbols"] else "")
                _desktop_notify(f"TradePilot: {head}", it["title"])
        else:
            syms = sorted({s for it in deals for s in it["symbols"]})
            _desktop_notify(f"TradePilot: {len(deals)} block deals", ", ".join(syms[:12]) or deals[0]["title"])

    async def run(self, provider_getter) -> None:
        headers = {"User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/xml, text/xml, text/csv, */*"}
        async with httpx.AsyncClient(timeout=15.0, headers=headers, follow_redirects=True) as client:
            while True:
                try:
                    await self._load_universe(provider_getter())
                    new = await self.poll_once(client)
                    if new:
                        logger.info("News: %d new item(s)", new)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("News poll failed")
                await asyncio.sleep(5)

    def start(self, provider_getter) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self.run(provider_getter))

    def stop(self) -> None:
        if self._task:
            self._task.cancel()


news_feed = NewsFeed()
