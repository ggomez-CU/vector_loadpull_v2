"""
K34400A hardware smoke tests.

Verifies basic communication and measurement function. No external
connections are assumed — floating-input readings are expected.

Run with:
    pytest tests/hardware/ --bench benches/lab.yaml
"""

import pytest

from loadpull.instruments.dmm.k34400a import K34400A


@pytest.fixture(scope="module")
def dmm(connected_transport):
    driver = K34400A(connected_transport)
    yield driver


def test_identify(dmm):
    """Instrument responds to *IDN? with a non-empty string."""
    idn = dmm.identify()
    assert isinstance(idn, str)
    assert len(idn) > 0


def test_identify_mentions_keysight(dmm):
    """IDN string identifies the instrument as a Keysight device."""
    idn = dmm.identify()
    assert any(token in idn for token in ("Keysight", "KEYSIGHT", "Agilent", "344"))


def test_check_errors_returns_list(dmm):
    """check_errors() returns a list (empty on a clean instrument)."""
    errors = dmm.check_errors()
    assert isinstance(errors, list)


def test_clear_does_not_raise(dmm):
    """clear() sends *CLS without raising."""
    dmm.clear()


def test_measure_voltage_returns_float(dmm):
    """measure_voltage() returns a float."""
    v = dmm.measure_voltage()
    assert isinstance(v, float)


def test_measure_current_returns_float(dmm):
    """measure_current() returns a float."""
    i = dmm.measure_current()
    assert isinstance(i, float)


def test_measure_resistance_returns_float(dmm):
    """measure_resistance() returns a non-negative float."""
    r = dmm.measure_resistance()
    assert isinstance(r, float)
    assert r >= 0.0
