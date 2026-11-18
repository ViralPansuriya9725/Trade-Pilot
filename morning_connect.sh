#!/bin/bash
# ==============================================================================
# TradePilot morning start (run by launchd at 08:45 on weekdays)
#  1. starts the backend + dashboard (launch_desktop.sh)
#  2. skips NSE holidays
#  3. if today's Upstox login is missing, opens the Upstox login page and alerts you;
#     you enter OTP + PIN yourself (they are never stored). Re-alerts until 09:10.
# ==============================================================================

PROJECT_DIR="/Users/viralpansuriya/Documents/DASHBOARD TRADING VIEW"
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
API="http://127.0.0.1:8000/api/v1"
LOGIN_URL="$API/system/upstox/login"
LOG=/tmp/tradepilot_morning.log

log() { echo "$(date '+%F %T') $*" >> "$LOG"; }
notify() { osascript -e "display notification \"$2\" with title \"TradePilot\" subtitle \"$1\" sound name \"Glass\"" >/dev/null 2>&1; }
status_field() {  # status_field <path> <python expr on d>
    curl -s -m 10 "$API$1" | /usr/bin/python3 -c "import json,sys
try:
    d=json.load(sys.stdin); print($2)
except Exception:
    print('')" 2>/dev/null
}

# Weekends: nothing to do
dow=$(date +%u)
if [ "$dow" -ge 6 ]; then log "weekend, skipping"; exit 0; fi

log "starting TradePilot"
# Start through the Desktop app: it has macOS permission to run from ~/Documents,
# which a launchd job does not. It starts both servers and opens the dashboard.
open "$HOME/Desktop/TradePilot.app" >> "$LOG" 2>&1 || log "could not open TradePilot.app"

# wait for the backend
for _ in $(seq 1 30); do
    curl -s -m 3 -o /dev/null "$API/system/health" && break
    sleep 2
done

if [ "$(status_field /market/status "d.get('is_trading_holiday')")" = "True" ]; then
    log "NSE holiday, no login needed"
    notify "Market holiday" "NSE is closed today. TradePilot is open but won't trade."
    exit 0
fi

needs_login() { [ "$(status_field /system/upstox/status "d.get('connected')")" != "True" ]; }

if ! needs_login; then
    log "Upstox already connected"
    notify "Upstox connected" "Live data is on. PDH breakout trading is active."
    exit 0
fi

log "Upstox login needed, opening login page"
if [ -d "/Applications/Google Chrome.app" ]; then
    open -a "Google Chrome" "$LOGIN_URL"
else
    open "$LOGIN_URL"
fi
notify "Connect Upstox now" "Login page is open: enter OTP + PIN before 9:15."

# Remind every 5 minutes until connected or 09:10
while needs_login; do
    if [ "$(date +%H%M)" -ge 0910 ]; then
        log "still not connected at 09:10"
        notify "Upstox NOT connected" "Market opens at 9:15. Click CONNECT UPSTOX in TradePilot."
        exit 0
    fi
    sleep 300
    needs_login && notify "Upstox still not connected" "Enter OTP + PIN on the Upstox page to start trading."
done
log "Upstox connected"
notify "Upstox connected" "Live data is on. PDH breakout trading is active."
