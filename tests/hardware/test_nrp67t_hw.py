"""
NRP67T hardware smoke tests.

Verifies that the sensor can connect, identify itself, and return a
power reading. The sensor must be terminated (e.g. with a 50 Ω load)
for a valid reading — noise-floor values are acceptable.

Run with:
    pytest tests/hardware/test_nrp67t_hw.py --bench benches/example_nrp67t.yaml
"""

import pytest

from loadpull.instruments.power_meter.nrp67t import NRP67T

_TEST_FREQ_HZ = 3e9  # 3 GHz — within NRP67T range


@pytest.fixture(scope="module")
def meter(bench):
    """Instantiate an NRP67T driver, connect it, yield, then disconnect."""
    from loadpull.transport.visa import VisaTransport
    from loadpull.core.registry import registry

    cfg       = next(iter(bench.instruments.values()))
    cls       = registry.resolve(cfg.driver)
    read_term  = cfg.read_terminator  or getattr(cls, "READ_TERMINATOR",  None)
    write_term = cfg.write_terminator or getattr(cls, "WRITE_TERMINATOR", None)

    transport = VisaTransport(cfg.resource, cfg.timeout_s,
                              read_terminator=read_term,
                              write_terminator=write_term)
    driver = NRP67T(transport)
    try:
        driver.connect()
    except Exception as e:
        pytest.skip(f"NRP67T not reachable at {cfg.resource}: {e}")
    yield driver
    driver.disconnect()


def test_identify(meter):
    """Sensor responds to *IDN? with a non-empty string."""
    idn = meter.identify()
    assert isinstance(idn, str)
    assert len(idn) > 0


def test_identify_mentions_rohde_schwarz(meter):
    """IDN string identifies the sensor as an R&S device."""
    idn = meter.identify()
    assert any(token in idn for token in ("Rohde", "ROHDE", "NRP", "R&S"))


def test_check_errors_returns_list(meter):
    """check_errors() returns a list."""
    errors = meter.check_errors()
    assert isinstance(errors, list)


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
    # Noise floor to well below instrument max — confirms no wildly wrong value
    assert -120.0 <= pwr <= 30.0
