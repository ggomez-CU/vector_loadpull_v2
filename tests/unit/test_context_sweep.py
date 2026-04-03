"""
Tests for TestContext sweep helper.
"""

import pytest
import numpy as np

from unittest.mock import MagicMock
from pathlib import Path

from loadpull.core.context import TestContext


def make_ctx() -> TestContext:
    writer    = MagicMock()
    cal_store = MagicMock()
    return TestContext(writer=writer, cal_store=cal_store, run_dir=Path("/tmp"))


# ── Linear sweep ──────────────────────────────────────────────────────────────

def test_linear_sweep_correct_points():
    ctx    = make_ctx()
    points = list(ctx.sweep(1e9, 6e9, steps=11))
    assert len(points) == 11
    assert points[0]  == pytest.approx(1e9)
    assert points[-1] == pytest.approx(6e9)


def test_linear_sweep_two_args_defaults_to_two_points():
    ctx    = make_ctx()
    points = list(ctx.sweep(1e9, 6e9))
    assert len(points) == 2


def test_linear_sweep_evenly_spaced():
    ctx    = make_ctx()
    points = list(ctx.sweep(0.0, 10.0, steps=6))
    diffs  = [points[i+1] - points[i] for i in range(len(points)-1)]
    for d in diffs:
        assert d == pytest.approx(2.0)


# ── User-defined sweep ────────────────────────────────────────────────────────

def test_user_defined_sweep():
    ctx    = make_ctx()
    freqs  = [1e9, 2.4e9, 5e9, 5.5e9, 6e9]
    result = list(ctx.sweep(freqs))
    assert result == pytest.approx(freqs)


def test_user_defined_sweep_single_element():
    ctx    = make_ctx()
    result = list(ctx.sweep([3e9]))
    assert result == [pytest.approx(3e9)]


def test_user_defined_sweep_numpy_array():
    ctx   = make_ctx()
    arr   = np.array([1e9, 2e9, 3e9])
    result = list(ctx.sweep(arr))
    assert len(result) == 3


# ── Sweep as iterator ─────────────────────────────────────────────────────────

def test_sweep_is_iterable():
    ctx   = make_ctx()
    sweep = ctx.sweep(1e9, 3e9, steps=3)
    assert hasattr(sweep, "__iter__")
    assert hasattr(sweep, "__next__")


def test_sweep_len():
    ctx   = make_ctx()
    sweep = ctx.sweep(1e9, 6e9, steps=11)
    assert len(sweep) == 11


def test_sweep_stops_after_all_points():
    ctx   = make_ctx()
    count = 0
    for _ in ctx.sweep(1e9, 6e9, steps=5):
        count += 1
    assert count == 5


# ── Bad input ─────────────────────────────────────────────────────────────────

def test_sweep_bad_signature_raises():
    ctx = make_ctx()
    with pytest.raises(TypeError, match="ctx.sweep"):
        ctx.sweep(1e9, 2e9, 3e9, 4e9)   # too many positional args


# ── ctx.record ────────────────────────────────────────────────────────────────

def test_record_calls_writer(tmp_path):
    writer    = MagicMock()
    cal_store = MagicMock()
    ctx       = TestContext(writer=writer, cal_store=cal_store, run_dir=tmp_path)

    ctx.record("sparams", freq_hz=5e9, S11=-0.1+0.05j)
    writer.write.assert_called_once()
    call_args = writer.write.call_args
    assert call_args[0][0] == "sparams"
    data = call_args[0][1]
    assert data["freq_hz"] == 5e9
    assert data["S11"] == -0.1 + 0.05j


def test_record_multiple_groups():
    writer    = MagicMock()
    cal_store = MagicMock()
    ctx       = TestContext(writer=writer, cal_store=cal_store, run_dir=Path("/tmp"))

    ctx.record("sparams", S11=0.1+0.0j)
    ctx.record("dc_bias", V_drain=3.0, I_drain=0.05)

    assert writer.write.call_count == 2


# ── ctx.log ───────────────────────────────────────────────────────────────────

def test_log_info_does_not_raise():
    ctx = make_ctx()
    ctx.log.info("test message")


def test_log_warning_does_not_raise():
    ctx = make_ctx()
    ctx.log.warning("something looks off")


def test_log_error_does_not_raise():
    ctx = make_ctx()
    ctx.log.error("something went wrong")
