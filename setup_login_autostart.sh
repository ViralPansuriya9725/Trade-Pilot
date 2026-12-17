#!/bin/bash
# ==============================================================================
# TradePilot: start at every login (macOS LaunchAgent com.tradepilot.login)
#
# The 08:45 weekday job (com.tradepilot.morning) only runs if the Mac is on or
# asleep at 08:45; a Mac that was switched off misses it. This login item opens
# ~/Desktop/TradePilot.app each time you log in (after a boot or restart, any
# day). Servers already running are left alone and the dashboard tab is reused.
#
#   bash setup_login_autostart.sh            install (or reinstall)
#   bash setup_login_autostart.sh remove     uninstall
# ==============================================================================

LABEL="com.tradepilot.login"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
APP="$HOME/Desktop/TradePilot.app"

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null

if [ "$1" = "remove" ]; then
    rm -f "$PLIST"
    echo "TradePilot will no longer start at login."
    exit 0
fi

if [ ! -d "$APP" ]; then
    echo "TradePilot.app not found on the Desktop ($APP)." >&2
    exit 1
fi

mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>$LABEL</string>
    <!-- Starts TradePilot each time you log in (after a boot or restart), any day, so a Mac that was switched
         off at 08:45 still trades once it is on. Goes through the Desktop app, which may run from ~/Documents.
         Servers already running are left alone; the dashboard tab is reused. -->
    <key>ProgramArguments</key>
    <array>
        <string>/usr/bin/open</string>
        <string>$APP</string>
    </array>
    <key>RunAtLoad</key><true/>
    <key>StandardErrorPath</key><string>/tmp/tradepilot_login.err</string>
</dict>
</plist>
EOF

plutil -lint "$PLIST" >/dev/null || exit 1
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "TradePilot will now start every time you log in."
