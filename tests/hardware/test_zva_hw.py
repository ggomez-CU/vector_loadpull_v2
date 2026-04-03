"""
ZVA hardware smoke tests.

Verifies that the ZVA driver can connect, identify itself, and respond
to basic configuration commands. No measurements are triggered — RF is
never turned on.

Run with:
    pytest tests/hardware/ --bench benches/lab.yaml
"""

import pytest

from loadpull.instruments.vna.zva import ZVA


@pytest.fixture(scope="module")
def zva(connected_transport):
    """Instantiate a ZVA driver on the live transport."""
    driver = ZVA(connected_transport)
    yield driver


def test_identify(zva):
    """Instrument responds to *IDN? with a non-empty string."""
    idn = zva.identify()
    assert isinstance(idn, str)
    assert len(idn) > 0


def test_identify_mentions_rohde_schwarz(zva):
    """IDN string identifies the instrument as a Rohde & Schwarz device."""
    idn = zva.identify()
    assert any(token in idn for token in ("Rohde", "ROHDE", "ZVA", "ZNB", "ZNA"))


def test_check_errors_returns_list(zva):
    """check_errors() returns a list (empty on a clean instrument)."""
    errors = zva.check_errors()
    assert isinstance(errors, list)


def test_clear_does_not_raise(zva):
    """clear() sends *CLS without raising."""
    zva.clear()


def test_set_if_bandwidth_does_not_raise(zva):
    """set_if_bandwidth() sends BWID command without raising."""
    zva.set_if_bandwidth(1000.0)


def test_set_power_does_not_raise(zva):
    """set_power() sends POW command without raising."""
    zva.set_power(-60.0)
