"""
ARCHIVED — superseded by tuner_cal_2d.py (2D grid cal).
Not used by any active test script or cal_store path.

Tuner calibration — model fitting and inverse solve.

Magnitude model: monotonic PCHIP spline over measured (y, |Γ_f|) pairs.
  Inverse: scipy.optimize.brentq root-find on the spline.

Phase model:     φ(x) = phase_ref + slope × (x - x_ref)
  Fitted from phase pass (X sweep at y_max) with phase unwrapping.

Phase-mag coupling: Δφ = k_deg × basis(|Γ_f|_norm)
  Fitted from mag pass (Y sweep at x=0) residuals vs phase model at x=0.

Inverse solve:
  Given target Γ at a frequency:
    1. Solve y from |Γ_f| via spline inversion
    2. Compute phase offset from magnitude coupling
    3. Solve x from phase via linear inversion (360° wrap handling)
    4. Clamp (x, y) to measured bounds
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from loadpull.core.exceptions import CalFitError
from loadpull.instruments.tuner.interface import TunerPosition


# ── Model parameter dataclasses ───────────────────────────────────────────────

@dataclass
class MagModel:
    """PCHIP spline over sorted (y_knots, mag_knots) measured data."""
    y_knots:   list[float]  # y motor positions, sorted ascending, starting at 0
    mag_knots: list[float]  # |Γ_f| at each knot, monotone non-decreasing
    peak:      float        # max |Γ_f| (= mag_knots[-1])
    y_max:     float        # max y (= y_knots[-1])


@dataclass
class PhaseModel:
    x_ref:           float  # x position at reference phase
    phase_ref_deg:   float  # phase at x_ref (degrees)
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
        self._freqs   = sorted(frequencies, key=lambda f: f.frequency_hz)
        self._ref_ohm = reference_ohm

    def to_motor_position(
        self,
        gamma:   complex,
        freq_hz: float,
    ) -> TunerPosition:
        """Convert a target Γ (50-ohm reference) to motor position."""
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

            # Support both legacy exp_rise and current pchip format
            if mm.get("type") == "exp_rise":
                # Convert legacy exponential to dense knot table for uniform handling
                import numpy as np
                y0, y1, peak, a = mm["y0"], mm["y1"], mm["peak"], mm["a"]
                yn = np.linspace(0.0, 1.0, 100)
                if abs(1.0 - math.exp(a)) > 1e-12:
                    mag = peak * (1.0 - np.exp(a * yn)) / (1.0 - math.exp(a))
                else:
                    mag = peak * yn
                mag_knots = list(np.maximum.accumulate(np.clip(mag, 0.0, None)))
                y_knots   = list(y0 + yn * (y1 - y0))
                mag_model = MagModel(
                    y_knots=y_knots, mag_knots=mag_knots,
                    peak=float(peak), y_max=float(y1),
                )
            else:
                mag_model = MagModel(
                    y_knots=mm["y_knots"],
                    mag_knots=mm["mag_knots"],
                    peak=float(mm["peak"]),
                    y_max=float(mm["y_max"]),
                )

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
                mag_model       = mag_model,
                phase_model     = PhaseModel(
                    x_ref           = pm["x_ref"],
                    phase_ref_deg   = pm["phase_ref_deg"],
                    slope_deg_per_x = pm["slope_deg_per_x"],
                ),
                phase_mag_model = PhaseMagModel(a=pcm["a"], k_deg=pcm["k_deg"]),
                fit_error       = f.get("fit_error", {}),
            ))
        return cls(freqs, reference_ohm=data.get("reference_ohm", 50.0))


# ── Spline helpers ────────────────────────────────────────────────────────────

def _spline_eval(mm: MagModel, y: float) -> float:
    """Evaluate |Γ_f| at y using PCHIP spline."""
    from scipy.interpolate import PchipInterpolator
    if not hasattr(mm, "_interp") or mm._interp is None:
        import numpy as np
        mm._interp = PchipInterpolator(mm.y_knots, mm.mag_knots, extrapolate=False)
    val = float(mm._interp(y))
    return max(0.0, min(mm.peak, val if not math.isnan(val) else 0.0))


def _spline_invert(mm: MagModel, target_mag: float) -> float:
    """Find y such that |Γ_f|(y) = target_mag via bracketed root find."""
    from scipy.optimize import brentq
    target_mag = max(0.0, min(mm.peak, target_mag))
    if target_mag <= mm.mag_knots[0]:
        return mm.y_knots[0]
    if target_mag >= mm.peak:
        return mm.y_max

    def f(y):
        return _spline_eval(mm, y) - target_mag

    # Find a bracket where f changes sign
    try:
        return brentq(f, mm.y_knots[0], mm.y_max, xtol=0.5, maxiter=100)
    except ValueError:
        # Fallback: linear scan to find bracket
        n = 200
        ys = [mm.y_knots[0] + i * (mm.y_max - mm.y_knots[0]) / n for i in range(n + 1)]
        for i in range(len(ys) - 1):
            fa, fb = f(ys[i]), f(ys[i + 1])
            if fa * fb <= 0:
                return brentq(f, ys[i], ys[i + 1], xtol=0.5)
        return mm.y_max


# ── Gamma normalisation ───────────────────────────────────────────────────────

def _gamma_normalize(gamma_50: complex, z_f: complex, z0: float = 50.0) -> complex:
    """Convert Γ from 50-ohm reference to device-reference Γ_f."""
    z_l   = z0 * (1.0 + gamma_50) / (1.0 - gamma_50)
    gamma = (z_l - z_f) / (z_l + z_f.conjugate())
    return gamma


# ── Phase-mag coupling basis ──────────────────────────────────────────────────

def _phase_mag_basis(mn: float, a: float) -> float:
    """Phase-magnitude coupling basis: 0 at mn=1, -1 at mn=0."""
    return ((1.0 - math.exp(a * mn)) / (1.0 - math.exp(a))) - 1.0


# ── Inverse solve ─────────────────────────────────────────────────────────────

def _solve_motor_position(gamma_f: complex, m: FreqModel) -> TunerPosition:
    """Invert the tuner model to find (x, y) for a target Γ_f."""
    mag_t   = abs(gamma_f)
    phase_t = math.degrees(math.atan2(gamma_f.imag, gamma_f.real))

    mm  = m.mag_model
    pm  = m.phase_model
    pcm = m.phase_mag_model

    # ── Step A: solve y from magnitude via spline inversion ───────────────────
    y = _spline_invert(mm, mag_t)

    # ── Step B: phase offset from magnitude coupling ───────────────────────────
    mag_norm     = min(mag_t / mm.peak, 1.0) if mm.peak > 0 else 0.0
    basis        = _phase_mag_basis(mag_norm, pcm.a)
    phase_offset = pcm.k_deg * basis

    # ── Step C: solve x from phase ────────────────────────────────────────────
    slope = pm.slope_deg_per_x
    if abs(slope) < 1e-12:
        x = pm.x_ref
    else:
        x_period = abs(360.0 / slope)
        target   = phase_t - pm.phase_ref_deg - phase_offset

        best_x    = None
        best_dist = float("inf")
        for k in (-1, 0, 1):
            x_k  = pm.x_ref + (target + 360.0 * k) / slope
            dist = abs(x_k - pm.x_ref)
            if dist < best_dist:
                best_dist = dist
                best_x    = x_k

        x = best_x
        if x < m.x_bounds[0]:
            n = math.ceil((m.x_bounds[0] - x) / x_period)
            x += n * x_period

    # ── Step D: clamp to measured bounds ──────────────────────────────────────
    x = max(m.x_bounds[0], min(m.x_bounds[1], x))
    y = max(m.y_bounds[0], min(m.y_bounds[1], y))

    if m.y_axis == "y_high":
        return TunerPosition(x=x, y_low=0.0, y_high=y)
    else:
        return TunerPosition(x=x, y_low=y, y_high=0.0)


# ── Model fitting ─────────────────────────────────────────────────────────────

def fit_tuner_cal(points: list[dict]) -> dict:
    """Fit the tuner model to raw measured points.

    Points must have keys: x, y, freq_hz, gamma (complex), z_f (complex),
    point_type ('mag' or 'phase'), y_axis ('y_low' or 'y_high').
    """
    if not points:
        raise ValueError("fit_tuner_cal() requires at least one calibration point")

    from collections import defaultdict
    import numpy as np
    from scipy.optimize import minimize_scalar

    by_freq: dict[float, list[dict]] = defaultdict(list)
    for pt in points:
        by_freq[float(pt["freq_hz"])].append(pt)

    frequencies = []
    for freq_hz, pts in sorted(by_freq.items()):
        y_axis = pts[0].get("y_axis", "y_low")
        z_f    = complex(pts[0].get("z_f", 50.0))

        mag_pts   = [p for p in pts if p.get("point_type") == "mag"]
        phase_pts = [p for p in pts if p.get("point_type") == "phase"]
        if not mag_pts:
            mag_pts = pts
        if not phase_pts:
            phase_pts = pts

        # ── Magnitude: monotonic spline over measured data ────────────────────
        mag_gammas = [complex(p["gamma"]) for p in mag_pts]
        mag_ys     = [float(p["y"])       for p in mag_pts]
        mag_mags   = [abs(g) for g in mag_gammas]

        # Sort by y, prepend y=0 anchor (|Γ_f|=0 exactly at retracted position)
        order    = sorted(range(len(mag_ys)), key=lambda i: mag_ys[i])
        ys_s     = [mag_ys[i]   for i in order]
        mags_s   = [mag_mags[i] for i in order]

        if ys_s[0] > 0.0:
            ys_s   = [0.0] + ys_s
            mags_s = [0.0] + mags_s

        # Enforce monotonicity (cumulative max) to prevent spline oscillation
        mags_mono = list(np.maximum.accumulate(mags_s))

        y_max      = ys_s[-1]
        gamma_peak = mags_mono[-1]
        y_peak     = ys_s[mags_mono.index(gamma_peak)]
        y_min      = ys_s[1] if len(ys_s) > 1 else 0.0   # first measured point

        # ── Phase fit ─────────────────────────────────────────────────────────
        phase_gammas = [complex(p["gamma"]) for p in phase_pts]
        phase_xs     = [float(p["x"])       for p in phase_pts]
        phase_degs   = [math.degrees(math.atan2(g.imag, g.real)) for g in phase_gammas]

        xs_all = [float(p["x"]) for p in pts]
        x_min  = min(xs_all)
        x_max  = max(xs_all)

        if len(phase_pts) >= 2:
            order_ph         = np.argsort(phase_xs)
            xs_p             = np.array(phase_xs)[order_ph]
            phi_p            = np.rad2deg(np.unwrap(np.deg2rad(np.array(phase_degs)[order_ph])))
            slope, intercept = np.polyfit(xs_p, phi_p, 1)
            x_ref            = float(np.mean(xs_p))
            phase_ref        = float(intercept + slope * x_ref)
        else:
            slope     = -0.1
            x_ref     = float(np.mean(phase_xs)) if phase_xs else 0.0
            phase_ref = float(np.mean(phase_degs)) if phase_degs else 0.0

        # ── Phase-magnitude coupling ───────────────────────────────────────────
        pm_a  = 0.5
        k_deg = 0.0
        MIN_MAG_FRAC = 0.25
        if len(mag_pts) >= 3:
            order_y    = np.argsort([float(p["y"]) for p in mag_pts])
            mag_sorted = [mag_pts[j] for j in order_y]
            threshold  = MIN_MAG_FRAC * gamma_peak
            valid      = [p for p in mag_sorted
                          if abs(complex(p["gamma"])) >= threshold]
            if len(valid) >= 3:
                ph_raw = np.array([math.degrees(math.atan2(
                                       complex(p["gamma"]).imag,
                                       complex(p["gamma"]).real))
                                   for p in valid])
                ph_uw     = np.rad2deg(np.unwrap(np.deg2rad(ph_raw)))
                ph_ref    = ph_uw[-1]
                residuals = ph_uw - ph_ref
                bases     = np.array([
                    _phase_mag_basis(
                        min(abs(complex(p["gamma"])) / gamma_peak, 1.0)
                        if gamma_peak > 0 else 0.0,
                        pm_a)
                    for p in valid
                ])
                residuals = residuals[:-1]
                bases     = bases[:-1]
                denom = float(np.dot(bases, bases))
                if abs(denom) > 1e-12:
                    k_deg = float(np.dot(residuals, bases) / denom)

        # ── y_cross_0p2 ───────────────────────────────────────────────────────
        y_cross = y_min
        for yi, mi in zip(ys_s, mags_mono):
            if mi >= 0.2:
                y_cross = yi
                break

        frequencies.append({
            "frequency_hz": freq_hz,
            "z_f_ohm":      {"real": z_f.real, "imag": z_f.imag},
            "y_axis":       y_axis,
            "gamma_peak":   gamma_peak,
            "y_peak":       y_peak,
            "y_cross_0p2":  y_cross,
            "y_min":        y_min,
            "x_bounds":     {"min": x_min, "max": x_max},
            "y_bounds":     {"min": 0.0,   "max": y_max},
            "mag_model": {
                "type":      "pchip",
                "y_knots":   ys_s,
                "mag_knots": mags_mono,
                "peak":      gamma_peak,
                "y_max":     y_max,
            },
            "phase_model": {
                "type":            "linear_x",
                "x_ref":           x_ref,
                "phase_ref_deg":   phase_ref,
                "slope_deg_per_x": float(slope),
            },
            "phase_mag_model": {
                "type":  "exp_peak_anchor",
                "a":     pm_a,
                "k_deg": k_deg,
            },
            "fit_error": {},
        })

    return {
        "schema":        "loadpull.tuner_cal.v1",
        "reference_ohm": 50.0,
        "frequencies":   frequencies,
    }
