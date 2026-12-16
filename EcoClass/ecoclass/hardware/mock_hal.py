"""Thread-safe Laptop Simulator HAL for EcoClass: Smart Energy Saver.

Allows full testing and live demonstration on Windows/macOS/Linux without
physical Raspberry Pi hardware. Supports interactive controls, preset classroom
scenarios, and synthetic PIR single-pulse glitch injection to verify the
3-reading debounce filter.
"""

import threading
from typing import Dict, Optional

from ecoclass.core.air_quality import (
    adc_voltage_to_sensor_voltage,
    ppm_to_sensor_voltage,
    sensor_voltage_to_adc_voltage,
    voltage_to_ppm_and_status,
)
from ecoclass.hardware.base import HardwareInterface
from ecoclass.models import ActuatorState, SensorReading


PRESET_SCENARIOS: Dict[str, Dict] = {
    "empty_room": {
        "label": "Empty Classroom (Idle)",
        "description": "No students detected; daylight off; comfortable 25°C; clean air.",
        "pir_raw": False,
        "is_daylight": False,
        "temperature_c": 25.0,
        "humidity_pct": 55.0,
        "air_quality_ppm": 430.0,
        "emergency_button_pressed": False,
    },
    "sunny_morning": {
        "label": "Sunny Morning Lecture",
        "description": "Students present, bright daylight keeps lights OFF, mild 25.5°C -> Low fan (40%).",
        "pir_raw": True,
        "is_daylight": True,
        "temperature_c": 25.5,
        "humidity_pct": 52.0,
        "air_quality_ppm": 520.0,
        "emergency_button_pressed": False,
    },
    "cloudy_afternoon": {
        "label": "Cloudy Afternoon Class",
        "description": "Students present, low daylight turns lights ON, warm 28.5°C -> Medium fan (70%).",
        "pir_raw": True,
        "is_daylight": False,
        "temperature_c": 28.5,
        "humidity_pct": 64.0,
        "air_quality_ppm": 760.0,
        "emergency_button_pressed": False,
    },
    "hot_crowded_stuffy": {
        "label": "Hot & Stuffy Classroom",
        "description": "High heat (32.5°C) + high CO2-eq (1280 ppm) -> Lights ON, Fan 100%, Exhaust ON.",
        "pir_raw": True,
        "is_daylight": False,
        "temperature_c": 32.5,
        "humidity_pct": 74.0,
        "air_quality_ppm": 1280.0,
        "emergency_button_pressed": False,
    },
    "poor_air_mild_temp": {
        "label": "Cool Room, Poor Air Quality",
        "description": "Mild 23.5°C (Main fan OFF), but MQ-135 detects 1350 ppm -> Exhaust ON for ventilation.",
        "pir_raw": True,
        "is_daylight": True,
        "temperature_c": 23.5,
        "humidity_pct": 58.0,
        "air_quality_ppm": 1350.0,
        "emergency_button_pressed": False,
    },
    "teacher_emergency": {
        "label": "Teacher Emergency Alert",
        "description": "Emergency button pressed -> Buzzer + Red LED alarm latched immediately.",
        "pir_raw": True,
        "is_daylight": False,
        "temperature_c": 27.5,
        "humidity_pct": 60.0,
        "air_quality_ppm": 600.0,
        "emergency_button_pressed": True,
    },
}


class MockHardware(HardwareInterface):
    """Simulated Raspberry Pi 4 sensors and actuators for laptop testing & demo."""

    mode_name = "sim"

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pir_raw: bool = False
        self._is_daylight: bool = True
        self._raw_temperature_c: float = 26.0
        self._humidity_pct: float = 56.0
        self._target_ppm: float = 480.0
        self._emergency_button_pressed: bool = False
        self._pir_glitch_ticks_remaining: int = 0
        self.last_actuators: ActuatorState = ActuatorState()

    def set_inputs(
        self,
        pir_raw: Optional[bool] = None,
        is_daylight: Optional[bool] = None,
        temperature_c: Optional[float] = None,
        humidity_pct: Optional[float] = None,
        air_quality_ppm: Optional[float] = None,
        emergency_button_pressed: Optional[bool] = None,
    ) -> None:
        """Update one or more simulated sensor inputs safely from UI or tests."""
        with self._lock:
            if pir_raw is not None:
                self._pir_raw = bool(pir_raw)
                self._pir_glitch_ticks_remaining = 0
            if is_daylight is not None:
                self._is_daylight = bool(is_daylight)
            if temperature_c is not None:
                self._raw_temperature_c = max(0.0, min(60.0, float(temperature_c)))
            if humidity_pct is not None:
                self._humidity_pct = max(0.0, min(100.0, float(humidity_pct)))
            if air_quality_ppm is not None:
                self._target_ppm = max(350.0, min(5000.0, float(air_quality_ppm)))
            if emergency_button_pressed is not None:
                self._emergency_button_pressed = bool(emergency_button_pressed)

    def inject_pir_glitch(self, ticks: int = 1) -> None:
        """Inject a brief false PIR pulse (1 or 2 ticks) to demonstrate 3-reading debounce."""
        with self._lock:
            self._pir_glitch_ticks_remaining = max(1, min(2, int(ticks)))

    def apply_scenario(self, scenario_key: str) -> bool:
        """Apply a named preset classroom scenario."""
        preset = PRESET_SCENARIOS.get(scenario_key)
        if not preset:
            return False
        self.set_inputs(
            pir_raw=preset["pir_raw"],
            is_daylight=preset["is_daylight"],
            temperature_c=preset["temperature_c"],
            humidity_pct=preset["humidity_pct"],
            air_quality_ppm=preset["air_quality_ppm"],
            emergency_button_pressed=preset["emergency_button_pressed"],
        )
        return True

    def get_sim_inputs(self) -> Dict:
        with self._lock:
            return {
                "pir_raw": self._pir_raw,
                "is_daylight": self._is_daylight,
                "temperature_c": self._raw_temperature_c,
                "humidity_pct": self._humidity_pct,
                "air_quality_ppm": self._target_ppm,
                "emergency_button_pressed": self._emergency_button_pressed,
            }

    def read_sensors(self, temp_calibration_offset_c: float = 0.0) -> SensorReading:
        with self._lock:
            if self._pir_glitch_ticks_remaining > 0:
                pir_val = True
                self._pir_glitch_ticks_remaining -= 1
            else:
                pir_val = self._pir_raw

            # Simulate the full MQ-135 -> 10k/20k divider -> ADS1115 -> reconstructed voltage pipeline
            expected_sensor_v = ppm_to_sensor_voltage(self._target_ppm)
            adc_v = sensor_voltage_to_adc_voltage(expected_sensor_v)
            reconstructed_v = adc_voltage_to_sensor_voltage(adc_v)
            ppm, status = voltage_to_ppm_and_status(reconstructed_v)

            calibrated_temp = round(self._raw_temperature_c + temp_calibration_offset_c, 2)

            # Momentary emergency push button resets after being read once in manual trigger
            emergency_pressed = self._emergency_button_pressed
            if emergency_pressed:
                self._emergency_button_pressed = False

            return SensorReading(
                pir_raw=pir_val,
                is_daylight=self._is_daylight,
                temperature_c=calibrated_temp,
                humidity_pct=round(self._humidity_pct, 1),
                dht_ok=True,
                mq135_adc_voltage=adc_v,
                mq135_sensor_voltage=reconstructed_v,
                air_quality_ppm=ppm,
                air_quality_status=status,
                adc_ok=True,
                emergency_button_pressed=emergency_pressed,
            )

    def apply_actuators(self, state: ActuatorState) -> None:
        with self._lock:
            self.last_actuators = ActuatorState(
                light_on=state.light_on,
                fan_pwm_pct=state.fan_pwm_pct,
                exhaust_on=state.exhaust_on,
                buzzer_on=state.buzzer_on,
                emergency_led_on=state.emergency_led_on,
            )

    def cleanup(self) -> None:
        self.apply_actuators(ActuatorState())
