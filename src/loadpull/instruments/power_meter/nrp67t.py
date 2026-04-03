"""
Rohde & Schwarz NRP67T power sensor driver.

Communicates via SCPI over TCP socket or VISA. The sensor is configured
for continuous average power mode and returns measurements in dBm.

The frequency must be supplied at each measurement call so the sensor
applies the correct internal calibration factor.

YAML bench config example:
    power_meter:
      driver: NRP67T
      transport: socket
      host: 192.168.1.50
      port: 5025
"""

from __future__ import annotations

import math

from loadpull.core.registry import registry
from loadpull.instruments.power_meter.interface import PowerMeter


class NRP67T(PowerMeter):

    def __init__(self, transport):
        super().__init__()
        self._t = transport

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def connect(self) -> None:
        self._t.connect()
        self._connected = True
        # Configure for continuous average power, result unit dBm.
        self._t.write("SENS:FUNC 'POW:AVG'")
        self._t.write("UNIT:POW DBM")
        self._t.write("INIT:CONT ON")

    def disconnect(self) -> None:
        self._t.disconnect()
        self._connected = False

    # ── Identity / state ──────────────────────────────────────────────────────

    def identify(self) -> str:
        return self._t.query("*IDN?")

    def reset(self) -> None:
        self._t.write("*RST")
        self._t.query("*OPC?")
        # Re-apply defaults after reset.
        self._t.write("SENS:FUNC 'POW:AVG'")
        self._t.write("UNIT:POW DBM")
        self._t.write("INIT:CONT ON")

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

    # ── Measurement ───────────────────────────────────────────────────────────

    def measure(self, freq_hz: float) -> float:
        """Set frequency for cal-factor selection and return power in dBm."""
        self._t.write(f"SENS:FREQ {freq_hz}")
        return float(self._t.query("FETCH?"))

    def trigger(self) -> None:
        """Send an explicit trigger (switches to single-shot mode)."""
        self._t.write("INIT:CONT OFF")
        self._t.write("INIT")


registry.register("NRP67T", NRP67T)
