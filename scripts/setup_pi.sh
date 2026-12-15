#!/usr/bin/env bash
set -euo pipefail

# Setup script for Raspberry Pi 5 (8GB) + Raspberry Pi OS Bookworm 64-bit
# Hardware: AI HAT+ 26 TOPS (Hailo-8), Camera Module 3 (IMX708), 7" Touch Display

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"

echo "=== [1/5] Checking PCIe Gen3 setting in /boot/firmware/config.txt ==="
BOOT_CFG="/boot/firmware/config.txt"
if [[ -f "$BOOT_CFG" ]]; then
  if ! grep -qE '^\s*dtparam=pciex1_gen=3' "$BOOT_CFG"; then
    echo "[WARN] dtparam=pciex1_gen=3 not found in $BOOT_CFG."
    echo "       Add the following lines to $BOOT_CFG and reboot for full 26 TOPS PCIe Gen3 speed:"
    echo "         dtparam=pciex1"
    echo "         dtparam=pciex1_gen=3"
  else
    echo "[OK] PCIe Gen3 enabled."
  fi
fi

echo "=== [2/5] Installing Bookworm system packages ==="
sudo apt update
sudo apt install -y \
  hailo-all \
  python3-picamera2 \
  python3-libcamera \
  python3-opencv \
  python3-venv \
  python3-pip \
  python3-gpiozero \
  libxcb-cursor0 \
  alsa-utils \
  cmake \
  g++

echo "=== [3/5] Verifying Hailo-8 AI HAT+ and Camera Module 3 ==="
if command -v hailortcli >/dev/null 2>&1; then
  hailortcli fw-control identify || echo "[WARN] Hailo device not ready yet (reboot may be required after installing hailo-all)."
fi
if [[ -d /usr/share/hailo-models ]]; then
  echo "Available Hailo models:"
  ls -1 /usr/share/hailo-models/*.hef 2>/dev/null || echo "  (no .hef files found in /usr/share/hailo-models)"
fi
if command -v rpicam-hello >/dev/null 2>&1; then
  rpicam-hello --list-cameras || true
fi

echo "=== [4/5] Creating Python venv (--system-site-packages) ==="
if [[ ! -d .venv ]]; then
  python3 -m venv --system-site-packages .venv
fi
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements-pi.txt
pip install -e . --no-deps

echo "=== [5/6] Disabling screen blanking for 24/7 kiosk display ==="
if command -v raspi-config >/dev/null 2>&1; then
  sudo raspi-config nonint do_blanking 1 || echo "[WARN] Could not set do_blanking via raspi-config."
fi

echo "=== [6/6] Done! ==="
echo "Next steps:"
echo "  1. If needed, copy config/production.yaml.example -> config/production.yaml and set api.enabled: true + api.url."
echo "     (Or put PISCAN_API_URL / PISCAN_API_TOKEN inside .env)"
echo "  2. Run app: source .venv/bin/activate && python -m piscan.app"
echo "  3. Optional auto-start: cp scripts/piscan.service ~/.config/systemd/user/ && systemctl --user enable --now piscan.service"
