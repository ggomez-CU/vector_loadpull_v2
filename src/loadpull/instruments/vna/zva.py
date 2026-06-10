"""
Rohde & Schwarz ZVA VNA driver.

Communicates via SCPI over TCP socket (port 5025) or VISA.
Compatible with ZVA, ZNB, and ZNA models that share the same SCPI set.

Trace groups ("waves", "sparams") are initialized once and tracked in
_active_traces. Multiple groups can coexist on the same channel — the ZVA
supports mixed wave-quantity and S-parameter traces simultaneously.
Traces are only configured when not already present in _active_traces.
Sweep parameters are cached and only re-sent when they change.
Only the trigger fires on every measurement.

YAML bench config example:
    vna:
      driver: ZVA
      resource: "TCPIP0::192.168.1.10::inst0::INSTR"
      channel: 1
      input_port: 3
      output_port: 4
      timeout_s: 10.0
"""

from __future__ import annotations

import numpy as np

from loadpull.instruments.vna.interface import VNA, SParams, WaveParams
from loadpull.core.registry import registry


class ZVA(VNA):

    def __init__(
        self,
        transport,
        channel:        int        = 1,
        input_port:     int        = 1,
        output_port:    int        = 2,
        generator_port: int | None = None,
    ):
        super().__init__()
        self._t              = transport
        self._channel        = channel
        self._input_port     = input_port
        self._output_port    = output_port
        self._generator_port = generator_port if generator_port is not None else input_port

        # Tracks which trace groups are currently defined on the instrument.
        # Values: "waves" | "sparams"
        # Add to this set when traces are defined; remove when cleared.
        self._active_traces: set[str] = set()

        # Sweep parameter cache — only re-send when values change
        self._sweep_type:   str   = ""
        self._sweep_start:  float = -1.0
        self._sweep_stop:   float = -1.0
        self._sweep_points: int   = -1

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
        self._active_traces.clear()
        self._sweep_type = ""

    def clear(self) -> None:
        self._t.write("*CLS")

    def check_errors(self) -> list[str]:
        errors = []
        while True:
            resp = self._t.query("SYST:ERR?").strip()
            if resp.startswith("0,"):
                break
            errors.append(resp)
            if len(errors) > 20:
                break
        return errors

    # ── Configuration ─────────────────────────────────────────────────────────

    def set_power(self, dbm: float) -> None:
        self._t.write(f"SOUR{self._channel}:POW{self._generator_port} {dbm}")
        self._trigger_sweep()
        
    def set_rf_output(self, enabled: bool) -> None:
        self._t.write(f"OUTP {'ON' if enabled else 'OFF'}")

    def set_if_bandwidth(self, hz: float) -> None:
        self._t.write(f"SENS{self._channel}:BWID {hz}")

    def set_cw(self, freq_hz: float) -> None:
        ch = self._channel
        self._t.write(f"SENS{ch}:SWE:TYPE CW")
        self._t.write(f"SENS{ch}:FREQ:CW {freq_hz}")
        self._t.write(f"INIT{ch}:CONT OFF")

    # ── Trace management ──────────────────────────────────────────────────────

    def clear_traces(self) -> None:
        """Delete all traces from the channel and reset the active trace registry."""
        self._t.write(f"CALC{self._channel}:PAR:DEL:ALL")
        self._active_traces.clear()

    def init_wave_traces(self) -> None:
        """Define wave quantity traces if not already present."""
        if "waves" in self._active_traces:
            return
        ch = self._channel
        ip = self._input_port
        op = self._output_port
        gp = self._generator_port
        self._t.write(f"CALC{ch}:PAR:SDEF 'a_in',  'A{ip}D{gp}'")
        self._t.write(f"CALC{ch}:PAR:SDEF 'b_in',  'B{ip}D{gp}'")
        self._t.write(f"CALC{ch}:PAR:SDEF 'a_out', 'A{op}D{gp}'")
        self._t.write(f"CALC{ch}:PAR:SDEF 'b_out', 'B{op}D{gp}'")
        self._active_traces.add("waves")

    def init_sparam_traces(self) -> None:
        """Define S-parameter traces if not already present."""
        if "sparams" in self._active_traces:
            return
        ch = self._channel
        for name in ("S11", "S21", "S12", "S22"):
            self._t.write(f"CALC{ch}:PAR:SDEF '{name}', '{name}'")
        self._active_traces.add("sparams")

    def remove_wave_traces(self) -> None:
        """Delete wave quantity traces and remove from active registry."""
        if "waves" not in self._active_traces:
            return
        ch = self._channel
        for name in ("a_in", "b_in", "a_out", "b_out"):
            self._t.write(f"CALC{ch}:PAR:DEL '{name}'")
        self._active_traces.discard("waves")

    def remove_sparam_traces(self) -> None:
        """Delete S-parameter traces and remove from active registry."""
        if "sparams" not in self._active_traces:
            return
        ch = self._channel
        for name in ("S11", "S21", "S12", "S22"):
            self._t.write(f"CALC{ch}:PAR:DEL '{name}'")
        self._active_traces.discard("sparams")

    def _init_wave_power_trace(self, wave: str, port: int) -> str:
        """Define a log-magnitude wave trace (a or b) for port, return its name.

        wave must be 'a' or 'b'.  MLOG format gives 20·log10(|wave|) in dB;
        adding 30 at read time converts from √W reference to dBm.
        """
        trace_key  = f"pwr_{wave}{port}"
        trace_name = f"{wave}{port}_pwr"
        if trace_key not in self._active_traces:
            ch       = self._channel
            quantity = f"{wave.upper()}{port}D{self._generator_port}"
            self._t.write(f"CALC{ch}:PAR:SDEF '{trace_name}', '{quantity}'")
            self._t.write(f"CALC{ch}:PAR:SEL '{trace_name}'")
            self._t.write(f"CALC{ch}:FORM MLOG")
            self._active_traces.add(trace_key)
        return trace_name

    # ── Internal helpers ──────────────────────────────────────────────────────

    def _ensure_lin_sweep(self, start_hz: float, stop_hz: float, points: int) -> None:
        """Configure linear sweep — only re-sends if parameters have changed."""
        if (self._sweep_type   == "LIN"
                and self._sweep_start  == start_hz
                and self._sweep_stop   == stop_hz
                and self._sweep_points == points):
            return
        ch = self._channel
        self._t.write(f"SENS{ch}:SWE:TYPE LIN")
        self._t.write(f"SENS{ch}:FREQ:STAR {start_hz}")
        self._t.write(f"SENS{ch}:FREQ:STOP {stop_hz}")
        self._t.write(f"SENS{ch}:SWE:POIN {points}")
        self._sweep_type   = "LIN"
        self._sweep_start  = start_hz
        self._sweep_stop   = stop_hz
        self._sweep_points = points

    def _ensure_cw(self, freq_hz: float) -> None:
        """Configure CW mode — only re-sends if frequency has changed."""
        if self._sweep_type == "CW" and self._sweep_start == freq_hz:
            return
        ch = self._channel
        self._t.write(f"SENS{ch}:SWE:TYPE CW")
        self._t.write(f"SENS{ch}:SWE:POIN 1")
        self._t.write(f"SENS{ch}:FREQ:CW {freq_hz}")
        self._sweep_type  = "CW"
        self._sweep_start = freq_hz

    def _trigger_sweep(self, timeout_s: float = 60.0) -> None:
        ch = self._channel
        self._t.write(f"TRIG:SOUR IMM")
        self._t.write(f"INIT{ch}:CONT OFF")
        self._t.write(f"INIT{ch}:IMM")
        self._t.query("*OPC?", timeout_s=timeout_s)

    def _fetch_freq_axis(self) -> np.ndarray:
        raw = self._t.query(f"CALC{self._channel}:DATA:STIM?")
        return np.array([float(x) for x in raw.split(",") if x.strip()])

    def _fetch_trace_complex(self, tracename: str) -> np.ndarray:
        """Fetch a named trace as a complex numpy array (SDATA = interleaved re/im)."""
        ch = self._channel
        self._t.write(f"CALC{ch}:PAR:SEL '{tracename}'")
        raw  = self._t.query(f"CALC{ch}:DATA? SDATA")
        nums = [float(x) for x in raw.split(",") if x.strip()]
        return np.array(nums[0::2]) + 1j * np.array(nums[1::2])

    # ── Sweep measurements ────────────────────────────────────────────────────

    def measure_waves_sweep(
        self,
        start_hz: float,
        stop_hz:  float,
        points:   int,
    ) -> WaveParams:
        self.init_wave_traces()
        self._ensure_lin_sweep(start_hz, stop_hz, points)
        self._trigger_sweep()
        freq_hz = self._fetch_freq_axis()
        return WaveParams(
            freq_hz = freq_hz,
            a1      = self._fetch_trace_complex("a_in"),
            b1      = self._fetch_trace_complex("b_in"),
            a2      = self._fetch_trace_complex("a_out"),
            b2      = self._fetch_trace_complex("b_out"),
        )

    def measure_sparams_sweep(
        self,
        start_hz: float,
        stop_hz:  float,
        points:   int,
    ) -> SParams:
        self.init_sparam_traces()
        self._ensure_lin_sweep(start_hz, stop_hz, points)
        self._trigger_sweep()
        freq_hz = self._fetch_freq_axis()
        return SParams(
            freq_hz = freq_hz,
            s11     = self._fetch_trace_complex("S11"),
            s21     = self._fetch_trace_complex("S21"),
            s12     = self._fetch_trace_complex("S12"),
            s22     = self._fetch_trace_complex("S22"),
        )

    # ── Absolute power ────────────────────────────────────────────────────────

    def _read_power_trace_dbm(self, trace_name: str) -> float:
        """Fetch the MLOG trace value and convert to dBm (+30 for √W ref)."""
        ch = self._channel
        self._t.write(f"CALC{ch}:PAR:SEL '{trace_name}'")
        raw = self._t.query(f"CALC{ch}:DATA? FDAT")
        return float(raw.split(",")[0]) + 30.0

    def measure_input_power_dbm(self, freq_hz: float) -> float:
        trace_name = self._init_wave_power_trace("a", self._input_port)
        self._ensure_cw(freq_hz)
        self._trigger_sweep()
        return self._read_power_trace_dbm(trace_name)

    def measure_output_power_dbm(self, freq_hz: float) -> float:
        trace_name = self._init_wave_power_trace("b", self._output_port)
        self._ensure_cw(freq_hz)
        self._trigger_sweep()
        return self._read_power_trace_dbm(trace_name)

    def measure_reflected_input_power_dbm(self, freq_hz: float) -> float:
        trace_name = self._init_wave_power_trace("b", self._input_port)
        self._ensure_cw(freq_hz)
        self._trigger_sweep()
        return self._read_power_trace_dbm(trace_name)

    def measure_incident_output_power_dbm(self, freq_hz: float) -> float:
        trace_name = self._init_wave_power_trace("a", self._output_port)
        self._ensure_cw(freq_hz)
        self._trigger_sweep()
        return self._read_power_trace_dbm(trace_name)

    # ── Attenuator ────────────────────────────────────────────────────────────

    def get_source_attenuation_db(self, port: int | None = None) -> float:
        p = port if port is not None else self._generator_port
        return float(self._t.query(f"SOUR{self._channel}:POW{p}:ATT:AUTO:VAL?"))

    # ── Single-point measurements ─────────────────────────────────────────────

    def measure_waves(self, freq_hz: float) -> WaveParams:
        self.init_wave_traces()
        self._ensure_cw(freq_hz)
        self._trigger_sweep()
        return WaveParams(
            freq_hz = freq_hz,
            a1      = complex(self._fetch_trace_complex("a_in")[0]),
            b1      = complex(self._fetch_trace_complex("b_in")[0]),
            a2      = complex(self._fetch_trace_complex("a_out")[0]),
            b2      = complex(self._fetch_trace_complex("b_out")[0]),
        )

    def measure_sparams(self, freq_hz: float) -> SParams:
        self.init_sparam_traces()
        self._ensure_cw(freq_hz)
        self._trigger_sweep()
        return SParams(
            freq_hz = freq_hz,
            s11     = complex(self._fetch_trace_complex("S11")[0]),
            s21     = complex(self._fetch_trace_complex("S21")[0]),
            s12     = complex(self._fetch_trace_complex("S12")[0]),
            s22     = complex(self._fetch_trace_complex("S22")[0]),
        )


registry.register("ZVA", ZVA)
