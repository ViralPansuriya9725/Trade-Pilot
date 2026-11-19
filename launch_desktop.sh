#!/bin/bash
# ==============================================================================
# TradePilot Desktop Launcher
# Automated Indian Stock Market Intelligence & Paper Trading Terminal
# ==============================================================================

PROJECT_DIR="/Users/viralpansuriya/Documents/DASHBOARD TRADING VIEW"
# Apps started from Finder/Desktop get a bare PATH; add Homebrew so node/npm are found
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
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
    if ! command -v npm >/dev/null 2>&1; then
        echo "npm not found (looked in /opt/homebrew/bin and /usr/local/bin)" > /tmp/tradepilot_frontend.log
    fi
    npm start >> /tmp/tradepilot_frontend.log 2>&1 &
    sleep 2
else
    echo "[2/2] TradePilot Frontend is already active on port 3000."
fi

# 3. Launch Desktop Trading Window
#    Always open the dashboard; if today's Upstox login is missing it shows a CONNECT UPSTOX button.
URL="http://localhost:3000"
for _ in $(seq 1 20); do
    curl -s -o /dev/null "$URL" && break
    sleep 1
done

echo "Opening TradePilot..."
if [ -d "/Applications/Google Chrome.app" ]; then
    # Open as a normal Chrome tab; reuse the TradePilot tab if one is already open (no duplicates).
    osascript >/dev/null 2>&1 <<EOF || open -a "Google Chrome" "$URL"
tell application "Google Chrome"
    activate
    if (count of windows) = 0 then make new window
    -- main window = the one with the most tabs (old single-tab "--app" windows are ignored)
    set mainW to window 1
    repeat with w in windows
        if (count of tabs of w) > (count of tabs of mainW) then set mainW to w
    end repeat
    -- reuse an existing TradePilot tab in the main window, so there are never duplicates
    set i to 0
    repeat with t in tabs of mainW
        set i to i + 1
        if (URL of t contains "localhost:3000") or (URL of t contains "127.0.0.1:3000") then
            set active tab index of mainW to i
            set index of mainW to 1
            return
        end if
    end repeat
    tell mainW to make new tab with properties {URL:"$URL"}
    set index of mainW to 1
end tell
EOF
else
    open "$URL"
fi

echo "TradePilot is running! Access anytime at: http://localhost:3000"
