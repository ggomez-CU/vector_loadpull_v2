"""
DMM (Digital Multimeter) ABC.

Voltage and current measurement are required — every driver must implement them.
Resistance and temperature are optional — drivers that support them override
the default implementations. Calling an unsupported method raises
NotImplementedError with a clear message.
"""

from abc import abstractmethod

from loadpull.instruments.base import Instrument


class DMM(Instrument):

    # ── Required ──────────────────────────────────────────────────────────────

    @abstractmethod
    def measure_voltage(self) -> float:
        """Measure DC voltage. Returns value in volts."""

    @abstractmethod
    def measure_current(self) -> float:
        """Measure DC current. Returns value in amps."""

    # ── Optional ──────────────────────────────────────────────────────────────

    def measure_resistance(self) -> float:
        """Measure resistance. Returns value in ohms.

        Raises NotImplementedError if this driver does not support
        resistance measurement.
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} does not support resistance measurement"
        )

    def measure_temperature(self) -> float:
        """Measure temperature. Returns value in degrees Celsius.

        Raises NotImplementedError if this driver does not support
        temperature measurement.
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} does not support temperature measurement"
        )
