"""Data models for EcoClass: Smart Energy Saver."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Dict, Optional


@dataclass
class SensorReading:
    """Raw & converted readings from all classroom sensors for a single loop tick."""
    pir_raw: bool = False                 # Raw HC-SR501 state (True = motion detected)
    is_daylight: bool = False             # LDR module (True = sufficient ambient daylight)
    temperature_c: float = 26.0           # Calibrated DHT11/22 temperature (°C)
    humidity_pct: float = 55.0            # DHT11/22 relative humidity (%)
    dht_ok: bool = True                   # False if last read fell back to cached value
    mq135_adc_voltage: float = 0.85       # Voltage measured at ADS1115 A0 (after 10k/20k divider)
    mq135_sensor_voltage: float = 1.275   # Reconstructed MQ-135 analog output voltage (0-5V)
    air_quality_ppm: float = 450.0        # Estimated CO2-equivalent PPM
    air_quality_status: str = "Good"      # Good / Moderate / Poor / Hazardous
    adc_ok: bool = True                   # False if ADS1115 I2C read failed
    emergency_button_pressed: bool = False


@dataclass
class ActuatorState:
    """Commanded states of all output relays, PWM fan driver, and emergency indicators."""
    light_on: bool = False                # 4-ch Relay CH1
    fan_pwm_pct: int = 0                  # PWM Motor/Fan Driver (0, 40, 70, 100 or manual 0-100)
    exhaust_on: bool = False              # 4-ch Relay CH2
    buzzer_on: bool = False               # Emergency buzzer
    emergency_led_on: bool = False        # Emergency Red LED


@dataclass
class ControlSettings:
    """Runtime-adjustable automation settings."""
    auto_mode: bool = True
    pir_debounce_readings: int = 3
    auto_shutdown_timeout_sec: int = 600
    temp_fan_low_c: float = 24.0
    temp_fan_med_c: float = 27.0
    temp_fan_high_c: float = 30.0
    exhaust_temp_threshold_c: float = 30.0
    exhaust_aqi_ppm_threshold: float = 1000.0
    temp_calibration_offset_c: float = 0.0

    # Manual overrides (used only when auto_mode is False)
    manual_light_on: bool = False
    manual_fan_pwm_pct: int = 0
    manual_exhaust_on: bool = False

    def to_dict(self) -> Dict:
        return asdict(self)


@dataclass
class EnergyMetrics:
    """Instantaneous and cumulative power & energy-saving metrics."""
    baseline_watts: float = 275.0         # Power if all classroom loads stayed blindly ON
    current_watts: float = 0.0            # Current active classroom power draw
    saved_watts: float = 275.0            # Instantaneous Watts saved vs full load
    savings_pct: float = 100.0            # Instantaneous percentage savings
    total_consumed_wh: float = 0.0        # Cumulative Watt-hours consumed this session
    total_saved_wh: float = 0.0           # Cumulative Watt-hours saved this session
    estimated_saved_bdt: float = 0.0      # Estimated cost saved (BDT)
    runtime_seconds: float = 0.0


@dataclass
class SystemSnapshot:
    """Complete system state served to the Web Dashboard, CLI, and SQLite logger."""
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    mode: str = "sim"                     # "sim" or "pi"
    occupied: bool = False                # Confirmed room occupancy (after debounce & before timeout)
    pir_debounce_count: int = 0           # Current consecutive PIR HIGH counter (0..N)
    vacant_seconds: float = 0.0           # Seconds elapsed since last confirmed motion
    shutdown_remaining_sec: float = 0.0   # Countdown until auto-shutdown (0 if already off)
    emergency_active: bool = False        # Latched emergency alert state
    emergency_since: Optional[str] = None
    status_reason: str = "Initializing"   # Human-readable explanation of current automation decision
    sensors: SensorReading = field(default_factory=SensorReading)
    actuators: ActuatorState = field(default_factory=ActuatorState)
    settings: ControlSettings = field(default_factory=ControlSettings)
    energy: EnergyMetrics = field(default_factory=EnergyMetrics)

    def to_dict(self) -> Dict:
        return asdict(self)
