"""
Keysight 34400-series DMM driver.

Compatible with 34401A, 34410A, 34411A, 34460A, 34461A, 34465A, 34470A.
Communicates via SCPI over TCP socket (port 5025) or VISA.

All four measurement modes (voltage, current, resistance, temperature) are
supported. Temperature requires an appropriate probe to be connected and
configured on the instrument.

YAML bench config example:
    dmm:
      driver: K34400A
      transport: socket
      host: 192.168.1.40
      port: 5025
"""

from __future__ import annotations

from loadpull.core.registry import registry
from loadpull.instruments.dmm.interface import DMM


class K34400A(DMM):

    def __init__(self, transport):
        super().__init__()
        self._t = transport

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
            if resp.startswith("+0,") or resp.startswith("0,"):
                break
            errors.append(resp)
            if len(errors) > 20:
                break
        return errors

    # ── Required measurements ─────────────────────────────────────────────────

    def measure_voltage(self) -> float:
        """Measure DC voltage in volts."""
        return float(self._t.query("MEAS:VOLT:DC?"))

    def measure_current(self) -> float:
        """Measure DC current in amps."""
        return float(self._t.query("MEAS:CURR:DC?"))

    # ── Optional measurements ─────────────────────────────────────────────────

    def measure_resistance(self) -> float:
        """Measure 2-wire resistance in ohms."""
        return float(self._t.query("MEAS:RES?"))

    def measure_temperature(self) -> float:
        """Measure temperature in °C using the configured probe."""
        return float(self._t.query("MEAS:TEMP?"))


registry.register("K34400A", K34400A)
