"""
Tuner ABC and associated dataclasses.

The tuner interface operates exclusively in motor coordinates.
All gamma/impedance conversion is handled by the cal layer
(loadpull.cal.tuner_cal), not here.

move_to() blocks until settled by default (wait=True).
For non-blocking motion, pass wait=False and call wait_until_settled()
when the measurement is ready to proceed.
"""

from abc import abstractmethod
from dataclasses import dataclass

from loadpull.instruments.base import Instrument


@dataclass
class TunerPosition:
    """Motor position in tuner-native units (float steps).

    Three-axis position for Focus CCMT tuners:
      x:      A1 — probe insertion depth (controls |Γ|)
      y_low:  A2 — below-cutoff carriage (controls phase at low frequencies)
      y_high: A3 — above-cutoff carriage (controls phase at high frequencies)
    """
    x:      float
    y_low:  float
    y_high: float


@dataclass
class TunerLimits:
    """Valid motor position range for this tuner."""
    x_min:      float
    x_max:      float
    y_low_min:  float
    y_low_max:  float
    y_high_min: float
    y_high_max: float


class Tuner(Instrument):

    # ── Motion ────────────────────────────────────────────────────────────────

    @abstractmethod
    def move_to(self, position: TunerPosition, wait: bool = True) -> None:
        """Command the tuner to move to the given motor position.

        Args:
            position: Target (x, y) in motor steps. The instrument will
                      move to the nearest physically realisable position.
            wait:     If True (default), block until the tuner has settled.
                      If False, return immediately and call
                      wait_until_settled() before measuring.
        """

    @abstractmethod
    def wait_until_settled(self, timeout_s: float = 30.0) -> None:
        """Block until the tuner reports it has finished moving.

        Args:
            timeout_s: Maximum time to wait before raising TimeoutError.
        """

    # ── State ─────────────────────────────────────────────────────────────────

    @abstractmethod
    def get_position(self) -> TunerPosition:
        """Return the current motor position."""

    @abstractmethod
    def get_limits(self) -> TunerLimits:
        """Return the valid motor position range for this tuner."""
