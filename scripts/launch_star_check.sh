#!/usr/bin/env bash
set -euo pipefail

# Launch Chromium (star-check web) and PiScanQRCode in top/bottom 50-50 split on labwc Wayland
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"

source "$PROJECT_DIR/.venv/bin/activate"

LABWC_PID="$(pgrep -x labwc | head -n1 || true)"
SHOULD_CFG=0
if [[ -n "$LABWC_PID" ]] || [[ -d "$HOME/.config/labwc" ]]; then
  SHOULD_CFG=1
fi

read -r CFG_URL CFG_PORT SCR_W SCR_H TOP_H STATUS < <(
  python -c '
from pathlib import Path
import sys
from piscan.config import load_config

project_dir = Path(sys.argv[1])
should_cfg = sys.argv[2] == "1"
c = load_config()
status = "SKIPPED"
if should_cfg:
    sys.path.insert(0, str(project_dir / "scripts"))
    from configure_labwc_split import apply_split_rules
    changed = apply_split_rules(
        Path.home() / ".config/labwc/rc.xml",
        screen_w=c.display.width,
        screen_h=c.display.height,
        top_h=c.display.overlay_height,
    )
    status = "CHANGED" if changed else "UNCHANGED"
print(c.web.url, c.web.cdp_port, c.display.width, c.display.height, c.display.overlay_height, status)
' "$PROJECT_DIR" "$SHOULD_CFG"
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

# Reconfigure labwc only if rc.xml changed (prevents re-triggering labwc autostart on boot)
if [[ "$STATUS" == "CHANGED" ]] && [[ -n "$LABWC_PID" ]]; then
  LABWC_PID="$LABWC_PID" labwc --reconfigure || kill -HUP "$LABWC_PID" || true
fi

CHROMIUM_BIN="$(command -v chromium || command -v chromium-browser || true)"
if [[ -n "$CHROMIUM_BIN" ]]; then
  (
    # Wait briefly for Wi-Fi/network on fresh boot without blocking scanner startup
    for _ in $(seq 1 10); do
      if ip route get 1.1.1.1 >/dev/null 2>&1; then
        break
      fi
      sleep 1
    done
    exec "$CHROMIUM_BIN" \
      --user-data-dir="$HOME/.config/chromium-piscan" \
      --remote-debugging-port="$CDP_PORT" \
      --remote-allow-origins="*" \
      --ozone-platform=wayland \
      --window-position="0,${TOP_H}" \
      --window-size="${SCR_W},${BOTTOM_H}" \
      --app="$WEB_URL" \
      >/dev/null 2>&1
  ) &
else
  echo "[WARN] Chromium not found; starting scanner only."
fi

exec python -m piscan.app
