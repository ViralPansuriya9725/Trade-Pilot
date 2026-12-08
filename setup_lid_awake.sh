#!/bin/bash
# ==============================================================================
# One-time setup: lets TradePilot keep the Mac awake with the lid closed during
# market hours (KEEP_AWAKE_LID_CLOSED, weekdays KEEP_AWAKE_START-KEEP_AWAKE_END).
#
# Adds a sudo rule that allows exactly two commands without a password:
#     /usr/bin/pmset -a disablesleep 1     (closed-lid sleep off)
#     /usr/bin/pmset -a disablesleep 0     (closed-lid sleep back on)
# Nothing else. TradePilot turns sleep back on outside market hours, when it
# stops, and when the battery is low off the charger.
#
# Run it yourself (it asks for your Mac password):   bash setup_lid_awake.sh
# Undo:                                              bash setup_lid_awake.sh --remove
# ==============================================================================
set -e
RULE=/etc/sudoers.d/tradepilot-sleep
USER_NAME="${TP_USER:-$(id -un)}"   # TP_USER: set when run through the macOS password dialog (as root)

if [ "$1" = "--remove" ]; then
    sudo /usr/bin/pmset -a disablesleep 0
    sudo rm -f "$RULE"
    echo "Removed. The Mac sleeps normally when the lid is closed."
    exit 0
fi

TMP="$(mktemp)"
cat > "$TMP" <<EOF
# TradePilot: closed-lid sleep off/on during market hours (setup_lid_awake.sh)
$USER_NAME ALL=(root) NOPASSWD: /usr/bin/pmset -a disablesleep 1, /usr/bin/pmset -a disablesleep 0
EOF
sudo /usr/sbin/visudo -cf "$TMP"
sudo install -m 0440 -o root -g wheel "$TMP" "$RULE"
rm -f "$TMP"
sudo -n /usr/bin/pmset -a disablesleep 0 && echo "Done. TradePilot will keep the Mac awake with the lid closed during market hours."
