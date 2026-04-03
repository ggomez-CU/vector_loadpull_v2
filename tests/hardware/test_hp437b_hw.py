"""
HP 437B hardware smoke tests.

The meter must have a sensor connected and terminated for a valid reading.
Noise-floor values are acceptable — the test only checks type and range.

Run with:
    pytest tests/hardware/ --bench benches/lab.yaml
"""

import pytest

from loadpull.instruments.power_meter.hp437b import HP437B

_TEST_FREQ_HZ = 3e9  # 1 GHz


@pytest.fixture(scope="module")
def meter(connected_transport):
    driver = HP437B(connected_transport)
    yield driver


def test_identify(meter):
    """Instrument responds to ID with a non-empty string."""
    idn = meter.identify()
    assert isinstance(idn, str)
    assert len(idn) > 0


def test_identify_mentions_hp437(meter):
    """IDN string identifies the instrument as an HP 437B."""
    idn = meter.identify()
    assert any(token in idn for token in ("437", "HP", "Hewlett"))


def test_check_errors_returns_list(meter):
    """check_errors() returns an empty list (no error queue on HP 437B)."""
    errors = meter.check_errors()
    assert errors == []


def test_clear_does_not_raise(meter):
    """clear() sends CS without raising."""
    meter.clear()


def test_measure_returns_float(meter):
    """measure() returns a float (dBm reading at 1 GHz)."""
    pwr = meter.measure(_TEST_FREQ_HZ)
    assert isinstance(pwr, float)


def test_measure_returns_plausible_dbm(meter):
    """Power reading is within a plausible range for a terminated sensor."""
    pwr = meter.measure(_TEST_FREQ_HZ)
    assert -120.0 <= pwr <= 30.0
