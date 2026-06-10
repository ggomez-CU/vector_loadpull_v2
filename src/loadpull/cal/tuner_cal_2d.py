"""
2D grid tuner calibration — inverse solve.

Stores measured Γ_f on a 2D (x, y) motor grid.  No parametric model is
fitted; the inverse solve uses:
  1. Exhaustive grid search  — finds the nearest measured point.
  2. Nelder-Mead refinement  — walks interpolated surfaces to sub-grid accuracy.

Interpolation is done in polar coordinates: |Γ_f|(x,y) and ∠Γ_f(x,y) with
phase unwrapped along X at each Y level.  This respects the physical structure
of the tuner (Y → magnitude, X → phase) and is much smoother than Cartesian
(real, imag) interpolation which cuts across curved gamma arcs.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from loadpull.instruments.tuner.interface import TunerPosition


# ── Model dataclass ───────────────────────────────────────────────────────────

@dataclass
class FreqModel2D:
    frequency_hz: float
    z_f_ohm:      complex
    y_axis:       str
    x_bounds:     tuple[float, float]
    y_bounds:     tuple[float, float]
    grid_points:  list[dict]  # [{"x", "y", "gamma_f_real", "gamma_f_imag"}, ...]
    # Polar interpolants built lazily and cached here:
    _interp_mag:   object = None   # |Γ_f|(x, y)
    _interp_phase: object = None   # ∠Γ_f(x, y), unwrapped along X


# ── TunerCal2D ────────────────────────────────────────────────────────────────

class TunerCal2D:
    """Loaded 2D cal file ready for inverse solve."""

    def __init__(self, frequencies: list[FreqModel2D], reference_ohm: float = 50.0):
        self._freqs   = sorted(frequencies, key=lambda f: f.frequency_hz)
        self._ref_ohm = reference_ohm

    def to_motor_position(self, gamma: complex, freq_hz: float) -> TunerPosition:
        """Convert a target Γ (50-ohm reference) to motor position."""
        model   = self._nearest_freq(freq_hz)
        gamma_f = _gamma_normalize(gamma, model.z_f_ohm, self._ref_ohm)
        return _solve_2d(gamma_f, model)

    def _nearest_freq(self, freq_hz: float) -> FreqModel2D:
        return min(self._freqs, key=lambda f: abs(f.frequency_hz - freq_hz))

    @classmethod
    def from_dict(cls, data: dict) -> TunerCal2D:
        freqs = []
        for f in data["frequencies"]:
            zf = f["z_f_ohm"]
            freqs.append(FreqModel2D(
                frequency_hz  = f["frequency_hz"],
                z_f_ohm       = complex(zf["real"], zf["imag"]),
                y_axis        = f["y_axis"],
                x_bounds      = (f["x_bounds"]["min"], f["x_bounds"]["max"]),
                y_bounds      = (f["y_bounds"]["min"], f["y_bounds"]["max"]),
                grid_points   = f["grid_points"],
            ))
        return cls(freqs, reference_ohm=data.get("reference_ohm", 50.0))


# ── Gamma normalisation ───────────────────────────────────────────────────────

def _gamma_normalize(gamma_50: complex, z_f: complex, z0: float = 50.0) -> complex:
    """Convert Γ from 50-ohm reference to device-reference Γ_f."""
    z_l = z0 * (1.0 + gamma_50) / (1.0 - gamma_50)
    return (z_l - z_f) / (z_l + z_f.conjugate())


# ── Inverse solve ─────────────────────────────────────────────────────────────

def _build_interpolants(m: FreqModel2D) -> None:
    """Build and cache polar interpolants for |Γ_f|(x,y) and ∠Γ_f(x,y).

    Phase is unwrapped along X at each Y level, then the rows are aligned
    vertically so that no adjacent Y levels differ by a full 2π turn.
    Without vertical alignment, per-row X-unwrap can place adjacent rows in
    different 2π buckets — the LinearNDInterpolator then crosses a 2π step
    and the Nelder-Mead optimizer can land on the wrong side of the Smith
    chart (symptom: correct |Γ| but phase ≈ 180° wrong at certain frequencies).
    """
    import numpy as np
    from scipy.interpolate import LinearNDInterpolator

    pts = m.grid_points
    xs  = np.array([p["x"] for p in pts])
    ys  = np.array([p["y"] for p in pts])
    gr  = np.array([p["gamma_f_real"] for p in pts])
    gi  = np.array([p["gamma_f_imag"] for p in pts])

    mags       = np.hypot(gr, gi)
    raw_phases = np.arctan2(gi, gr)
    phases     = raw_phases.copy()

    # Unwrap along X within each Y level, then chain-align consecutive grid rows
    # so no adjacent Y levels differ by a full 2π turn.
    #
    # Only rows with >= 4 distinct x values participate in the alignment chain.
    # This excludes:
    #   - y=0 boundary (exactly 3 points: x_min, x_mid, x_max, |Γ_f|≈0,
    #     phase undefined/noisy — using it as the chain anchor corrupts every
    #     row above it)
    #   - probe sweep rows (1 point each at x=0)
    # Grid rows (N_X_STEPS points each) anchor and propagate the chain.
    # Excluded rows are still stored in phases[] with their per-row unwrapped
    # value so the interpolator has data at those positions, but they do not
    # update prev_mean.
    prev_mean: float | None = None
    for yi in np.sort(np.unique(ys)):
        mask       = ys == yi
        idx        = np.where(mask)[0]
        sorted_idx = idx[np.argsort(xs[idx])]

        ph = np.unwrap(raw_phases[sorted_idx])

        if len(sorted_idx) >= 4:          # grid row — participates in chain
            if prev_mean is not None:
                n = round((prev_mean - float(np.mean(ph))) / (2.0 * math.pi))
                ph = ph + n * 2.0 * math.pi
            prev_mean = float(np.mean(ph))
        # else: probe / boundary row — store as-is, do not update prev_mean

        phases[sorted_idx] = ph

    xy = np.column_stack([xs, ys])
    m._interp_mag   = LinearNDInterpolator(xy, mags)
    m._interp_phase = LinearNDInterpolator(xy, phases)


def _solve_2d(gamma_f_target: complex, m: FreqModel2D) -> TunerPosition:
    """Find (x, y) minimising |Γ_f_model(x,y) − Γ_f_target| in Cartesian space."""
    import numpy as np
    from scipy.optimize import minimize

    pts = m.grid_points
    xs  = np.array([p["x"]            for p in pts])
    ys  = np.array([p["y"]            for p in pts])
    gr  = np.array([p["gamma_f_real"] for p in pts])
    gi  = np.array([p["gamma_f_imag"] for p in pts])

    # ── Step 1: build polar interpolants (lazy, cached) ───────────────────────
    if m._interp_mag is None:
        _build_interpolants(m)

    # ── Objective: Cartesian distance via polar interpolants ──────────────────
    # cos/sin absorb any 2π multiple in the unwrapped phase automatically, so
    # the objective is smooth with no discontinuity at ±π.  This eliminates
    # the asymmetric-simplex failure mode that occurs when the polar dphi²
    # objective straddles ±π (common at high frequencies where the target
    # phase happens to land near the wrapping boundary).
    target_r = gamma_f_target.real
    target_i = gamma_f_target.imag

    def objective(xy):
        pt  = np.array([[xy[0], xy[1]]])
        mag = m._interp_mag(pt)[0]
        ph  = m._interp_phase(pt)[0]
        if math.isnan(mag) or math.isnan(ph):
            return 1e6
        return (mag * math.cos(ph) - target_r) ** 2 + \
               (mag * math.sin(ph) - target_i) ** 2

    # ── Step 2: exhaustive grid search — top-5 seeds ─────────────────────────
    dists   = (gr - target_r) ** 2 + (gi - target_i) ** 2
    n_seeds = min(5, len(pts))
    top_idx = np.argsort(dists)[:n_seeds]

    # Initialise best result with the nearest measured grid point so that
    # Nelder-Mead can only improve on this baseline, never make it worse.
    best_pos = (float(xs[top_idx[0]]), float(ys[top_idx[0]]))
    best_val = objective(best_pos)

    # ── Step 3: Nelder-Mead from each seed — keep best ────────────────────────
    for si in top_idx:
        res = minimize(
            objective,
            [float(xs[si]), float(ys[si])],
            method="Nelder-Mead",
            options={"xatol": 0.1, "fatol": 1e-8, "maxiter": 1000},
        )
        if res.fun < best_val:
            best_val = res.fun
            best_pos = (res.x[0], res.x[1])

    x = float(np.clip(best_pos[0], m.x_bounds[0], m.x_bounds[1]))
    y = float(np.clip(best_pos[1], m.y_bounds[0], m.y_bounds[1]))

    if m.y_axis == "y_high":
        return TunerPosition(x=x, y_low=0.0, y_high=y)
    else:
        return TunerPosition(x=x, y_low=y, y_high=0.0)


# ── Model fitting (data organisation only — no parametric fit) ────────────────

def fit_tuner_cal_2d(points: list[dict]) -> dict:
    """Organise raw 2D grid points into the cal file format.

    No model is fitted — data is stored as-is for interpolation at solve time.
    Points must have keys: freq_hz, x, y, y_axis, gamma (complex), z_f (complex).
    """
    from collections import defaultdict

    if not points:
        raise ValueError("fit_tuner_cal_2d() requires at least one calibration point")

    by_freq: dict[float, list[dict]] = defaultdict(list)
    for pt in points:
        by_freq[float(pt["freq_hz"])].append(pt)

    frequencies = []
    for freq_hz, pts in sorted(by_freq.items()):
        z_f    = complex(pts[0].get("z_f", 50.0))
        y_axis = pts[0].get("y_axis", "y_low")
        xs     = [float(p["x"]) for p in pts]
        ys     = [float(p["y"]) for p in pts]

        frequencies.append({
            "frequency_hz": freq_hz,
            "z_f_ohm":      {"real": z_f.real, "imag": z_f.imag},
            "y_axis":       y_axis,
            "x_bounds":     {"min": min(xs), "max": max(xs)},
            "y_bounds":     {"min": 0.0,     "max": max(ys)},
            "grid_points":  [
                {
                    "x":            float(p["x"]),
                    "y":            float(p["y"]),
                    "gamma_f_real": float(complex(p["gamma"]).real),
                    "gamma_f_imag": float(complex(p["gamma"]).imag),
                }
                for p in pts
            ],
        })

    return {
        "schema":        "loadpull.tuner_cal_2d.v1",
        "reference_ohm": 50.0,
        "frequencies":   frequencies,
    }
