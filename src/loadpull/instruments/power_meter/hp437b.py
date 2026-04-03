"""
HP 437B Power Meter driver.

Logic ported directly from the reference implementation. Transport and
base class adapted to this app's conventions (self._t, PowerMeter ABC).

YAML bench config example:
    power_meter:
      driver: HP437B
      transport: visa
      resource: "GPIB::13::INSTR"
      timeout_s: 10.0
"""

from __future__ import annotations

import re
import time
from typing import Optional

from loadpull.core.registry import registry
from loadpull.instruments.power_meter.interface import PowerMeter


class HP437B(PowerMeter):

    WRITE_TERMINATOR = ""   # HP437B uses EOI only — no newline

    def __init__(self, transport):
        super().__init__()
        self._t         = transport
        self._frequency = None

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def connect(self) -> None:
        self._t.connect()
        self._t.device_clear()
        self._connected = True

    def disconnect(self) -> None:
        self._t.disconnect()
        self._connected = False

    # ── Identity / state ──────────────────────────────────────────────────────

    def identify(self) -> str:
        return self._t.query("ID")

    def reset(self) -> None:
        """Clear status and reset (best-effort)."""
        try:
            self._t.write("*CLS")
            self._t.write("*RST")
        except Exception:
            pass
        self._frequency = None

    def clear(self) -> None:
        self.clear_syserror()

    def check_errors(self) -> list[str]:
        return []

    # ── Reference implementation ──────────────────────────────────────────────

    def clear_syserror(self):
        try:
            self._t.write("*CLS")
        except Exception:
            pass

    def set_frequency(self, freq_hz: float) -> str:
        """Set the measurement frequency (used for calibration lookup)."""
        self._frequency = int(float(freq_hz))
        self._t.write(f"FR")
        self._t.write(f"{self._frequency} HZ")
        self._t.write(f"EN")
        self._t.write("TR3")
        self._t.write("AV 3")
        self.clear_syserror()
        self._frequency = freq_hz
        return "OK"

    def set_linear(self) -> str:
        """Set the measurement to linear Watts."""
        self._t.write(f"LN;EN")
        self.clear_syserror()
        return "OK"

    def set_dBm(self) -> str:
        """Set the measurement to log (dBm)."""
        self._t.write(f"LG;EN")
        self.clear_syserror()
        return "OK"

    def measure_power(self, freq_hz: Optional[float] = None) -> dict:
        """Return power reading as a dict with 'unit' and 'value' keys."""
        if freq_hz is not None and freq_hz != self._frequency:
            self.set_frequency(freq_hz)
        last_resp = ""
        time.sleep(2)
        for _ in range(3):
            time.sleep(2)
            resp = self._t.query("OD?").strip()
            last_resp = resp
            if not resp:
                time.sleep(0.2)
                continue
            if "TRIGGER HOLD" in resp.upper() or "RANGING" in resp.upper():
                time.sleep(2)
                continue
            match = re.match(
                r"^\s*([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*([A-Za-z]+)?\s*$",
                resp,
            )
            if not match:
                time.sleep(0.2)
                continue
            value = float(match.group(1))
            unit  = match.group(2) or "data"
            return {"unit": unit, "value": value}
        if last_resp:
            return {"data": None, "raw": last_resp}
        return {"data": None}

    # ── PowerMeter ABC ────────────────────────────────────────────────────────

    def measure(self, freq_hz: float) -> float:
        """Return power in dBm. Raises RuntimeError if no valid reading."""
        result = self.measure_power(freq_hz)
        if result.get("value") is None:
            raise RuntimeError(
                f"HP437B: no valid reading (last response: {result.get('raw')!r})"
            )
        return float(result["value"])

    def trigger(self) -> None:
        """Cycle trigger mode to force a fresh measurement."""
        self._t.write("TR3")


registry.register("HP437B", HP437B)
