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

    @abstractmethod
    def set_cw(self, freq_hz: float) -> None:
        """Enter CW hold mode at freq_hz.

        Sets sweep type to CW, configures the frequency, and holds (INIT:CONT OFF)
        so the RF output stays on continuously with no sweep cycling.
        Required before using thermistor power meters — continuous sweeping
        causes brief RF interruptions that corrupt slow thermal readings.
        """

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

    # ── Absolute power (dBm direct from VNA hardware) ─────────────────────────

    @abstractmethod
    def measure_input_power_dbm(self, freq_hz: float) -> float:
        """Return incident power at the input port in dBm (MLOG of a-wave).

        Reads the a-wave at the port configured as input_port in the bench YAML.
        The VNA formats the reading as MLOG → FDAT so the application receives
        a scalar dBm value referred to the VNA port reference plane.
        Use VnaPowerCal to correct to the DUT plane.
        """

    @abstractmethod
    def measure_output_power_dbm(self, freq_hz: float) -> float:
        """Return delivered power at the output port in dBm (MLOG of b-wave).

        Reads the b-wave at the port configured as output_port in the bench YAML.
        The VNA formats the reading as MLOG → FDAT so the application receives
        a scalar dBm value referred to the VNA port reference plane.
        Use VnaPowerCal to correct to the DUT plane.
        """

    @abstractmethod
    def measure_reflected_input_power_dbm(self, freq_hz: float) -> float:
        """Return reflected power at the input port in dBm (MLOG of b-wave at input_port).

        This is b1 — the wave coming back out of the DUT input toward the source.
        Referred to the VNA port reference plane.
        """

    @abstractmethod
    def measure_incident_output_power_dbm(self, freq_hz: float) -> float:
        """Return incident power at the output port in dBm (MLOG of a-wave at output_port).

        This is a2 — the wave arriving at the output port from the load side.
        Referred to the VNA port reference plane.
        """

    # ── Attenuator ────────────────────────────────────────────────────────────

    @abstractmethod
    def get_source_attenuation_db(self, port: int | None = None) -> float:
        """Return the current source attenuator setting in dB for the given port.

        If port is None, queries the generator port configured in the bench YAML.
        In low-noise (auto) mode the hardware selects the attenuator value based
        on the set power level — this method reads back whatever the instrument
        has chosen.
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
