"""Real-time power consumption & energy-saving tracker for EcoClass."""

from ecoclass.config import DEFAULTS
from ecoclass.models import ActuatorState, EnergyMetrics


class EnergyTracker:
    """Tracks instantaneous power draw and cumulative Watt-hours saved.

    Compares actual automated classroom load against an unmanaged classroom baseline
    (lights + full-speed fans + exhaust left running continuously).
    """

    def __init__(
        self,
        light_watts: float = DEFAULTS.CLASSROOM_LIGHT_WATTS,
        fan_max_watts: float = DEFAULTS.CLASSROOM_FAN_MAX_WATTS,
        exhaust_watts: float = DEFAULTS.CLASSROOM_EXHAUST_WATTS,
        tariff_bdt_per_kwh: float = DEFAULTS.ELECTRICITY_TARIFF_BDT_PER_KWH,
    ) -> None:
        self.light_watts = light_watts
        self.fan_max_watts = fan_max_watts
        self.exhaust_watts = exhaust_watts
        self.tariff_bdt_per_kwh = tariff_bdt_per_kwh

        self.baseline_watts = light_watts + fan_max_watts + exhaust_watts
        self.total_consumed_wh = 0.0
        self.total_saved_wh = 0.0
        self.runtime_seconds = 0.0

    def compute_current_watts(self, actuators: ActuatorState) -> float:
        """Estimate active classroom power draw in Watts."""
        watts = 0.0
        if actuators.light_on:
            watts += self.light_watts
        if actuators.fan_pwm_pct > 0:
            # Fan power scales roughly with speed fraction (conservative linear model)
            watts += self.fan_max_watts * (max(0, min(100, actuators.fan_pwm_pct)) / 100.0)
        if actuators.exhaust_on:
            watts += self.exhaust_watts
        return round(watts, 2)

    def update(self, actuators: ActuatorState, elapsed_seconds: float) -> EnergyMetrics:
        """Accumulate Wh consumed and saved over `elapsed_seconds`."""
        dt = max(0.0, elapsed_seconds)
        current_w = self.compute_current_watts(actuators)
        saved_w = max(0.0, round(self.baseline_watts - current_w, 2))
        savings_pct = round((saved_w / self.baseline_watts) * 100.0, 1) if self.baseline_watts > 0 else 0.0

        hours = dt / 3600.0
        self.total_consumed_wh += current_w * hours
        self.total_saved_wh += saved_w * hours
        self.runtime_seconds += dt

        saved_kwh = self.total_saved_wh / 1000.0
        saved_bdt = saved_kwh * self.tariff_bdt_per_kwh

        return EnergyMetrics(
            baseline_watts=round(self.baseline_watts, 2),
            current_watts=current_w,
            saved_watts=saved_w,
            savings_pct=savings_pct,
            total_consumed_wh=round(self.total_consumed_wh, 4),
            total_saved_wh=round(self.total_saved_wh, 4),
            estimated_saved_bdt=round(saved_bdt, 4),
            runtime_seconds=round(self.runtime_seconds, 1),
        )

    def reset(self) -> None:
        self.total_consumed_wh = 0.0
        self.total_saved_wh = 0.0
        self.runtime_seconds = 0.0
