#!/usr/bin/env bash
set -euo pipefail

# Register PiScanQRCode + Chromium star-check split screen to auto-start on Raspberry Pi boot (labwc)
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LABWC_DIR="$HOME/.config/labwc"
AUTOSTART_FILE="$LABWC_DIR/autostart"

mkdir -p "$LABWC_DIR"

# Pre-write labwc split rules so they are active right on boot
"$PROJECT_DIR/.venv/bin/python" "$PROJECT_DIR/scripts/configure_labwc_split.py" >/dev/null

touch "$AUTOSTART_FILE"
# Remove any previous PiScan entry to avoid duplicates
grep -v "launch_star_check.sh" "$AUTOSTART_FILE" > "${AUTOSTART_FILE}.tmp" || true
mv "${AUTOSTART_FILE}.tmp" "$AUTOSTART_FILE"

echo "bash -c 'sleep 2 && exec \"$PROJECT_DIR/scripts/launch_star_check.sh\"' &" >> "$AUTOSTART_FILE"

echo "[OK] Registered autostart in $AUTOSTART_FILE"
echo "     Test with: sudo reboot"
