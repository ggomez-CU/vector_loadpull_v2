"""
Keysight E36232A Dual-Output DC Power Supply driver.

Communicates via SCPI over TCP socket (port 5025) or VISA.
Channel selection uses INST:NSEL. Declare each output as a separate
named instrument in the bench YAML:

    vdd:
      driver: E36232A
      transport: socket
      host: 192.168.1.31
      port: 5025
      channel: 1

    vgg:
      driver: E36232A
      transport: socket
      host: 192.168.1.31
      port: 5025
      channel: 2

Both entries share one physical TCP connection (the runner caches by address).
Power is computed as V × I (the E36232A has no direct power query).
"""

from __future__ import annotations

from loadpull.core.registry import registry
from loadpull.instruments.power_supply.interface import PowerSupply, SupplyReading


class E36232A(PowerSupply):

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
        self._t.write(f"INST:NSEL {self._ch}")
        self._t.write(f"VOLT {volts}")

    def set_current_limit(self, amps: float) -> None:
        self._t.write(f"INST:NSEL {self._ch}")
        self._t.write(f"CURR {amps}")

    def set_output(self, enabled: bool) -> None:
        self._t.write(f"INST:NSEL {self._ch}")
        self._t.write(f"OUTP {'ON' if enabled else 'OFF'}")

    # ── Measurement ───────────────────────────────────────────────────────────

    def measure_voltage(self) -> float:
        self._t.write(f"INST:NSEL {self._ch}")
        return float(self._t.query("MEAS:VOLT?"))

    def measure_current(self) -> float:
        self._t.write(f"INST:NSEL {self._ch}")
        return float(self._t.query("MEAS:CURR?"))

    def measure(self) -> SupplyReading:
        self._t.write(f"INST:NSEL {self._ch}")
        v = float(self._t.query("MEAS:VOLT?"))
        i = float(self._t.query("MEAS:CURR?"))
        return SupplyReading(voltage_v=v, current_a=i, power_w=v * i)


registry.register("E36232A", E36232A)
