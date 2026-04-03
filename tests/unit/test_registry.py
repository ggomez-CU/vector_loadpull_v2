"""Tests for DriverRegistry."""

import pytest

from loadpull.core.registry import DriverRegistry
from loadpull.core.exceptions import DriverNotFoundError, DriverInterfaceMismatchError


# ── Fixtures ──────────────────────────────────────────────────────────────────

class _Instrument:
    pass

class _VNA(_Instrument):
    pass

class _Tuner(_Instrument):
    pass

class _NotAnInstrument:
    pass


# ── Register ──────────────────────────────────────────────────────────────────

def test_register_and_resolve():
    r = DriverRegistry()
    r.register("ZVA", _VNA)
    assert r.resolve("ZVA") is _VNA


def test_register_overwrites():
    r = DriverRegistry()
    r.register("ZVA", _VNA)
    r.register("ZVA", _Tuner)
    assert r.resolve("ZVA") is _Tuner


def test_resolve_unknown_raises():
    r = DriverRegistry()
    with pytest.raises(DriverNotFoundError, match="Unknown driver 'Missing'"):
        r.resolve("Missing")


def test_resolve_error_lists_available():
    r = DriverRegistry()
    r.register("ZVA", _VNA)
    r.register("PNA", _VNA)
    with pytest.raises(DriverNotFoundError, match="PNA"):
        r.resolve("Unknown")


# ── Validate ──────────────────────────────────────────────────────────────────

def test_validate_correct_interface_passes():
    r = DriverRegistry()
    r.register("ZVA", _VNA)
    r.validate("ZVA", _Instrument)   # _VNA is a subclass of _Instrument
    r.validate("ZVA", _VNA)          # exact match also fine


def test_validate_wrong_interface_raises():
    r = DriverRegistry()
    r.register("ZVA", _VNA)
    with pytest.raises(DriverInterfaceMismatchError, match="_Tuner"):
        r.validate("ZVA", _Tuner)


def test_validate_unrelated_class_raises():
    r = DriverRegistry()
    r.register("ZVA", _VNA)
    with pytest.raises(DriverInterfaceMismatchError):
        r.validate("ZVA", _NotAnInstrument)


def test_validate_unknown_driver_raises_not_found():
    r = DriverRegistry()
    with pytest.raises(DriverNotFoundError):
        r.validate("Missing", _VNA)


# ── Available ─────────────────────────────────────────────────────────────────

def test_available_returns_sorted():
    r = DriverRegistry()
    r.register("ZVA", _VNA)
    r.register("PNA", _VNA)
    r.register("FocusTuner", _Tuner)
    assert r.available == ["FocusTuner", "PNA", "ZVA"]


def test_available_empty():
    r = DriverRegistry()
    assert r.available == []
