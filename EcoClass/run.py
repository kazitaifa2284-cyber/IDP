"""Main entry point for EcoClass: Smart Energy Saver.

Usage examples:
  # 1. Laptop Simulation Mode + Web Dashboard (default, works on Windows/Mac/Linux):
  python run.py

  # 2. Laptop Demo with fast 15-second auto-shutdown timeout:
  python run.py --mode sim --timeout 15

  # 3. Real Raspberry Pi 4 Hardware Mode + Web Dashboard (accessible over LAN):
  python run.py --mode pi --host 0.0.0.0 --port 5000

  # 4. Headless Terminal / CLI Mode (no web server):
  python run.py --mode sim --cli
"""

import argparse
import logging
import signal
import sys
import time

from ecoclass.config import DEFAULTS
from ecoclass.core.controller import EcoClassController
from ecoclass.core.storage import EcoClassStorage
from ecoclass.hardware import create_hardware
from ecoclass.models import ControlSettings


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="EcoClass: Smart Energy Saver — Raspberry Pi 4 IoT Classroom Automation"
    )
    parser.add_argument(
        "--mode",
        choices=["sim", "pi"],
        default="sim",
        help="Execution mode: 'sim' for Laptop Simulator (default), 'pi' for Raspberry Pi 4 GPIO/I2C.",
    )
    parser.add_argument(
        "--host",
        default="0.0.0.0",
        help="Web dashboard bind host (default: 0.0.0.0).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=5000,
        help="Web dashboard port (default: 5000).",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEFAULTS.AUTO_SHUTDOWN_TIMEOUT_SEC,
        help="Auto-shutdown timeout in seconds when vacant (default: 600 = 10 min).",
    )
    parser.add_argument(
        "--debounce",
        type=int,
        default=DEFAULTS.PIR_DEBOUNCE_READINGS,
        help="Consecutive PIR HIGH readings required to confirm presence (default: 3).",
    )
    parser.add_argument(
        "--cli",
        action="store_true",
        help="Run in headless terminal mode (without Flask web dashboard).",
    )
    return parser.parse_args()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%H:%M:%S",
    )
    args = parse_args()

    hardware = create_hardware(mode=args.mode)
    storage = EcoClassStorage()
    settings = ControlSettings(
        pir_debounce_readings=args.debounce,
        auto_shutdown_timeout_sec=args.timeout,
        temp_fan_low_c=DEFAULTS.TEMP_FAN_LOW_C,
        temp_fan_med_c=DEFAULTS.TEMP_FAN_MED_C,
        temp_fan_high_c=DEFAULTS.TEMP_FAN_HIGH_C,
        exhaust_temp_threshold_c=DEFAULTS.EXHAUST_TEMP_THRESHOLD_C,
        exhaust_aqi_ppm_threshold=DEFAULTS.EXHAUST_AQI_PPM_THRESHOLD,
        temp_calibration_offset_c=DEFAULTS.TEMP_CALIBRATION_OFFSET_C,
    )
    controller = EcoClassController(hardware=hardware, storage=storage, settings=settings)

    def _handle_exit(signum, frame):
        print("\nShutting down EcoClass safely...")
        controller.stop()
        storage.close()
        sys.exit(0)

    signal.signal(signal.SIGINT, _handle_exit)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_exit)

    if args.cli:
        print("=" * 72)
        print(f"EcoClass: Smart Energy Saver [CLI MODE | {args.mode.upper()}]")
        print("Press Ctrl+C to safely turn off all outputs and exit.")
        print("=" * 72)
        try:
            while True:
                snap = controller.step()
                s = snap.sensors
                a = snap.actuators
                print(
                    f"[{'OCC' if snap.occupied else 'VAC'}] "
                    f"PIR={int(s.pir_raw)}({snap.pir_debounce_count}/{snap.settings.pir_debounce_readings}) | "
                    f"LDR={'DAY' if s.is_daylight else 'DRK'} | "
                    f"T={s.temperature_c:4.1f}C H={s.humidity_pct:3.0f}% | "
                    f"MQ135={s.air_quality_ppm:5.0f}ppm({s.air_quality_status}) | "
                    f"LIGHT={'ON ' if a.light_on else 'OFF'} FAN={a.fan_pwm_pct:3d}% "
                    f"EXH={'ON ' if a.exhaust_on else 'OFF'} | "
                    f"EMERG={'YES' if snap.emergency_active else 'NO '} | "
                    f"SAVE={snap.energy.savings_pct:4.0f}%"
                )
                time.sleep(DEFAULTS.LOOP_INTERVAL_SEC)
        finally:
            controller.stop()
            storage.close()
    else:
        from ecoclass.web.app import create_app

        controller.start_background(interval_sec=DEFAULTS.LOOP_INTERVAL_SEC)
        app = create_app(controller)
        print("=" * 72)
        print(f"EcoClass: Smart Energy Saver [{args.mode.upper()} MODE]")
        print(f"Web Dashboard : http://localhost:{args.port}")
        print(f"Auto-Shutdown : {args.timeout}s | PIR Debounce: {args.debounce} readings")
        print("=" * 72)
        try:
            app.run(host=args.host, port=args.port, debug=False, use_reloader=False)
        finally:
            controller.stop()
            storage.close()


if __name__ == "__main__":
    main()
