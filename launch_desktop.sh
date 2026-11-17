#!/bin/bash
# ==============================================================================
# TradePilot Desktop Launcher
# Automated Indian Stock Market Intelligence & Paper Trading Terminal
# ==============================================================================

PROJECT_DIR="/Users/viralpansuriya/Documents/DASHBOARD TRADING VIEW"
cd "$PROJECT_DIR" || exit 1

echo "====================================================="
echo "   TRADEPILOT – STARTING DESKTOP TRADING TERMINAL    "
echo "====================================================="

# 1. Start Backend if not already running on port 8000
if ! lsof -i :8000 -sTCP:LISTEN >/dev/null 2>&1; then
    echo "[1/2] Starting TradePilot Backend (port 8000)..."
    PYTHONPATH="$PROJECT_DIR/backend" "$PROJECT_DIR/backend/venv/bin/uvicorn" app.main:app --host 127.0.0.1 --port 8000 > /tmp/tradepilot_backend.log 2>&1 &
    sleep 2
else
    echo "[1/2] TradePilot Backend is already active on port 8000."
fi

# 2. Start Frontend if not already running on port 3000
if ! lsof -i :3000 -sTCP:LISTEN >/dev/null 2>&1; then
    echo "[2/2] Starting TradePilot Frontend (port 3000)..."
    cd "$PROJECT_DIR/frontend" || exit 1
    npm start > /tmp/tradepilot_frontend.log 2>&1 &
    sleep 2
else
    echo "[2/2] TradePilot Frontend is already active on port 3000."
fi

# 3. Launch Desktop Trading Window
#    If today's Upstox login is missing, open the Upstox login first; it returns to the dashboard.
URL="http://localhost:3000"
for _ in $(seq 1 20); do
    curl -s -o /dev/null http://127.0.0.1:8000/api/v1/system/upstox/status && break
    sleep 1
done
if curl -s http://127.0.0.1:8000/api/v1/system/upstox/status | grep -q '"needs_login":true'; then
    echo "Upstox login needed today - opening Upstox login..."
    URL="http://localhost:8000/api/v1/system/upstox/login"
fi

echo "Opening TradePilot..."
if [ -d "/Applications/Google Chrome.app" ]; then
    open -n -a "Google Chrome" --args "--app=$URL" || open "$URL"
else
    open "$URL"
fi

echo "TradePilot is running! Access anytime at: http://localhost:3000"
