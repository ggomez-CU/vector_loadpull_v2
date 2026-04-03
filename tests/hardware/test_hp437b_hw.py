"""
HP 437B hardware smoke tests.

The meter must have a sensor connected and terminated for a valid reading.
Noise-floor values are acceptable — the test only checks type and range.

Run with:
    pytest tests/hardware/test_hp437b_hw.py --bench benches/example_hp437b.yaml
"""

import pytest

from loadpull.instruments.power_meter.hp437b import HP437B

_TEST_FREQ_HZ = 3e9


@pytest.fixture(scope="module")
def meter(bench):
    """Instantiate an HP437B driver, connect it, yield, then disconnect."""
    from loadpull.transport.visa import VisaTransport
    from loadpull.core.registry import registry

    cfg       = next(iter(bench.instruments.values()))
    cls       = registry.resolve(cfg.driver)
    read_term  = cfg.read_terminator  or getattr(cls, "READ_TERMINATOR",  None)
    write_term = cfg.write_terminator or getattr(cls, "WRITE_TERMINATOR", None)

    transport = VisaTransport(cfg.resource, cfg.timeout_s,
                              read_terminator=read_term,
                              write_terminator=write_term)
    driver = HP437B(transport)
    try:
        driver.connect()
    except Exception as e:
        pytest.skip(f"HP437B not reachable at {cfg.resource}: {e}")
    yield driver
    driver.disconnect()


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
    """clear() sends *CLS without raising."""
    meter.clear()


def test_measure_returns_float(meter):
    """measure() returns a float (dBm reading at 3 GHz)."""
    pwr = meter.measure(_TEST_FREQ_HZ)
    assert isinstance(pwr, float)


def test_measure_returns_plausible_dbm(meter):
    """Power reading is within a plausible range for a terminated sensor."""
    pwr = meter.measure(_TEST_FREQ_HZ)
    assert -120.0 <= pwr <= 30.0
