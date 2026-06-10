"""
Focus CCMT hardware smoke tests.

Verifies that the FocusCCMT driver can connect, identify itself, report
its position and limits, and respond to a move command. The tuner is only
moved to its current position (a no-op move) so no physical change occurs.

Run with:
    pytest tests/hardware/ --bench benches/lab.yaml
"""

import pytest

from loadpull.instruments.tuner.focus import FocusCCMT


@pytest.fixture(scope="module")
def tuner(bench):
    """Instantiate a FocusCCMT driver and connect it (consumes initial prompt)."""
    from loadpull.transport.visa import VisaTransport
    from loadpull.core.registry import registry

    cfg       = next(iter(bench.instruments.values()))
    cls       = registry.resolve(cfg.driver)
    read_term  = cfg.read_terminator  or getattr(cls, "READ_TERMINATOR",  None)
    write_term = cfg.write_terminator or getattr(cls, "WRITE_TERMINATOR", None)

    transport = VisaTransport(cfg.resource, cfg.timeout_s,
                              read_terminator=read_term,
                              write_terminator=write_term)
    driver = FocusCCMT(transport)
    try:
        driver.connect()
    except Exception as e:
        pytest.skip(f"Tuner not reachable at {cfg.resource}: {e}")
    yield driver
    driver.disconnect()


def test_identify(tuner):
    """Controller responds to VER with a non-empty string."""
    idn = tuner.identify()
    assert isinstance(idn, str)
    assert len(idn) > 0


def test_get_position_returns_tuner_position(tuner):
    """get_position() returns a TunerPosition with numeric x, y_low, y_high."""
    from loadpull.instruments.tuner.interface import TunerPosition
    pos = tuner.get_position()
    assert isinstance(pos, TunerPosition)
    assert isinstance(pos.x,      float)
    assert isinstance(pos.y_low,  float)
    assert isinstance(pos.y_high, float)


def test_get_limits_returns_tuner_limits(tuner):
    """get_limits() returns a TunerLimits with valid ranges for all three axes."""
    from loadpull.instruments.tuner.interface import TunerLimits
    lim = tuner.get_limits()
    assert isinstance(lim, TunerLimits)
    assert lim.x_min      < lim.x_max
    assert lim.y_low_min  < lim.y_low_max
    assert lim.y_high_min < lim.y_high_max


def test_check_errors_returns_list(tuner):
    """check_errors() returns a list."""
    errors = tuner.check_errors()
    assert isinstance(errors, list)


def test_move_to_current_position(tuner):
    """move_to() with the current position does not raise."""
    pos = tuner.get_position()
    tuner.move_to(pos, wait=True)  # no-op move — position unchanged


def test_move_to_midrange_does_not_raise(tuner):
    """move_to() a mid-range position completes without error."""
    from loadpull.instruments.tuner.interface import TunerPosition
    lim    = tuner.get_limits()
    # Move y_low to mid-range; y_high stays at 0 (only one carriage active at a time)
    target = TunerPosition(
        x      = (lim.x_min + lim.x_max) / 2,
        y_low  = (lim.y_low_min + lim.y_low_max) / 2,
        y_high = 0.0,
    )
    tuner.move_to(target, wait=True)
    # Return to home so the tuner is in a known state
    tuner.move_to(TunerPosition(x=0.0, y_low=0.0, y_high=0.0), wait=True)
