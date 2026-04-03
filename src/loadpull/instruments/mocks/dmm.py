"""
MockDMM — implements the DMM ABC with fixed return values.
"""

from loadpull.instruments.mocks.base import MockInstrument
from loadpull.instruments.dmm.interface import DMM


class MockDMM(MockInstrument, DMM):

    def __init__(self, voltage_v: float = 3.0, current_a: float = 0.05):
        MockInstrument.__init__(self)
        DMM.__init__(self)
        object.__setattr__(self, "_voltage_v", voltage_v)
        object.__setattr__(self, "_current_a", current_a)

    # ── Base Instrument ───────────────────────────────────────────────────────

    def connect(self) -> None:
        object.__setattr__(self, "_connected", True)

    def disconnect(self) -> None:
        object.__setattr__(self, "_connected", False)

    def identify(self) -> str:
        return "MockDMM/1.0"

    def reset(self) -> None:
        pass

    def clear(self) -> None:
        pass

    def check_errors(self) -> list[str]:
        return []

    # ── Measurement ───────────────────────────────────────────────────────────

    def measure_voltage(self) -> float:
        return object.__getattribute__(self, "_voltage_v")

    def measure_current(self) -> float:
        return object.__getattribute__(self, "_current_a")
