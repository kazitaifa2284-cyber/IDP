#!/usr/bin/env bash
# EcoClass: Smart Energy Saver — One-Step Raspberry Pi 4 Setup Script
# Run on Raspberry Pi OS (64-bit or 32-bit Bookworm/Bullseye):
#   chmod +x scripts/setup_pi.sh && ./scripts/setup_pi.sh

set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
echo "=== Setting up EcoClass in ${PROJECT_DIR} ==="

echo "[1/5] Updating apt packages and installing system GPIO/I2C dependencies..."
sudo apt-get update
sudo apt-get install -y python3-venv python3-pip python3-dev libgpiod2 i2c-tools

echo "[2/5] Enabling I2C bus for ADS1115 ADC..."
sudo raspi-config nonint do_i2c 0 || true

echo "[3/5] Creating Python virtual environment (.venv)..."
cd "${PROJECT_DIR}"
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements-pi.txt

echo "[4/5] Scanning I2C bus (ADS1115 should appear at 0x48 once wired)..."
i2cdetect -y 1 || true

echo "[5/5] Setup complete!"
echo ""
echo "Next steps:"
echo "  1. Test hardware one by one : source .venv/bin/activate && python scripts/hardware_selftest.py"
echo "  2. Run live on Pi 4         : source .venv/bin/activate && python run.py --mode pi --host 0.0.0.0 --port 5000"
echo "  3. Optional boot autostart  : sudo cp scripts/ecoclass.service /etc/systemd/system/ && sudo systemctl enable --now ecoclass"
