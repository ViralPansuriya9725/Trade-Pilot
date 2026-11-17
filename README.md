# TradePilot – Automated Indian Stock Market Intelligence & Paper Trading Platform

TradePilot is an institutional-grade stock intelligence and simulated paper execution platform designed for Indian financial markets (NSE & BSE).

## Key Capabilities
- **Primary Market Data Provider:** Upstox API V3 (Market Feed V3 WebSocket with Protobuf decoding, historical candle ingestion, option chain analytics).
- **Core Indicator:** Exact mathematical implementation of **SwiftTrend** (TradingView Pine Script v6 by `J_K_` under MPL 2.0).
- **Multi-Timeframe Engine:** Simultaneous calculation across 9 timeframes (1m, 3m, 5m, 15m, 30m, 1h, 4h, Daily, Weekly) with a dedicated live MTF matrix.
- **Options Intelligence:** Real-time Greeks (Delta, Gamma, Theta, Vega), Implied Volatility (IV), Put-Call Ratio (PCR), and Max Pain calculator for NIFTY and BANKNIFTY.
- **Automated Paper Trading:** Strict execution simulation with slippage, brokerage, STT and turnover taxes, stop-loss and multiple target tracking (1R, 2R, 3R), risk budget barriers, and emergency controls.
- **Automated Market Scheduler:** Seamless execution adhering to `Asia/Kolkata` exchange schedule (8:45 AM pre-init, 9:00 AM pre-market, 9:15 AM market open, 3:30 PM session close, EOD analytics).
- **Labelled Demo Mode:** Fully functional offline simulation with realistic dynamics when API credentials are unconfigured; live data is never faked.

---

## Documentation Links
- [Technical Architecture](file:///Users/viralpansuriya/Documents/DASHBOARD%20TRADING%20VIEW/docs/ARCHITECTURE.md)
- [Database Schema](file:///Users/viralpansuriya/Documents/DASHBOARD%20TRADING%20VIEW/docs/DATABASE_SCHEMA.md)
- [SwiftTrend & Strategy Guide](file:///Users/viralpansuriya/Documents/DASHBOARD%20TRADING%20VIEW/docs/STRATEGY_DOCUMENTATION.md)
- [REST & WebSocket API Docs](file:///Users/viralpansuriya/Documents/DASHBOARD%20TRADING%20VIEW/docs/API_DOCUMENTATION.md)
- [Deployment Guide](file:///Users/viralpansuriya/Documents/DASHBOARD%20TRADING%20VIEW/docs/DEPLOYMENT.md)
- [Testing & Quality Assurance](file:///Users/viralpansuriya/Documents/DASHBOARD%20TRADING%20VIEW/docs/TESTING.md)

---

## Quickstart

```bash
# 1. Clone & Setup Configuration
cp .env.example .env

# 2. Run with Docker Compose
docker-compose up -d --build
```
Or run backend and frontend separately as documented in [Deployment Guide](file:///Users/viralpansuriya/Documents/DASHBOARD%20TRADING%20VIEW/docs/DEPLOYMENT.md).
