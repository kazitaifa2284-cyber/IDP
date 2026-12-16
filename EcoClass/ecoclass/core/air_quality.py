"""MQ-135 Air Quality calculations via ADS1115 ADC and 10k/20k voltage divider.

Hardware wiring (matching EcoClass equipment list):
    MQ-135 AO (0-5V) ---[R1 = 10k ohm]---+---[R2 = 20k ohm]--- GND
                                         |
                                    ADS1115 A0 (0 - 3.33V safe for 3.3V Pi)
"""

from typing import Tuple
from ecoclass.config import HARDWARE


def adc_voltage_to_sensor_voltage(
    adc_voltage: float,
    r1_ohm: float = HARDWARE.MQ135_DIVIDER_R1_OHM,
    r2_ohm: float = HARDWARE.MQ135_DIVIDER_R2_OHM,
    max_v: float = HARDWARE.MQ135_SUPPLY_V,
) -> float:
    """Reconstruct original MQ-135 analog output voltage from voltage-divided ADC reading."""
    clamped_adc = max(0.0, adc_voltage)
    ratio = (r1_ohm + r2_ohm) / r2_ohm  # (10k + 20k) / 20k = 1.5
    sensor_v = clamped_adc * ratio
    return round(min(sensor_v, max_v), 4)


def sensor_voltage_to_adc_voltage(
    sensor_voltage: float,
    r1_ohm: float = HARDWARE.MQ135_DIVIDER_R1_OHM,
    r2_ohm: float = HARDWARE.MQ135_DIVIDER_R2_OHM,
) -> float:
    """Compute expected ADS1115 input voltage for a given MQ-135 sensor voltage (used in simulator)."""
    ratio = r2_ohm / (r1_ohm + r2_ohm)  # 20k / 30k = 0.6667
    return round(max(0.0, sensor_voltage) * ratio, 4)


def voltage_to_ppm_and_status(
    sensor_voltage: float,
    v_supply: float = HARDWARE.MQ135_SUPPLY_V,
    rl_kohm: float = HARDWARE.MQ135_RL_KOHM,
    r0_kohm: float = HARDWARE.MQ135_R0_KOHM,
) -> Tuple[float, str]:
    """Convert MQ-135 analog voltage (0-5V) to estimated CO2-eq PPM and qualitative air label.

    Uses the standard MQ-135 power-law approximation:
        Rs = RL * (Vc - Vout) / Vout
        ppm = 116.6020682 * (Rs / R0) ^ (-2.769034857)
    Clamped to [350, 5000] ppm for classroom air quality monitoring stability.
    """
    v_out = max(0.05, min(sensor_voltage, v_supply - 0.05))
    rs_kohm = rl_kohm * (v_supply - v_out) / v_out
    ratio = max(0.01, rs_kohm / max(0.1, r0_kohm))

    # Standard MQ-135 CO2 curve constant (calibrated around ~400 ppm outdoor air baseline)
    # Scaled smoothly so ~1.0-1.3V maps to Good (400-700 ppm), ~1.6-2.0V to Moderate/Poor,
    # and >2.3V to Poor/Hazardous in typical uncalibrated classroom modules.
    ppm = 116.6020682 * (ratio ** -2.769034857)
    # Normalize against clean-air offset (~400 ppm floor)
    ppm = max(350.0, min(5000.0, round(ppm, 1)))

    return ppm, classify_air_quality(ppm)


def ppm_to_sensor_voltage(
    target_ppm: float,
    v_supply: float = HARDWARE.MQ135_SUPPLY_V,
    rl_kohm: float = HARDWARE.MQ135_RL_KOHM,
    r0_kohm: float = HARDWARE.MQ135_R0_KOHM,
) -> float:
    """Inverse helper for Simulator: compute MQ-135 voltage corresponding to a target PPM."""
    ppm = max(350.0, min(5000.0, target_ppm))
    ratio = (ppm / 116.6020682) ** (-1.0 / 2.769034857)
    rs_kohm = ratio * r0_kohm
    v_out = (v_supply * rl_kohm) / (rs_kohm + rl_kohm)
    return round(max(0.05, min(v_supply - 0.05, v_out)), 4)


def classify_air_quality(ppm: float) -> str:
    """Return human-readable classroom air quality category from CO2-equivalent PPM."""
    if ppm < 700.0:
        return "Good"
    if ppm < 1000.0:
        return "Moderate"
    if ppm < 1500.0:
        return "Poor"
    return "Hazardous"
