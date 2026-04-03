"""
VNA ABC and associated dataclasses.

Two measurement modes:
  - sweep:  VNA sweeps internally across a frequency range, returns arrays
  - single: VNA measures at one frequency, returns scalars

Two measurement types:
  - S-parameters: S11, S21, S12, S22
  - Wave quantities: corrected a1, b1, a2, b2
"""

from abc import abstractmethod
from dataclasses import dataclass

import numpy as np

from loadpull.instruments.base import Instrument


@dataclass
class SParams:
    """S-parameter measurement result.

    For sweep mode: freq_hz and each Sij are numpy arrays of equal length.
    For single mode: freq_hz is a float, each Sij is a complex scalar.
    """
    freq_hz: np.ndarray | float
    s11:     np.ndarray | complex
    s21:     np.ndarray | complex
    s12:     np.ndarray | complex
    s22:     np.ndarray | complex


@dataclass
class WaveParams:
    """Corrected wave quantity measurement result.

    a1, b1, a2, b2 are the corrected incident and reflected waves
    at ports 1 and 2 respectively.

    For sweep mode: freq_hz and each wave are numpy arrays of equal length.
    For single mode: freq_hz is a float, each wave is a complex scalar.
    """
    freq_hz: np.ndarray | float
    a1:      np.ndarray | complex
    b1:      np.ndarray | complex
    a2:      np.ndarray | complex
    b2:      np.ndarray | complex


class VNA(Instrument):

    # ── Configuration ─────────────────────────────────────────────────────────

    @abstractmethod
    def set_power(self, dbm: float) -> None:
        """Set the VNA source power in dBm."""

    @abstractmethod
    def set_rf_output(self, enabled: bool) -> None:
        """Enable or disable the RF output."""

    @abstractmethod
    def set_if_bandwidth(self, hz: float) -> None:
        """Set the IF bandwidth in Hz. Lower = less noise, slower sweep."""

    # ── Sweep mode ────────────────────────────────────────────────────────────

    @abstractmethod
    def measure_sparams_sweep(
        self,
        start_hz: float,
        stop_hz:  float,
        points:   int,
    ) -> SParams:
        """Trigger a frequency sweep and return S-parameters at all points.

        The VNA configures start/stop/points internally and sweeps.
        Returns SParams with numpy array fields.
        """

    @abstractmethod
    def measure_waves_sweep(
        self,
        start_hz: float,
        stop_hz:  float,
        points:   int,
    ) -> WaveParams:
        """Trigger a frequency sweep and return wave quantities at all points.

        Returns WaveParams with numpy array fields.
        """

    # ── Single point mode ─────────────────────────────────────────────────────

    @abstractmethod
    def measure_sparams(self, freq_hz: float) -> SParams:
        """Measure S-parameters at a single frequency.

        Returns SParams with scalar complex fields.
        """

    @abstractmethod
    def measure_waves(self, freq_hz: float) -> WaveParams:
        """Measure wave quantities at a single frequency.

        Returns WaveParams with scalar complex fields.
        """
