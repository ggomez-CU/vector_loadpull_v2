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


class _MockTransport:
    """No-op transport stub so scripts that call vna._t.write() / query()
    directly still work during preflight dry-runs."""

    def write(self, cmd: str) -> None:
        pass

    def query(self, cmd: str) -> str:
        return "1"


class MockVNA(MockInstrument, VNA):

    def __init__(self, fixture: str = "vna_good"):
        MockInstrument.__init__(self)
        VNA.__init__(self)
        data = json.loads((_FIXTURES / f"{fixture}.json").read_text())
        object.__setattr__(self, "_fixture", data)
        object.__setattr__(self, "_rf_on", False)
        object.__setattr__(self, "_power_dbm", -10.0)
        object.__setattr__(self, "_ifbw_hz", 1000.0)
        object.__setattr__(self, "_t", _MockTransport())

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

    # ── Configuration (continued) ────────────────────────────────────────────

    def set_cw(self, freq_hz: float) -> None:
        pass  # no-op in mock — CW hold has no meaningful state to track

    # ── Trace management (no-ops in mock) ────────────────────────────────────

    def init_wave_traces(self)   -> None: pass
    def init_sparam_traces(self) -> None: pass
    def remove_wave_traces(self) -> None: pass
    def remove_sparam_traces(self) -> None: pass
    def clear_traces(self)       -> None: pass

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
        def _tile(key_r, key_i):
            arr = np.array(d[key_r]) + 1j * np.array(d[key_i])
            return np.resize(arr, points)
        return SParams(
            freq_hz = freq,
            s11     = _tile("s11_real", "s11_imag"),
            s21     = _tile("s21_real", "s21_imag"),
            s12     = _tile("s12_real", "s12_imag"),
            s22     = _tile("s22_real", "s22_imag"),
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
        def _tile(key_r, key_i):
            arr = np.array(d[key_r]) + 1j * np.array(d[key_i])
            return np.resize(arr, points)
        return WaveParams(
            freq_hz = freq,
            a1      = _tile("a1_real", "a1_imag"),
            b1      = _tile("b1_real", "b1_imag"),
            a2      = _tile("a2_real", "a2_imag"),
            b2      = _tile("b2_real", "b2_imag"),
        )

    # ── Measurements ──────────────────────────────────────────────────────────

    def measure_input_power_dbm(self, freq_hz: float) -> float:
        self._assert_rf_on()
        self._check_timeout_fixture("measure_input_power_dbm")
        w = self._build_waves_single()
        return 20.0 * float(np.log10(abs(w.a1) + 1e-300)) + 30.0

    def measure_output_power_dbm(self, freq_hz: float) -> float:
        self._assert_rf_on()
        self._check_timeout_fixture("measure_output_power_dbm")
        w = self._build_waves_single()
        return 20.0 * float(np.log10(abs(w.b2) + 1e-300)) + 30.0

    def measure_reflected_input_power_dbm(self, freq_hz: float) -> float:
        self._assert_rf_on()
        self._check_timeout_fixture("measure_reflected_input_power_dbm")
        w = self._build_waves_single()
        return 20.0 * float(np.log10(abs(w.b1) + 1e-300)) + 30.0

    def measure_incident_output_power_dbm(self, freq_hz: float) -> float:
        self._assert_rf_on()
        self._check_timeout_fixture("measure_incident_output_power_dbm")
        w = self._build_waves_single()
        return 20.0 * float(np.log10(abs(w.a2) + 1e-300)) + 30.0

    def get_source_attenuation_db(self, port: int | None = None) -> float:
        return 0.0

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
