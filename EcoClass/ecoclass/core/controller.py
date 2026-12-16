"""Core EcoClass classroom automation controller.

Implements:
  - 3-reading PIR debounce filter (prevents false triggers)
  - Adjustable vacant auto-shutdown timeout (default 600s = 10 minutes)
  - LDR ambient daylight light suppression
  - Dynamic PWM fan speed control based on calibrated DHT11/22 temperature
  - Exhaust ventilation control driven by temperature, occupancy, and MQ-135 air quality
  - Latched teacher emergency alert (Buzzer + Red LED) with explicit reset
  - Manual override mode for live demonstration & admin control
"""

from datetime import datetime, timezone
import logging
import threading
import time
from typing import Dict, Optional

from ecoclass.config import DEFAULTS
from ecoclass.core.energy import EnergyTracker
from ecoclass.core.storage import EcoClassStorage
from ecoclass.hardware.base import HardwareInterface
from ecoclass.models import (
    ActuatorState,
    ControlSettings,
    EnergyMetrics,
    SensorReading,
    SystemSnapshot,
)

logger = logging.getLogger("ecoclass.controller")


class EcoClassController:
    """Thread-safe deterministic automation engine for EcoClass: Smart Energy Saver."""

    def __init__(
        self,
        hardware: HardwareInterface,
        storage: Optional[EcoClassStorage] = None,
        settings: Optional[ControlSettings] = None,
        telemetry_log_every_n_ticks: int = 2,
    ) -> None:
        self.hardware = hardware
        self.storage = storage
        self.settings = settings or ControlSettings(
            pir_debounce_readings=DEFAULTS.PIR_DEBOUNCE_READINGS,
            auto_shutdown_timeout_sec=DEFAULTS.AUTO_SHUTDOWN_TIMEOUT_SEC,
            temp_fan_low_c=DEFAULTS.TEMP_FAN_LOW_C,
            temp_fan_med_c=DEFAULTS.TEMP_FAN_MED_C,
            temp_fan_high_c=DEFAULTS.TEMP_FAN_HIGH_C,
            exhaust_temp_threshold_c=DEFAULTS.EXHAUST_TEMP_THRESHOLD_C,
            exhaust_aqi_ppm_threshold=DEFAULTS.EXHAUST_AQI_PPM_THRESHOLD,
            temp_calibration_offset_c=DEFAULTS.TEMP_CALIBRATION_OFFSET_C,
        )
        self.energy = EnergyTracker()
        self._telemetry_every = max(1, int(telemetry_log_every_n_ticks))

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        # Occupancy & debounce state
        self._pir_consecutive_high: int = 0
        self._occupied: bool = False
        self._last_motion_time: Optional[float] = None
        self._last_step_time: Optional[float] = None

        # Emergency latch state
        self._emergency_active: bool = False
        self._emergency_since: Optional[str] = None
        self._emergency_pulse_tick: int = 0

        # Edge-triggered logging trackers
        self._prev_light_on: bool = False
        self._prev_exhaust_on: bool = False
        self._prev_fan_pwm: int = 0
        self._tick_count: int = 0

        self._latest_snapshot = SystemSnapshot(
            mode=self.hardware.mode_name,
            settings=ControlSettings(**self.settings.to_dict()),
        )

        self._log_event(
            "SYSTEM_START",
            f"EcoClass controller started in '{self.hardware.mode_name.upper()}' mode "
            f"(Debounce={self.settings.pir_debounce_readings}, Timeout={self.settings.auto_shutdown_timeout_sec}s).",
        )

    def _log_event(self, event_type: str, message: str, level: str = "INFO") -> None:
        logger.info("[%s] %s: %s", level, event_type, message)
        if self.storage is not None:
            self.storage.log_event(event_type, message, level=level)

    def compute_fan_pwm(self, temperature_c: float, occupied: bool) -> int:
        """Determine main DC fan PWM duty cycle (%) from occupancy and temperature."""
        if not occupied:
            return 0
        if temperature_c >= self.settings.temp_fan_high_c:
            return 100
        if temperature_c >= self.settings.temp_fan_med_c:
            return 70
        if temperature_c >= self.settings.temp_fan_low_c:
            return 40
        return 0

    def step(self, now: Optional[float] = None) -> SystemSnapshot:
        """Execute one deterministic control loop cycle and apply actuator outputs."""
        current_t = time.monotonic() if now is None else float(now)

        with self._lock:
            dt = 0.0 if self._last_step_time is None else max(0.0, current_t - self._last_step_time)
            self._last_step_time = current_t
            self._tick_count += 1

            sensors = self.hardware.read_sensors(
                temp_calibration_offset_c=self.settings.temp_calibration_offset_c
            )

            # 1. Teacher Emergency Push Button (always active in both Auto & Manual modes)
            if sensors.emergency_button_pressed and not self._emergency_active:
                self._activate_emergency_locked("Physical teacher emergency button pressed.")

            # 2. PIR 3-Reading Debounce & Occupancy Tracking
            req_reads = max(1, int(self.settings.pir_debounce_readings))
            if sensors.pir_raw:
                self._pir_consecutive_high = min(req_reads, self._pir_consecutive_high + 1)
                if self._pir_consecutive_high >= req_reads:
                    if not self._occupied:
                        self._occupied = True
                        self._log_event(
                            "OCCUPANCY_CONFIRMED",
                            f"Human presence confirmed after {req_reads} consecutive PIR readings.",
                        )
                    self._last_motion_time = current_t
            else:
                if 0 < self._pir_consecutive_high < req_reads:
                    self._log_event(
                        "PIR_GLITCH_FILTERED",
                        f"Ignored brief PIR pulse ({self._pir_consecutive_high}/{req_reads} readings) — debounce protected.",
                        level="WARNING",
                    )
                self._pir_consecutive_high = 0

            # 3. Adjustable Vacant Auto-Shutdown Timer
            vacant_seconds = 0.0
            shutdown_remaining_sec = 0.0
            if self._occupied:
                if sensors.pir_raw and self._pir_consecutive_high >= req_reads:
                    vacant_seconds = 0.0
                    shutdown_remaining_sec = float(self.settings.auto_shutdown_timeout_sec)
                elif self._last_motion_time is not None:
                    vacant_seconds = max(0.0, current_t - self._last_motion_time)
                    remaining = self.settings.auto_shutdown_timeout_sec - vacant_seconds
                    if remaining <= 0.0:
                        self._occupied = False
                        vacant_seconds = float(self.settings.auto_shutdown_timeout_sec)
                        shutdown_remaining_sec = 0.0
                        self._log_event(
                            "AUTO_SHUTDOWN_TRIGGERED",
                            f"Classroom vacant for {self.settings.auto_shutdown_timeout_sec}s — all loads automatically shut down.",
                        )
                    else:
                        shutdown_remaining_sec = round(remaining, 1)

            # 4. Actuator Decision Logic (Auto vs Manual Override)
            reasons = []
            if self.settings.auto_mode:
                # Light Relay (LDR daylight suppression)
                if self._occupied and not sensors.is_daylight:
                    light_on = True
                    reasons.append("Lights ON (occupied, low daylight)")
                elif self._occupied and sensors.is_daylight:
                    light_on = False
                    reasons.append("Lights OFF (sufficient daylight saved energy)")
                else:
                    light_on = False
                    reasons.append("Room vacant — Lights OFF")

                # Main DC Fan PWM Speed Control
                fan_pwm = self.compute_fan_pwm(sensors.temperature_c, self._occupied)
                if self._occupied:
                    reasons.append(f"Fan {fan_pwm}% ({sensors.temperature_c:.1f}°C)")

                # Exhaust Fan Relay (Temperature + Occupancy + MQ-135 Air Quality)
                hot_occupied = self._occupied and (sensors.temperature_c >= self.settings.exhaust_temp_threshold_c)
                poor_air_occupied = self._occupied and (sensors.air_quality_ppm >= self.settings.exhaust_aqi_ppm_threshold)
                hazard_air_purge = sensors.air_quality_ppm >= DEFAULTS.EXHAUST_HAZARD_PPM_THRESHOLD

                exhaust_on = hot_occupied or poor_air_occupied or hazard_air_purge
                if hazard_air_purge and not self._occupied:
                    reasons.append(f"Exhaust PURGE ON (Hazardous air {sensors.air_quality_ppm:.0f} ppm)")
                elif poor_air_occupied:
                    reasons.append(f"Exhaust ON (MQ-135 {sensors.air_quality_ppm:.0f} ppm)")
                elif hot_occupied:
                    reasons.append(f"Exhaust ON (Temp {sensors.temperature_c:.1f}°C)")
            else:
                light_on = bool(self.settings.manual_light_on)
                fan_pwm = max(0, min(100, int(self.settings.manual_fan_pwm_pct)))
                exhaust_on = bool(self.settings.manual_exhaust_on)
                reasons.append(
                    f"Manual Override (Light={'ON' if light_on else 'OFF'}, "
                    f"Fan={fan_pwm}%, Exhaust={'ON' if exhaust_on else 'OFF'})"
                )

            # 5. Emergency Buzzer & Red LED Pattern
            if self._emergency_active:
                # First tick on trigger is always BOTH ON; thereafter Red LED stays ON and buzzer pulses
                emergency_led_on = True
                buzzer_on = (self._emergency_pulse_tick % 2 == 0)
                self._emergency_pulse_tick += 1
                reasons.insert(0, "EMERGENCY ALERT ACTIVE")
            else:
                buzzer_on = False
                emergency_led_on = False

            actuators = ActuatorState(
                light_on=light_on,
                fan_pwm_pct=fan_pwm,
                exhaust_on=exhaust_on,
                buzzer_on=buzzer_on,
                emergency_led_on=emergency_led_on,
            )

            # Apply physical / simulated hardware outputs
            self.hardware.apply_actuators(actuators)

            # Log notable actuator state transitions
            if actuators.light_on != self._prev_light_on:
                state_str = "ON" if actuators.light_on else "OFF"
                detail = " (daylight detected)" if (not actuators.light_on and self._occupied and sensors.is_daylight) else ""
                self._log_event("LIGHT_STATE_CHANGE", f"Classroom Light turned {state_str}{detail}.")
                self._prev_light_on = actuators.light_on

            if actuators.fan_pwm_pct != self._prev_fan_pwm:
                self._log_event(
                    "FAN_SPEED_CHANGE",
                    f"Main DC Fan PWM adjusted from {self._prev_fan_pwm}% to {actuators.fan_pwm_pct}% "
                    f"(Temp={sensors.temperature_c:.1f}°C).",
                )
                self._prev_fan_pwm = actuators.fan_pwm_pct

            if actuators.exhaust_on != self._prev_exhaust_on:
                state_str = "ON" if actuators.exhaust_on else "OFF"
                self._log_event(
                    "EXHAUST_STATE_CHANGE",
                    f"Exhaust Fan turned {state_str} (Temp={sensors.temperature_c:.1f}°C, "
                    f"Air={sensors.air_quality_ppm:.0f} ppm [{sensors.air_quality_status}]).",
                )
                self._prev_exhaust_on = actuators.exhaust_on

            # 6. Update Energy Tracker
            energy_metrics = self.energy.update(actuators, elapsed_seconds=dt)

            snapshot = SystemSnapshot(
                timestamp=datetime.now(timezone.utc).isoformat(),
                mode=self.hardware.mode_name,
                occupied=self._occupied,
                pir_debounce_count=self._pir_consecutive_high,
                vacant_seconds=round(vacant_seconds, 1),
                shutdown_remaining_sec=round(shutdown_remaining_sec, 1),
                emergency_active=self._emergency_active,
                emergency_since=self._emergency_since,
                status_reason=" | ".join(reasons),
                sensors=sensors,
                actuators=actuators,
                settings=ControlSettings(**self.settings.to_dict()),
                energy=energy_metrics,
            )
            self._latest_snapshot = snapshot

            # Persist periodic telemetry to SQLite
            if self.storage is not None and (self._tick_count % self._telemetry_every == 0):
                self.storage.log_telemetry(snapshot)

            return snapshot

    def _activate_emergency_locked(self, source: str) -> None:
        self._emergency_active = True
        self._emergency_since = datetime.now(timezone.utc).isoformat()
        self._emergency_pulse_tick = 0
        self._log_event("EMERGENCY_TRIGGERED", f"EMERGENCY ALERT ACTIVATED — {source}", level="CRITICAL")

    def trigger_emergency(self, source: str = "Triggered from dashboard/teacher panel.") -> None:
        with self._lock:
            if not self._emergency_active:
                self._activate_emergency_locked(source)

    def reset_emergency(self) -> None:
        with self._lock:
            if self._emergency_active:
                self._emergency_active = False
                self._emergency_since = None
                self._emergency_pulse_tick = 0
                self._log_event("EMERGENCY_RESET", "Emergency alert acknowledged and cleared.", level="WARNING")

    def update_settings(self, updates: Dict) -> ControlSettings:
        """Safely update runtime settings from Web Dashboard or API."""
        with self._lock:
            if "auto_mode" in updates:
                new_mode = bool(updates["auto_mode"])
                if new_mode != self.settings.auto_mode:
                    self.settings.auto_mode = new_mode
                    self._log_event(
                        "MODE_CHANGE",
                        f"Control mode switched to {'AUTOMATIC' if new_mode else 'MANUAL OVERRIDE'}.",
                    )

            if "pir_debounce_readings" in updates:
                self.settings.pir_debounce_readings = max(1, min(10, int(updates["pir_debounce_readings"])))

            if "auto_shutdown_timeout_sec" in updates:
                self.settings.auto_shutdown_timeout_sec = max(5, min(3600, int(updates["auto_shutdown_timeout_sec"])))

            if "temp_fan_low_c" in updates:
                self.settings.temp_fan_low_c = float(updates["temp_fan_low_c"])
            if "temp_fan_med_c" in updates:
                self.settings.temp_fan_med_c = float(updates["temp_fan_med_c"])
            if "temp_fan_high_c" in updates:
                self.settings.temp_fan_high_c = float(updates["temp_fan_high_c"])
            if "exhaust_temp_threshold_c" in updates:
                self.settings.exhaust_temp_threshold_c = float(updates["exhaust_temp_threshold_c"])
            if "exhaust_aqi_ppm_threshold" in updates:
                self.settings.exhaust_aqi_ppm_threshold = max(400.0, min(3000.0, float(updates["exhaust_aqi_ppm_threshold"])))
            if "temp_calibration_offset_c" in updates:
                self.settings.temp_calibration_offset_c = max(-10.0, min(10.0, float(updates["temp_calibration_offset_c"])))

            if "manual_light_on" in updates:
                self.settings.manual_light_on = bool(updates["manual_light_on"])
            if "manual_fan_pwm_pct" in updates:
                self.settings.manual_fan_pwm_pct = max(0, min(100, int(updates["manual_fan_pwm_pct"])))
            if "manual_exhaust_on" in updates:
                self.settings.manual_exhaust_on = bool(updates["manual_exhaust_on"])

            return ControlSettings(**self.settings.to_dict())

    def get_snapshot(self) -> SystemSnapshot:
        with self._lock:
            return self._latest_snapshot

    def start_background(self, interval_sec: float = DEFAULTS.LOOP_INTERVAL_SEC) -> None:
        """Start the periodic control loop in a daemon thread."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()

        def _loop() -> None:
            while not self._stop_event.is_set():
                try:
                    self.step()
                except Exception as exc:
                    logger.exception("Error in EcoClass control loop tick: %s", exc)
                self._stop_event.wait(interval_sec)

        self._thread = threading.Thread(target=_loop, name="ecoclass-loop", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop background loop and safely power down all actuators."""
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
        self.hardware.cleanup()
        self._log_event("SYSTEM_STOP", "EcoClass controller shut down cleanly; all actuators turned OFF.")
