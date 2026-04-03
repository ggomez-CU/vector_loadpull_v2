"""
PowerSupply ABC and associated dataclasses.

Single-channel interface. Multi-channel physical supplies are handled
at the bench YAML level by declaring each channel as a separate named
instrument with a 'channel' key. The driver receives the channel number
at instantiation and bakes it into all SCPI commands internally.

The test script always sees a single-channel supply with no channel numbers.
"""

from abc import abstractmethod
from dataclasses import dataclass

from loadpull.instruments.base import Instrument


@dataclass
class SupplyReading:
    """Simultaneous voltage, current, and power reading."""
    voltage_v: float
    current_a: float
    power_w:   float


class PowerSupply(Instrument):

    # ── Configuration ─────────────────────────────────────────────────────────

    @abstractmethod
    def set_voltage(self, volts: float) -> None:
        """Set the output voltage setpoint."""

    @abstractmethod
    def set_current_limit(self, amps: float) -> None:
        """Set the current limit. Supply will drop voltage to stay within limit."""

    @abstractmethod
    def set_output(self, enabled: bool) -> None:
        """Enable or disable the output."""

    # ── Measurement ───────────────────────────────────────────────────────────

    @abstractmethod
    def measure(self) -> SupplyReading:
        """Read voltage, current, and computed power simultaneously."""

    @abstractmethod
    def measure_voltage(self) -> float:
        """Read the output voltage in volts."""

    @abstractmethod
    def measure_current(self) -> float:
        """Read the output current in amps."""
