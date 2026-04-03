"""
E36232A hardware smoke tests.

Verifies basic communication and SCPI compliance. Output is never enabled —
no voltage is applied to anything.

Run with:
    pytest tests/hardware/ --bench benches/lab.yaml
"""

import pytest

from loadpull.instruments.power_supply.e36232a import E36232A


@pytest.fixture(scope="module")
def supply(bench, connected_transport):
    """Instantiate an E36232A on the live transport, using the bench channel."""
    cfg     = next(iter(bench.instruments.values()))
    channel = cfg.channel if cfg.channel is not None else 1
    driver  = E36232A(connected_transport, channel=channel)
    yield driver


def test_identify(supply):
    """Instrument responds to *IDN? with a non-empty string."""
    idn = supply.identify()
    assert isinstance(idn, str)
    assert len(idn) > 0


def test_identify_mentions_keysight(supply):
    """IDN string identifies the instrument as a Keysight device."""
    idn = supply.identify()
    assert any(token in idn for token in ("Keysight", "KEYSIGHT", "Agilent", "E3623"))


def test_check_errors_returns_list(supply):
    """check_errors() returns a list (empty on a clean instrument)."""
    errors = supply.check_errors()
    assert isinstance(errors, list)


def test_clear_does_not_raise(supply):
    """clear() sends *CLS without raising."""
    supply.clear()


def test_set_voltage_does_not_raise(supply):
    """set_voltage() sends VOLT command without raising."""
    supply.set_voltage(0.0)


def test_set_current_limit_does_not_raise(supply):
    """set_current_limit() sends CURR command without raising."""
    supply.set_current_limit(0.1)


def test_measure_voltage_returns_float(supply):
    """measure_voltage() returns a float."""
    v = supply.measure_voltage()
    assert isinstance(v, float)


def test_measure_current_returns_float(supply):
    """measure_current() returns a float."""
    i = supply.measure_current()
    assert isinstance(i, float)


def test_measure_returns_supply_reading(supply):
    """measure() returns a SupplyReading with numeric fields."""
    from loadpull.instruments.power_supply.interface import SupplyReading
    reading = supply.measure()
    assert isinstance(reading, SupplyReading)
    assert isinstance(reading.voltage_v, float)
    assert isinstance(reading.current_a, float)
    assert isinstance(reading.power_w,   float)
