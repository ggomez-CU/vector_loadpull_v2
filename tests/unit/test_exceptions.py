"""Tests for the exception hierarchy."""

import pytest

from loadpull.core.exceptions import (
    LoadPullError,
    InstrumentError,
    ConnectionError,
    TimeoutError,
    CommandError,
    InstrumentStateError,
    ConfigurationError,
    MissingInstrumentError,
    DriverNotFoundError,
    DriverInterfaceMismatchError,
    PreflightError,
    CalError,
    CalFileNotFoundError,
    CalFitError,
)


def test_all_inherit_from_loadpull_error():
    errors = [
        InstrumentError,
        ConnectionError,
        TimeoutError,
        CommandError,
        InstrumentStateError,
        ConfigurationError,
        MissingInstrumentError,
        DriverNotFoundError,
        DriverInterfaceMismatchError,
        PreflightError,
        CalError,
        CalFileNotFoundError,
        CalFitError,
    ]
    for cls in errors:
        assert issubclass(cls, LoadPullError), f"{cls.__name__} must inherit from LoadPullError"


def test_instrument_errors_inherit_instrument_error():
    for cls in (ConnectionError, TimeoutError, CommandError, InstrumentStateError):
        assert issubclass(cls, InstrumentError)


def test_configuration_errors_inherit_configuration_error():
    for cls in (MissingInstrumentError, DriverNotFoundError, DriverInterfaceMismatchError):
        assert issubclass(cls, ConfigurationError)


def test_cal_errors_inherit_cal_error():
    for cls in (CalFileNotFoundError, CalFitError):
        assert issubclass(cls, CalError)


def test_errors_are_catchable_as_base():
    with pytest.raises(LoadPullError):
        raise ConnectionError("test")

    with pytest.raises(InstrumentError):
        raise TimeoutError("test")

    with pytest.raises(ConfigurationError):
        raise MissingInstrumentError("test")


def test_error_messages_preserved():
    msg = "instrument not responding"
    err = TimeoutError(msg)
    assert msg in str(err)
