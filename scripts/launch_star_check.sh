#!/usr/bin/env bash
set -euo pipefail

# Launch Chromium (star-check web) alongside PiScanQRCode (top 480x260 Mirror overlay + auto-type)
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"

WEB_URL="${1:-https://webapp.slri.or.th/newyear2027/Administrator/star-check}"

export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
if [[ -z "${WAYLAND_DISPLAY:-}" ]]; then
  for sock in wayland-0 wayland-1; do
    if [[ -e "$XDG_RUNTIME_DIR/$sock" ]]; then
      export WAYLAND_DISPLAY="$sock"
      break
    fi
  done
fi
export QT_QPA_PLATFORM="${QT_QPA_PLATFORM:-wayland}"

CHROMIUM_BIN="$(command -v chromium || command -v chromium-browser || true)"
if [[ -n "$CHROMIUM_BIN" ]]; then
  "$CHROMIUM_BIN" \
    --ozone-platform=wayland \
    --window-position=0,260 \
    --window-size=480,540 \
    --app="$WEB_URL" \
    >/dev/null 2>&1 &
  sleep 2
else
  echo "[WARN] Chromium not found; starting scanner only."
fi

source "$PROJECT_DIR/.venv/bin/activate"
exec python -m piscan.app
