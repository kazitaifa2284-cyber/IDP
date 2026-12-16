# EcoClass: Smart Energy Saver

**Raspberry Pi 4 & Python IoT Classroom Automation System**  
Integrated Design Project (IDP) — CSE-3200/4100, Bangladesh Army University of Engineering & Technology (BAUET)

## Software Architecture

EcoClass uses a clean **Hardware Abstraction Layer (HAL)** so the **exact same Python automation engine** runs both:
- **Laptop Simulation Mode (`--mode sim`)** — Test and demo every feature immediately on Windows/macOS/Linux without physical Pi hardware.
- **Raspberry Pi 4 Hardware Mode (`--mode pi`)** — Drives physical HC-SR501 PIR, LDR digital module, DHT11/22, MQ-135 via ADS1115 I2C ADC (with 10kΩ/20kΩ voltage divider), 4-channel optocoupler relay module, PWM fan driver, emergency push button, buzzer, and red LED.

### Key Software Features
1. **3-Reading PIR Debounce Filter**: Rejects 1- or 2-reading transient spikes (`PIR_GLITCH_FILTERED` event logged) and confirms presence only after 3 consecutive HIGH readings.
2. **LDR Daylight Suppression**: Automatically keeps lights OFF when ambient daylight is sufficient, even while the classroom is occupied.
3. **Dynamic PWM Fan Speed Control**: Scales Main DC Fan duty cycle (`0%`, `40%`, `70%`, `100%`) using calibrated DHT11/22 temperature readings.
4. **Smart Exhaust Ventilation**: Activates the DC Exhaust Fan based on occupancy + high temperature ($\ge 30^\circ\text{C}$) OR poor MQ-135 air quality ($\ge 1000\text{ ppm}$ via ADS1115), plus automatic hazardous-air purge ($\ge 1500\text{ ppm}$).
5. **Adjustable Auto-Shutdown Timeout**: Defaults to **600 seconds (10 minutes)** when vacant (live-adjustable down to 10s for quick IDP defense demonstrations).
6. **Teacher Emergency Alert Latch**: Pressing the emergency push button (or dashboard emergency trigger) immediately activates the **Buzzer + Red LED** and displays a flashing alert banner until explicitly acknowledged/reset.
7. **Live Web Dashboard, SQLite Logger & CSV Export**: Real-time charts, interactive laptop simulator presets, manual override mode, reference-thermometer calibration offset, energy savings tracker (Watts, Wh, BDT), and one-click CSV export for your IDP report.

## Quick Start (Laptop Simulation Mode)

```powershell
# From the project root folder:
python run.py
```
Then open **http://localhost:5000** in your browser.

### Useful Launch Options
```powershell
# Fast 15-second auto-shutdown timeout for live defense demo:
python run.py --mode sim --timeout 15

# Headless terminal/CLI mode (no browser needed):
python run.py --mode sim --cli

# Live Raspberry Pi 4 Hardware Mode:
python run.py --mode pi --host 0.0.0.0 --port 5000
```

## Run Automated Tests

```powershell
python -m unittest discover -s tests -v
```

## Documentation
- [Raspberry Pi 4 GPIO Pinout & Wiring Guide](docs/PINOUT_AND_WIRING.md)
- [Raspberry Pi OS, VS Code Remote-SSH & Calibration Guide](docs/RASPBERRY_PI_SETUP.md)
