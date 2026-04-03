"""
ZVA hardware smoke tests.

Verifies that the ZVA driver can connect, identify itself, configure itself,
and return correctly-typed measurement data. RF output is NEVER enabled —
the instrument is exercised with whatever state it was manually left in.
Data-value assertions are intentionally omitted; only types and shapes are
checked because noise-floor results are expected with RF off.

Run with:
    pytest tests/hardware/test_zva_hw.py --bench benches/example_zva.yaml
"""

import numpy as np
import pytest

from loadpull.instruments.vna.zva import ZVA
from loadpull.instruments.vna.interface import SParams, WaveParams


@pytest.fixture(scope="module")
def zva(bench):
    """Instantiate a ZVA driver, connect it, yield, then disconnect."""
    from loadpull.transport.visa import VisaTransport
    from loadpull.core.registry import registry

    cfg       = next(iter(bench.instruments.values()))
    cls       = registry.resolve(cfg.driver)
    read_term  = cfg.read_terminator  or getattr(cls, "READ_TERMINATOR",  None)
    write_term = cfg.write_terminator or getattr(cls, "WRITE_TERMINATOR", None)

    transport = VisaTransport(cfg.resource, cfg.timeout_s,
                              read_terminator=read_term,
                              write_terminator=write_term)
    driver = ZVA(transport)
    try:
        driver.connect()
    except Exception as e:
        pytest.skip(f"ZVA not reachable at {cfg.resource}: {e}")
    yield driver
    driver.disconnect()


# ── Identity / error state ─────────────────────────────────────────────────────

def test_identify(zva):
    """Instrument responds to *IDN? with a non-empty string."""
    idn = zva.identify()
    assert isinstance(idn, str)
    assert len(idn) > 0


def test_identify_mentions_rohde_schwarz(zva):
    """IDN string identifies the instrument as a Rohde & Schwarz VNA."""
    idn = zva.identify()
    assert any(token in idn for token in ("Rohde", "ROHDE", "ZVA", "ZNB", "ZNA"))


def test_check_errors_returns_list(zva):
    """check_errors() returns a list."""
    errors = zva.check_errors()
    assert isinstance(errors, list)


def test_clear_does_not_raise(zva):
    """clear() sends *CLS without raising."""
    zva.clear()


# ── Configuration commands ─────────────────────────────────────────────────────

def test_set_if_bandwidth_does_not_raise(zva):
    """set_if_bandwidth() accepts a value without raising."""
    zva.set_if_bandwidth(1000.0)


def test_set_power_does_not_raise(zva):
    """set_power() accepts a value without raising. RF output is NOT enabled."""
    zva.set_power(-60.0)


# ── Measurement type checks (RF off — no value assertions) ────────────────────

def test_measure_sparams_sweep_returns_sparams(zva):
    """measure_sparams_sweep() returns SParams with numpy array fields."""
    result = zva.measure_sparams_sweep(1e9, 2e9, points=5)
    assert isinstance(result, SParams)
    assert isinstance(result.freq_hz, np.ndarray)
    assert len(result.freq_hz) == 5
    for field in (result.s11, result.s21, result.s12, result.s22):
        assert isinstance(field, np.ndarray)
        assert len(field) == 5
        assert np.iscomplexobj(field)


def test_measure_sparams_single_returns_sparams(zva):
    """measure_sparams() returns SParams with complex scalar fields."""
    result = zva.measure_sparams(3e9)
    assert isinstance(result, SParams)
    assert isinstance(result.freq_hz, float)
    for field in (result.s11, result.s21, result.s12, result.s22):
        assert isinstance(field, complex)


def test_measure_waves_sweep_returns_waveparams(zva):
    """measure_waves_sweep() returns WaveParams with numpy array fields."""
    result = zva.measure_waves_sweep(1e9, 2e9, points=5)
    assert isinstance(result, WaveParams)
    assert isinstance(result.freq_hz, np.ndarray)
    assert len(result.freq_hz) == 5
    for field in (result.a1, result.b1, result.a2, result.b2):
        assert isinstance(field, np.ndarray)
        assert len(field) == 5
        assert np.iscomplexobj(field)


def test_measure_waves_single_returns_waveparams(zva):
    """measure_waves() returns WaveParams with complex scalar fields."""
    result = zva.measure_waves(3e9)
    assert isinstance(result, WaveParams)
    assert isinstance(result.freq_hz, float)
    for field in (result.a1, result.b1, result.a2, result.b2):
        assert isinstance(field, complex)
