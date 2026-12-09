"use client";

import React, { useState, useEffect, useRef, useMemo } from "react";
import {
  TrendingUp,
  TrendingDown,
  BarChart2,
  Grid,
  Layers,
  Shield,
  Activity,
  Play,
  Pause,
  AlertTriangle,
  RefreshCw,
  Search,
  DollarSign,
  History,
  Clock,
  CheckCircle2,
  XCircle,
  ExternalLink,
  Volume2,
  VolumeX,
  Bell,
  Sun,
  Moon,
  Radio,
  Zap,
  Briefcase,
  Flame,
  Gem,
} from "lucide-react";

import {
  fetchMarketStatus,
  fetchMarketQuotes,
  fetchSwiftTrendScanner,
  fetchSwiftTrendMatrix,
  fetchOptionChain,
  fetchChartCandles,
  fetchPaperAccount,
  fetchPaperPositions,
  fetchPaperTrades,
  togglePaperPause,
  emergencyCloseAll,
  exitPosition,
  exitGroup,
  setPositionLevels,
  fetchPdhFilters,
  fetchHighVolume,
  fetchNews,
  fetchLiveIndices,
  fetchLive,
  LiveIndex,
  fetchBackupStatus,
  runBackupNow,
  BackupStatus,
  NewsResponse,
  NewsItem,
  HighVolume,
  setTradeSizing,
  PdhFilters,
  ExitGroup,
  placeManualOrder,
  fetchSystemHealth,
  fetchUpstoxStatus,
  UPSTOX_LOGIN_URL,
  UpstoxStatus,
  fetchTradeHistory,
  ClosedTrade,
  SourceSummary,
  StrategySideSummary,
  TradeHistorySummary,
  DailyPnl,
  HistoryAccountPnl,
} from "@/lib/api";

import {
  MarketStatus,
  Quote,
  SwiftTrendScannerItem,
  MTFMatrixRow,
  OptionChainResponse,
  CandleResponse,
  PaperAccountSummary,
  PaperPosition,
  PaperTradeAudit,
} from "@/types";

import LiveNews, { isAlertWorthy } from "@/components/LiveNews";
import HvBtstPanel from "@/components/HvBtstPanel";
import NiftyCrossPanel from "@/components/NiftyCrossPanel";
import UsdIndexPanel from "@/components/UsdIndexPanel";
import SkipReversePanel from "@/components/SkipReversePanel";
import SkippedResultPanel from "@/components/SkippedResultPanel";
import SkippedTradesBox from "@/components/SkippedTradesBox";
import { setTheme, useTheme } from "@/lib/theme";
import MostActiveOptions from "@/components/MostActiveOptions";
import PositionChartModal from "@/components/PositionChartModal";
import BrokersPanel from "@/components/BrokersPanel";
import McxCrossPanel from "@/components/McxCrossPanel";
import ManualTradePanel, { TradePreset } from "@/components/ManualTradePanel";
import ManualTradeRecord from "@/components/ManualTradeRecord";
import ManualOverview from "@/components/ManualOverview";
import IndexLiveChart from "@/components/IndexLiveChart";

const fmtDay = (d?: string | null) =>
  d ? new Date(`${d}T00:00:00`).toLocaleDateString("en-IN", { day: "2-digit", month: "short" }) : "—";
const inr0 = (n?: number | null) => `₹${(n ?? 0).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
const heldLabel = (days?: number) => (days && days > 0 ? `${days}d` : "Today");

export default function TradePilotDashboard() {
  // Navigation tabs
  const [activeTab, setActiveTab] = useState<
    | "overview"
    | "options"
    | "active"
    | "niftyxo"
    | "mcxxo"
    | "usdix"
    | "skiprev"
    | "skipped"
    | "hvbtst"
    | "paper"
    | "manual"
    | "news"
    | "brokers"
    | "history"
    | "settings"
  >("overview");
  // contract to open pre-filled in Manual Trading (Most Active Options' Buy button)
  const [tradePreset, setTradePreset] = useState<TradePreset | null>(null);

  // State
  const [status, setStatus] = useState<MarketStatus | null>(null);
  const [quotes, setQuotes] = useState<Quote[]>([]);
  const [stItems, setStItems] = useState<SwiftTrendScannerItem[]>([]);
  const [matrixRows, setMatrixRows] = useState<MTFMatrixRow[]>([]);
  const [optionChain, setOptionChain] = useState<OptionChainResponse | null>(null);
  const [selectedOptionUnderlying, setSelectedOptionUnderlying] = useState<string>("NIFTY");
  const [paperAcct, setPaperAcct] = useState<PaperAccountSummary | null>(null);
  const [paperPositions, setPaperPositions] = useState<PaperPosition[]>([]);
  const [paperTrades, setPaperTrades] = useState<PaperTradeAudit[]>([]);
  const [systemHealth, setSystemHealth] = useState<any>(null);
  const [upstox, setUpstox] = useState<UpstoxStatus | null>(null);
  const [historyDays, setHistoryDays] = useState<number>(0);
  const [history, setHistory] = useState<{
    summary: TradeHistorySummary;
    trades: ClosedTrade[];
    daily?: DailyPnl[];
    account?: HistoryAccountPnl;
    by_source?: { auto: SourceSummary; manual: SourceSummary };
    by_strategy?: StrategySideSummary[];
  } | null>(null);
  const [historySource, setHistorySource] = useState<"all" | "auto" | "manual">("all");

  // Filters & search
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [stSignalFilter, setStSignalFilter] = useState<string>("ALL");
  const [loading, setLoading] = useState<boolean>(false);
  const [notice, setNotice] = useState<string>("");
  const [editPos, setEditPos] = useState<PaperPosition | null>(null);
  const [editTarget, setEditTarget] = useState("");
  const [editSL, setEditSL] = useState("");
  const [noTarget, setNoTarget] = useState(false);
  const [editErr, setEditErr] = useState("");
  const [pdhFilters, setPdhFilters] = useState<PdhFilters | null>(null);
  const [highVolume, setHighVolume] = useState<HighVolume | null>(null);
  const [sizeMode, setSizeMode] = useState<"AMOUNT" | "LOTS">("AMOUNT");
  const [sizeAmount, setSizeAmount] = useState("50000");
  const [sizeLots, setSizeLots] = useState("1");
  const [sizeDirty, setSizeDirty] = useState(false);
  const [sizeMsg, setSizeMsg] = useState("");

  // Sound and browser notifications
  const [soundEnabled, setSoundEnabled] = useState<boolean>(true);
  const theme = useTheme();
  const [notificationsEnabled, setNotificationsEnabled] = useState<boolean>(false);
  const previousSignalsRef = useRef<Map<string, string>>(new Map());

  // Web Audio Chime generator
  const playAlertChime = (type: "BUY" | "SELL") => {
    if (!soundEnabled || typeof window === "undefined") return;
    try {
      const audioCtx = new (window.AudioContext || (window as any).webkitAudioContext)();
      const osc = audioCtx.createOscillator();
      const gain = audioCtx.createGain();
      osc.connect(gain);
      gain.connect(audioCtx.destination);

      if (type === "BUY") {
        // High ascending chime
        osc.frequency.setValueAtTime(587.33, audioCtx.currentTime); // D5
        osc.frequency.exponentialRampToValueAtTime(880.0, audioCtx.currentTime + 0.15); // A5
      } else {
        // Low descending chime
        osc.frequency.setValueAtTime(659.25, audioCtx.currentTime); // E5
        osc.frequency.exponentialRampToValueAtTime(392.0, audioCtx.currentTime + 0.15); // G4
      }

      gain.gain.setValueAtTime(0.2, audioCtx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.01, audioCtx.currentTime + 0.3);
      osc.start();
      osc.stop(audioCtx.currentTime + 0.3);
    } catch (e) {}
  };

  // Request browser notification permission
  const enableBrowserNotifications = async () => {
    if (typeof window !== "undefined" && "Notification" in window) {
      const perm = await Notification.requestPermission();
      if (perm === "granted") {
        setNotificationsEnabled(true);
        new Notification("TradePilot Alerts Active", {
          body: "You will now receive live BUY and SELL signals during market hours.",
        });
      }
    }
  };

  // Live news: polled every 15s; pop-ups for price-moving filings and news on your / high-volume stocks
  const [news, setNews] = useState<NewsResponse | null>(null);
  const [newsSeenAt, setNewsSeenAt] = useState<string | null>(null);      // newest item seen when you last opened the tab
  const [newsHighlightFrom, setNewsHighlightFrom] = useState<string | null>(null);
  const [newsToasts, setNewsToasts] = useState<NewsItem[]>([]);
  const newsMaxSeenRef = useRef<string | null>(null);
  const soundRef = useRef(soundEnabled);
  const notifyRef = useRef(notificationsEnabled);
  soundRef.current = soundEnabled;
  notifyRef.current = notificationsEnabled;

  useEffect(() => {
    try {
      setNewsSeenAt(window.localStorage.getItem("tp_news_seen_at"));
    } catch {}
    const load = () =>
      fetchNews(300)
        .then((data) => {
          setNews(data);
          const maxSeen = data.items.reduce((m, n) => (n.seen > m ? n.seen : m), "");
          const prev = newsMaxSeenRef.current;
          newsMaxSeenRef.current = maxSeen || prev;
          if (!prev) return; // first load: no pop-ups for the backlog
          const fresh = data.items.filter((n) => n.seen > prev && !n.routine && isAlertWorthy(n));
          if (fresh.length === 0) return;
          fresh.sort((a, b) => Number(!!b.block_deal) - Number(!!a.block_deal)); // block deals first
          setNewsToasts((t) => [...fresh.slice(0, 3), ...t].slice(0, 4));
          fresh
            .slice(0, 3)
            .forEach((n) => setTimeout(() => setNewsToasts((t) => t.filter((x) => x.id !== n.id)), n.block_deal ? 120000 : 20000));
          if (soundRef.current) {
            try {
              const ctx = new (window.AudioContext || (window as any).webkitAudioContext)();
              const osc = ctx.createOscillator();
              const gain = ctx.createGain();
              osc.connect(gain);
              gain.connect(ctx.destination);
              osc.frequency.setValueAtTime(1046.5, ctx.currentTime);
              osc.frequency.setValueAtTime(1318.5, ctx.currentTime + 0.12);
              gain.gain.setValueAtTime(0.15, ctx.currentTime);
              gain.gain.exponentialRampToValueAtTime(0.01, ctx.currentTime + 0.35);
              osc.start();
              osc.stop(ctx.currentTime + 0.35);
            } catch {}
          }
          if (notifyRef.current && "Notification" in window) {
            fresh
              .slice(0, 2)
              .forEach((n) => new Notification(`${n.block_deal ? "BLOCK DEAL" : "News"} · ${n.symbols.join(", ") || n.source}`, { body: n.title }));
          }
        })
        .catch(() => {});
    load();
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  }, []);

  const newsUnread = (news?.items ?? []).filter((n) => !n.routine && (!newsSeenAt || n.seen > newsSeenAt)).length;

  function markNewsSeen() {
    const maxSeen = newsMaxSeenRef.current;
    setNewsHighlightFrom(newsSeenAt);
    if (maxSeen) {
      setNewsSeenAt(maxSeen);
      try {
        window.localStorage.setItem("tp_news_seen_at", maxSeen);
      } catch {}
    }
  }


  // Back from a broker's login page (?broker=...): open the Brokers tab, which shows the result
  useEffect(() => {
    if (typeof window !== "undefined" && new URLSearchParams(window.location.search).get("broker")) setActiveTab("brokers");
  }, []);

  // Overview: NIFTY / BANK NIFTY / SENSEX live charts, prices polled every second while the Overview is open
  const [indexTf, setIndexTf] = useState("1m");
  const [liveIdx, setLiveIdx] = useState<Record<string, LiveIndex>>({});
  useEffect(() => {
    if (activeTab !== "overview") return;
    let busy = false;
    const load = () => {
      if (busy) return;
      busy = true;
      fetchLiveIndices()
        .then((rows) => setLiveIdx(Object.fromEntries(rows.map((r) => [r.symbol, r]))))
        .catch(() => {})
        .finally(() => (busy = false));
    };
    load();
    const t = setInterval(load, 1000);
    return () => clearInterval(t);
  }, [activeTab]);

  // Daily OneDrive backup (API & Daily Routine tab)
  const [backup, setBackup] = useState<BackupStatus | null>(null);
  const [backupMsg, setBackupMsg] = useState("");
  useEffect(() => {
    if (activeTab !== "settings") return;
    fetchBackupStatus().then(setBackup).catch(() => {});
  }, [activeTab]);
  async function handleBackupNow() {
    setBackupMsg("Backing up…");
    try {
      const r = await runBackupNow();
      setBackupMsg(`Done: ${r.files} files copied at ${new Date(r.backed_up_at).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata" })}`);
      fetchBackupStatus().then(setBackup).catch(() => {});
    } catch (e: any) {
      setBackupMsg(e.message);
    }
  }

  // LIVE TRADING (real orders on the picked broker accounts): shown as a red badge in the header while ON
  const [liveOn, setLiveOn] = useState(false);
  const [liveBroker, setLiveBroker] = useState("ZERODHA");
  useEffect(() => {
    const load = () =>
      fetchLive()
        .then((x) => {
          setLiveOn(x.settings.enabled);
          setLiveBroker((x.settings.brokers ?? [x.settings.broker]).map((b) => x.names?.[b] ?? b).join(" + ").toUpperCase());
        })
        .catch(() => {});
    load();
    const t = setInterval(load, 10000);
    return () => clearInterval(t);
  }, []);

  // TradePilot's own (automatic) open positions; manual ones live on the Manual Trading tab
  const autoPositions = paperPositions.filter((p) => p.strategy !== "MANUAL");

  // Bumped after a manual buy so the Manual Trade Record refreshes at once
  const [manualRefresh, setManualRefresh] = useState(0);

  // Equity / option chart window for one open position
  const [posChart, setPosChart] = useState<{ id: string; view: "option" | "stock"; isOption: boolean } | null>(null);

  // New buys: a short notice at the top when TradePilot (or you) buys something
  const knownPositionIdsRef = useRef<Set<string> | null>(null);
  const [positionsReady, setPositionsReady] = useState(false);   // first real fetch done: don't announce old positions
  useEffect(() => {
    const load = () => {
      fetchPaperPositions()
        .then((p) => {
          setPaperPositions(p);
          setPositionsReady(true);
        })
        .catch(() => {});
    };
    load();
    const t = setInterval(load, 10000);
    return () => clearInterval(t);
  }, []);

  useEffect(() => {
    if (!positionsReady) return;
    const open = paperPositions.filter((p) => p.status === "OPEN");
    const known = knownPositionIdsRef.current;
    knownPositionIdsRef.current = new Set(paperPositions.map((p) => p.id));
    if (!known) return; // first load: don't announce positions that were already open
    const fresh = open.filter((p) => !known.has(p.id));
    if (fresh.length === 0) return;
    setNotice(`Bought ${fresh.map((p) => p.symbol).join(", ")}`);
    setTimeout(() => setNotice(""), 15000);
  }, [paperPositions, positionsReady]);

  // Upstox login state: polled so the Connect button / LIVE badge stay current
  useEffect(() => {
    const load = () => fetchUpstoxStatus().then(setUpstox).catch(() => {});
    load();
    if (typeof window !== "undefined") {
      const params = new URLSearchParams(window.location.search);
      const result = params.get("upstox");
      if (result === "connected") {
        setNotice("Upstox connected. Live market data is starting.");
        setTimeout(refreshAllData, 4000);
      } else if (result === "error") {
        setNotice(`Upstox login failed: ${params.get("reason") || "unknown error"}`);
      }
      if (result) window.history.replaceState({}, "", window.location.pathname);
    }
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  }, []);

  // Trade history: reload on period change and every 30s
  useEffect(() => {
    const load = () => fetchTradeHistory(historyDays, historySource).then(setHistory).catch(() => {});
    load();
    const t = setInterval(load, 30000);
    return () => clearInterval(t);
  }, [historyDays, historySource]);

  // Initial Data Fetch
  useEffect(() => {
    refreshAllData();
    const interval = setInterval(() => {
      refreshMarketQuotes();
    }, 4000);
    // Scanner, MTF matrix, positions and signals must follow the market too, not just load once
    const fullRefresh = setInterval(() => {
      refreshAllData(true);
    }, 30000);
    return () => {
      clearInterval(interval);
      clearInterval(fullRefresh);
    };
  }, []);

  // Fetch option chain when underlying changes
  useEffect(() => {
    loadOptionChain(selectedOptionUnderlying);
    const t = setInterval(() => loadOptionChain(selectedOptionUnderlying), 30000);
    return () => clearInterval(t);
  }, [selectedOptionUnderlying]);

  async function refreshAllData(silent: boolean = false) {
    if (!silent) setLoading(true);
    try {
      const [mStatus, mQuotes, stData, mtx, pAcct, pPos, pTrd, health] = await Promise.all([
        fetchMarketStatus().catch(() => null),
        fetchMarketQuotes().catch(() => []),
        fetchSwiftTrendScanner("15m").catch(() => []),
        fetchSwiftTrendMatrix().catch(() => []),
        fetchPaperAccount().catch(() => null),
        fetchPaperPositions().catch(() => []),
        fetchPaperTrades().catch(() => []),
        fetchSystemHealth().catch(() => null),
      ]);
      fetchPdhFilters().then(setPdhFilters).catch(() => {});
      fetchHighVolume().then(setHighVolume).catch(() => {});

      if (mStatus) setStatus(mStatus);
      if (mQuotes) setQuotes(mQuotes);
      if (stData) {
        // Detect fresh signals to trigger chime
        stData.forEach((item) => {
          if (item.latest_signal === "BUY" || item.latest_signal === "SELL") {
            const prev = previousSignalsRef.current.get(item.symbol);
            if (prev && prev !== item.latest_signal) {
              playAlertChime(item.latest_signal);
              if (notificationsEnabled && typeof window !== "undefined" && "Notification" in window) {
                new Notification(`TradePilot ${item.latest_signal}: ${item.symbol}`, {
                  body: `Entry: ₹${item.suggested_entry.toFixed(2)} | Target 1: ₹${item.target_1.toFixed(
                    2
                  )} | SL: ₹${item.stop_loss.toFixed(2)}`,
                });
              }
            }
            previousSignalsRef.current.set(item.symbol, item.latest_signal);
          }
        });
        setStItems(stData);
      }
      if (mtx) setMatrixRows(mtx);
      if (pAcct) setPaperAcct(pAcct);
      if (pPos) setPaperPositions(pPos);
      if (pTrd) setPaperTrades(pTrd);
      if (health) setSystemHealth(health);
    } finally {
      setLoading(false);
    }
  }

  async function refreshMarketQuotes() {
    try {
      const mQuotes = await fetchMarketQuotes();
      if (mQuotes) setQuotes(mQuotes);
      const pAcct = await fetchPaperAccount();
      if (pAcct) setPaperAcct(pAcct);
    } catch (e) {}
  }

  async function loadOptionChain(sym: string) {
    try {
      const chain = await fetchOptionChain(sym);
      setOptionChain(chain);
    } catch (e) {}
  }

  async function handleTogglePause() {
    try {
      const res = await togglePaperPause();
      setNotice(res.message);
      const pAcct = await fetchPaperAccount();
      setPaperAcct(pAcct);
      setTimeout(() => setNotice(""), 3000);
    } catch (e: any) {
      alert(e.message);
    }
  }

  async function handleCloseAll() {
    if (
      !confirm("EMERGENCY ACTION: Are you sure you want to CLOSE ALL open paper positions at prevailing market prices?")
    )
      return;
    try {
      const res = await emergencyCloseAll();
      setNotice(`Closed ${res.closed_positions_count} open positions.`);
      refreshAllData();
      setTimeout(() => setNotice(""), 3000);
    } catch (e: any) {
      alert(e.message);
    }
  }

  async function handleExitPosition(pos: PaperPosition, portion: "all" | "half") {
    const what = portion === "all" ? "EXIT ALL" : "EXIT 50% of";
    if (!confirm(`${what} ${pos.symbol} (${pos.quantity} qty) at about ₹${pos.current_price.toFixed(2)}?`)) return;
    try {
      const res = await exitPosition(pos.id, portion);
      setNotice(res.message);
      refreshAllData();
      setTimeout(() => setNotice(""), 4000);
    } catch (e: any) {
      alert(e.message);
    }
  }

  const EXIT_GROUPS: { key: ExitGroup; label: string; test: (p: PaperPosition) => boolean; cls: string }[] = [
    { key: "all", label: "Exit All", test: () => true, cls: "bg-bearish/10 text-bearish border-bearish/40 hover:bg-bearish" },
    { key: "profit", label: "Exit Profitable", test: (p) => p.unrealized_pnl > 0, cls: "bg-bullish/10 text-bullish border-bullish/40 hover:bg-bullish" },
    { key: "loss", label: "Exit Losing", test: (p) => p.unrealized_pnl < 0, cls: "bg-bearish/10 text-bearish border-bearish/40 hover:bg-bearish" },
    { key: "carried", label: "Exit Carried", test: (p) => !!p.carried_forward, cls: "bg-warning/10 text-warning border-warning/40 hover:bg-warning" },
    { key: "today", label: "Exit Today's", test: (p) => !p.carried_forward, cls: "bg-surfaceHover text-white border-surfaceBorder hover:bg-surfaceBorder" },
  ];

  async function handleExitGroup(g: (typeof EXIT_GROUPS)[number]) {
    const n = paperPositions.filter(g.test).length;
    if (n === 0) {
      setNotice(`No positions to exit for "${g.label}".`);
      setTimeout(() => setNotice(""), 3000);
      return;
    }
    if (!confirm(`${g.label}: close ${n} position${n > 1 ? "s" : ""} at current prices?`)) return;
    try {
      const res = await exitGroup(g.key);
      setNotice(`${g.label}: closed ${res.closed_positions_count} position(s).`);
      refreshAllData();
      setTimeout(() => setNotice(""), 4000);
    } catch (e: any) {
      alert(e.message);
    }
  }

  function openLevels(pos: PaperPosition) {
    setEditPos(pos);
    setEditTarget(pos.has_target === false ? "" : pos.target_1.toFixed(2));
    setEditSL(pos.spot_stop ? "" : pos.stop_loss.toFixed(2));
    setNoTarget(pos.has_target === false);
    setEditErr("");
  }

  async function saveLevels() {
    if (!editPos) return;
    const t = parseFloat(editTarget);
    const slBlank = editSL.trim() === "";
    const sl = parseFloat(editSL);
    if (!noTarget && !(t > 0)) return setEditErr("Enter a target price, or tick No target.");
    if (slBlank && !editPos.spot_stop) return setEditErr("Enter a stop loss price (0 = no stop loss).");
    if (!slBlank && !(sl >= 0)) return setEditErr("Stop loss must be 0 or more.");
    const slPart = slBlank ? {} : { stop_loss: sl };
    try {
      const res = await setPositionLevels(editPos.id, noTarget ? { no_target: true, ...slPart } : { target: t, ...slPart });
      setEditPos(null);
      setNotice(res.message);
      refreshAllData();
      setTimeout(() => setNotice(""), 4000);
    } catch (e: any) {
      setEditErr(e.message);
    }
  }

  const pctOf = (base: number, pct: number) => (base * (1 + pct / 100)).toFixed(2);
  const fromEntryPct = (v: string) => {
    const n = parseFloat(v);
    if (!editPos || !(n > 0)) return "";
    const pct = ((n - editPos.entry_price) / editPos.entry_price) * 100;
    return `${pct >= 0 ? "+" : ""}${pct.toFixed(1)}% from entry`;
  };

  const levelsModal = editPos && (
    <div className="fixed inset-0 z-50 bg-black/60 flex items-center justify-center p-4" onClick={() => setEditPos(null)}>
      <div className="bg-surface border border-surfaceBorder rounded-lg p-5 w-full max-w-md space-y-4" onClick={(e) => e.stopPropagation()}>
        <div>
          <div className="font-bold text-white">Set exit for {editPos.symbol}</div>
          <div className="text-xs text-mutedText font-mono mt-1">
            Entry ₹{editPos.entry_price.toFixed(2)} · Now ₹{editPos.current_price.toFixed(2)} · {editPos.quantity} qty
          </div>
        </div>

        <div className="space-y-1.5">
          <label className="text-xs font-semibold text-bullish">Target price (₹) — exits the whole trade</label>
          <input
            type="number" step="0.05" value={editTarget} disabled={noTarget}
            onChange={(e) => setEditTarget(e.target.value)}
            className="w-full bg-background border border-surfaceBorder rounded px-3 py-2 text-sm font-mono text-white disabled:opacity-40"
          />
          <div className="flex flex-wrap gap-1 items-center">
            {[10, 20, 30, 50, 100].map((p) => (
              <button key={p} disabled={noTarget} onClick={() => setEditTarget(pctOf(editPos.entry_price, p))}
                className="px-2 py-0.5 rounded text-[10px] font-bold bg-bullish/10 text-bullish border border-bullish/30 hover:bg-bullish/25 disabled:opacity-30">
                +{p}%
              </button>
            ))}
            <span className="text-[10px] text-mutedText font-mono ml-1">{noTarget ? "" : fromEntryPct(editTarget)}</span>
          </div>
          <label className="flex items-center gap-2 text-xs text-mutedText">
            <input type="checkbox" checked={noTarget} onChange={(e) => setNoTarget(e.target.checked)} />
            No target (hold until stop loss, manual exit or expiry)
          </label>
        </div>

        <div className="space-y-1.5">
          <label className="text-xs font-semibold text-bearish">Stop loss price (₹)</label>
          {editPos.spot_stop ? (
            <div className="text-[11px] text-warning font-mono">
              Now: exits when {editPos.underlying} falls to ₹{editPos.spot_stop.toFixed(2)}. Leave blank to keep that; enter a premium to replace it.
            </div>
          ) : null}
          <input
            type="number" step="0.05" value={editSL}
            onChange={(e) => setEditSL(e.target.value)}
            className="w-full bg-background border border-surfaceBorder rounded px-3 py-2 text-sm font-mono text-white"
          />
          <div className="flex flex-wrap gap-1 items-center">
            {[-5, -10, -20, -30].map((p) => (
              <button key={p} onClick={() => setEditSL(pctOf(editPos.entry_price, p))}
                className="px-2 py-0.5 rounded text-[10px] font-bold bg-bearish/10 text-bearish border border-bearish/30 hover:bg-bearish/25">
                {p}%
              </button>
            ))}
            <button onClick={() => setEditSL(editPos.entry_price.toFixed(2))}
              className="px-2 py-0.5 rounded text-[10px] font-bold bg-warning/10 text-warning border border-warning/30 hover:bg-warning/25">
              Cost (breakeven)
            </button>
            <span className="text-[10px] text-mutedText font-mono ml-1">{fromEntryPct(editSL)}</span>
          </div>
        </div>

        {editErr && <div className="text-xs text-bearish">{editErr}</div>}

        <div className="flex justify-end gap-2 pt-1">
          <button onClick={() => setEditPos(null)} className="px-3 py-1.5 rounded text-xs font-semibold bg-surfaceHover border border-surfaceBorder text-mutedText hover:text-white">
            Cancel
          </button>
          <button onClick={saveLevels} className="px-3 py-1.5 rounded text-xs font-bold bg-bullish text-black hover:bg-bullish/90">
            Save
          </button>
        </div>
      </div>
    </div>
  );

  const slLabel = (pos: PaperPosition) => (
    <>
      {slBase(pos)}
      {pos.half_booked && (
        <span
          className="ml-1 px-1 rounded text-[9px] font-bold bg-bullish/15 text-bullish"
          title="Half booked at +10%; the rest is sold at the cost price (break-even) if it falls back"
        >
          ½ BOOKED · BE
        </span>
      )}
    </>
  );

  const slBase = (pos: PaperPosition) =>
    pos.spot_stop ? (
      <span title={`Exit when ${pos.underlying} falls to ₹${pos.spot_stop.toFixed(2)} (back below yesterday's high)`}>
        {pos.underlying} &lt; {pos.spot_stop.toFixed(2)}
      </span>
    ) : pos.trailing_active ? (
      <span title={`Trailing ${pos.trail_pct}% below the highest premium ₹${(pos.peak_price ?? 0).toFixed(2)}`}>
        {pos.stop_loss.toFixed(2)}
        <span className="ml-1 px-1 rounded text-[9px] font-bold bg-bullish/15 text-bullish">TRAIL</span>
      </span>
    ) : (
      <span title={pos.trail_pct ? `Starts trailing ${pos.trail_pct}% under the peak once the premium is up ${pos.trail_start_pct}%` : undefined}>
        {pos.stop_loss.toFixed(2)}
      </span>
    );

  const targetCell = (pos: PaperPosition) => (
    <>
      {pos.has_target === false ? <span className="text-mutedText">None</span> : pos.target_1.toFixed(2)}
      {pos.manual_levels ? <span className="ml-1 text-[9px] text-warning font-bold" title="Set by you">✎</span> : null}
    </>
  );

  useEffect(() => {
    if (!paperAcct || sizeDirty) return;
    setSizeMode(paperAcct.sizing_mode === "LOTS" ? "LOTS" : "AMOUNT");
    if (paperAcct.capital_per_trade) setSizeAmount(String(Math.round(paperAcct.capital_per_trade)));
    if (paperAcct.lots_per_trade) setSizeLots(String(paperAcct.lots_per_trade));
  }, [paperAcct, sizeDirty]);

  async function saveSizing() {
    const amount = parseFloat(sizeAmount);
    const lots = parseInt(sizeLots, 10);
    if (sizeMode === "AMOUNT" && !(amount >= 1000)) return setSizeMsg("Enter an amount of at least ₹1,000.");
    if (sizeMode === "LOTS" && !(lots >= 1 && lots <= 100)) return setSizeMsg("Lots must be between 1 and 100.");
    try {
      const res = await setTradeSizing(sizeMode === "AMOUNT" ? { mode: "AMOUNT", amount } : { mode: "LOTS", lots });
      setSizeMsg(res.message);
      setSizeDirty(false);
      refreshAllData(true);
      setTimeout(() => setSizeMsg(""), 5000);
    } catch (e: any) {
      setSizeMsg(e.message);
    }
  }

  const sizingPanel = (
    <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-surfaceBorder mb-3">
        <h3 className="font-bold text-sm text-white">Trade Size</h3>
        <span className="text-xs text-mutedText font-mono">
          Now: {paperAcct?.sizing_mode === "LOTS"
            ? `${paperAcct?.lots_per_trade} lot${(paperAcct?.lots_per_trade ?? 1) > 1 ? "s" : ""} per trade`
            : `₹${(paperAcct?.capital_per_trade ?? 0).toLocaleString("en-IN", { maximumFractionDigits: 0 })} per trade`}
          {" "}· applies to new trades only
        </span>
      </div>
      <div className="flex flex-wrap items-end gap-4">
        <div className="flex rounded border border-surfaceBorder overflow-hidden text-xs font-semibold">
          {(["AMOUNT", "LOTS"] as const).map((md) => (
            <button
              key={md}
              onClick={() => { setSizeMode(md); setSizeDirty(true); }}
              className={`px-3 py-1.5 transition ${sizeMode === md ? "bg-bullish text-black" : "bg-surfaceHover text-mutedText hover:text-white"}`}
            >
              {md === "AMOUNT" ? "Fixed amount (₹)" : "Fixed lots"}
            </button>
          ))}
        </div>

        {sizeMode === "AMOUNT" ? (
          <div className="space-y-1.5">
            <label className="text-[11px] text-mutedText font-mono">Amount per trade (₹) — buys as many whole lots as fit</label>
            <div className="flex flex-wrap items-center gap-1.5">
              <input
                type="number" min={1000} step={1000} value={sizeAmount}
                onChange={(e) => { setSizeAmount(e.target.value); setSizeDirty(true); }}
                className="w-32 bg-background border border-surfaceBorder rounded px-2.5 py-1.5 text-sm font-mono text-white"
              />
              {[10000, 25000, 50000, 100000, 200000].map((a) => (
                <button key={a} onClick={() => { setSizeAmount(String(a)); setSizeDirty(true); }}
                  className={`px-2 py-1 rounded text-[11px] font-mono border ${Number(sizeAmount) === a ? "border-bullish text-bullish" : "border-surfaceBorder text-mutedText hover:text-white"}`}>
                  {a >= 100000 ? `₹${a / 100000}L` : `₹${a / 1000}k`}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="space-y-1.5">
            <label className="text-[11px] text-mutedText font-mono">Lots per trade — cost depends on the option&apos;s premium and lot size</label>
            <div className="flex flex-wrap items-center gap-1.5">
              <button onClick={() => { setSizeLots(String(Math.max(1, (parseInt(sizeLots, 10) || 1) - 1))); setSizeDirty(true); }}
                className="w-7 h-7 rounded border border-surfaceBorder text-white hover:bg-surfaceHover">−</button>
              <input
                type="number" min={1} max={100} value={sizeLots}
                onChange={(e) => { setSizeLots(e.target.value); setSizeDirty(true); }}
                className="w-16 text-center bg-background border border-surfaceBorder rounded px-2 py-1.5 text-sm font-mono text-white"
              />
              <button onClick={() => { setSizeLots(String(Math.min(100, (parseInt(sizeLots, 10) || 0) + 1))); setSizeDirty(true); }}
                className="w-7 h-7 rounded border border-surfaceBorder text-white hover:bg-surfaceHover">+</button>
              {[1, 2, 3, 5, 10].map((n) => (
                <button key={n} onClick={() => { setSizeLots(String(n)); setSizeDirty(true); }}
                  className={`px-2 py-1 rounded text-[11px] font-mono border ${Number(sizeLots) === n ? "border-bullish text-bullish" : "border-surfaceBorder text-mutedText hover:text-white"}`}>
                  {n} lot{n > 1 ? "s" : ""}
                </button>
              ))}
            </div>
          </div>
        )}

        <button
          onClick={saveSizing}
          disabled={!sizeDirty}
          className="px-4 py-1.5 rounded text-xs font-bold bg-bullish text-black hover:bg-bullish/90 disabled:opacity-40 disabled:cursor-not-allowed"
        >
          Save
        </button>
        {sizeDirty && (
          <button onClick={() => { setSizeDirty(false); setSizeMsg(""); }} className="text-xs text-mutedText hover:text-white">
            Cancel
          </button>
        )}
      </div>
      {sizeMode === "LOTS" && (
        <div className="text-[11px] text-warning font-mono mt-2">
          Fixed lots can cost much more on expensive options (e.g. 1 lot of a ₹150 premium × 150 qty = ₹22,500). A trade is skipped if free cash runs short.
        </div>
      )}
      {sizeMsg && <div className="text-xs text-white font-mono mt-2">{sizeMsg}</div>}
    </div>
  );

  const signedInr = (v?: number) =>
    `${(v ?? 0) >= 0 ? "+" : "−"}₹${Math.abs(v ?? 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  const pnlCls = (v?: number) => ((v ?? 0) > 0 ? "text-bullish" : (v ?? 0) < 0 ? "text-bearish" : "text-white");
  const todayPct = paperAcct?.current_equity
    ? ((paperAcct.today_pnl ?? 0) / (paperAcct.current_equity - (paperAcct.today_pnl ?? 0))) * 100
    : 0;

  const todayCard = (
    <div className={`bg-surface border rounded-lg p-3.5 ${(paperAcct?.today_pnl ?? 0) >= 0 ? "border-bullish/50" : "border-bearish/50"}`}>
      <div className="text-xs text-mutedText font-mono uppercase">Today&apos;s P&amp;L · auto trades</div>
      <div className={`text-xl font-bold mt-1 tabular-nums ${pnlCls(paperAcct?.today_pnl)}`}>
        {signedInr(paperAcct?.today_pnl)}
        <span className="text-xs font-semibold ml-1.5">({todayPct >= 0 ? "+" : ""}{todayPct.toFixed(2)}%)</span>
      </div>
      <div className="flex items-center justify-between text-xs mt-2 text-mutedText font-mono">
        <span title="Net P&L of exits made today (after charges)">
          Booked: <span className={pnlCls(paperAcct?.today_booked)}>{signedInr(paperAcct?.today_booked)}</span>
        </span>
        <span title="Today's move on trades still open">
          Open: <span className={pnlCls(paperAcct?.today_open_mtm)}>{signedInr(paperAcct?.today_open_mtm)}</span>
        </span>
      </div>
      <div className="text-xs mt-1 font-mono text-mutedText">
        Closed today: {paperAcct?.today_closed_count ?? 0}
        {paperAcct?.today_closed_count ? ` (${paperAcct?.today_wins ?? 0}W / ${paperAcct?.today_losses ?? 0}L)` : ""}
      </div>
    </div>
  );

  const exitButtons = (pos: PaperPosition) => (
    <div className="flex gap-1">
      <button
        onClick={() => openLevels(pos)}
        className="px-2 py-0.5 rounded text-[10px] font-bold bg-bullish/15 text-bullish border border-bullish/40 hover:bg-bullish hover:text-black transition whitespace-nowrap"
        title="Set your own target / stop loss for this trade"
      >
        SET SL/TGT
      </button>
      <button
        onClick={() => handleExitPosition(pos, "all")}
        className="px-2 py-0.5 rounded text-[10px] font-bold bg-bearish/15 text-bearish border border-bearish/40 hover:bg-bearish hover:text-onAccent transition"
        title="Close the whole position at the current price"
      >
        EXIT
      </button>
      <button
        onClick={() => handleExitPosition(pos, "half")}
        disabled={pos.lots ? pos.lots < 2 : pos.quantity < 2}
        className="px-2 py-0.5 rounded text-[10px] font-bold bg-warning/15 text-warning border border-warning/40 hover:bg-warning hover:text-black transition disabled:opacity-30 disabled:cursor-not-allowed"
        title="Close half the lots, keep the rest running"
      >
        50%
      </button>
    </div>
  );

  const exitGroupBar = (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="text-[10px] uppercase text-mutedText font-mono mr-1">Manual exit:</span>
      {EXIT_GROUPS.map((g) => {
        const n = paperPositions.filter(g.test).length;
        return (
          <button
            key={g.key}
            onClick={() => handleExitGroup(g)}
            disabled={n === 0}
            className={`px-2.5 py-1 rounded text-[11px] font-semibold border hover:text-white transition disabled:opacity-30 disabled:cursor-not-allowed ${g.cls}`}
          >
            {g.label} ({n})
          </button>
        );
      })}
    </div>
  );

  async function handleOneClickPaperTrade(item: SwiftTrendScannerItem) {
    try {
      const res = await placeManualOrder({
        symbol: item.symbol,
        side: item.latest_signal,
        price: item.suggested_entry,
        quantity: Math.max(1, Math.floor(10000 / item.suggested_entry)),
      });
      setNotice(`Paper Order Executed: ${item.latest_signal} ${item.symbol}`);
      refreshAllData();
      setTimeout(() => setNotice(""), 3000);
    } catch (e: any) {
      alert(e.message);
    }
  }

  // Active BUY and SELL signal counts
  const activeBuySignals = stItems.filter((i) => i.latest_signal === "BUY");
  const activeSellSignals = stItems.filter((i) => i.latest_signal === "SELL");

  // Filtered lists
  const filteredStItems = stItems.filter((item) => {
    const matchesSearch = item.symbol.toLowerCase().includes(searchQuery.toLowerCase());
    const matchesFilter =
      stSignalFilter === "ALL" ||
      (stSignalFilter === "BUY" && item.latest_signal === "BUY") ||
      (stSignalFilter === "SELL" && item.latest_signal === "SELL") ||
      (stSignalFilter === "BULLISH" && item.swifttrend_direction === "BULLISH") ||
      (stSignalFilter === "BEARISH" && item.swifttrend_direction === "BEARISH") ||
      (stSignalFilter === "ACTIONABLE" && item.is_actionable);
    return matchesSearch && matchesFilter;
  });

  const niftyQuote = quotes.find((q) => q.symbol === "NIFTY");
  const bankNiftyQuote = quotes.find((q) => q.symbol === "BANKNIFTY");

  return (
    <div className="min-h-screen bg-background text-lightText flex flex-col">
      {/* Top Navigation & Status Bar */}
      <header className="bg-surface border-b border-surfaceBorder px-4 py-2.5 flex flex-wrap items-center justify-between gap-3 sticky top-0 z-50">
        <div className="flex items-center space-x-3">
          <div className="flex items-center space-x-2">
            <div className="w-7 h-7 rounded bg-bullish flex items-center justify-center font-black text-black text-sm">
              TP
            </div>
            <span className="font-bold text-lg tracking-wider text-white">TRADEPILOT</span>
          </div>

          {/* Light / dark theme switch (remembered in this browser) */}
          <div className="flex items-center rounded border border-surfaceBorder overflow-hidden text-xs font-semibold" role="group" aria-label="Theme">
            {([["light", "Light", Sun], ["dark", "Dark", Moon]] as const).map(([t, label, Icon]) => (
              <button
                key={t}
                onClick={() => setTheme(t)}
                title={`Switch to ${t} theme`}
                aria-pressed={theme === t}
                className={`flex items-center gap-1 px-2.5 py-1 transition ${
                  theme === t ? "bg-warning/15 text-warning" : "bg-surfaceHover text-mutedText hover:text-white"
                }`}
              >
                <Icon className="w-3.5 h-3.5" /> {label}
              </button>
            ))}
          </div>

          <span className="text-xs px-2 py-0.5 rounded border border-surfaceBorder text-mutedText font-mono">
            NSE / BSE INTELLIGENCE
          </span>

          {status && (
            <div className="flex items-center space-x-2 text-xs font-mono ml-2">
              <span
                className={`px-2 py-0.5 rounded font-semibold ${
                  status.status === "OPEN"
                    ? "bg-bullishLight text-bullish border border-bullish/30"
                    : status.status === "PRE_MARKET"
                    ? "bg-warning/20 text-warning border border-warning/30"
                    : "bg-surfaceBorder text-mutedText"
                }`}
              >
                ● {status.status}
              </span>
              <span className="text-mutedText hidden md:inline">{status.current_time_ist}</span>
            </div>
          )}

          {upstox?.needs_login ? (
            <a
              href={UPSTOX_LOGIN_URL}
              className="text-xs bg-warning/20 text-warning border border-warning/40 px-2.5 py-0.5 rounded font-mono font-bold hover:bg-warning/30 transition"
              title="Log in to Upstox once today to get live prices"
            >
              CONNECT UPSTOX
            </a>
          ) : !upstox || (upstox.live_mode && !upstox.feed_connected) ? (
            <span className="text-xs bg-surfaceBorder text-mutedText px-2 py-0.5 rounded font-mono">
              UPSTOX CONNECTING…
            </span>
          ) : status?.is_demo_mode ? (
            <span className="text-xs bg-amber-500/20 text-amber-400 border border-amber-500/30 px-2 py-0.5 rounded font-mono font-medium">
              DEMO MODE
            </span>
          ) : (
            <span className="text-xs bg-bullishLight text-bullish border border-bullish/30 px-2 py-0.5 rounded font-mono">
              UPSTOX V3 LIVE
            </span>
          )}
        </div>


        {/* Paper Controls, Alerts & Action Buttons */}
        <div className="flex items-center space-x-3">
          {/* Sound Toggle */}
          <button
            onClick={() => setSoundEnabled(!soundEnabled)}
            className={`p-1.5 rounded border ${
              soundEnabled
                ? "bg-surfaceHover text-bullish border-bullish/40"
                : "bg-surfaceHover text-mutedText border-surfaceBorder"
            }`}
            title={soundEnabled ? "Audio Signal Alerts ON" : "Audio Signal Alerts OFF"}
          >
            {soundEnabled ? <Volume2 className="w-3.5 h-3.5" /> : <VolumeX className="w-3.5 h-3.5" />}
          </button>

          {/* Browser Notification Button */}
          <button
            onClick={enableBrowserNotifications}
            className={`p-1.5 rounded border ${
              notificationsEnabled
                ? "bg-surfaceHover text-warning border-warning/40"
                : "bg-surfaceHover text-mutedText border-surfaceBorder"
            }`}
            title="Enable Browser Push Notifications"
          >
            <Bell className="w-3.5 h-3.5" />
          </button>

          {levelsModal}
          {liveOn && (
            <button
              onClick={() => setActiveTab("brokers")}
              title={`Live trading is ON: buys and exits are sent to ${liveBroker} with real money`}
              className="px-2.5 py-1 rounded text-xs font-black bg-bearish text-onAccent animate-pulse"
            >
              ● LIVE · {liveBroker}
            </button>
          )}
          {paperAcct && (
            <span
              className={`text-xs font-mono font-bold px-2.5 py-1 rounded border tabular-nums ${
                (paperAcct.today_pnl ?? 0) >= 0 ? "border-bullish/40 bg-bullish/10 text-bullish" : "border-bearish/40 bg-bearish/10 text-bearish"
              }`}
              title="Today's P&L of TradePilot's automatic trades (manual trades: Manual Trading tab)"
            >
              AUTO TODAY {signedInr(paperAcct.today_pnl)}
            </span>
          )}
          {notice && (
            <span className="text-xs bg-surfaceBorder px-2.5 py-1 rounded text-warning animate-pulse">
              {notice}
            </span>
          )}

          <button
            onClick={handleTogglePause}
            className={`flex items-center space-x-1.5 px-3 py-1.5 rounded text-xs font-semibold transition border ${
              paperAcct?.is_auto_trading_active
                ? "bg-surfaceHover text-warning border-warning/40 hover:bg-warning/10"
                : "bg-bullish text-black border-bullish hover:bg-bullish/90"
            }`}
          >
            {paperAcct?.is_auto_trading_active ? (
              <>
                <Pause className="w-3.5 h-3.5" />
                <span>PAUSE TRADING</span>
              </>
            ) : (
              <>
                <Play className="w-3.5 h-3.5" />
                <span>RESUME TRADING</span>
              </>
            )}
          </button>

          <button
            onClick={handleCloseAll}
            className="flex items-center space-x-1.5 px-3 py-1.5 rounded text-xs font-semibold bg-bearish/10 text-bearish border border-bearish/40 hover:bg-bearish hover:text-onAccent transition"
          >
            <AlertTriangle className="w-3.5 h-3.5" />
            <span>CLOSE ALL</span>
          </button>

          <button
            onClick={() => refreshAllData()}
            disabled={loading}
            className="p-1.5 rounded bg-surfaceHover border border-surfaceBorder text-mutedText hover:text-white transition"
            title="Refresh All"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
          </button>
        </div>
      </header>

      {/* Main Navigation Subheader */}
      <div className="bg-surface/80 border-b border-surfaceBorder px-4 py-1 flex items-center space-x-1 overflow-x-auto text-xs font-medium">
        {[
          { id: "overview", label: "Overview", icon: Activity },
          { id: "options", label: "Options Scanner & Greeks", icon: Layers },
          { id: "active", label: "Most Active Options", icon: Flame },
          { id: "niftyxo", label: "NIFTY EMA/SMA Cross", icon: Activity },
          { id: "mcxxo", label: "MCX EMA Cross", icon: Gem },
          { id: "usdix", label: "USD Index", icon: DollarSign },
          { id: "hvbtst", label: "High Volume BTST", icon: Zap },
          { id: "paper", label: "Paper Trading Terminal", icon: Shield },
          { id: "manual", label: "Manual Trading", icon: DollarSign },
          { id: "news", label: "Live News", icon: Radio },
          { id: "history", label: "Trade History & P&L", icon: History },
          { id: "skipped", label: "Skipped Trades Result", icon: XCircle },
          { id: "skiprev", label: "Reverse Skips", icon: RefreshCw },
          { id: "brokers", label: "Brokers", icon: Briefcase },
          { id: "settings", label: "API & Daily Routine", icon: ExternalLink },
        ].map((tab) => {
          const Icon = tab.icon;
          const isActive = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              onClick={() => {
                if (tab.id === "news" || activeTab === "news") markNewsSeen();
                setActiveTab(tab.id as any);
              }}
              className={`flex items-center space-x-1.5 px-3 py-1.5 rounded transition whitespace-nowrap ${
                isActive
                  ? "bg-surfaceHover text-white font-semibold border-b-2 border-bullish"
                  : "text-mutedText hover:text-lightText hover:bg-surfaceHover/50"
              }`}
            >
              <Icon className={`w-3.5 h-3.5 ${isActive ? "text-bullish" : ""}`} />
              <span>{tab.label}</span>
              {tab.id === "news" && activeTab !== "news" && newsUnread > 0 && (
                <span className="ml-1 px-1.5 py-0.2 rounded-full bg-warning text-black font-black text-[10px]">
                  {newsUnread > 99 ? "99+" : newsUnread}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* Main Content Area */}
      <main className="flex-1 p-4 overflow-y-auto">
        {/* ======================= TAB 1: OVERVIEW ======================= */}
        {activeTab === "overview" && (
          <div className="space-y-4 max-w-7xl mx-auto">
            {/* Top Metrics Cards */}
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5 gap-3">
              {todayCard}
              <div className="bg-surface border border-surfaceBorder rounded-lg p-3.5">
                <div className="text-xs text-mutedText font-mono uppercase">Virtual Capital</div>
                <div className="text-xl font-bold text-white mt-1 tabular-nums">
                  ₹{paperAcct?.current_equity?.toLocaleString("en-IN") || "10,00,000.00"}
                </div>
                <div className="flex items-center justify-between text-xs mt-2 text-mutedText font-mono">
                  <span>Free cash: ₹{paperAcct?.available_balance?.toLocaleString("en-IN", { maximumFractionDigits: 0 }) ?? "0"}</span>
                  <span className="text-white font-semibold">
                    Invested: ₹{paperAcct?.total_invested?.toLocaleString("en-IN", { maximumFractionDigits: 0 }) ?? "0"}
                  </span>
                </div>
              </div>

              <div className="bg-surface border border-warning/50 rounded-lg p-3.5">
                <div className="text-xs text-mutedText font-mono uppercase">Invested Now</div>
                <div className="text-xl font-bold text-white mt-1 tabular-nums">
                  ₹{(paperAcct?.total_invested ?? 0).toLocaleString("en-IN", { maximumFractionDigits: 0 })}
                </div>
                <div className="flex items-center justify-between text-xs mt-2 text-mutedText font-mono">
                  <span>
                    Worth now:{" "}
                    <span className={(paperAcct?.current_value ?? 0) >= (paperAcct?.total_invested ?? 0) ? "text-bullish" : "text-bearish"}>
                      ₹{(paperAcct?.current_value ?? 0).toLocaleString("en-IN", { maximumFractionDigits: 0 })}
                    </span>
                  </span>
                  <span>
                    {paperAcct?.sizing_mode === "LOTS"
                      ? `${paperAcct.lots_per_trade} lot${(paperAcct.lots_per_trade ?? 1) > 1 ? "s" : ""}/trade`
                      : paperAcct?.capital_per_trade
                      ? `₹${paperAcct.capital_per_trade.toLocaleString("en-IN", { maximumFractionDigits: 0 })}/trade`
                      : "1% risk/trade"}
                  </span>
                </div>
                <div className="text-xs mt-1 font-mono text-warning">
                  Carried forward: {paperAcct?.carried_count ?? 0}
                  {paperAcct?.carried_count ? ` (${inr0(paperAcct?.carried_invested)})` : ""}
                </div>
              </div>

              <div className="bg-surface border border-surfaceBorder rounded-lg p-3.5">
                <div className="text-xs text-mutedText font-mono uppercase">Unrealized P&L</div>
                <div
                  className={`text-xl font-bold mt-1 tabular-nums ${
                    (paperAcct?.unrealized_pnl || 0) >= 0 ? "text-bullish" : "text-bearish"
                  }`}
                >
                  {(paperAcct?.unrealized_pnl || 0) >= 0 ? "+" : ""}₹
                  {paperAcct?.unrealized_pnl?.toFixed(2) || "0.00"}
                </div>
                <div className="flex items-center justify-between text-xs mt-2 text-mutedText font-mono">
                  <span>Realized: ₹{paperAcct?.realized_pnl?.toFixed(2) || "0.00"}</span>
                  <span>Open: {paperAcct?.open_positions_count || 0}</span>
                </div>
              </div>

              <div className="bg-surface border border-surfaceBorder rounded-lg p-3.5">
                <div className="text-xs text-mutedText font-mono uppercase">Paper Win Rate</div>
                <div className="text-xl font-bold text-white mt-1 tabular-nums">
                  {paperAcct?.win_rate_pct?.toFixed(1) || "0.0"}%
                </div>
                <div className="flex items-center justify-between text-xs mt-2 text-mutedText font-mono">
                  <span>Trades: {paperAcct?.total_trades_count || 0}</span>
                  <span>Profit Factor: {paperAcct?.profit_factor?.toFixed(2) || "1.0"}</span>
                </div>
              </div>

            </div>

            {/* Live index charts: NIFTY, BANK NIFTY, SENSEX */}
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-xs text-mutedText font-mono">Index charts · prices update every second from the live feed</span>
                <div className="flex items-center gap-1 text-xs font-mono">
                  {["1m", "3m", "5m", "15m"].map((tf) => (
                    <button
                      key={tf}
                      onClick={() => setIndexTf(tf)}
                      className={`px-2.5 py-1 rounded ${indexTf === tf ? "bg-bullish text-black font-bold" : "bg-surfaceHover text-mutedText hover:text-white"}`}
                    >
                      {tf}
                    </button>
                  ))}
                </div>
              </div>
              <div className="grid grid-cols-1 xl:grid-cols-3 gap-3">
                {[
                  { s: "NIFTY", l: "NIFTY 50" },
                  { s: "BANKNIFTY", l: "BANK NIFTY" },
                  { s: "SENSEX", l: "SENSEX" },
                ].map((x) => (
                  <IndexLiveChart key={x.s} symbol={x.s} label={x.l} timeframe={indexTf} live={liveIdx[x.s]} />
                ))}
              </div>
            </div>

            {/* Carried Forward Positions */}
            <div className="bg-surface border border-warning/40 rounded-lg p-4">
              <div className="flex items-center justify-between pb-3 border-b border-surfaceBorder mb-3">
                <h3 className="font-bold text-sm text-white">
                  Carried Forward Positions ({autoPositions.filter((p) => p.carried_forward).length})
                </h3>
                <span className="text-xs text-mutedText font-mono">
                  Only High Volume runners are carried · any other leftover closes at the next market open
                </span>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs font-mono">
                  <thead className="bg-surfaceHover/80 text-mutedText uppercase">
                    <tr>
                      <th className="py-2.5 px-3">Symbol</th>
                      <th className="py-2.5 px-3">Bought On</th>
                      <th className="py-2.5 px-3">Held</th>
                      <th className="py-2.5 px-3">Expiry</th>
                      <th className="py-2.5 px-3">Qty</th>
                      <th className="py-2.5 px-3">Entry → Now</th>
                      <th className="py-2.5 px-3">Invested</th>
                      <th className="py-2.5 px-3">SL / Target</th>
                      <th className="py-2.5 px-3">P&L</th>
                      <th className="py-2.5 px-3">Exit</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-surfaceBorder">
                    {autoPositions
                      .filter((p) => p.carried_forward)
                      .map((pos) => (
                        <tr key={pos.id} className="hover:bg-surfaceHover/50 transition">
                          <td className="py-2.5 px-3 font-bold text-white whitespace-nowrap">
                          {pos.symbol}
                          {pos.live_status && (
                            <span
                              className={`ml-1.5 px-1 rounded text-[9px] font-bold ${pos.live_status === "FILLED" || pos.live_status === "PARTIAL" ? "bg-bearish text-onAccent" : "bg-surfaceHover text-mutedText"}`}
                              title={`Live trading: ${pos.live_detail || `${pos.live_status}${pos.live_filled ? ` · ${pos.live_filled} held` : ""}`}`}
                            >
                              {pos.live_status === "FILLED" || pos.live_status === "PARTIAL" ? `LIVE ${pos.live_filled}` : `LIVE ${pos.live_status}`}
                            </span>
                          )}
                          {(pos.entry_no ?? 1) > 1 && (
                            <span className="ml-1.5 px-1 rounded text-[9px] font-bold bg-warning/15 text-warning" title="Bought again after a stop loss, on a fresh break of yesterday's high">
                              RE-ENTRY #{pos.entry_no}
                            </span>
                          )}
                        </td>
                          <td className="py-2.5 px-3">{fmtDay(pos.opened_on)}</td>
                          <td className="py-2.5 px-3 text-warning font-semibold">{heldLabel(pos.days_held)}</td>
                          <td className="py-2.5 px-3">{fmtDay(pos.expiry)}</td>
                          <td className="py-2.5 px-3 tabular-nums">
                            {pos.quantity}
                            {pos.lots ? <span className="text-mutedText"> ({pos.lots}L)</span> : null}
                          </td>
                          <td className="py-2.5 px-3 tabular-nums">
                            {pos.entry_price.toFixed(2)} → <span className="text-white font-semibold">{pos.current_price.toFixed(2)}</span>
                          </td>
                          <td className="py-2.5 px-3 tabular-nums">{inr0(pos.invested_amount)}</td>
                          <td className="py-2.5 px-3 tabular-nums">
                            <span className="text-bearish">{slLabel(pos)}</span> /{" "}
                            <span className="text-bullish">{targetCell(pos)}</span>
                          </td>
                          <td className={`py-2.5 px-3 font-bold tabular-nums ${pos.unrealized_pnl >= 0 ? "text-bullish" : "text-bearish"}`}>
                            {pos.unrealized_pnl >= 0 ? "+" : ""}₹{pos.unrealized_pnl.toFixed(2)} ({pos.pnl_pct.toFixed(2)}%)
                          </td>
                          <td className="py-2.5 px-3">{exitButtons(pos)}</td>
                        </tr>
                      ))}
                    {autoPositions.filter((p) => p.carried_forward).length === 0 && (
                      <tr>
                        <td colSpan={10} className="py-6 text-center text-mutedText text-xs font-mono">
                          No positions carried forward. Today&apos;s buys appear here from the next trading day.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}

        {/* ======================= TAB 5: OPTIONS SCANNER & GREEKS ======================= */}
        {activeTab === "options" && (
          <div className="space-y-4 max-w-7xl mx-auto">
            {/* Options Underlyings and Analytics Cards */}
            <div className="bg-surface border border-surfaceBorder rounded-lg p-3.5 flex flex-wrap items-center justify-between gap-4">
              <div className="flex items-center space-x-3">
                <span className="text-xs text-mutedText font-mono uppercase">Underlying:</span>
                {["NIFTY", "BANKNIFTY"].map((sym) => (
                  <button
                    key={sym}
                    onClick={() => setSelectedOptionUnderlying(sym)}
                    className={`px-3 py-1.5 rounded text-xs font-bold transition font-mono ${
                      selectedOptionUnderlying === sym
                        ? "bg-bullish text-black"
                        : "bg-surfaceHover text-mutedText hover:text-white"
                    }`}
                  >
                    {sym}
                  </button>
                ))}
              </div>

              {optionChain && (
                <div className="flex items-center space-x-6 text-xs font-mono">
                  <div>
                    <span className="text-mutedText">Spot:</span>{" "}
                    <span className="font-bold text-white tabular-nums">
                      ₹{optionChain.underlying_price.toFixed(2)}
                    </span>
                  </div>
                  <div>
                    <span className="text-mutedText">ATM:</span>{" "}
                    <span className="font-bold text-warning tabular-nums">{optionChain.atm_strike}</span>
                  </div>
                  <div>
                    <span className="text-mutedText">PCR (OI):</span>{" "}
                    <span
                      className={`font-bold tabular-nums ${
                        optionChain.pcr_oi >= 1.0 ? "text-bullish" : "text-bearish"
                      }`}
                    >
                      {optionChain.pcr_oi.toFixed(2)}
                    </span>
                  </div>
                  <div>
                    <span className="text-mutedText">Max Pain:</span>{" "}
                    <span className="font-bold text-amber-400 tabular-nums">{optionChain.max_pain}</span>
                  </div>
                </div>
              )}
            </div>

            {/* Option Chain Table */}
            <div className="bg-surface border border-surfaceBorder rounded-lg overflow-x-auto">
              <table className="w-full text-center text-xs font-mono">
                <thead className="bg-surfaceHover/80 text-mutedText border-b border-surfaceBorder uppercase">
                  <tr>
                    <th colSpan={6} className="py-1.5 bg-bullish/10 text-bullish border-r border-surfaceBorder">
                      CALLS (CE)
                    </th>
                    <th className="py-1.5 bg-surfaceBorder text-white font-bold">STRIKE</th>
                    <th colSpan={6} className="py-1.5 bg-bearish/10 text-bearish border-l border-surfaceBorder">
                      PUTS (PE)
                    </th>
                  </tr>
                  <tr className="border-b border-surfaceBorder text-[11px]">
                    <th className="py-2 px-2">OI</th>
                    <th className="py-2 px-2">IV %</th>
                    <th className="py-2 px-2">Delta</th>
                    <th className="py-2 px-2">Theta</th>
                    <th className="py-2 px-2">LTP</th>
                    <th className="py-2 px-2 border-r border-surfaceBorder">Chg %</th>
                    <th className="py-2 px-3 bg-surfaceBorder text-white">PRICE</th>
                    <th className="py-2 px-2 border-l border-surfaceBorder">Chg %</th>
                    <th className="py-2 px-2">LTP</th>
                    <th className="py-2 px-2">Theta</th>
                    <th className="py-2 px-2">Delta</th>
                    <th className="py-2 px-2">IV %</th>
                    <th className="py-2 px-2">OI</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-surfaceBorder">
                  {optionChain?.strikes.map((s) => {
                    const isATM = s.strike_price === optionChain.atm_strike;
                    return (
                      <tr
                        key={s.strike_price}
                        className={`hover:bg-surfaceHover/60 transition ${
                          isATM ? "bg-warning/10 font-bold" : ""
                        }`}
                      >
                        <td className="py-2 px-2 text-mutedText tabular-nums">{s.ce_oi.toLocaleString("en-IN")}</td>
                        <td className="py-2 px-2 text-mutedText tabular-nums">{s.ce_iv.toFixed(1)}%</td>
                        <td className="py-2 px-2 text-bullish tabular-nums">{s.ce_delta.toFixed(2)}</td>
                        <td className="py-2 px-2 text-bearish tabular-nums">{s.ce_theta.toFixed(1)}</td>
                        <td className="py-2 px-2 font-bold text-white tabular-nums">{s.ce_ltp.toFixed(2)}</td>
                        <td
                          className={`py-2 px-2 border-r border-surfaceBorder font-semibold tabular-nums ${
                            s.ce_change_pct >= 0 ? "text-bullish" : "text-bearish"
                          }`}
                        >
                          {s.ce_change_pct >= 0 ? "+" : ""}
                          {s.ce_change_pct.toFixed(1)}%
                        </td>
                        <td className="py-2 px-3 bg-surfaceBorder/60 font-black text-white tabular-nums">
                          {s.strike_price}
                          {isATM && <span className="ml-1 text-[9px] text-warning uppercase">ATM</span>}
                        </td>
                        <td
                          className={`py-2 px-2 border-l border-surfaceBorder font-semibold tabular-nums ${
                            s.pe_change_pct >= 0 ? "text-bullish" : "text-bearish"
                          }`}
                        >
                          {s.pe_change_pct >= 0 ? "+" : ""}
                          {s.pe_change_pct.toFixed(1)}%
                        </td>
                        <td className="py-2 px-2 font-bold text-white tabular-nums">{s.pe_ltp.toFixed(2)}</td>
                        <td className="py-2 px-2 text-bearish tabular-nums">{s.pe_theta.toFixed(1)}</td>
                        <td className="py-2 px-2 text-bearish tabular-nums">{s.pe_delta.toFixed(2)}</td>
                        <td className="py-2 px-2 text-mutedText tabular-nums">{s.pe_iv.toFixed(1)}%</td>
                        <td className="py-2 px-2 text-mutedText tabular-nums">{s.pe_oi.toLocaleString("en-IN")}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* ======================= TAB 7: PAPER TRADING TERMINAL ======================= */}
        {/* ======================= MANUAL TRADING (your own trades only) ======================= */}
        {activeTab === "manual" && (
          <div className="space-y-4 max-w-7xl mx-auto">
            <ManualOverview refreshKey={manualRefresh} />

            {/* Manual paper trade: search -> expiry -> strike -> buy */}
            <ManualTradePanel
              preset={tradePreset}
              onPresetUsed={() => setTradePreset(null)}
              onBought={() => {
                fetchPaperPositions().then(setPaperPositions).catch(() => {});
                fetchPaperAccount().then(setPaperAcct).catch(() => {});
                setManualRefresh((n) => n + 1);
              }}
            />

            {/* Record: open + closed manual trades, with Exit and Chart */}
            <ManualTradeRecord
              positions={paperPositions}
              refreshKey={manualRefresh}
              onExit={async (pos, portion) => {
                await handleExitPosition(pos, portion);
                setManualRefresh((n) => n + 1);
              }}
              onChart={(pos) => setPosChart({ id: pos.id, view: "option", isOption: pos.is_option })}
            />
          </div>
        )}

        {activeTab === "brokers" && (
          <div className="max-w-6xl mx-auto">
            <BrokersPanel />
          </div>
        )}

        {activeTab === "niftyxo" && (
          <div className="max-w-7xl mx-auto">
            <NiftyCrossPanel />
          </div>
        )}

        {activeTab === "usdix" && (
          <div className="max-w-7xl mx-auto">
            <UsdIndexPanel />
          </div>
        )}

        {activeTab === "mcxxo" && (
          <div className="max-w-7xl mx-auto">
            <McxCrossPanel />
          </div>
        )}

        {activeTab === "skiprev" && (
          <div className="max-w-7xl mx-auto">
            <SkipReversePanel />
          </div>
        )}

        {activeTab === "skipped" && (
          <div className="max-w-7xl mx-auto">
            <SkippedResultPanel />
          </div>
        )}

        {activeTab === "hvbtst" && (
          <div className="max-w-7xl mx-auto">
            <HvBtstPanel />
          </div>
        )}

        {activeTab === "active" && (
          <div className="max-w-7xl mx-auto">
            <MostActiveOptions
              onBuy={(c) => {
                setTradePreset({ ...c, nonce: Date.now() });
                setActiveTab("manual");
              }}
            />
          </div>
        )}

        {activeTab === "news" && (
          <div className="max-w-7xl mx-auto">
            <LiveNews news={news} lastSeen={newsHighlightFrom} />
          </div>
        )}

        {activeTab === "paper" && (
          <div className="space-y-4 max-w-7xl mx-auto">
            {/* Portfolio Summary Cards */}
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
              {todayCard}
              <div className="bg-surface border border-surfaceBorder rounded-lg p-3.5">
                <div className="text-xs text-mutedText font-mono uppercase">Virtual Capital</div>
                <div className="text-xl font-bold text-white mt-1 tabular-nums">
                  ₹{paperAcct?.current_equity?.toLocaleString("en-IN") || "10,00,000.00"}
                </div>
                <div className="flex items-center justify-between text-xs text-mutedText font-mono mt-1">
                  <span>Free cash: ₹{paperAcct?.available_balance?.toLocaleString("en-IN", { maximumFractionDigits: 0 }) ?? "0"}</span>
                  <span className="text-white font-semibold">
                    Invested: ₹{paperAcct?.total_invested?.toLocaleString("en-IN", { maximumFractionDigits: 0 }) ?? "0"}
                  </span>
                </div>
                <div className="text-xs text-mutedText font-mono mt-0.5">
                  Worth now: ₹{paperAcct?.current_value?.toLocaleString("en-IN", { maximumFractionDigits: 0 }) ?? "0"}
                </div>
              </div>

              <div className="bg-surface border border-surfaceBorder rounded-lg p-3.5">
                <div className="text-xs text-mutedText font-mono uppercase">Unrealized P&L</div>
                <div
                  className={`text-xl font-bold mt-1 tabular-nums ${
                    (paperAcct?.unrealized_pnl || 0) >= 0 ? "text-bullish" : "text-bearish"
                  }`}
                >
                  {(paperAcct?.unrealized_pnl || 0) >= 0 ? "+" : ""}₹
                  {paperAcct?.unrealized_pnl?.toFixed(2) || "0.00"}
                </div>
                <div className="text-xs text-mutedText font-mono mt-1">
                  Realized: ₹{paperAcct?.realized_pnl?.toFixed(2) || "0.00"}
                </div>
              </div>

              <div className="bg-surface border border-surfaceBorder rounded-lg p-3.5">
                <div className="text-xs text-mutedText font-mono uppercase">Win Rate & Trades</div>
                <div className="text-xl font-bold text-white mt-1 tabular-nums">
                  {paperAcct?.win_rate_pct?.toFixed(1) || "0.0"}%
                </div>
                <div className="text-xs text-mutedText font-mono mt-1">
                  Total Closed: {paperAcct?.total_trades_count || 0} trades
                </div>
              </div>

              <div className="bg-surface border border-surfaceBorder rounded-lg p-3.5">
                <div className="text-xs text-mutedText font-mono uppercase">Total Statutory Charges</div>
                <div className="text-xl font-bold text-amber-400 mt-1 tabular-nums">
                  ₹{paperAcct?.total_charges_paid?.toFixed(2) || "0.00"}
                </div>
                <div className="text-xs text-mutedText font-mono mt-1">STT, GST, Brokerage & SEBI fees</div>
              </div>
            </div>

            {sizingPanel}

            {/* Breakout filters + breakouts skipped today, split into calls (PDH) and puts (PDL) */}
            <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
              <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-surfaceBorder mb-3">
                <h3 className="font-bold text-sm text-white">Breakout Filters</h3>
                {pdhFilters && (
                  <div className="flex flex-wrap gap-1.5 text-[11px] font-mono">
                    <span className="text-mutedText self-center">Exits (both):</span>
                    <span className="px-2 py-0.5 rounded bg-bearish/10 text-bearish border border-bearish/30">
                      {pdhFilters.stop_mode === "SPOT" ? `Stop: stock < PDH −${pdhFilters.spot_stop_pct}%` : `Stop loss −${pdhFilters.sl_pct}%`}
                    </span>
                    {pdhFilters.trail_pct > 0 && (
                      <span className="px-2 py-0.5 rounded bg-warning/10 text-warning border border-warning/30">
                        Trailing {pdhFilters.trail_pct}% after +{pdhFilters.trail_start_pct}%
                      </span>
                    )}
                    <span className="px-2 py-0.5 rounded bg-bullish/10 text-bullish border border-bullish/30">Target +{pdhFilters.target_pct}%</span>
                    {pdhFilters.reenter_after_sl && (
                      <span className="px-2 py-0.5 rounded bg-surfaceHover border border-surfaceBorder">
                        Re-buy after SL (max {pdhFilters.max_entries_per_day}/stock/day)
                      </span>
                    )}
                  </div>
                )}
              </div>
              {(() => {
                const skips = pdhFilters?.skipped_today || [];
                // Highest volume first; skips without a volume figure (NIFTY, premium) go last
                const vol = (r: string) => {
                  const m = r.match(/volume ([\d.]+)x/);
                  return m ? parseFloat(m[1]) : -1;
                };
                const byVolume = (a: (typeof skips)[number], b: (typeof skips)[number]) => vol(b.reason) - vol(a.reason);
                const putSkips = skips.filter((x) => x.reason.startsWith("PDL")).sort(byVolume);
                const callSkips = skips.filter((x) => !x.reason.startsWith("PDL")).sort(byVolume);
                const chip = "px-2 py-0.5 rounded bg-surfaceHover border border-surfaceBorder";
                const section = (
                  title: string,
                  tone: string,
                  enabled: boolean,
                  chips: (string | false)[],
                  rows: typeof skips,
                ) => (
                  <div className="min-w-0">
                    <div className={`text-xs font-bold mb-2 ${tone}`}>{title}</div>
                    <div className="flex flex-wrap gap-1.5 text-[11px] font-mono mb-2">
                      {enabled
                        ? chips.filter(Boolean).map((c) => <span key={c as string} className={chip}>{c}</span>)
                        : <span className={chip}>Off</span>}
                    </div>
                    <div className="text-xs text-mutedText font-mono mb-1">Skipped today: {rows.length} · highest volume first</div>
                    <div className="max-h-40 overflow-y-auto">
                      <table className="w-full text-left text-xs font-mono">
                        <tbody className="divide-y divide-surfaceBorder">
                          {rows.slice(0, 50).map((x, i) => (
                            <tr key={i}>
                              <td className="py-1.5 px-2 text-mutedText w-20">{x.time}</td>
                              <td className="py-1.5 px-2 font-bold text-white w-32">{x.symbol}</td>
                              <td className="py-1.5 px-2 text-warning">{x.reason.replace(/^PDL:\s*/, "")}</td>
                            </tr>
                          ))}
                          {rows.length === 0 && (
                            <tr>
                              <td className="py-3 px-2 text-mutedText">None yet. Breakouts that fail a filter are listed here with the reason.</td>
                            </tr>
                          )}
                        </tbody>
                      </table>
                    </div>
                  </div>
                );
                return (
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    {section(
                      "CALLS · break above previous-day high (PDH)",
                      "text-bullish",
                      true,
                      [
                        !!pdhFilters && pdhFilters.min_rvol > 0 && `Volume ≥ ${pdhFilters.min_rvol}× normal`,
                        !!pdhFilters && pdhFilters.min_premium > 0 && `Premium ≥ ₹${pdhFilters.min_premium}`,
                        !!pdhFilters?.require_nifty_up && "NIFTY above open",
                      ],
                      callSkips,
                    )}
                    {section(
                      "PUTS · break below previous-day low (PDL)",
                      "text-bearish",
                      !!pdhFilters?.pdl_enabled,
                      [
                        !!pdhFilters && pdhFilters.pdl_min_rvol > 0 && `Volume ≥ ${pdhFilters.pdl_min_rvol}× normal`,
                        !!pdhFilters && pdhFilters.min_premium > 0 && `Premium ≥ ₹${pdhFilters.min_premium}`,
                        pdhFilters?.pdl_require_nifty_down ? "NIFTY below open" : "Any NIFTY direction",
                      ],
                      putSkips,
                    )}
                  </div>
                );
              })()}
            </div>

            {/* Every auto-trade signal today that was not bought, with the reason */}
            <SkippedTradesBox />

            {/* High-volume F&O stocks right now: calls side (stock up), puts side (stock down). Display only. */}
            <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
              <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-surfaceBorder mb-3">
                <h3 className="font-bold text-sm text-white">
                  High Volume Stocks <span className="text-mutedText font-normal">· volume ≥ {highVolume?.min_rvol ?? 1.5}× normal for the time of day</span>
                </h3>
                <span className="text-[11px] text-mutedText font-mono">
                  {highVolume ? `${highVolume.stocks_tracked} F&O stocks tracked · updated ${highVolume.updated}` : "Loading…"}
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-mono mb-3">
                <span className="text-mutedText">Auto-trade:</span>
                {highVolume?.auto_trade?.enabled ? (
                  <>
                    <span className="px-2 py-0.5 rounded bg-surfaceHover border border-surfaceBorder">Volume ≥ {highVolume.auto_trade.min_rvol}×</span>
                    <span className="px-2 py-0.5 rounded bg-surfaceHover border border-surfaceBorder">Breaks 09:15–09:30 high (call) / low (put)</span>
                    {highVolume.auto_trade.require_nifty && (
                      <span className="px-2 py-0.5 rounded bg-surfaceHover border border-surfaceBorder">
                        {highVolume.auto_trade.nifty_calls === false ? "Puts: NIFTY below open"
                          : highVolume.auto_trade.nifty_puts === false ? "Calls: NIFTY above open"
                          : "NIFTY same way"}
                      </span>
                    )}
                    <span className="px-2 py-0.5 rounded bg-bearish/10 text-bearish border border-bearish/30">Stop loss −{highVolume.auto_trade.sl_pct}%</span>
                    <span className="px-2 py-0.5 rounded bg-bullish/10 text-bullish border border-bullish/30">Target +{highVolume.auto_trade.target_pct}%</span>
                    {highVolume.auto_trade.runner && (
                      <span className="px-2 py-0.5 rounded bg-warning/10 text-warning border border-warning/30">
                        Book {highVolume.auto_trade.runner.book_pct}%, trail the rest{highVolume.auto_trade.runner.carry ? " (BTST)" : ""}
                      </span>
                    )}
                    <span className="text-mutedText">· 1 trade per stock per day</span>
                  </>
                ) : (
                  <span className="px-2 py-0.5 rounded bg-surfaceHover border border-surfaceBorder">Off</span>
                )}
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {([
                  ["CALLS · stock up on the day", "text-bullish", highVolume?.calls ?? []],
                  ["PUTS · stock down on the day", "text-bearish", highVolume?.puts ?? []],
                ] as const).map(([title, tone, rows]) => (
                  <div key={title} className="min-w-0">
                    <div className={`text-xs font-bold mb-2 ${tone}`}>{title} ({rows.length}) <span className="text-mutedText font-normal">· highest volume first</span></div>
                    <div className="max-h-64 overflow-y-auto">
                      <table className="w-full text-left text-xs font-mono">
                        <thead className="text-mutedText">
                          <tr>
                            <th className="py-1 px-2" title="When the stock first turned high-volume today">Time</th>
                            <th className="py-1 px-2">Stock</th>
                            <th className="py-1 px-2 text-right">Price</th>
                            <th className="py-1 px-2 text-right">Change</th>
                            <th className="py-1 px-2 text-right">Volume</th>
                            <th className="py-1 px-2" title="Above previous-day high / below previous-day low, and when it broke out">Level · breakout time</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-surfaceBorder">
                          {rows.map((r) => (
                            <tr key={r.symbol}>
                              <td className="py-1.5 px-2 text-mutedText tabular-nums">{r.since}</td>
                              <td className="py-1.5 px-2 font-bold text-white whitespace-nowrap">
                                {r.symbol}
                                {r.traded && (
                                  <span className="ml-1.5 px-1 rounded text-[9px] font-bold bg-bullish/15 text-bullish" title="Bought today: 3x volume + opening-range break">BOUGHT</span>
                                )}
                              </td>
                              <td className="py-1.5 px-2 text-right tabular-nums">{r.ltp.toFixed(2)}</td>
                              <td className={`py-1.5 px-2 text-right tabular-nums ${r.change_pct >= 0 ? "text-bullish" : "text-bearish"}`}>
                                {r.change_pct >= 0 ? "+" : ""}{r.change_pct.toFixed(2)}%
                              </td>
                              <td className="py-1.5 px-2 text-right tabular-nums text-warning font-bold">{r.rvol.toFixed(2)}×</td>
                              <td className="py-1.5 px-2">
                                <span className={`px-1.5 rounded text-[10px] ${
                                  r.level === "Above PDH" ? "bg-bullish/10 text-bullish" : r.level === "Below PDL" ? "bg-bearish/10 text-bearish" : "text-mutedText"
                                }`}>{r.level === "Levels loading" ? "Levels loading…" : r.level}</span>
                                {r.breakout && (
                                  <span
                                    className="ml-1.5 text-white tabular-nums"
                                    title={r.breakout.exact ? "Breakout time, seen live" : "Breakout in the 5-min bar starting at this time (before TradePilot was watching)"}
                                  >
                                    {r.breakout.exact ? "" : "~"}{r.breakout.time}
                                  </span>
                                )}
                              </td>
                            </tr>
                          ))}
                          {rows.length === 0 && (
                            <tr>
                              <td colSpan={6} className="py-3 px-2 text-mutedText">No stock above the volume threshold right now.</td>
                            </tr>
                          )}
                        </tbody>
                      </table>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {/* Open Positions Table */}
            <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
              <div className="flex items-center justify-between pb-3 border-b border-surfaceBorder mb-3">
                <h3 className="font-bold text-sm text-white">
                  Active Open Positions ({autoPositions.length})
                  <span className="text-mutedText font-normal text-xs"> · automatic trades · manual trades are on the Manual Trading tab</span>
                </h3>
                <span className="text-xs text-mutedText font-mono">
                  <span
                    className="mr-2 px-1.5 py-0.5 rounded bg-bullish/10 text-bullish border border-bullish/30"
                    title="Every bought position: at +10% half the lots are sold, and the stop on the rest moves to the cost price. A single lot can't be split, so only its stop moves to cost."
                  >
                    +10%: book 50%, rest at cost
                  </span>
                  Slippage & statutory costs applied realistically
                </span>
              </div>
              <div className="pb-3 mb-3 border-b border-surfaceBorder">{exitGroupBar}</div>

              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs font-mono">
                  <thead className="bg-surfaceHover/80 text-mutedText uppercase">
                    <tr>
                      <th className="py-2.5 px-3">Symbol</th>
                      <th className="py-2.5 px-3">Charts</th>
                      <th className="py-2.5 px-3">Side</th>
                      <th className="py-2.5 px-3">Qty</th>
                      <th className="py-2.5 px-3">Entry (₹)</th>
                      <th className="py-2.5 px-3">Current (₹)</th>
                      <th className="py-2.5 px-3">Invested (₹)</th>
                      <th className="py-2.5 px-3">Value Now (₹)</th>
                      <th className="py-2.5 px-3">Stop Loss</th>
                      <th className="py-2.5 px-3">Target</th>
                      <th className="py-2.5 px-3">Held</th>
                      <th className="py-2.5 px-3">Expiry</th>
                      <th className="py-2.5 px-3">Unrealized P&L</th>
                      <th className="py-2.5 px-3">Exit</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-surfaceBorder">
                    {autoPositions.map((pos) => (
                      <tr key={pos.id} className="hover:bg-surfaceHover/50 transition">
                        <td className="py-2.5 px-3 font-bold text-white whitespace-nowrap">
                          {pos.symbol}
                          {pos.live_status && (
                            <span
                              className={`ml-1.5 px-1 rounded text-[9px] font-bold ${pos.live_status === "FILLED" || pos.live_status === "PARTIAL" ? "bg-bearish text-onAccent" : "bg-surfaceHover text-mutedText"}`}
                              title={`Live trading: ${pos.live_detail || `${pos.live_status}${pos.live_filled ? ` · ${pos.live_filled} held` : ""}`}`}
                            >
                              {pos.live_status === "FILLED" || pos.live_status === "PARTIAL" ? `LIVE ${pos.live_filled}` : `LIVE ${pos.live_status}`}
                            </span>
                          )}
                          {(pos.entry_no ?? 1) > 1 && (
                            <span className="ml-1.5 px-1 rounded text-[9px] font-bold bg-warning/15 text-warning" title="Bought again after a stop loss, on a fresh break of yesterday's high">
                              RE-ENTRY #{pos.entry_no}
                            </span>
                          )}
                        </td>
                        <td className="py-2.5 px-3 whitespace-nowrap">
                          <button
                            onClick={() => setPosChart({ id: pos.id, view: "stock", isOption: pos.is_option })}
                            className="px-2 py-0.5 rounded text-[10px] font-bold border border-surfaceBorder bg-surfaceHover text-lightText hover:border-bullish/60 hover:text-white mr-1"
                            title="Stock chart with buy price, stop loss and target"
                          >
                            Equity chart
                          </button>
                          {pos.is_option && (
                            <button
                              onClick={() => setPosChart({ id: pos.id, view: "option", isOption: true })}
                              className="px-2 py-0.5 rounded text-[10px] font-bold border border-surfaceBorder bg-surfaceHover text-lightText hover:border-bullish/60 hover:text-white"
                              title="Option premium chart with buy price, stop loss and target"
                            >
                              Option chart
                            </button>
                          )}
                        </td>
                        <td className="py-2.5 px-3">
                          <span
                            className={`px-2 py-0.5 rounded text-[10px] font-bold ${
                              pos.side === "LONG"
                                ? "bg-bullishLight text-bullish"
                                : "bg-bearishLight text-bearish"
                            }`}
                          >
                            {pos.side}
                          </span>
                        </td>
                        <td className="py-2.5 px-3 tabular-nums">
                          {pos.quantity}
                          {pos.lots ? <span className="text-mutedText"> ({pos.lots} lot{pos.lots > 1 ? "s" : ""})</span> : null}
                        </td>
                        <td className="py-2.5 px-3 tabular-nums">{pos.entry_price.toFixed(2)}</td>
                        <td className="py-2.5 px-3 font-semibold text-white tabular-nums">
                          {pos.current_price.toFixed(2)}
                        </td>
                        <td className="py-2.5 px-3 font-semibold text-white tabular-nums">
                          ₹{pos.invested_amount?.toLocaleString("en-IN", { maximumFractionDigits: 0 })}
                        </td>
                        <td className="py-2.5 px-3 tabular-nums">₹{pos.current_value?.toLocaleString("en-IN", { maximumFractionDigits: 0 })}</td>
                        <td className="py-2.5 px-3 text-bearish tabular-nums whitespace-nowrap">{slLabel(pos)}</td>
                        <td className="py-2.5 px-3 text-bullish tabular-nums">{targetCell(pos)}</td>
                        <td className="py-2.5 px-3">
                          {pos.carried_forward ? (
                            <span className="px-2 py-0.5 rounded text-[10px] font-bold bg-warning/15 text-warning">
                              CARRIED · {heldLabel(pos.days_held)}
                            </span>
                          ) : (
                            <span className="text-mutedText">Today</span>
                          )}
                        </td>
                        <td className="py-2.5 px-3 tabular-nums">{fmtDay(pos.expiry)}</td>
                        <td
                          className={`py-2.5 px-3 font-bold tabular-nums ${
                            pos.unrealized_pnl >= 0 ? "text-bullish" : "text-bearish"
                          }`}
                        >
                          {pos.unrealized_pnl >= 0 ? "+" : ""}₹{pos.unrealized_pnl.toFixed(2)} (
                          {pos.pnl_pct.toFixed(2)}%)
                        </td>
                        <td className="py-2.5 px-3">{exitButtons(pos)}</td>
                      </tr>
                    ))}
                    {autoPositions.length === 0 && (
                      <tr>
                        <td colSpan={14} className="py-8 text-center text-mutedText text-xs font-mono">
                          No open positions. Automated signals will execute when confirmed.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}

        {/* ======================= TAB 8: TRADE HISTORY & CHARGES AUDIT ======================= */}
        {activeTab === "history" && (
          <div className="space-y-3 max-w-7xl mx-auto">
            {/* ---- Finished trades with profit & loss ---- */}
            <div className="bg-surface border border-surfaceBorder rounded-lg p-3 flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="font-bold text-sm text-white">Trade History &amp; Profit / Loss</h3>
                <p className="text-xs text-mutedText font-mono mt-0.5">
                  One row per finished paper trade. P&amp;L is after all charges (entry + exit).
                </p>
              </div>
              <div className="flex items-center gap-1 text-xs font-mono">
                {[
                  { s: "all", label: "All trades" },
                  { s: "auto", label: "Auto" },
                  { s: "manual", label: "Manual" },
                ].map((x) => (
                  <button
                    key={x.s}
                    onClick={() => setHistorySource(x.s as "all" | "auto" | "manual")}
                    className={`px-2.5 py-1 rounded border transition ${
                      historySource === x.s
                        ? x.s === "manual"
                          ? "bg-warning/15 text-warning border-warning/50"
                          : "bg-surfaceHover text-white border-white/30"
                        : "text-mutedText border-surfaceBorder hover:text-white"
                    }`}
                  >
                    {x.label}
                  </button>
                ))}
                <span className="w-3" />
                {[
                  { d: 1, label: "Today" },
                  { d: 7, label: "7 days" },
                  { d: 30, label: "30 days" },
                  { d: 0, label: "All" },
                ].map((p) => (
                  <button
                    key={p.d}
                    onClick={() => setHistoryDays(p.d)}
                    className={`px-2.5 py-1 rounded border transition ${
                      historyDays === p.d
                        ? "bg-surfaceHover text-white border-white/30"
                        : "text-mutedText border-surfaceBorder hover:text-white"
                    }`}
                  >
                    {p.label}
                  </button>
                ))}
              </div>
            </div>

            {/* ---- Auto vs manual, side by side for the selected period ---- */}
            {history?.by_source && (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {(
                  [
                    { k: "auto", title: "Auto trades (TradePilot)", s: history.by_source.auto, cls: "border-surfaceBorder" },
                    { k: "manual", title: "Manual trades (you)", s: history.by_source.manual, cls: "border-warning/50" },
                  ] as const
                ).map((c) => (
                  <button
                    key={c.k}
                    onClick={() => setHistorySource(historySource === c.k ? "all" : c.k)}
                    title="Click to show only these trades"
                    className={`text-left bg-surface border rounded-lg p-3 transition hover:bg-surfaceHover/40 ${historySource === c.k ? "ring-1 ring-warning/60" : ""} ${c.cls}`}
                  >
                    <div className="flex items-center justify-between">
                      <span className={`text-xs font-mono uppercase ${c.k === "manual" ? "text-warning" : "text-mutedText"}`}>{c.title}</span>
                      <span className={`text-lg font-bold tabular-nums ${pnlCls(c.s.net_pnl)}`}>{signedInr(c.s.net_pnl)}</span>
                    </div>
                    <div className="mt-1 flex flex-wrap gap-x-4 text-xs font-mono text-mutedText">
                      <span>{c.s.trades} closed</span>
                      <span>
                        <span className="text-bullish">{c.s.wins} won</span> / <span className="text-bearish">{c.s.losses} lost</span>
                      </span>
                      <span>Win rate {c.s.win_rate_pct.toFixed(1)}%</span>
                      <span>
                        Open {c.s.open_count} · <span className={pnlCls(c.s.open_pnl)}>{signedInr(c.s.open_pnl)}</span>
                      </span>
                    </div>
                  </button>
                ))}
              </div>
            )}

            {/* ---- Each strategy, calls and puts apart, for the selected period ---- */}
            {!!history?.by_strategy?.length && (
              <div className="bg-surface border border-surfaceBorder rounded-lg p-3">
                <div className="text-xs font-mono uppercase text-mutedText mb-2">By strategy · calls vs puts</div>
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2">
                  {history.by_strategy.map((r) => (
                    <div key={`${r.strategy}-${r.side}`} className="border border-surfaceBorder rounded p-2">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-mono">{r.label}</span>
                        <span className={`text-sm font-bold tabular-nums ${pnlCls(r.net_pnl)}`}>{signedInr(r.net_pnl)}</span>
                      </div>
                      <div className="mt-1 flex flex-wrap gap-x-3 text-[11px] font-mono text-mutedText">
                        <span>{r.trades} trades</span>
                        <span>Win {r.win_rate_pct.toFixed(1)}%</span>
                        <span>PF {r.profit_factor ?? "–"}</span>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* ---- P&L at a glance ---- */}
            <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
              {[
                {
                  label: "Total P&L (since start)",
                  v: history?.account?.account_pnl,
                  sub: `On ₹${(history?.account?.initial_capital ?? 0).toLocaleString("en-IN", { maximumFractionDigits: 0 })} capital · ${
                    history?.account?.initial_capital
                      ? (((history.account.account_pnl ?? 0) / history.account.initial_capital) * 100).toFixed(2)
                      : "0.00"
                  }%`,
                  tip: "Booked + open, after charges",
                },
                {
                  label: `Booked P&L (${historyDays === 1 ? "today" : historyDays ? `${historyDays} days` : "all"})`,
                  v: history?.summary.net_pnl,
                  sub: `${history?.summary.trades ?? 0} closed trades`,
                  tip: "Closed trades in the selected period, after charges",
                },
                {
                  label: "Open Trades P&L",
                  v: history?.account?.open_pnl,
                  sub: `${history?.account?.open_count ?? 0} open · not booked yet`,
                  tip: "Profit / loss on trades still running",
                },
                {
                  label: "Today's P&L",
                  v: history?.account?.today_pnl,
                  sub: `Booked ${signedInr(history?.account?.today_booked)} · Open ${signedInr(history?.account?.today_open_mtm)}`,
                  tip: "Exits today + today's move on open trades",
                },
              ].map((c) => (
                <div
                  key={c.label}
                  title={c.tip}
                  className={`bg-surface border rounded-lg p-3.5 ${(c.v ?? 0) >= 0 ? "border-bullish/40" : "border-bearish/40"}`}
                >
                  <div className="text-xs text-mutedText font-mono uppercase">{c.label}</div>
                  <div className={`text-2xl font-bold mt-1 tabular-nums ${pnlCls(c.v)}`}>{signedInr(c.v)}</div>
                  <div className="text-xs text-mutedText font-mono mt-1">{c.sub}</div>
                </div>
              ))}
            </div>

            <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
              <div className="bg-surface border border-surfaceBorder rounded-lg p-3">
                <div className="text-xs text-mutedText font-mono uppercase">Net Profit / Loss</div>
                <div
                  className={`text-xl font-bold mt-1 tabular-nums ${
                    (history?.summary.net_pnl || 0) >= 0 ? "text-bullish" : "text-bearish"
                  }`}
                >
                  {(history?.summary.net_pnl || 0) >= 0 ? "+" : "-"}₹
                  {Math.abs(history?.summary.net_pnl || 0).toLocaleString("en-IN", { maximumFractionDigits: 0 })}
                </div>
              </div>
              <div className="bg-surface border border-surfaceBorder rounded-lg p-3">
                <div className="text-xs text-mutedText font-mono uppercase">Trades</div>
                <div className="text-xl font-bold text-white mt-1 tabular-nums">{history?.summary.trades || 0}</div>
                <div className="text-xs font-mono mt-1">
                  <span className="text-bullish">{history?.summary.wins || 0} won</span>
                  <span className="text-mutedText"> · </span>
                  <span className="text-bearish">{history?.summary.losses || 0} lost</span>
                </div>
              </div>
              <div className="bg-surface border border-surfaceBorder rounded-lg p-3">
                <div className="text-xs text-mutedText font-mono uppercase">Win Rate</div>
                <div className="text-xl font-bold text-white mt-1 tabular-nums">
                  {(history?.summary.win_rate_pct || 0).toFixed(1)}%
                </div>
                <div className="text-xs text-mutedText font-mono mt-1">
                  Profit factor: {history?.summary.profit_factor ?? "–"}
                </div>
              </div>
              <div className="bg-surface border border-surfaceBorder rounded-lg p-3">
                <div className="text-xs text-mutedText font-mono uppercase">Best / Worst</div>
                <div className="text-sm font-bold mt-1.5 tabular-nums">
                  <span className="text-bullish">+₹{Math.max(0, history?.summary.best_trade || 0).toLocaleString("en-IN", { maximumFractionDigits: 0 })}</span>
                  <span className="text-mutedText"> / </span>
                  <span className="text-bearish">₹{Math.min(0, history?.summary.worst_trade || 0).toLocaleString("en-IN", { maximumFractionDigits: 0 })}</span>
                </div>
              </div>
              <div className="bg-surface border border-surfaceBorder rounded-lg p-3">
                <div className="text-xs text-mutedText font-mono uppercase">Invested / Charges</div>
                <div className="text-sm font-bold text-white mt-1.5 tabular-nums">
                  ₹{(history?.summary.total_invested || 0).toLocaleString("en-IN", { maximumFractionDigits: 0 })}
                </div>
                <div className="text-xs text-amber-400 font-mono mt-0.5">
                  Charges ₹{(history?.summary.charges || 0).toLocaleString("en-IN", { maximumFractionDigits: 0 })}
                </div>
              </div>
            </div>

            {/* ---- Day-wise P&L ---- */}
            <div className="bg-surface border border-surfaceBorder rounded-lg overflow-x-auto">
              <div className="px-3 pt-3 pb-2 flex items-center justify-between">
                <h3 className="font-bold text-sm text-white">Day-wise P&amp;L</h3>
                <span className="text-xs text-mutedText font-mono">Booked trades by close date · after charges</span>
              </div>
              <table className="w-full text-left text-xs font-mono">
                <thead className="bg-surfaceHover/80 text-mutedText uppercase">
                  <tr>
                    <th className="py-2.5 px-3">Date</th>
                    <th className="py-2.5 px-3">Trades</th>
                    <th className="py-2.5 px-3">Won / Lost</th>
                    <th className="py-2.5 px-3">Invested (₹)</th>
                    <th className="py-2.5 px-3">Charges (₹)</th>
                    <th className="py-2.5 px-3">Day P&amp;L</th>
                    <th className="py-2.5 px-3 w-1/4"></th>
                    <th className="py-2.5 px-3">Running Total</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-surfaceBorder">
                  {(() => {
                    const rows = history?.daily || [];
                    const maxAbs = Math.max(1, ...rows.map((d) => Math.abs(d.net_pnl)));
                    return rows.map((d) => (
                      <tr key={d.date} className="hover:bg-surfaceHover/50 transition">
                        <td className="py-2.5 px-3 text-white font-semibold whitespace-nowrap">
                          {new Date(d.date + "T00:00:00").toLocaleDateString("en-IN", { weekday: "short", day: "2-digit", month: "short", year: "numeric" })}
                        </td>
                        <td className="py-2.5 px-3 tabular-nums">{d.trades}</td>
                        <td className="py-2.5 px-3 tabular-nums">
                          <span className="text-bullish">{d.wins}</span> / <span className="text-bearish">{d.losses}</span>
                        </td>
                        <td className="py-2.5 px-3 tabular-nums">{d.invested.toLocaleString("en-IN", { maximumFractionDigits: 0 })}</td>
                        <td className="py-2.5 px-3 tabular-nums text-amber-400">{d.charges.toLocaleString("en-IN", { maximumFractionDigits: 0 })}</td>
                        <td className={`py-2.5 px-3 font-bold tabular-nums whitespace-nowrap ${pnlCls(d.net_pnl)}`}>{signedInr(d.net_pnl)}</td>
                        <td className="py-2.5 px-3">
                          <div className="h-2 rounded bg-surfaceHover overflow-hidden">
                            <div
                              className={`h-full ${d.net_pnl >= 0 ? "bg-bullish" : "bg-bearish"}`}
                              style={{ width: `${(Math.abs(d.net_pnl) / maxAbs) * 100}%` }}
                            />
                          </div>
                        </td>
                        <td className={`py-2.5 px-3 tabular-nums whitespace-nowrap ${pnlCls(d.cumulative)}`}>{signedInr(d.cumulative)}</td>
                      </tr>
                    ));
                  })()}
                  {(history?.daily || []).length === 0 && (
                    <tr>
                      <td colSpan={8} className="py-6 text-center text-mutedText text-xs font-mono">
                        No booked trades in this period yet.
                      </td>
                    </tr>
                  )}
                </tbody>
                {(history?.daily || []).length > 1 && (
                  <tfoot className="border-t border-surfaceBorder bg-surfaceHover/40">
                    <tr className="font-bold">
                      <td className="py-2.5 px-3 text-white">Total</td>
                      <td className="py-2.5 px-3 tabular-nums">{history?.summary.trades}</td>
                      <td className="py-2.5 px-3 tabular-nums">
                        <span className="text-bullish">{history?.summary.wins}</span> / <span className="text-bearish">{history?.summary.losses}</span>
                      </td>
                      <td className="py-2.5 px-3 tabular-nums">{(history?.summary.total_invested ?? 0).toLocaleString("en-IN", { maximumFractionDigits: 0 })}</td>
                      <td className="py-2.5 px-3 tabular-nums text-amber-400">{(history?.summary.charges ?? 0).toLocaleString("en-IN", { maximumFractionDigits: 0 })}</td>
                      <td className={`py-2.5 px-3 tabular-nums ${pnlCls(history?.summary.net_pnl)}`}>{signedInr(history?.summary.net_pnl)}</td>
                      <td colSpan={2}></td>
                    </tr>
                  </tfoot>
                )}
              </table>
            </div>

            <div className="bg-surface border border-surfaceBorder rounded-lg overflow-x-auto">
              <table className="w-full text-left text-xs font-mono">
                <thead className="bg-surfaceHover/80 text-mutedText uppercase">
                  <tr>
                    <th className="py-2.5 px-3">Closed</th>
                    <th className="py-2.5 px-3">Symbol</th>
                    <th className="py-2.5 px-3">Strategy</th>
                    <th className="py-2.5 px-3">Qty</th>
                    <th className="py-2.5 px-3">Buy (₹)</th>
                    <th className="py-2.5 px-3">Sell (₹)</th>
                    <th className="py-2.5 px-3">Invested (₹)</th>
                    <th className="py-2.5 px-3">Profit / Loss</th>
                    <th className="py-2.5 px-3">Exit</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-surfaceBorder">
                  {(history?.trades || []).map((t) => (
                    <tr key={t.id + (t.closed_at || "")} className="hover:bg-surfaceHover/50 transition">
                      <td className="py-2.5 px-3 text-mutedText whitespace-nowrap">
                        {t.closed_at
                          ? new Date(t.closed_at).toLocaleString("en-IN", {
                              day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit",
                            })
                          : "–"}
                      </td>
                      <td className="py-2.5 px-3 font-bold text-white whitespace-nowrap">{t.symbol}</td>
                      <td className="py-2.5 px-3 text-mutedText">
                        {t.strategy === "MANUAL" ? (
                          <span className="px-1.5 py-0.5 rounded text-[10px] font-bold bg-warning/15 text-warning">MANUAL</span>
                        ) : (
                          (t.strategy || "—").replace(/_/g, " ")
                        )}
                      </td>
                      <td className="py-2.5 px-3 tabular-nums whitespace-nowrap">
                        {t.quantity}
                        {t.lots ? <span className="text-mutedText"> ({t.lots} lot{t.lots > 1 ? "s" : ""})</span> : null}
                      </td>
                      <td className="py-2.5 px-3 tabular-nums">{t.entry_price.toFixed(2)}</td>
                      <td className="py-2.5 px-3 tabular-nums">{t.exit_price.toFixed(2)}</td>
                      <td className="py-2.5 px-3 tabular-nums">₹{t.invested.toLocaleString("en-IN", { maximumFractionDigits: 0 })}</td>
                      <td
                        className={`py-2.5 px-3 font-bold tabular-nums whitespace-nowrap ${
                          t.net_pnl >= 0 ? "text-bullish" : "text-bearish"
                        }`}
                      >
                        {t.net_pnl >= 0 ? "+" : "-"}₹{Math.abs(t.net_pnl).toLocaleString("en-IN", { maximumFractionDigits: 2 })}
                        <span className="font-normal"> ({t.pnl_pct >= 0 ? "+" : ""}{t.pnl_pct.toFixed(1)}%)</span>
                      </td>
                      <td
                        className="py-2.5 px-3 font-semibold text-warning whitespace-nowrap"
                        title={t.exits.map((e) => `${e.reason}: ${e.quantity} @ ₹${e.price}`).join("\n")}
                      >
                        {(t.exit_reason || "–").replace(/_/g, " ")}
                        {t.exits.length > 1 ? <span className="text-mutedText font-normal"> +{t.exits.length - 1}</span> : null}
                      </td>
                    </tr>
                  ))}
                  {(!history || history.trades.length === 0) && (
                    <tr>
                      <td colSpan={9} className="py-8 text-center text-mutedText text-xs font-mono">
                        No finished trades {historyDays === 1 ? "today" : historyDays ? `in the last ${historyDays} days` : "yet"}.
                        Trades appear here once they close (stop loss, target, or expiry day). Open and carried trades are on Overview and Paper Trading.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>

            <div className="bg-surface border border-surfaceBorder rounded-lg p-3">
              <h3 className="font-bold text-sm text-white">Fill-by-Fill Log &amp; Charges (this session)</h3>
              <p className="text-xs text-mutedText font-mono mt-0.5">
                Full breakdown of brokerage, STT, exchange turnover fees, GST, and SEBI charges.
              </p>
            </div>

            <div className="bg-surface border border-surfaceBorder rounded-lg overflow-x-auto">
              <table className="w-full text-left text-xs font-mono">
                <thead className="bg-surfaceHover/80 text-mutedText uppercase">
                  <tr>
                    <th className="py-2.5 px-3">#</th>
                    <th className="py-2.5 px-3">Symbol</th>
                    <th className="py-2.5 px-3">Side</th>
                    <th className="py-2.5 px-3">Qty</th>
                    <th className="py-2.5 px-3">Fill Price</th>
                    <th className="py-2.5 px-3">Brokerage</th>
                    <th className="py-2.5 px-3">Total Charges</th>
                    <th className="py-2.5 px-3">Net Realized P&L</th>
                    <th className="py-2.5 px-3">Exit Reason</th>
                    <th className="py-2.5 px-3">Timestamp</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-surfaceBorder">
                  {paperTrades.map((t) => (
                    <tr key={t.id} className="hover:bg-surfaceHover/50 transition">
                      <td className="py-2.5 px-3 text-mutedText">{t.id}</td>
                      <td className="py-2.5 px-3 font-bold text-white">{t.symbol}</td>
                      <td className="py-2.5 px-3 font-semibold">{t.side}</td>
                      <td className="py-2.5 px-3 tabular-nums">{t.quantity}</td>
                      <td className="py-2.5 px-3 tabular-nums">₹{t.price.toFixed(2)}</td>
                      <td className="py-2.5 px-3 text-mutedText tabular-nums">₹{t.brokerage.toFixed(2)}</td>
                      <td className="py-2.5 px-3 text-amber-400 tabular-nums">₹{t.total_charges.toFixed(2)}</td>
                      <td
                        className={`py-2.5 px-3 font-bold tabular-nums ${
                          t.net_realized_pnl >= 0 ? "text-bullish" : "text-bearish"
                        }`}
                      >
                        {t.net_realized_pnl >= 0 ? "+" : ""}₹{t.net_realized_pnl.toFixed(2)}
                      </td>
                      <td className="py-2.5 px-3 font-semibold text-warning">{t.exit_reason || "FILL"}</td>
                      <td className="py-2.5 px-3 text-mutedText">{new Date(t.executed_at).toLocaleTimeString()}</td>
                    </tr>
                  ))}
                  {paperTrades.length === 0 && (
                    <tr>
                      <td colSpan={10} className="py-8 text-center text-mutedText text-xs font-mono">
                        No closed trades yet.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* ======================= TAB 10: SETTINGS & DAILY ROUTINE ======================= */}
        {activeTab === "settings" && (
          <div className="space-y-4 max-w-4xl mx-auto">
            {/* Daily OneDrive backup */}
            <div className="bg-surface border border-surfaceBorder rounded-lg p-4 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="font-bold text-sm text-white">OneDrive Backup</h3>
                  <p className="text-mutedText font-mono mt-0.5">
                    Trade history, open positions and settings are copied to OneDrive every weekday at {backup?.time ?? "15:45"} ·
                    daily copies kept {backup?.keep_days ?? 60} days · no login tokens are copied
                  </p>
                </div>
                <button
                  onClick={handleBackupNow}
                  className="px-3 py-1.5 rounded text-xs font-semibold bg-bullish/10 text-bullish border border-bullish/40 hover:bg-bullish hover:text-black transition"
                >
                  Back up now
                </button>
              </div>
              <div className="mt-2 font-mono text-mutedText space-y-0.5">
                <div>Folder: <span className="text-lightText">{backup?.folder ?? (backup ? "OneDrive not found on this Mac" : "…")}</span></div>
                <div>
                  Last backup:{" "}
                  <span className="text-lightText">
                    {backup?.last ? `${new Date(backup.last.backed_up_at).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" })} · ${backup.last.files} files` : "none since the backend started"}
                  </span>
                </div>
                {backup?.error && <div className="text-bearish">Last error: {backup.error}</div>}
                {backupMsg && <div className="text-warning">{backupMsg}</div>}
              </div>
            </div>

            {/* Daily Routine Guide */}
            <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
              <h3 className="font-bold text-sm text-white flex items-center space-x-2 mb-2">
                <Clock className="w-4 h-4 text-warning" />
                <span>How to Open & Run TradePilot Everyday (Asia/Kolkata Schedule)</span>
              </h3>
              <p className="text-xs text-mutedText font-mono mb-4">
                TradePilot runs automatically according to the official Indian market timetable:
              </p>

              <div className="space-y-3 text-xs font-mono">
                <div className="p-3 rounded bg-background border border-surfaceBorder flex items-start space-x-3">
                  <span className="px-2 py-0.5 rounded bg-surfaceHover text-warning font-bold">8:45 AM IST</span>
                  <div>
                    <div className="font-bold text-white">System Pre-Init & Authentication</div>
                    <div className="text-mutedText">
                      Open TradePilot by double-clicking the icon on your Desktop. Backend boots, verifies Upstox token,
                      and refreshes the instrument master.
                    </div>
                  </div>
                </div>

                <div className="p-3 rounded bg-background border border-surfaceBorder flex items-start space-x-3">
                  <span className="px-2 py-0.5 rounded bg-surfaceHover text-warning font-bold">9:00 AM IST</span>
                  <div>
                    <div className="font-bold text-white">Pre-Market Open Monitoring</div>
                    <div className="text-mutedText">
                      Pre-open market prices, index equilibrium levels, and options scanners calibrate.
                    </div>
                  </div>
                </div>

                <div className="p-3 rounded bg-background border border-surfaceBorder flex items-start space-x-3">
                  <span className="px-2 py-0.5 rounded bg-bullishLight text-bullish font-bold">9:15 AM IST</span>
                  <div>
                    <div className="font-bold text-white">Market Opens – Live Scanning & Signals Active</div>
                    <div className="text-mutedText">
                      Live candle aggregation begins across all 9 timeframes. SwiftTrend reversal boundaries evaluate on
                      every tick, generating BUY & SELL signals with entry, SL, and 3 targets.
                    </div>
                  </div>
                </div>

                <div className="p-3 rounded bg-background border border-surfaceBorder flex items-start space-x-3">
                  <span className="px-2 py-0.5 rounded bg-bearishLight text-bearish font-bold">3:30 PM IST</span>
                  <div>
                    <div className="font-bold text-white">Session Close & Daily Analytics</div>
                    <div className="text-mutedText">
                      Scanning stops, daily candles finalize, paper positions are evaluated according to EOD policy, and
                      performance reports save.
                    </div>
                  </div>
                </div>
              </div>
            </div>

            {/* Quick 1-Click Launch Options */}
            <div className="bg-surface border border-surfaceBorder rounded-lg p-4">
              <h3 className="font-bold text-sm text-white mb-2">Desktop Launch Shortcuts</h3>
              <div className="space-y-2 text-xs font-mono text-mutedText">
                <p>
                  ● <strong>Desktop App:</strong> Double-click <code className="text-white">TradePilot.app</code> on your Desktop.
                </p>
                <p>
                  ● <strong>Terminal Shell:</strong> Double-click <code className="text-white">TradePilot.command</code> on your Desktop.
                </p>
                <p>
                  ● <strong>Automated 9:00 AM Startup:</strong> Run <code className="text-white">./setup_autostart.sh</code> in your terminal to automatically wake and open TradePilot every weekday morning!
                </p>
              </div>
            </div>
          </div>
        )}
      </main>

      {posChart && (
        <PositionChartModal
          key={posChart.id}
          positionId={posChart.id}
          initialView={posChart.view}
          isOption={posChart.isOption}
          onClose={() => setPosChart(null)}
        />
      )}

      {/* Live news pop-ups (bottom right) */}
      {newsToasts.length > 0 && (
        <div className="fixed bottom-4 right-4 z-50 flex flex-col gap-2 w-[380px] max-w-[calc(100vw-2rem)]">
          {newsToasts.map((n) => (
            <div
              key={n.id}
              className={`bg-surface shadow-xl rounded-lg p-3 text-xs border ${n.block_deal ? "border-bearish ring-1 ring-bearish/40" : "border-warning/50"}`}
            >
              <div className="flex items-center justify-between gap-2 mb-1">
                <span className={`flex items-center gap-1.5 font-bold ${n.block_deal ? "text-bearish" : "text-warning"}`}>
                  <Radio className="w-3.5 h-3.5" /> {n.block_deal ? "BLOCK DEAL" : n.kind === "EXCHANGE" ? "NSE filing" : n.source}
                  {n.symbols.map((sym) => (
                    <span key={sym} className="px-1.5 rounded bg-surfaceHover text-lightText font-mono text-[10px]">
                      {sym}
                      {n.held.includes(sym) ? " · HELD" : n.high_volume.includes(sym) ? " · HIGH VOL" : ""}
                    </span>
                  ))}
                </span>
                <button onClick={() => setNewsToasts((t) => t.filter((x) => x.id !== n.id))} className="text-mutedText hover:text-white" title="Dismiss">
                  <XCircle className="w-3.5 h-3.5" />
                </button>
              </div>
              <button
                onClick={() => {
                  markNewsSeen();
                  setActiveTab("news");
                  setNewsToasts((t) => t.filter((x) => x.id !== n.id));
                }}
                className="text-left text-lightText hover:text-white"
              >
                {n.title}
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
