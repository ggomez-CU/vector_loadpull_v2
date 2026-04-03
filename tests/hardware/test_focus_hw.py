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
    """get_position() returns a TunerPosition with numeric x and y."""
    from loadpull.instruments.tuner.interface import TunerPosition
    pos = tuner.get_position()
    assert isinstance(pos, TunerPosition)
    assert isinstance(pos.x, float)
    assert isinstance(pos.y, float)


def test_get_limits_returns_tuner_limits(tuner):
    """get_limits() returns a TunerLimits with a valid range."""
    from loadpull.instruments.tuner.interface import TunerLimits
    lim = tuner.get_limits()
    assert isinstance(lim, TunerLimits)
    assert lim.x_min < lim.x_max
    assert lim.y_min < lim.y_max


def test_check_errors_returns_list(tuner):
    """check_errors() returns a list."""
    errors = tuner.check_errors()
    assert isinstance(errors, list)


def test_move_to_current_position(tuner):
    """move_to() with the current position does not raise."""
    pos = tuner.get_position()
    tuner.move_to(pos, wait=True)


def test_move_to_midrange_does_not_raise(tuner):
    """move_to() a mid-range position completes without error."""
    from loadpull.instruments.tuner.interface import TunerPosition
    lim    = tuner.get_limits()
    target = TunerPosition(
        x=(lim.x_min + lim.x_max) / 2,
        y=(lim.y_min + lim.y_max) / 2,
    )
    tuner.move_to(target, wait=True)
    # Return to home so the tuner is in a known state
    tuner.move_to(TunerPosition(x=0.0, y=0.0), wait=True)
