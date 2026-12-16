"""Component-by-component Raspberry Pi 4 Hardware Self-Test for EcoClass.

Run this on your Raspberry Pi 4 BEFORE starting the full automation loop so you
can verify every sensor, relay, PWM fan, and emergency indicator safely.

Usage:
    python scripts/hardware_selftest.py
"""

import sys
import time
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ecoclass.hardware.rpi_hal import RaspberryPiHardware
from ecoclass.models import ActuatorState


def main() -> None:
    print("=== EcoClass Raspberry Pi 4 Hardware Self-Test ===")
    hw = RaspberryPiHardware()

    try:
        print("\n[1/5] Reading all sensors for 6 seconds (wave at PIR, cover LDR, test button)...")
        for i in range(3):
            s = hw.read_sensors()
            print(
                f"  Read {i + 1}: PIR={s.pir_raw} | LDR_Daylight={s.is_daylight} | "
                f"Temp={s.temperature_c:.1f}C Hum={s.humidity_pct:.0f}% (DHT_OK={s.dht_ok}) | "
                f"ADS1115={s.mq135_adc_voltage:.3f}V -> MQ135={s.mq135_sensor_voltage:.3f}V "
                f"({s.air_quality_ppm:.0f} ppm, {s.air_quality_status}, ADC_OK={s.adc_ok}) | "
                f"EmergBtn={s.emergency_button_pressed}"
            )
            time.sleep(2)

        print("\n[2/5] Testing Light Relay (CH1 / GPIO 23) ON for 2 seconds...")
        hw.apply_actuators(ActuatorState(light_on=True))
        time.sleep(2)
        hw.apply_actuators(ActuatorState())

        print("\n[3/5] Testing Main DC Fan PWM (GPIO 18): 40% -> 70% -> 100% -> 0%...")
        for duty in (40, 70, 100, 0):
            print(f"  PWM = {duty}%")
            hw.apply_actuators(ActuatorState(fan_pwm_pct=duty))
            time.sleep(2)

        print("\n[4/5] Testing Exhaust Fan Relay (CH2 / GPIO 24) ON for 2 seconds...")
        hw.apply_actuators(ActuatorState(exhaust_on=True))
        time.sleep(2)
        hw.apply_actuators(ActuatorState())

        print("\n[5/5] Testing Emergency Buzzer (GPIO 26) & Red LED (GPIO 16) for 1.5 seconds...")
        hw.apply_actuators(ActuatorState(buzzer_on=True, emergency_led_on=True))
        time.sleep(1.5)
        hw.apply_actuators(ActuatorState())

        print("\nHardware self-test completed successfully!")
    finally:
        hw.cleanup()


if __name__ == "__main__":
    main()
