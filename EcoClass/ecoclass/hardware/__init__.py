"""Hardware Abstraction Layer (HAL) for Raspberry Pi 4 and Laptop Simulator."""

from ecoclass.hardware.base import HardwareInterface
from ecoclass.hardware.mock_hal import MockHardware

__all__ = ["HardwareInterface", "MockHardware", "create_hardware"]


def create_hardware(mode: str = "sim") -> HardwareInterface:
    """Factory that returns either the Laptop Simulator HAL or real Raspberry Pi 4 HAL."""
    normalized = (mode or "sim").strip().lower()
    if normalized in ("pi", "rpi", "hardware", "hw"):
        from ecoclass.hardware.rpi_hal import RaspberryPiHardware
        return RaspberryPiHardware()
    return MockHardware()
