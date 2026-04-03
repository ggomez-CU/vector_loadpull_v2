"""
MockPowerSupply — implements the PowerSupply ABC backed by a JSON fixture file.

Returns fixture voltage and current values from measure calls.
Tracks setpoint and output state in memory.
"""

import json
from pathlib import Path

from loadpull.instruments.mocks.base import MockInstrument
from loadpull.instruments.power_supply.interface import PowerSupply, SupplyReading

_FIXTURES = Path(__file__).parent / "fixtures"


class MockPowerSupply(MockInstrument, PowerSupply):

    def __init__(self, fixture: str = "supply_good"):
        MockInstrument.__init__(self)
        PowerSupply.__init__(self)
        data = json.loads((_FIXTURES / f"{fixture}.json").read_text())
        object.__setattr__(self, "_fixture", data)
        object.__setattr__(self, "_voltage_setpoint", 0.0)
        object.__setattr__(self, "_current_limit", 1.0)
        object.__setattr__(self, "_output_enabled", False)

    # ── Base Instrument ───────────────────────────────────────────────────────

    def connect(self) -> None:
        object.__setattr__(self, "_connected", True)
        object.__setattr__(self, "_state", "connected")

    def disconnect(self) -> None:
        object.__setattr__(self, "_connected", False)
        object.__setattr__(self, "_state", "disconnected")

    def identify(self) -> str:
        return object.__getattribute__(self, "_fixture").get(
            "identify", "MockPowerSupply/1.0"
        )

    def reset(self) -> None:
        object.__setattr__(self, "_voltage_setpoint", 0.0)
        object.__setattr__(self, "_output_enabled", False)

    def clear(self) -> None:
        pass

    def check_errors(self) -> list[str]:
        return []

    # ── Configuration ─────────────────────────────────────────────────────────

    def set_voltage(self, volts: float) -> None:
        object.__setattr__(self, "_voltage_setpoint", volts)

    def set_current_limit(self, amps: float) -> None:
        object.__setattr__(self, "_current_limit", amps)

    def set_output(self, enabled: bool) -> None:
        object.__setattr__(self, "_output_enabled", enabled)

    # ── Measurement ───────────────────────────────────────────────────────────

    def measure_voltage(self) -> float:
        return object.__getattribute__(self, "_fixture")["voltage_v"]

    def measure_current(self) -> float:
        return object.__getattribute__(self, "_fixture")["current_a"]

    def measure(self) -> SupplyReading:
        v = self.measure_voltage()
        i = self.measure_current()
        return SupplyReading(voltage_v=v, current_a=i, power_w=v * i)
