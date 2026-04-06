"""
Rohde & Schwarz ZVA VNA driver.

Communicates via SCPI over TCP socket (port 5025) or VISA.
Compatible with ZVA, ZNB, and ZNA models that share the same SCPI set.

YAML bench config example:
    vna:
      driver: ZVA
      transport: socket
      host: 192.168.1.10
      port: 5025
      channel: 1          # optional, defaults to 1
"""

from __future__ import annotations

import numpy as np

from loadpull.instruments.vna.interface import VNA, SParams, WaveParams
from loadpull.core.registry import registry


class ZVA(VNA):

    def __init__(
        self,
        transport,
        channel:        int      = 1,
        input_port:     int      = 1,
        output_port:    int      = 2,
        generator_port: int | None = None,
    ):
        super().__init__()
        self._t              = transport
        self._channel        = channel
        self._input_port     = input_port
        self._output_port    = output_port
        self._generator_port = generator_port if generator_port is not None else input_port

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def connect(self) -> None:
        self._t.connect()
        self._connected = True

    def disconnect(self) -> None:
        self._t.disconnect()
        self._connected = False

    # ── Identity / state ──────────────────────────────────────────────────────

    def identify(self) -> str:
        return self._t.query("*IDN?")

    def reset(self) -> None:
        self._t.write("*RST")
        self._t.query("*OPC?")

    def clear(self) -> None:
        self._t.write("*CLS")

    def check_errors(self) -> list[str]:
        errors = []
        while True:
            resp = self._t.query("SYST:ERR?").strip()
            if resp.startswith("0,"):
                break
            errors.append(resp)
            if len(errors) > 20:   # safety cap — never loop indefinitely
                break
        return errors

    # ── Configuration ─────────────────────────────────────────────────────────

    def set_power(self, dbm: float) -> None:
        """Set source power on the generator port."""
        self._t.write(f"SOUR{self._channel}:POW:PORT{self._generator_port} {dbm}")

    def set_rf_output(self, enabled: bool) -> None:
        """Enable or disable all RF outputs."""
        self._t.write(f"OUTP {'ON' if enabled else 'OFF'}")

    def set_if_bandwidth(self, hz: float) -> None:
        self._t.write(f"SENS{self._channel}:BWID {hz}")

    # ── Internal helpers ──────────────────────────────────────────────────────

    def _setup_lin_sweep(self, start_hz: float, stop_hz: float, points: int) -> None:
        ch = self._channel
        self._t.write(f"SENS{ch}:SWE:TYPE LIN")
        self._t.write(f"SENS{ch}:FREQ:STAR {start_hz}")
        self._t.write(f"SENS{ch}:FREQ:STOP {stop_hz}")
        self._t.write(f"SENS{ch}:SWE:POIN {points}")

    def _setup_cw(self, freq_hz: float) -> None:
        ch = self._channel
        self._t.write(f"SENS{ch}:SWE:TYPE CW")
        self._t.write(f"SENS{ch}:SWE:POIN 1")
        self._t.write(f"SENS{ch}:FREQ:CW {freq_hz}")

    def _trigger_sweep(self, timeout_s: float = 30.0) -> None:
        ch = self._channel
        self._t.write(f"INIT{ch}:CONT OFF")
        self._t.write(f"INIT{ch}:IMM")
        self._t.query("*OPC?", timeout_s=timeout_s)

    def _fetch_freq_axis(self) -> np.ndarray:
        raw = self._t.query(f"CALC{self._channel}:DATA:STIM?")
        return np.array([float(x) for x in raw.split(",") if x.strip()])

    def _fetch_trace_complex(self, tracename: str) -> np.ndarray:
        """Select a trace by name and return its data as a complex numpy array.

        SDATA returns interleaved real/imag float pairs regardless of display
        format, so no format command is needed.
        """
        ch = self._channel
        self._t.write(f"CALC{ch}:PAR:SEL '{tracename}'")
        raw  = self._t.query(f"CALC{ch}:DATA? SDATA")
        nums = [float(x) for x in raw.split(",") if x.strip()]
        return np.array(nums[0::2]) + 1j * np.array(nums[1::2])

    def _setup_sparam_traces(self) -> None:
        ch = self._channel
        self._t.write(f"CALC{ch}:PAR:DEL:ALL")
        for name in ("S11", "S21", "S12", "S22"):
            self._t.write(f"CALC{ch}:PAR:SDEF '{name}', '{name}'")

    def _setup_wave_traces(self) -> None:
        """Set up a_in, b_in, a_out, b_out wave quantity traces."""
        ch  = self._channel
        ip  = self._input_port
        op  = self._output_port
        gp  = self._generator_port
        self._t.write(f"CALC{ch}:PAR:DEL:ALL")
        self._t.write(f"CALC{ch}:PAR:SDEF 'a_in',  'A{ip}D{gp}'")
        self._t.write(f"CALC{ch}:PAR:SDEF 'b_in',  'B{ip}D{gp}'")
        self._t.write(f"CALC{ch}:PAR:SDEF 'a_out', 'A{op}D{gp}'")
        self._t.write(f"CALC{ch}:PAR:SDEF 'b_out', 'B{op}D{gp}'")

    # ── Sweep mode ────────────────────────────────────────────────────────────

    def measure_sparams_sweep(
        self,
        start_hz: float,
        stop_hz:  float,
        points:   int,
    ) -> SParams:
        self._setup_sparam_traces()
        self._setup_lin_sweep(start_hz, stop_hz, points)
        self._trigger_sweep()
        freq_hz = self._fetch_freq_axis()
        return SParams(
            freq_hz = freq_hz,
            s11     = self._fetch_trace_complex("S11"),
            s21     = self._fetch_trace_complex("S21"),
            s12     = self._fetch_trace_complex("S12"),
            s22     = self._fetch_trace_complex("S22"),
        )

    def measure_waves_sweep(
        self,
        start_hz: float,
        stop_hz:  float,
        points:   int,
    ) -> WaveParams:
        self._setup_wave_traces()
        self._setup_lin_sweep(start_hz, stop_hz, points)
        self._trigger_sweep()
        freq_hz = self._fetch_freq_axis()
        return WaveParams(
            freq_hz = freq_hz,
            a1      = self._fetch_trace_complex("a_in"),
            b1      = self._fetch_trace_complex("b_in"),
            a2      = self._fetch_trace_complex("a_out"),
            b2      = self._fetch_trace_complex("b_out"),
        )

    # ── Single-point mode ─────────────────────────────────────────────────────

    def measure_sparams(self, freq_hz: float) -> SParams:
        self._setup_sparam_traces()
        self._setup_cw(freq_hz)
        self._trigger_sweep()
        return SParams(
            freq_hz = freq_hz,
            s11     = complex(self._fetch_trace_complex("S11")[0]),
            s21     = complex(self._fetch_trace_complex("S21")[0]),
            s12     = complex(self._fetch_trace_complex("S12")[0]),
            s22     = complex(self._fetch_trace_complex("S22")[0]),
        )

    def measure_waves(self, freq_hz: float) -> WaveParams:
        self._setup_wave_traces()
        self._setup_cw(freq_hz)
        self._trigger_sweep()
        return WaveParams(
            freq_hz = freq_hz,
            a1      = complex(self._fetch_trace_complex("a_in")[0]),
            b1      = complex(self._fetch_trace_complex("b_in")[0]),
            a2      = complex(self._fetch_trace_complex("a_out")[0]),
            b2      = complex(self._fetch_trace_complex("b_out")[0]),
        )


registry.register("ZVA", ZVA)
