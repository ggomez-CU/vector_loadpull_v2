"""
MockTuner — implements the Tuner ABC backed by a JSON fixture file.

Tracks current position in memory. If the fixture has "stuck": true,
get_position() always returns the stuck position regardless of move_to().
"""

import json
from pathlib import Path

from loadpull.instruments.mocks.base import MockInstrument
from loadpull.instruments.tuner.interface import Tuner, TunerPosition, TunerLimits

_FIXTURES = Path(__file__).parent / "fixtures"


class MockTuner(MockInstrument, Tuner):

    def __init__(self, fixture: str = "tuner_good"):
        MockInstrument.__init__(self)
        Tuner.__init__(self)
        data = json.loads((_FIXTURES / f"{fixture}.json").read_text())
        object.__setattr__(self, "_fixture", data)
        object.__setattr__(self, "_position", TunerPosition(x=0.0, y_low=0.0, y_high=0.0))

    # ── Base Instrument ───────────────────────────────────────────────────────

    def connect(self) -> None:
        object.__setattr__(self, "_connected", True)
        object.__setattr__(self, "_state", "connected")

    def disconnect(self) -> None:
        object.__setattr__(self, "_connected", False)
        object.__setattr__(self, "_state", "disconnected")

    def identify(self) -> str:
        return object.__getattribute__(self, "_fixture").get(
            "identify", "MockTuner/1.0"
        )

    def reset(self) -> None:
        object.__setattr__(self, "_position", TunerPosition(x=0.0, y_low=0.0, y_high=0.0))

    def clear(self) -> None:
        pass

    def check_errors(self) -> list[str]:
        return []

    # ── Motion ────────────────────────────────────────────────────────────────

    def move_to(self, position: TunerPosition, wait: bool = True) -> None:
        fixture = object.__getattribute__(self, "_fixture")
        if not fixture.get("stuck", False):
            object.__setattr__(self, "_position", position)

    def wait_until_settled(self, timeout_s: float = 30.0) -> None:
        pass  # mock settles instantly

    # ── State ─────────────────────────────────────────────────────────────────

    def get_position(self) -> TunerPosition:
        fixture = object.__getattribute__(self, "_fixture")
        if fixture.get("stuck", False):
            sp = fixture["stuck_position"]
            return TunerPosition(x=sp["x"], y_low=sp["y_low"], y_high=sp["y_high"])
        return object.__getattribute__(self, "_position")

    def get_limits(self) -> TunerLimits:
        lim = object.__getattribute__(self, "_fixture")["limits"]
        return TunerLimits(
            x_min=0.0,      x_max=lim["x_max"],
            y_low_min=0.0,  y_low_max=lim["y_low_max"],
            y_high_min=0.0, y_high_max=lim["y_high_max"],
        )
