"""Real Raspberry Pi 4 Hardware Abstraction Layer for EcoClass: Smart Energy Saver.

Hardware mapped directly to the EcoClass equipment list:
  - PIR Sensor (HC-SR501)         -> GPIO 17 (Input)
  - LDR Digital Module            -> GPIO 27 (Input)
  - DHT11 / DHT22                 -> GPIO 4  (Single-wire digital via adafruit_dht)
  - MQ-135 + 10k/20k Divider      -> ADS1115 I2C (0x48, Channel A0 via GPIO 2/3)
  - Emergency Push Button         -> GPIO 22 (Input, internal pull-up)
  - 4-Ch Optocoupler Relay Module -> GPIO 23 (Light), GPIO 24 (Exhaust), GPIO 25 & 5 (Spare)
  - PWM Motor/Fan Driver Module   -> GPIO 18 (PWM 1 kHz)
  - Emergency Buzzer              -> GPIO 26 (Output)
  - Emergency Red LED             -> GPIO 16 (Output)
"""

import logging
import time
from typing import Optional

from ecoclass.config import HARDWARE, PINS
from ecoclass.core.air_quality import (
    adc_voltage_to_sensor_voltage,
    voltage_to_ppm_and_status,
)
from ecoclass.hardware.base import HardwareInterface
from ecoclass.models import ActuatorState, SensorReading

logger = logging.getLogger("ecoclass.rpi_hal")


class RaspberryPiHardware(HardwareInterface):
    """Physical Raspberry Pi 4 GPIO & I2C driver."""

    mode_name = "pi"

    def __init__(self) -> None:
        try:
            import RPi.GPIO as GPIO  # type: ignore
        except ImportError as exc:
            raise RuntimeError(
                "RPi.GPIO is not installed. Run on a Raspberry Pi 4 with "
                "'pip install -r requirements-pi.txt' (or run with '--mode sim' on a laptop)."
            ) from exc

        self.GPIO = GPIO
        self.GPIO.setwarnings(False)
        self.GPIO.setmode(GPIO.BCM)

        # Configure digital inputs
        self.GPIO.setup(PINS.PIR_SENSOR, GPIO.IN, pull_up_down=GPIO.PUD_DOWN)
        self.GPIO.setup(PINS.LDR_SENSOR, GPIO.IN)

        btn_pud = GPIO.PUD_UP if HARDWARE.EMERGENCY_ACTIVE_LOW else GPIO.PUD_DOWN
        self.GPIO.setup(PINS.EMERGENCY_BUTTON, GPIO.IN, pull_up_down=btn_pud)

        # Configure relay outputs (initialize safely OFF)
        relay_off = GPIO.HIGH if HARDWARE.RELAY_ACTIVE_LOW else GPIO.LOW
        for pin in (PINS.RELAY_LIGHT, PINS.RELAY_EXHAUST, PINS.RELAY_SPARE_1, PINS.RELAY_SPARE_2):
            self.GPIO.setup(pin, GPIO.OUT, initial=relay_off)

        # Configure emergency buzzer & red LED (initialize safely OFF)
        self.GPIO.setup(PINS.BUZZER, GPIO.OUT, initial=GPIO.LOW)
        self.GPIO.setup(PINS.EMERGENCY_LED, GPIO.OUT, initial=GPIO.LOW)

        # Configure PWM output for DC Fan Motor Driver
        self.GPIO.setup(PINS.FAN_PWM, GPIO.OUT, initial=GPIO.LOW)
        self._fan_pwm = self.GPIO.PWM(PINS.FAN_PWM, PINS.FAN_PWM_FREQ_HZ)
        self._fan_pwm.start(0)
        self._current_fan_duty = 0

        # Cached sensor values for fault resilience
        self._last_temp_c: float = 26.0
        self._last_humidity_pct: float = 55.0
        self._last_dht_read_ts: float = 0.0
        self._last_adc_voltage: float = 0.85

        # Optional DHT11 / DHT22 driver
        self._dht_device = self._init_dht()

        # Optional ADS1115 I2C ADC driver for MQ-135
        self._mq135_channel = self._init_ads1115()

        logger.info("RaspberryPiHardware initialized successfully (DHT=%s).", HARDWARE.DHT_TYPE)

    def _init_dht(self):
        try:
            import board  # type: ignore
            import adafruit_dht  # type: ignore

            pin_attr = f"D{PINS.DHT_SENSOR}"
            board_pin = getattr(board, pin_attr)
            if HARDWARE.DHT_TYPE.upper() == "DHT11":
                return adafruit_dht.DHT11(board_pin, use_pulseio=False)
            return adafruit_dht.DHT22(board_pin, use_pulseio=False)
        except Exception as exc:
            logger.warning("DHT sensor initialization failed (using fallback readings): %s", exc)
            return None

    def _init_ads1115(self):
        try:
            import board  # type: ignore
            import busio  # type: ignore
            import adafruit_ads1x15.ads1115 as ADS  # type: ignore
            from adafruit_ads1x15.analog_in import AnalogIn  # type: ignore

            i2c = busio.I2C(board.SCL, board.SDA)
            ads = ADS.ADS1115(i2c, address=PINS.ADS1115_I2C_ADDR)
            ads.gain = 1  # +/- 4.096V full-scale range (safe for 0-3.33V divided signal)
            channel_map = {0: ADS.P0, 1: ADS.P1, 2: ADS.P2, 3: ADS.P3}
            ch = channel_map.get(PINS.ADS1115_MQ135_CHANNEL, ADS.P0)
            return AnalogIn(ads, ch)
        except Exception as exc:
            logger.warning("ADS1115 I2C initialization failed (check raspi-config I2C): %s", exc)
            return None

    def _read_dht(self) -> tuple[float, float, bool]:
        """Read DHT11/22 respecting its 2-second minimum sampling period."""
        now = time.monotonic()
        if self._dht_device is None:
            return self._last_temp_c, self._last_humidity_pct, False

        # DHT11/22 sensors should not be polled faster than once every 2 seconds
        if now - self._last_dht_read_ts < 2.0:
            return self._last_temp_c, self._last_humidity_pct, True

        self._last_dht_read_ts = now
        try:
            temp = self._dht_device.temperature
            hum = self._dht_device.humidity
            if temp is not None and hum is not None:
                self._last_temp_c = float(temp)
                self._last_humidity_pct = float(hum)
                return self._last_temp_c, self._last_humidity_pct, True
        except RuntimeError as exc:
            # Normal intermittent DHT checksum miss — keep last valid reading
            logger.debug("Transient DHT read error (retrying next cycle): %s", exc)
        except Exception as exc:
            logger.warning("Unexpected DHT error: %s", exc)

        return self._last_temp_c, self._last_humidity_pct, False

    def _read_mq135(self) -> tuple[float, float, float, str, bool]:
        """Read ADS1115 A0 voltage and reconstruct MQ-135 voltage + CO2-eq PPM."""
        adc_ok = False
        if self._mq135_channel is not None:
            try:
                self._last_adc_voltage = round(max(0.0, float(self._mq135_channel.voltage)), 4)
                adc_ok = True
            except Exception as exc:
                logger.warning("ADS1115 read error: %s", exc)

        sensor_v = adc_voltage_to_sensor_voltage(self._last_adc_voltage)
        ppm, status = voltage_to_ppm_and_status(sensor_v)
        return self._last_adc_voltage, sensor_v, ppm, status, adc_ok

    def read_sensors(self, temp_calibration_offset_c: float = 0.0) -> SensorReading:
        pir_raw = bool(self.GPIO.input(PINS.PIR_SENSOR) == self.GPIO.HIGH)

        ldr_level = self.GPIO.input(PINS.LDR_SENSOR)
        is_daylight = (ldr_level == self.GPIO.HIGH) if HARDWARE.LDR_BRIGHT_HIGH else (ldr_level == self.GPIO.LOW)

        btn_level = self.GPIO.input(PINS.EMERGENCY_BUTTON)
        emergency_pressed = (
            (btn_level == self.GPIO.LOW) if HARDWARE.EMERGENCY_ACTIVE_LOW else (btn_level == self.GPIO.HIGH)
        )

        raw_temp, hum, dht_ok = self._read_dht()
        adc_v, sensor_v, ppm, air_status, adc_ok = self._read_mq135()

        return SensorReading(
            pir_raw=pir_raw,
            is_daylight=is_daylight,
            temperature_c=round(raw_temp + temp_calibration_offset_c, 2),
            humidity_pct=round(hum, 1),
            dht_ok=dht_ok,
            mq135_adc_voltage=adc_v,
            mq135_sensor_voltage=sensor_v,
            air_quality_ppm=ppm,
            air_quality_status=air_status,
            adc_ok=adc_ok,
            emergency_button_pressed=emergency_pressed,
        )

    def _set_relay(self, pin: int, turn_on: bool) -> None:
        if HARDWARE.RELAY_ACTIVE_LOW:
            level = self.GPIO.LOW if turn_on else self.GPIO.HIGH
        else:
            level = self.GPIO.HIGH if turn_on else self.GPIO.LOW
        self.GPIO.output(pin, level)

    def apply_actuators(self, state: ActuatorState) -> None:
        self._set_relay(PINS.RELAY_LIGHT, state.light_on)
        self._set_relay(PINS.RELAY_EXHAUST, state.exhaust_on)

        duty = max(0, min(100, int(state.fan_pwm_pct)))
        if duty != self._current_fan_duty:
            self._fan_pwm.ChangeDutyCycle(duty)
            self._current_fan_duty = duty

        self.GPIO.output(PINS.BUZZER, self.GPIO.HIGH if state.buzzer_on else self.GPIO.LOW)
        self.GPIO.output(PINS.EMERGENCY_LED, self.GPIO.HIGH if state.emergency_led_on else self.GPIO.LOW)

    def cleanup(self) -> None:
        logger.info("Shutting down RaspberryPiHardware safely...")
        try:
            self.apply_actuators(ActuatorState())
            self._fan_pwm.stop()
        except Exception:
            pass
        try:
            if self._dht_device is not None:
                self._dht_device.exit()
        except Exception:
            pass
        try:
            self.GPIO.cleanup()
        except Exception:
            pass
