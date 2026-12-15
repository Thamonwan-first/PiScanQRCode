#!/usr/bin/env bash
set -euo pipefail

# Launch Chromium (star-check web) and PiScanQRCode in top/bottom 50-50 split on labwc Wayland
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"

source "$PROJECT_DIR/.venv/bin/activate"

read -r CFG_URL CFG_PORT SCR_W SCR_H TOP_H < <(
  python -c "from piscan.config import load_config; c = load_config(); print(c.web.url, c.web.cdp_port, c.display.width, c.display.height, c.display.overlay_height)"
)

WEB_URL="${1:-$CFG_URL}"
CDP_PORT="${CFG_PORT:-9222}"
BOTTOM_H=$((SCR_H - TOP_H))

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

# Configure labwc window rules only if changed (prevents re-triggering labwc autostart on boot)
LABWC_PID="$(pgrep -x labwc | head -n1 || true)"
if [[ -n "$LABWC_PID" ]] || [[ -d "$HOME/.config/labwc" ]]; then
  STATUS="$(
    python "$PROJECT_DIR/scripts/configure_labwc_split.py" \
      --width "$SCR_W" \
      --height "$SCR_H" \
      --top-height "$TOP_H"
  )"
  if [[ "$STATUS" == "CHANGED" ]] && [[ -n "$LABWC_PID" ]]; then
    LABWC_PID="$LABWC_PID" labwc --reconfigure || kill -HUP "$LABWC_PID" || true
  fi
fi

# Wait briefly for Wi-Fi/network on fresh boot before opening star-check page
for _ in $(seq 1 10); do
  if ip route get 1.1.1.1 >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

CHROMIUM_BIN="$(command -v chromium || command -v chromium-browser || true)"
if [[ -n "$CHROMIUM_BIN" ]]; then
  "$CHROMIUM_BIN" \
    --user-data-dir="$HOME/.config/chromium-piscan" \
    --remote-debugging-port="$CDP_PORT" \
    --remote-allow-origins="*" \
    --ozone-platform=wayland \
    --window-position="0,${TOP_H}" \
    --window-size="${SCR_W},${BOTTOM_H}" \
    --app="$WEB_URL" \
    >/dev/null 2>&1 &
  sleep 2
else
  echo "[WARN] Chromium not found; starting scanner only."
fi

exec python -m piscan.app
