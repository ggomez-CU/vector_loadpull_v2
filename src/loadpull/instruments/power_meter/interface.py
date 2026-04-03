"""
PowerMeter ABC.

Frequency is passed at measurement time so the meter can apply the
correct sensor calibration factor automatically.

Triggering is optional — many power meters free-run and simply return
the current reading. Drivers that support explicit triggering override
the trigger() method.
"""

from abc import abstractmethod

from loadpull.instruments.base import Instrument


class PowerMeter(Instrument):

    # ── Required ──────────────────────────────────────────────────────────────

    @abstractmethod
    def measure(self, freq_hz: float) -> float:
        """Measure RF power with sensor cal factor applied at freq_hz.

        Args:
            freq_hz: Measurement frequency in Hz. Used to select the
                     correct sensor calibration factor.

        Returns:
            Power in dBm.
        """

    # ── Optional ──────────────────────────────────────────────────────────────

    def trigger(self) -> None:
        """Trigger a measurement on instruments that support it.

        Raises NotImplementedError if this driver does not support
        explicit triggering.
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} does not support explicit triggering"
        )
