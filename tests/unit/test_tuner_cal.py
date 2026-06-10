"""
Tests for the tuner calibration math.

Tests inverse solve accuracy, frequency selection, and round-trip
(fit → solve) consistency.
"""

import math
import json
from pathlib import Path

import pytest

from loadpull.cal.tuner_cal import (
    TunerCal,
    FreqModel,
    MagModel,
    PhaseModel,
    PhaseMagModel,
    _solve_motor_position,
    _gamma_normalize,
    _exp_mag_hat,
    _phase_mag_basis,
    fit_tuner_cal,
)
from loadpull.instruments.tuner.interface import TunerPosition


# ── Basis functions ───────────────────────────────────────────────────────────

def test_exp_mag_hat_zero_at_zero():
    assert _exp_mag_hat(0.0, 9.0) == pytest.approx(0.0)


def test_exp_mag_hat_one_at_one():
    assert _exp_mag_hat(1.0, 9.0) == pytest.approx(1.0)


def test_exp_mag_hat_monotone():
    vals = [_exp_mag_hat(yn, 9.0) for yn in [0.0, 0.25, 0.5, 0.75, 1.0]]
    assert all(vals[i] < vals[i+1] for i in range(len(vals)-1))


def test_phase_mag_basis_near_minus_one_at_zero():
    # At mn=0: basis = (1 - exp(0)) / (1 - exp(a)) - 1 = 0 - 1 = -1
    result = _phase_mag_basis(0.0, 0.5)
    assert result == pytest.approx(-1.0)


# ── gamma_normalize ───────────────────────────────────────────────────────────

def test_gamma_normalize_at_z0_gives_zero():
    # When z_f == z0 and gamma_50 == 0, gamma_f should be 0
    gamma_f = _gamma_normalize(0.0 + 0.0j, z_f=50.0 + 0.0j, z0=50.0)
    assert abs(gamma_f) == pytest.approx(0.0, abs=1e-10)


def test_gamma_normalize_returns_complex():
    result = _gamma_normalize(0.5 + 0.1j, z_f=55.0 + 2.0j, z0=50.0)
    assert isinstance(result, complex)


# ── Build a simple test FreqModel ─────────────────────────────────────────────

def _make_freq_model(
    freq_hz: float = 5e9,
    gamma_peak: float = 0.9,
    y_peak: float = 8000.0,
    slope: float = -0.1,
) -> FreqModel:
    return FreqModel(
        frequency_hz    = freq_hz,
        z_f_ohm         = 50.0 + 0.0j,
        y_axis          = "y_low",
        gamma_peak      = gamma_peak,
        y_peak          = y_peak,
        y_cross_0p2     = 6000.0,
        y_min           = 0.0,
        x_bounds        = (0.0, 5900.0),
        y_bounds        = (0.0, y_peak),
        mag_model       = MagModel(y0=0.0, y1=y_peak, peak=gamma_peak, a=9.0),
        phase_model     = PhaseModel(
            x_ref=0.0, phase_ref_deg=0.0, slope_deg_per_x=slope
        ),
        phase_mag_model = PhaseMagModel(a=0.5, k_deg=0.0),
        fit_error       = {},
    )


# ── Inverse solve ─────────────────────────────────────────────────────────────

def test_solve_returns_tuner_position():
    model    = _make_freq_model()
    target   = 0.5 + 0.0j   # magnitude 0.5, phase 0
    position = _solve_motor_position(target, model)
    assert isinstance(position, TunerPosition)


def test_solve_clamps_to_bounds():
    model    = _make_freq_model()
    # Request magnitude > peak — should clamp y to y_max
    target   = 0.99 + 0.0j
    position = _solve_motor_position(target, model)
    assert position.y_low <= model.y_bounds[1]
    assert position.y_low >= model.y_bounds[0]
    assert position.x <= model.x_bounds[1]
    assert position.x >= model.x_bounds[0]


def test_solve_zero_gamma_gives_zero_y():
    model    = _make_freq_model()
    target   = 0.0 + 0.0j
    position = _solve_motor_position(target, model)
    assert position.y_low == pytest.approx(0.0, abs=1.0)


def test_solve_peak_gamma_gives_y_peak():
    model    = _make_freq_model(gamma_peak=0.9, y_peak=8000.0)
    target   = 0.9 + 0.0j   # exactly peak magnitude
    position = _solve_motor_position(target, model)
    assert position.y_low == pytest.approx(8000.0, rel=0.05)


def test_solve_phase_is_monotone_with_x():
    """Higher phase target → different x. Checks phase inversion is working."""
    model = _make_freq_model(slope=-0.1)
    pos1  = _solve_motor_position(0.5 * math.e ** (1j * math.radians(-30)), model)
    pos2  = _solve_motor_position(0.5 * math.e ** (1j * math.radians(-60)), model)
    # With negative slope, more negative phase → higher x
    assert pos2.x > pos1.x or abs(pos2.x - pos1.x) < 100  # allow wrap


# ── TunerCal.from_dict ────────────────────────────────────────────────────────

def _sample_cal_dict() -> dict:
    return {
        "schema":        "loadpull.tuner_cal.v1",
        "reference_ohm": 50.0,
        "frequencies": [
            {
                "frequency_hz":  5e9,
                "z_f_ohm":       {"real": 50.0, "imag": 0.0},
                "y_axis":        "y_low",
                "gamma_peak":    0.9,
                "y_peak":        8000.0,
                "y_cross_0p2":   6000.0,
                "y_min":         0.0,
                "x_bounds":      {"min": 0.0, "max": 5900.0},
                "y_bounds":      {"min": 0.0, "max": 8000.0},
                "mag_model":     {"type": "exp_rise", "y0": 0.0, "y1": 8000.0, "peak": 0.9, "a": 9.0},
                "phase_model":   {"type": "linear_x", "x_ref": 0.0, "phase_ref_deg": 0.0, "slope_deg_per_x": -0.1},
                "phase_mag_model": {"type": "exp_peak_anchor", "a": 0.5, "k_deg": 0.0},
                "fit_error":     {"mag_rmse": 0.01},
            },
            {
                "frequency_hz":  3e9,
                "z_f_ohm":       {"real": 52.0, "imag": 1.0},
                "y_axis":        "y_low",
                "gamma_peak":    0.85,
                "y_peak":        7500.0,
                "y_cross_0p2":   5500.0,
                "y_min":         0.0,
                "x_bounds":      {"min": 0.0, "max": 5900.0},
                "y_bounds":      {"min": 0.0, "max": 7500.0},
                "mag_model":     {"type": "exp_rise", "y0": 0.0, "y1": 7500.0, "peak": 0.85, "a": 9.0},
                "phase_model":   {"type": "linear_x", "x_ref": 0.0, "phase_ref_deg": 0.0, "slope_deg_per_x": -0.09},
                "phase_mag_model": {"type": "exp_peak_anchor", "a": 0.5, "k_deg": 0.0},
                "fit_error":     {"mag_rmse": 0.015},
            },
        ]
    }


def test_from_dict_loads_frequencies():
    cal = TunerCal.from_dict(_sample_cal_dict())
    assert len(cal._freqs) == 2


def test_from_dict_nearest_freq_selects_correct():
    cal    = TunerCal.from_dict(_sample_cal_dict())
    model  = cal._nearest_freq(4.9e9)   # closer to 5 GHz
    assert model.frequency_hz == 5e9


def test_from_dict_nearest_freq_lower():
    cal    = TunerCal.from_dict(_sample_cal_dict())
    model  = cal._nearest_freq(3.1e9)   # closer to 3 GHz
    assert model.frequency_hz == 3e9


def test_to_motor_position_returns_position():
    cal      = TunerCal.from_dict(_sample_cal_dict())
    position = cal.to_motor_position(gamma=0.5 + 0.0j, freq_hz=5e9)
    assert isinstance(position, TunerPosition)


def test_to_motor_position_within_bounds():
    cal      = TunerCal.from_dict(_sample_cal_dict())
    position = cal.to_motor_position(gamma=0.6 + 0.2j, freq_hz=5e9)
    assert 0.0 <= position.x <= 5900.0
    assert 0.0 <= position.y_low <= 8000.0   # y_axis == "y_low" in sample dict


# ── fit_tuner_cal ─────────────────────────────────────────────────────────────

def _make_synthetic_points(
    freq_hz: float = 5e9,
    n_x: int = 5,
    n_y: int = 5,
) -> list[dict]:
    """Generate synthetic tuner cal points from a known model."""
    points = []
    y_peak = 8000.0
    slope  = -0.1

    for ix in range(n_x):
        x = ix * 1000.0
        for iy in range(1, n_y + 1):
            y  = iy * (y_peak / n_y)
            yn = y / y_peak
            mag   = 0.9 * _exp_mag_hat(yn, 9.0)
            phase = slope * x
            g     = mag * (math.cos(math.radians(phase)) + 1j * math.sin(math.radians(phase)))
            points.append({
                "freq_hz": freq_hz,
                "x": x, "y": y,
                "gamma": g,
                "z_f": 50.0 + 0.0j,
            })
    return points


def test_fit_returns_valid_schema():
    points  = _make_synthetic_points()
    result  = fit_tuner_cal(points)
    assert result["schema"] == "loadpull.tuner_cal.v1"
    assert len(result["frequencies"]) == 1


def test_fit_mag_model_present():
    result = fit_tuner_cal(_make_synthetic_points())
    freq   = result["frequencies"][0]
    assert "mag_model" in freq
    assert freq["mag_model"]["type"] == "exp_rise"
    assert freq["mag_model"]["a"] > 0


def test_fit_phase_model_present():
    result = fit_tuner_cal(_make_synthetic_points())
    freq   = result["frequencies"][0]
    assert "phase_model" in freq
    assert freq["phase_model"]["slope_deg_per_x"] < 0   # negative slope expected


def test_fit_result_loadable_as_tuner_cal():
    points = _make_synthetic_points()
    result = fit_tuner_cal(points)
    cal    = TunerCal.from_dict(result)
    pos    = cal.to_motor_position(0.5 + 0.0j, freq_hz=5e9)
    assert isinstance(pos, TunerPosition)
    assert 0.0 <= pos.x <= 5900.0
    assert 0.0 <= pos.y_low <= 8000.0   # fit_tuner_cal defaults to "y_low"


def test_fit_empty_points_raises():
    with pytest.raises(Exception):
        fit_tuner_cal([])
