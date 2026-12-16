"""Abstract base class defining the EcoClass hardware interface."""

from abc import ABC, abstractmethod
from ecoclass.models import ActuatorState, SensorReading


class HardwareInterface(ABC):
    """Common interface implemented by both MockHardware (laptop) and RaspberryPiHardware (Pi 4)."""

    mode_name: str = "base"

    @abstractmethod
    def read_sensors(self, temp_calibration_offset_c: float = 0.0) -> SensorReading:
        """Read all classroom sensors and return a populated SensorReading."""

    @abstractmethod
    def apply_actuators(self, state: ActuatorState) -> None:
        """Apply desired relay, PWM fan, buzzer, and LED states to physical/simulated outputs."""

    @abstractmethod
    def cleanup(self) -> None:
        """Safely turn off all outputs and release GPIO/I2C resources."""
