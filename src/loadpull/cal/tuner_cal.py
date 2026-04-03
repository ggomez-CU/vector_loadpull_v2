"""
Tuner calibration — model fitting and inverse solve.

Mathematical model (per frequency):
  Magnitude:  |Γ|(y) = gamma_peak × exp_rise(y_normalized, a)
  Phase:      φ(x)   = phase_ref + slope × (x - x_ref)
  Coupling:   Δφ(|Γ|) = k × exp_peak_anchor(|Γ|_normalized, a_ph)

Inverse solve:
  Given target Γ (magnitude + phase) at a frequency:
    1. Solve y from magnitude via analytical inversion of exp_rise
    2. Compute phase offset from magnitude coupling
    3. Solve x from phase via linear inversion (with 360° wrap handling)
    4. Clamp (x, y) to measured bounds

This math is ported from the reference implementation which was verified
against real Focus tuner measurements.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from loadpull.core.exceptions import CalFitError
from loadpull.instruments.tuner.interface import TunerPosition


# ── Model parameter dataclasses ───────────────────────────────────────────────

@dataclass
class MagModel:
    y0:   float  # y position at |Γ| = 0
    y1:   float  # y position at peak (y_max)
    peak: float  # peak |Γ_f|
    a:    float  # exponential shape parameter


@dataclass
class PhaseModel:
    x_ref:         float  # x position at reference phase
    phase_ref_deg: float  # phase at x_ref (degrees)
    slope_deg_per_x: float  # linear phase gradient (deg/step)


@dataclass
class PhaseMagModel:
    a:     float  # exponential shape parameter
    k_deg: float  # magnitude-coupling gain (degrees)


@dataclass
class FreqModel:
    frequency_hz:    float
    z_f_ohm:         complex
    y_axis:          str   # "y_low" or "y_high"
    gamma_peak:      float
    y_peak:          float
    y_cross_0p2:     float
    y_min:           float
    x_bounds:        tuple[float, float]
    y_bounds:        tuple[float, float]
    mag_model:       MagModel
    phase_model:     PhaseModel
    phase_mag_model: PhaseMagModel
    fit_error:       dict


# ── TunerCal ──────────────────────────────────────────────────────────────────

class TunerCal:
    """Loaded tuner cal file ready for inverse solve."""

    def __init__(self, frequencies: list[FreqModel], reference_ohm: float = 50.0):
        self._freqs    = sorted(frequencies, key=lambda f: f.frequency_hz)
        self._ref_ohm  = reference_ohm

    def to_motor_position(
        self,
        gamma:   complex,
        freq_hz: float,
    ) -> TunerPosition:
        """Convert a target reflection coefficient to motor position.

        Args:
            gamma:   Target Γ in 50-ohm reference plane (complex).
            freq_hz: Measurement frequency in Hz.

        Returns:
            TunerPosition (x, y) in motor steps.
        """
        freq_model = self._nearest_freq(freq_hz)
        gamma_f    = _gamma_normalize(gamma, freq_model.z_f_ohm, self._ref_ohm)
        return _solve_motor_position(gamma_f, freq_model)

    def _nearest_freq(self, freq_hz: float) -> FreqModel:
        return min(self._freqs, key=lambda f: abs(f.frequency_hz - freq_hz))

    @classmethod
    def from_dict(cls, data: dict) -> TunerCal:
        freqs = []
        for f in data["frequencies"]:
            mm  = f["mag_model"]
            pm  = f["phase_model"]
            pcm = f["phase_mag_model"]
            zf  = f["z_f_ohm"]
            freqs.append(FreqModel(
                frequency_hz    = f["frequency_hz"],
                z_f_ohm         = complex(zf["real"], zf["imag"]),
                y_axis          = f["y_axis"],
                gamma_peak      = f["gamma_peak"],
                y_peak          = f["y_peak"],
                y_cross_0p2     = f.get("y_cross_0p2", 0.0),
                y_min           = f.get("y_min", 0.0),
                x_bounds        = (f["x_bounds"]["min"], f["x_bounds"]["max"]),
                y_bounds        = (f["y_bounds"]["min"], f["y_bounds"]["max"]),
                mag_model       = MagModel(**{k: mm[k] for k in ("y0","y1","peak","a")}),
                phase_model     = PhaseModel(
                    x_ref           = pm["x_ref"],
                    phase_ref_deg   = pm["phase_ref_deg"],
                    slope_deg_per_x = pm["slope_deg_per_x"],
                ),
                phase_mag_model = PhaseMagModel(a=pcm["a"], k_deg=pcm["k_deg"]),
                fit_error       = f.get("fit_error", {}),
            ))
        return cls(freqs, reference_ohm=data.get("reference_ohm", 50.0))


# ── Basis functions ───────────────────────────────────────────────────────────

def _exp_mag_hat(yn: float, a: float) -> float:
    """Normalised exponential rise: 0 at yn=0, 1 at yn=1."""
    return (1.0 - math.exp(a * yn)) / (1.0 - math.exp(a))


def _phase_mag_basis(mn: float, a: float) -> float:
    """Phase-magnitude coupling basis function."""
    return ((1.0 - math.exp(a * mn)) / (1.0 - math.exp(a))) - 1.0


# ── Gamma normalisation ───────────────────────────────────────────────────────

def _gamma_normalize(gamma_50: complex, z_f: complex, z0: float = 50.0) -> complex:
    """Convert Γ from 50-ohm reference to device-reference Γ_f.

    z_f is the device reference impedance measured at the anchor point.
    """
    z_l   = z0 * (1.0 + gamma_50) / (1.0 - gamma_50)
    gamma = (z_l - z_f) / (z_l + z_f.conjugate())
    return gamma


# ── Inverse solve ─────────────────────────────────────────────────────────────

def _solve_motor_position(gamma_f: complex, m: FreqModel) -> TunerPosition:
    """Analytically invert the tuner model to find (x, y) for target Γ_f."""
    mag_t   = abs(gamma_f)
    phase_t = math.degrees(math.atan2(gamma_f.imag, gamma_f.real))

    mm  = m.mag_model
    pm  = m.phase_model
    pcm = m.phase_mag_model

    # ── Step A: solve y from magnitude ───────────────────────────────────────
    mag_norm = min(mag_t / mm.peak, 1.0) if mm.peak > 0 else 0.0

    den = 1.0 - math.exp(mm.a)
    u   = 1.0 - mag_norm * den
    if u <= 0.0:
        yn = 1.0
    else:
        yn = math.log(u) / mm.a

    yn = max(0.0, min(1.0, yn))
    y  = mm.y0 + yn * (mm.y1 - mm.y0)

    # ── Step B: phase offset from magnitude coupling ──────────────────────────
    basis        = _phase_mag_basis(mag_norm, pcm.a)
    phase_offset = pcm.k_deg * basis

    # ── Step C: solve x from phase ────────────────────────────────────────────
    slope = pm.slope_deg_per_x
    if abs(slope) < 1e-12:
        x = pm.x_ref
    else:
        x_period = abs(360.0 / slope)
        target   = phase_t - pm.phase_ref_deg - phase_offset

        best_x   = None
        best_dist = float("inf")
        for k in (-1, 0, 1):
            x_k = pm.x_ref + (target + 360.0 * k) / slope
            dist = abs(x_k - pm.x_ref)
            if dist < best_dist:
                best_dist = dist
                best_x    = x_k

        x = best_x
        # Wrap into valid range
        if x < m.x_bounds[0]:
            n = math.ceil((m.x_bounds[0] - x) / x_period)
            x += n * x_period

    # ── Step D: clamp to measured bounds ─────────────────────────────────────
    x = max(m.x_bounds[0], min(m.x_bounds[1], x))
    y = max(m.y_bounds[0], min(m.y_bounds[1], y))

    return TunerPosition(x=x, y=y)


# ── Model fitting ─────────────────────────────────────────────────────────────

def fit_tuner_cal(points: list[dict]) -> dict:
    """Fit the tuner model to raw measured points.

    Points should have keys: x, y, freq_hz, gamma (complex), z_f (complex).
    Returns a dict suitable for saving as a JSON cal file.

    This is a simplified fitting routine. For production use, collect
    points across a full (x, y, freq) grid as shown in calibrate_tuner.py.
    """
    if not points:
        raise ValueError("fit_tuner_cal() requires at least one calibration point")

    from collections import defaultdict
    import numpy as np

    # Group by frequency
    by_freq: dict[float, list[dict]] = defaultdict(list)
    for pt in points:
        by_freq[float(pt["freq_hz"])].append(pt)

    frequencies = []
    for freq_hz, pts in sorted(by_freq.items()):
        gammas = [complex(p["gamma"]) for p in pts]
        xs     = [float(p["x"])      for p in pts]
        ys     = [float(p["y"])      for p in pts]
        z_f    = complex(pts[0].get("z_f", 50.0))

        mags   = [abs(g)   for g in gammas]
        phases = [math.degrees(math.atan2(g.imag, g.real)) for g in gammas]

        gamma_peak = max(mags)
        y_peak     = ys[mags.index(gamma_peak)]
        y_min      = min(ys)
        y_max      = max(ys)
        x_min      = min(xs)
        x_max      = max(xs)

        # Fit magnitude model (grid search over a)
        best_a    = 9.0
        best_rmse = float("inf")
        y_norm    = [(yi - y_min) / (y_max - y_min) if y_max > y_min else 0.0 for yi in ys]

        for a_cand in range(5, 26):
            predicted = [gamma_peak * _exp_mag_hat(yn, a_cand) for yn in y_norm]
            rmse      = math.sqrt(
                sum((p - m) ** 2 for p, m in zip(predicted, mags)) / len(mags)
            )
            if rmse < best_rmse:
                best_rmse = rmse
                best_a    = float(a_cand)

        # Fit phase model (linear regression on x near y_peak)
        peak_pts  = [(xi, phi) for xi, yi, phi in zip(xs, ys, phases)
                     if yi >= 0.85 * y_peak]
        if len(peak_pts) >= 2:
            xs_p  = np.array([p[0] for p in peak_pts])
            phi_p = np.unwrap(np.deg2rad([p[1] for p in peak_pts]))
            phi_p = np.rad2deg(phi_p)
            slope, intercept = np.polyfit(xs_p, phi_p, 1)
            x_ref       = float(np.mean(xs_p))
            phase_ref   = float(intercept + slope * x_ref)
        else:
            slope     = -0.1
            x_ref     = float(np.mean(xs))
            phase_ref = float(np.mean(phases))

        # Determine y_cross_0p2
        y_cross = y_min
        for yi, mi in sorted(zip(ys, mags)):
            if mi >= 0.2:
                y_cross = yi
                break

        frequencies.append({
            "frequency_hz":  freq_hz,
            "z_f_ohm":       {"real": z_f.real, "imag": z_f.imag},
            "y_axis":        "y_low",
            "gamma_peak":    gamma_peak,
            "y_peak":        y_peak,
            "y_cross_0p2":   y_cross,
            "y_min":         y_min,
            "x_bounds":      {"min": x_min, "max": x_max},
            "y_bounds":      {"min": y_min, "max": y_max},
            "mag_model": {
                "type":  "exp_rise",
                "y0":    y_min,
                "y1":    y_max,
                "peak":  gamma_peak,
                "a":     best_a,
            },
            "phase_model": {
                "type":           "linear_x",
                "x_ref":          x_ref,
                "phase_ref_deg":  phase_ref,
                "slope_deg_per_x": float(slope),
            },
            "phase_mag_model": {
                "type":  "exp_peak_anchor",
                "a":     0.5,
                "k_deg": 0.0,
            },
            "fit_error": {
                "mag_rmse": best_rmse,
            },
        })

    return {
        "schema":        "loadpull.tuner_cal.v1",
        "reference_ohm": 50.0,
        "frequencies":   frequencies,
    }
