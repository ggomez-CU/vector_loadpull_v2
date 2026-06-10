"""
loadpull — vector load-pull test framework.

Public API imported by test scripts:
    from loadpull import TestContext
    from loadpull.instruments.vna.interface import VNA
    from loadpull.instruments.tuner.interface import Tuner
    from loadpull.instruments.power_supply.interface import PowerSupply
    from loadpull.instruments.dmm.interface import DMM
    from loadpull.instruments.power_meter.interface import PowerMeter
"""

def __getattr__(name):
    if name == "TestContext":
        from loadpull.core.context import TestContext
        return TestContext
    if name == "Touchstone":
        from loadpull.rf.touchstone import Touchstone
        return Touchstone
    raise AttributeError(f"module 'loadpull' has no attribute {name!r}")

__all__ = ["TestContext", "Touchstone"]
