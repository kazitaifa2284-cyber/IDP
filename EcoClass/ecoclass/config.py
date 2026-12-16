"""Central configuration for EcoClass: Smart Energy Saver.

All GPIO pin numbers use Broadcom (BCM) numbering for Raspberry Pi 4 Model B.
Adjust polarity flags or calibration offsets here after testing with a multimeter
and reference thermometer.
"""

from dataclasses import dataclass
import os


@dataclass(frozen=True)
class PinConfig:
    # --- Digital Sensor Inputs ---
    PIR_SENSOR: int = 17          # HC-SR501 OUT (3.3V digital, HIGH = motion)
    LDR_SENSOR: int = 27          # LDR module DO (digital daylight output)
    DHT_SENSOR: int = 4           # DHT11 / DHT22 DATA pin (with 10k pull-up)
    EMERGENCY_BUTTON: int = 22    # Teacher push button (connected to GND, internal pull-up)

    # --- I2C Bus (ADS1115 ADC for MQ-135 Air Quality Sensor) ---
    # Physical pins 3 (GPIO 2 = SDA) and 5 (GPIO 3 = SCL)
    ADS1115_I2C_ADDR: int = 0x48
    ADS1115_MQ135_CHANNEL: int = 0  # A0 channel on ADS1115

    # --- 4-Channel Optocoupler Relay Module (3.3V trigger) ---
    RELAY_LIGHT: int = 23         # CH1: Classroom Light / Demo LED
    RELAY_EXHAUST: int = 24       # CH2: Ventilation / Small DC Exhaust Fan
    RELAY_SPARE_1: int = 25       # CH3: Reserved (e.g., Zone 2 Light)
    RELAY_SPARE_2: int = 5        # CH4: Reserved (e.g., Projector / Socket)

    # --- PWM Motor / Fan Driver Module ---
    FAN_PWM: int = 18             # Hardware PWM0 pin for Main DC Fan speed control
    FAN_PWM_FREQ_HZ: int = 1000   # 1 kHz PWM frequency (smooth, low audible whine)

    # --- Emergency Visual & Audio Alerts ---
    BUZZER: int = 26              # Active/Passive buzzer alarm
    EMERGENCY_LED: int = 16       # Red LED + current-limiting resistor (220-330 ohm)


@dataclass(frozen=True)
class HardwareConfig:
    # Sensor model: "DHT22" or "DHT11"
    DHT_TYPE: str = os.getenv("ECOCLASS_DHT_TYPE", "DHT22")

    # Polarity flags (verify with multimeter during wiring):
    # Most 4-channel optocoupler relays turn ON when GPIO is LOW (active-LOW).
    RELAY_ACTIVE_LOW: bool = True

    # Most 4-pin LDR digital modules output LOW (0) when bright daylight is detected,
    # and HIGH (1) when dark. Set True if your module outputs HIGH in daylight.
    LDR_BRIGHT_HIGH: bool = False

    # Emergency push button wired between GPIO 22 and GND (active-LOW with pull-up).
    EMERGENCY_ACTIVE_LOW: bool = True

    # MQ-135 Voltage Divider resistors protecting 3.3V ADS1115 from 5V MQ-135 AO:
    # MQ-135 AO ---[R1: 10k ohm]---+---[R2: 20k ohm]--- GND
    #                              |---> ADS1115 A0 (max 5.0 * 20/30 = 3.33V)
    MQ135_DIVIDER_R1_OHM: float = 10_000.0
    MQ135_DIVIDER_R2_OHM: float = 20_000.0
    MQ135_SUPPLY_V: float = 5.0
    MQ135_RL_KOHM: float = 10.0   # Typical MQ-135 module load resistor
    MQ135_R0_KOHM: float = 76.63  # Clean-air baseline resistance (calibrate in fresh air)


@dataclass(frozen=True)
class DefaultControlConfig:
    # Reliability & Safety
    PIR_DEBOUNCE_READINGS: int = 3          # Consecutive HIGH reads required to confirm presence
    AUTO_SHUTDOWN_TIMEOUT_SEC: int = 600    # 10 minutes default (adjustable for live demo)
    LOOP_INTERVAL_SEC: float = 1.0          # Main control loop tick interval

    # Fan PWM Temperature Thresholds (°C)
    TEMP_FAN_LOW_C: float = 24.0            # >= 24°C -> 40% PWM
    TEMP_FAN_MED_C: float = 27.0            # >= 27°C -> 70% PWM
    TEMP_FAN_HIGH_C: float = 30.0           # >= 30°C -> 100% PWM

    # Exhaust Fan Trigger Thresholds
    EXHAUST_TEMP_THRESHOLD_C: float = 30.0  # Turn on exhaust when hot & occupied
    EXHAUST_AQI_PPM_THRESHOLD: float = 1000.0  # Turn on exhaust when MQ-135 CO2-eq >= 1000 ppm
    EXHAUST_HAZARD_PPM_THRESHOLD: float = 1500.0  # Force ventilation even briefly if air is hazardous

    # Reference Thermometer Calibration Offset (°C added to raw DHT reading)
    TEMP_CALIBRATION_OFFSET_C: float = 0.0

    # Classroom Equivalent Power Ratings (Watts) for Energy Savings Estimation
    # (Represents a typical BAUET classroom: 2x40W lights, 2x75W fans, 45W exhaust)
    CLASSROOM_LIGHT_WATTS: float = 80.0
    CLASSROOM_FAN_MAX_WATTS: float = 150.0
    CLASSROOM_EXHAUST_WATTS: float = 45.0
    ELECTRICITY_TARIFF_BDT_PER_KWH: float = 8.50  # Approximate Bangladesh commercial/edu tariff


PINS = PinConfig()
HARDWARE = HardwareConfig()
DEFAULTS = DefaultControlConfig()

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "ecoclass.db")
