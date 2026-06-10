"""
Tests for MockInstrument base class and CallRecorder.

These tests verify:
  - Every public method call is automatically recorded
  - Private/dunder methods are not recorded
  - Call sequence, args, kwargs, and results are captured correctly
  - State machine enforcement (InstrumentStateError on bad transitions)
  - Fixture loading in MockVNA
"""

import pytest

from loadpull.instruments.mocks.base import MockInstrument, CallRecorder, RecordedCall
from loadpull.core.exceptions import InstrumentStateError


# ── CallRecorder ──────────────────────────────────────────────────────────────

def test_recorder_records_calls():
    recorder = CallRecorder()
    recorder.record("connect", (), {}, None)
    recorder.record("identify", (), {}, "MockVNA/1.0")
    assert len(recorder.all_calls()) == 2


def test_recorder_was_called():
    recorder = CallRecorder()
    recorder.record("connect", (), {}, None)
    assert recorder.was_called("connect")
    assert not recorder.was_called("identify")


def test_recorder_calls_to():
    recorder = CallRecorder()
    recorder.record("set_voltage", (3.0,), {}, None)
    recorder.record("set_voltage", (0.0,), {}, None)
    recorder.record("set_output", (False,), {}, None)
    calls = recorder.calls_to("set_voltage")
    assert len(calls) == 2
    assert calls[0].args == (3.0,)
    assert calls[1].args == (0.0,)


def test_recorder_call_sequence():
    recorder = CallRecorder()
    for name in ("connect", "identify", "set_voltage", "disconnect"):
        recorder.record(name, (), {}, None)
    assert recorder.call_sequence() == ["connect", "identify", "set_voltage", "disconnect"]


def test_recorder_clear():
    recorder = CallRecorder()
    recorder.record("connect", (), {}, None)
    recorder.clear()
    assert recorder.all_calls() == []
    assert not recorder.was_called("connect")


# ── MockInstrument intercept ──────────────────────────────────────────────────

class _ConcreteInstrument(MockInstrument):
    """Minimal concrete mock for testing the intercept mechanism."""

    def greet(self, name: str) -> str:
        return f"hello {name}"

    def add(self, a: int, b: int) -> int:
        return a + b

    def no_args(self) -> str:
        return "ok"

    def with_kwargs(self, x: int = 0, y: int = 0) -> int:
        return x + y

    def _private(self) -> str:
        return "private"


def test_public_methods_are_recorded():
    inst = _ConcreteInstrument()
    inst.greet("world")
    inst.add(1, 2)
    assert inst.recorder.was_called("greet")
    assert inst.recorder.was_called("add")


def test_private_methods_are_not_recorded():
    inst = _ConcreteInstrument()
    inst._private()
    assert not inst.recorder.was_called("_private")


def test_return_values_are_captured():
    inst = _ConcreteInstrument()
    result = inst.greet("test")
    assert result == "hello test"
    call = inst.recorder.calls_to("greet")[0]
    assert call.result == "hello test"


def test_args_and_kwargs_captured():
    inst = _ConcreteInstrument()
    inst.with_kwargs(x=3, y=7)
    call = inst.recorder.calls_to("with_kwargs")[0]
    assert call.kwargs == {"x": 3, "y": 7}


def test_call_sequence_ordering():
    inst = _ConcreteInstrument()
    inst.greet("a")
    inst.add(1, 2)
    inst.no_args()
    assert inst.recorder.call_sequence() == ["greet", "add", "no_args"]


def test_multiple_calls_to_same_method():
    inst = _ConcreteInstrument()
    inst.greet("a")
    inst.greet("b")
    inst.greet("c")
    calls = inst.recorder.calls_to("greet")
    assert len(calls) == 3
    assert [c.args[0] for c in calls] == ["a", "b", "c"]


def test_recorder_accessible_via_property():
    inst = _ConcreteInstrument()
    assert isinstance(inst.recorder, CallRecorder)


# ── MockVNA state machine ─────────────────────────────────────────────────────

def test_mockvna_connect_sets_connected():
    from loadpull.instruments.mocks.vna import MockVNA
    vna = MockVNA()
    vna.connect()
    assert vna.is_connected


def test_mockvna_measure_without_rf_on_raises():
    from loadpull.instruments.mocks.vna import MockVNA
    vna = MockVNA()
    vna.connect()
    # RF is off by default after connect
    with pytest.raises(InstrumentStateError, match="RF output is off"):
        vna.measure_sparams(5e9)


def test_mockvna_measure_after_rf_on_succeeds():
    from loadpull.instruments.mocks.vna import MockVNA
    from loadpull.instruments.vna.interface import SParams
    vna = MockVNA()
    vna.connect()
    vna.set_rf_output(True)
    result = vna.measure_sparams(5e9)
    assert isinstance(result, SParams)


def test_mockvna_waves_without_rf_on_raises():
    from loadpull.instruments.mocks.vna import MockVNA
    vna = MockVNA()
    vna.connect()
    with pytest.raises(InstrumentStateError):
        vna.measure_waves(5e9)


def test_mockvna_timeout_fixture_raises():
    from loadpull.instruments.mocks.vna import MockVNA
    from loadpull.core.exceptions import TimeoutError
    vna = MockVNA(fixture="vna_timeout")
    vna.connect()
    vna.set_rf_output(True)
    with pytest.raises(TimeoutError, match="simulated timeout"):
        vna.measure_sparams(5e9)


def test_mockvna_records_set_rf_output_call():
    from loadpull.instruments.mocks.vna import MockVNA
    vna = MockVNA()
    vna.connect()
    vna.set_rf_output(True)
    assert vna.recorder.was_called("set_rf_output")
    call = vna.recorder.calls_to("set_rf_output")[0]
    assert call.args == (True,)


# ── MockTuner ─────────────────────────────────────────────────────────────────

def test_mocktuner_move_to_updates_position():
    from loadpull.instruments.mocks.tuner import MockTuner
    from loadpull.instruments.tuner.interface import TunerPosition
    tuner = MockTuner()
    tuner.connect()
    tuner.move_to(TunerPosition(x=1000.0, y_low=5000.0, y_high=0.0))
    pos = tuner.get_position()
    assert pos.x == 1000.0
    assert pos.y_low == 5000.0
    assert pos.y_high == 0.0


def test_mocktuner_stuck_fixture_ignores_move():
    from loadpull.instruments.mocks.tuner import MockTuner
    from loadpull.instruments.tuner.interface import TunerPosition
    tuner = MockTuner(fixture="tuner_stuck")
    tuner.connect()
    tuner.move_to(TunerPosition(x=1000.0, y_low=5000.0, y_high=0.0))
    pos = tuner.get_position()
    assert pos.x == 0.0
    assert pos.y_low == 0.0
    assert pos.y_high == 0.0


def test_mocktuner_get_limits():
    from loadpull.instruments.mocks.tuner import MockTuner
    tuner = MockTuner()
    tuner.connect()
    limits = tuner.get_limits()
    assert limits.x_max == 5900.0
    assert limits.y_low_max == 8780.0
    assert limits.y_high_max == 8780.0


# ── MockPowerSupply ───────────────────────────────────────────────────────────

def test_mocksupply_measure_returns_reading():
    from loadpull.instruments.mocks.power_supply import MockPowerSupply
    from loadpull.instruments.power_supply.interface import SupplyReading
    supply = MockPowerSupply()
    supply.connect()
    reading = supply.measure()
    assert isinstance(reading, SupplyReading)
    assert reading.power_w == pytest.approx(reading.voltage_v * reading.current_a)


def test_mocksupply_overcurrent_fixture():
    from loadpull.instruments.mocks.power_supply import MockPowerSupply
    supply = MockPowerSupply(fixture="supply_overcurrent")
    supply.connect()
    assert supply.measure_current() == pytest.approx(0.45)


def test_mocksupply_tracks_setpoints():
    from loadpull.instruments.mocks.power_supply import MockPowerSupply
    supply = MockPowerSupply()
    supply.connect()
    supply.set_voltage(3.3)
    supply.set_current_limit(0.1)
    supply.set_output(True)
    assert supply.recorder.was_called("set_voltage")
    assert supply.recorder.was_called("set_current_limit")
    assert supply.recorder.was_called("set_output")


# ── MockDMM ───────────────────────────────────────────────────────────────────

def test_mockdmm_default_values():
    from loadpull.instruments.mocks.dmm import MockDMM
    dmm = MockDMM()
    dmm.connect()
    assert dmm.measure_voltage() == pytest.approx(3.0)
    assert dmm.measure_current() == pytest.approx(0.05)


def test_mockdmm_custom_values():
    from loadpull.instruments.mocks.dmm import MockDMM
    dmm = MockDMM(voltage_v=5.0, current_a=0.2)
    dmm.connect()
    assert dmm.measure_voltage() == pytest.approx(5.0)
    assert dmm.measure_current() == pytest.approx(0.2)


def test_mockdmm_optional_methods_raise():
    from loadpull.instruments.mocks.dmm import MockDMM
    dmm = MockDMM()
    dmm.connect()
    with pytest.raises(NotImplementedError):
        dmm.measure_resistance()
    with pytest.raises(NotImplementedError):
        dmm.measure_temperature()


# ── MockPowerMeter ────────────────────────────────────────────────────────────

def test_mockpowermeter_returns_dbm():
    from loadpull.instruments.mocks.power_meter import MockPowerMeter
    pm = MockPowerMeter(power_dbm=-15.0)
    pm.connect()
    assert pm.measure(freq_hz=5e9) == pytest.approx(-15.0)


def test_mockpowermeter_trigger_not_supported():
    from loadpull.instruments.mocks.power_meter import MockPowerMeter
    pm = MockPowerMeter()
    pm.connect()
    with pytest.raises(NotImplementedError):
        pm.trigger()
