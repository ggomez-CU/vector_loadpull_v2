"""
Keysight N6705C DC Power Analyzer driver.

Communicates via SCPI over TCP socket (port 5025) or VISA.
Supports up to four output modules. Each channel is declared as a
separate named instrument in the bench YAML using the 'channel' key:

    vdd:
      driver: N6705C
      transport: socket
      host: 192.168.1.30
      port: 5025
      channel: 1

    vgg:
      driver: N6705C
      transport: socket
      host: 192.168.1.30
      port: 5025
      channel: 2

Both entries share one physical TCP connection (the runner caches by address).
"""

from __future__ import annotations

from loadpull.core.registry import registry
from loadpull.instruments.power_supply.interface import PowerSupply, SupplyReading


class N6705C(PowerSupply):

    def __init__(self, transport, channel: int = 1):
        super().__init__()
        self._t  = transport
        self._ch = channel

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

    # ── Configuration ─────────────────────────────────────────────────────────

    def set_voltage(self, volts: float) -> None:
        self._t.write(f"VOLT {volts}, (@{self._ch})")

    def set_current_limit(self, amps: float) -> None:
        self._t.write(f"CURR {amps}, (@{self._ch})")

    def set_output(self, enabled: bool) -> None:
        self._t.write(f"OUTP {'ON' if enabled else 'OFF'}, (@{self._ch})")

    # ── Measurement ───────────────────────────────────────────────────────────

    def measure_voltage(self) -> float:
        return float(self._t.query(f"MEAS:VOLT? (@{self._ch})"))

    def measure_current(self) -> float:
        return float(self._t.query(f"MEAS:CURR? (@{self._ch})"))

    def measure(self) -> SupplyReading:
        v = self.measure_voltage()
        i = self.measure_current()
        w = float(self._t.query(f"MEAS:POW? (@{self._ch})"))
        return SupplyReading(voltage_v=v, current_a=i, power_w=w)


registry.register("N6705C", N6705C)
