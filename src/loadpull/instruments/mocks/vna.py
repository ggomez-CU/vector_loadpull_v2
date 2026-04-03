"""
MockVNA — implements the VNA ABC backed by a JSON fixture file.

State machine enforces correct usage:
  disconnected → connected → rf_off ↔ rf_on

Calling a measurement method without RF on raises InstrumentStateError.
This catches test scripts that forget set_rf_output(True).
"""

import json
from pathlib import Path

import numpy as np

from loadpull.core.exceptions import InstrumentStateError, TimeoutError
from loadpull.instruments.mocks.base import MockInstrument
from loadpull.instruments.vna.interface import VNA, SParams, WaveParams

_FIXTURES = Path(__file__).parent / "fixtures"


class MockVNA(MockInstrument, VNA):

    def __init__(self, fixture: str = "vna_good"):
        MockInstrument.__init__(self)
        VNA.__init__(self)
        data = json.loads((_FIXTURES / f"{fixture}.json").read_text())
        object.__setattr__(self, "_fixture", data)
        object.__setattr__(self, "_rf_on", False)
        object.__setattr__(self, "_power_dbm", -10.0)
        object.__setattr__(self, "_ifbw_hz", 1000.0)

    # ── Base Instrument ───────────────────────────────────────────────────────

    def connect(self) -> None:
        object.__setattr__(self, "_connected", True)
        object.__setattr__(self, "_state", "connected")

    def disconnect(self) -> None:
        object.__setattr__(self, "_connected", False)
        object.__setattr__(self, "_state", "disconnected")

    def identify(self) -> str:
        return object.__getattribute__(self, "_fixture").get(
            "identify", "MockVNA/1.0"
        )

    def reset(self) -> None:
        object.__setattr__(self, "_rf_on", False)
        object.__setattr__(self, "_state", "connected")

    def clear(self) -> None:
        pass

    def check_errors(self) -> list[str]:
        return []

    # ── Configuration ─────────────────────────────────────────────────────────

    def set_power(self, dbm: float) -> None:
        object.__setattr__(self, "_power_dbm", dbm)

    def set_if_bandwidth(self, hz: float) -> None:
        object.__setattr__(self, "_ifbw_hz", hz)

    def set_rf_output(self, enabled: bool) -> None:
        object.__setattr__(self, "_rf_on", enabled)
        object.__setattr__(self, "_state", "rf_on" if enabled else "rf_off")

    # ── State guard ───────────────────────────────────────────────────────────

    def _assert_rf_on(self) -> None:
        if not object.__getattribute__(self, "_rf_on"):
            raise InstrumentStateError(
                "Measurement called but RF output is off — "
                "call set_rf_output(True) first"
            )

    def _check_timeout_fixture(self, method: str) -> None:
        fixture = object.__getattribute__(self, "_fixture")
        if method in fixture.get("simulate_timeout_on", []):
            raise TimeoutError(
                f"MockVNA: simulated timeout on {method}() "
                f"(fixture: {fixture.get('_description', '')})"
            )

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _build_sparams_single(self) -> SParams:
        d = object.__getattribute__(self, "_fixture")["sparams_single"]
        return SParams(
            freq_hz = d["freq_hz"],
            s11     = complex(d["s11_real"], d["s11_imag"]),
            s21     = complex(d["s21_real"], d["s21_imag"]),
            s12     = complex(d["s12_real"], d["s12_imag"]),
            s22     = complex(d["s22_real"], d["s22_imag"]),
        )

    def _build_sparams_sweep(self, start_hz, stop_hz, points) -> SParams:
        d = object.__getattribute__(self, "_fixture")["sparams_sweep"]
        freq = np.linspace(start_hz, stop_hz, points)
        return SParams(
            freq_hz = freq,
            s11     = np.array(d["s11_real"]) + 1j * np.array(d["s11_imag"]),
            s21     = np.array(d["s21_real"]) + 1j * np.array(d["s21_imag"]),
            s12     = np.array(d["s12_real"]) + 1j * np.array(d["s12_imag"]),
            s22     = np.array(d["s22_real"]) + 1j * np.array(d["s22_imag"]),
        )

    def _build_waves_single(self) -> WaveParams:
        d = object.__getattribute__(self, "_fixture")["waves_single"]
        return WaveParams(
            freq_hz = d["freq_hz"],
            a1      = complex(d["a1_real"], d["a1_imag"]),
            b1      = complex(d["b1_real"], d["b1_imag"]),
            a2      = complex(d["a2_real"], d["a2_imag"]),
            b2      = complex(d["b2_real"], d["b2_imag"]),
        )

    def _build_waves_sweep(self, start_hz, stop_hz, points) -> WaveParams:
        d = object.__getattribute__(self, "_fixture")["waves_sweep"]
        freq = np.linspace(start_hz, stop_hz, points)
        return WaveParams(
            freq_hz = freq,
            a1      = np.array(d["a1_real"]) + 1j * np.array(d["a1_imag"]),
            b1      = np.array(d["b1_real"]) + 1j * np.array(d["b1_imag"]),
            a2      = np.array(d["a2_real"]) + 1j * np.array(d["a2_imag"]),
            b2      = np.array(d["b2_real"]) + 1j * np.array(d["b2_imag"]),
        )

    # ── Measurements ──────────────────────────────────────────────────────────

    def measure_sparams(self, freq_hz: float) -> SParams:
        self._assert_rf_on()
        self._check_timeout_fixture("measure_sparams")
        return self._build_sparams_single()

    def measure_sparams_sweep(
        self, start_hz: float, stop_hz: float, points: int
    ) -> SParams:
        self._assert_rf_on()
        self._check_timeout_fixture("measure_sparams_sweep")
        return self._build_sparams_sweep(start_hz, stop_hz, points)

    def measure_waves(self, freq_hz: float) -> WaveParams:
        self._assert_rf_on()
        self._check_timeout_fixture("measure_waves")
        return self._build_waves_single()

    def measure_waves_sweep(
        self, start_hz: float, stop_hz: float, points: int
    ) -> WaveParams:
        self._assert_rf_on()
        self._check_timeout_fixture("measure_waves_sweep")
        return self._build_waves_sweep(start_hz, stop_hz, points)
