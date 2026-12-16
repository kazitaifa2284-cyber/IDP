# Raspberry Pi 4 OS, VS Code Remote-SSH & Calibration Guide

## Step 1: Flash Raspberry Pi OS (with microSD Card + USB Reader)
1. Download and open **Raspberry Pi Imager** on your laptop.
2. Choose Device: **Raspberry Pi 4**.
3. Choose OS: **Raspberry Pi OS (64-bit)** (or Lite if using strictly headless SSH).
4. Choose Storage: your **16GB+ microSD card** via USB card reader.
5. Click **Edit Settings (OS Customisation)** before writing:
   - Hostname: `ecoclass` (so you can reach it at `ecoclass.local`)
   - Username & Password: e.g. `pi` / your chosen password
   - Configure Wireless LAN: enter your **Wi-Fi Router SSID & Password** (same Wi-Fi as laptop)
   - Services tab: Enable **SSH** (Use password authentication)
6. Write the image, insert microSD into Raspberry Pi 4, and power it with the **5V 3A USB-C adapter**.

## Step 2: Connect from Laptop via VS Code Remote-SSH
1. Install the **Remote - SSH** extension in VS Code on your laptop.
2. Open PowerShell and verify connection:
   ```powershell
   ssh pi@ecoclass.local
   ```
   *(If `ecoclass.local` does not resolve, check the Pi's IP address on your Wi-Fi router admin page, e.g. `ssh pi@192.168.0.105`.)*
3. Copy this `ecoclass` folder to `/home/pi/ecoclass` (via `scp -r` or GitHub clone).
4. In VS Code: press `Ctrl+Shift+P` -> **Remote-SSH: Connect to Host** -> `pi@ecoclass.local` -> Open Folder `/home/pi/ecoclass`.

## Step 3: Install Dependencies & Verify Hardware
Run inside the Pi terminal:
```bash
cd ~/ecoclass
chmod +x scripts/setup_pi.sh
./scripts/setup_pi.sh
```

Verify ADS1115 is detected on I2C (`0x48`):
```bash
i2cdetect -y 1
```

Run the interactive component self-test:
```bash
source .venv/bin/activate
python scripts/hardware_selftest.py
```

## Step 4: Run EcoClass Live & View Dashboard from Laptop/Phone
```bash
source .venv/bin/activate
python run.py --mode pi --host 0.0.0.0 --port 5000
```
Open your laptop or mobile browser (connected to the same Wi-Fi router) and visit:
`http://ecoclass.local:5000` (or `http://<PI_IP>:5000`).

## Step 5: DHT Calibration & Energy Meter Verification (IDP Report Data)
- **DHT Calibration (Reference Thermometer)**:
  1. Place your **Reference Thermometer** next to the DHT11/22 for 5 minutes.
  2. Calculate `offset = Reference_Temp - DHT_Reading` (e.g., if reference reads `28.2°C` and DHT reads `27.5°C`, offset = `+0.7`).
  3. Enter `+0.7` into **DHT Calibration Offset** on the Dashboard (or `TEMP_CALIBRATION_OFFSET_C` in `ecoclass/config.py`).
- **Energy Savings Measurement (Plug-in Energy Meter)**:
  1. Run a 30-minute baseline trial with all loads continuously ON and record Wh on the plug-in energy meter.
  2. Run a 30-minute EcoClass automated trial (with vacant intervals, daylight, and temperature changes).
  3. Click **Export CSV** on the EcoClass Dashboard to get timestamped telemetry (`ecoclass_telemetry.csv`) to plot charts directly in your BAUET Word report!
