"""
MockPowerMeter — implements the PowerMeter ABC with fixed return values.
"""

from loadpull.instruments.mocks.base import MockInstrument
from loadpull.instruments.power_meter.interface import PowerMeter


class MockPowerMeter(MockInstrument, PowerMeter):

    def __init__(self, power_dbm: float = -10.0):
        MockInstrument.__init__(self)
        PowerMeter.__init__(self)
        object.__setattr__(self, "_power_dbm", power_dbm)

    # ── Base Instrument ───────────────────────────────────────────────────────

    def connect(self) -> None:
        object.__setattr__(self, "_connected", True)

    def disconnect(self) -> None:
        object.__setattr__(self, "_connected", False)

    def identify(self) -> str:
        return "MockPowerMeter/1.0"

    def reset(self) -> None:
        pass

    def clear(self) -> None:
        pass

    def check_errors(self) -> list[str]:
        return []

    # ── Measurement ───────────────────────────────────────────────────────────

    def measure(self, freq_hz: float) -> float:
        return object.__getattribute__(self, "_power_dbm")
