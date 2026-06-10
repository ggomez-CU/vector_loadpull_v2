"""
ARCHIVED — superseded by tuner_cal_2d.py (2D grid cal).
Not used by any active test script or cal_store path.

Interpolation-based tuner calibration — inverse solve.

Model
-----
  |Γ_f|(x, y) ≈ f(y)              — magnitude depends only on y
  ∠Γ_f(x, y)  = φ₀(y) + k · x    — phase = y-dependent offset + linear in x

Both f(y) and φ₀(y) are stored as lookup tables and linearly interpolated.
k (rad per motor unit) is a single scalar per frequency, fitted from the
measured phase-vs-x data across all Y levels.  It is constant with y because
it reflects the coaxial propagation constant, not the probe impedance.

Inverse solve (analytical — no optimizer, no local minima)
----------------------------------------------------------
  Given target Γ_f = |Γ_t| ∠ φ_t:
    1. y  = interp(|Γ_t|; mag_table → y_table)
    2. φ₀ = interp(y; y_table → phase0_table)
    3. x  = (φ_t − φ₀ + 2π·n) / k   where n brings x into [x_min, x_max]

This avoids the multi-period local-minima problem that affects gradient-free
solvers at high frequencies where many phase rotations span the x range.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from loadpull.instruments.tuner.interface import TunerPosition


# ── Model dataclass ───────────────────────────────────────────────────────────

@dataclass
class FreqModelInterp:
    frequency_hz:    float
    z_f_ohm:         complex
    y_axis:          str
    k_rad_per_unit:  float          # phase rate (rad per motor unit in x)
    y_table:         list[float]    # y positions, sorted ascending, starts at 0
    mag_table:       list[float]    # |Γ_f| at x=0 for each y (monotone ↑)
    phase0_table:    list[float]    # ∠Γ_f at x=0, unwrapped along y
    x_bounds:        tuple[float, float]
    y_bounds:        tuple[float, float]


# ── TunerCalInterp ────────────────────────────────────────────────────────────

class TunerCalInterp:
    """Loaded interpolation cal file ready for inverse solve."""

    def __init__(self, frequencies: list[FreqModelInterp], reference_ohm: float = 50.0):
        self._freqs   = sorted(frequencies, key=lambda f: f.frequency_hz)
        self._ref_ohm = reference_ohm

    def to_motor_position(self, gamma: complex, freq_hz: float) -> TunerPosition:
        """Convert a target Γ (50-ohm reference) to motor position."""
        model   = self._nearest_freq(freq_hz)
        gamma_f = _gamma_normalize(gamma, model.z_f_ohm, self._ref_ohm)
        return _solve_interp(gamma_f, model)

    def _nearest_freq(self, freq_hz: float) -> FreqModelInterp:
        return min(self._freqs, key=lambda f: abs(f.frequency_hz - freq_hz))

    @classmethod
    def from_dict(cls, data: dict) -> TunerCalInterp:
        freqs = []
        for f in data["frequencies"]:
            zf = f["z_f_ohm"]
            freqs.append(FreqModelInterp(
                frequency_hz   = f["frequency_hz"],
                z_f_ohm        = complex(zf["real"], zf["imag"]),
                y_axis         = f["y_axis"],
                k_rad_per_unit = f["k_rad_per_unit"],
                y_table        = f["y_table"],
                mag_table      = f["mag_table"],
                phase0_table   = f["phase0_table"],
                x_bounds       = (f["x_bounds"]["min"], f["x_bounds"]["max"]),
                y_bounds       = (f["y_bounds"]["min"], f["y_bounds"]["max"]),
            ))
        return cls(freqs, reference_ohm=data.get("reference_ohm", 50.0))


# ── Gamma normalisation ───────────────────────────────────────────────────────

def _gamma_normalize(gamma_50: complex, z_f: complex, z0: float = 50.0) -> complex:
    z_l = z0 * (1.0 + gamma_50) / (1.0 - gamma_50)
    return (z_l - z_f) / (z_l + z_f.conjugate())


# ── Analytical inverse solve ──────────────────────────────────────────────────

def _solve_interp(gamma_f_target: complex, m: FreqModelInterp) -> TunerPosition:
    """Analytical inverse: magnitude → y, phase model → x."""
    import numpy as np

    target_mag   = abs(gamma_f_target)
    target_phase = math.atan2(gamma_f_target.imag, gamma_f_target.real)

    mag_arr = np.array(m.mag_table)
    y_arr   = np.array(m.y_table)

    # ── Step 1: y from magnitude (monotone 1D inversion) ─────────────────────
    mag_clamped = float(np.clip(target_mag, mag_arr[0], mag_arr[-1]))
    y = float(np.interp(mag_clamped, mag_arr, y_arr))
    y = float(np.clip(y, m.y_bounds[0], m.y_bounds[1]))

    # ── Step 2: phase offset at that y ───────────────────────────────────────
    phase0 = float(np.interp(y, m.y_table, m.phase0_table))

    # ── Step 3: x from phase model ────────────────────────────────────────────
    # phase0 + k*x = target_phase  (mod 2π)
    # x = (target_phase - phase0 + 2π·n) / k
    # Choose n to place x nearest the centre of the x range.
    k = m.k_rad_per_unit
    if abs(k) < 1e-15:
        x = m.x_bounds[0]
    else:
        x_mid    = (m.x_bounds[0] + m.x_bounds[1]) * 0.5
        x_period = 2.0 * math.pi / abs(k)
        x_base   = (target_phase - phase0) / k
        n        = round((x_mid - x_base) / x_period)
        x        = x_base + n * x_period

    x = float(np.clip(x, m.x_bounds[0], m.x_bounds[1]))

    if m.y_axis == "y_high":
        return TunerPosition(x=x, y_low=0.0, y_high=y)
    else:
        return TunerPosition(x=x, y_low=y, y_high=0.0)


# ── Model fitting ─────────────────────────────────────────────────────────────

def fit_tuner_cal_interp(points: list[dict]) -> dict:
    """Derive interpolation tables and phase rate k from raw 2D cal points.

    Works directly on the points accumulated by calibrate_tuner_2d.py — no
    separate data collection required.

    For each frequency:
      • x=0 column → y_table, mag_table, phase0_table
      • Grid rows (≥4 distinct x values per y level) → k via linear phase fit
    """
    import math
    from collections import defaultdict

    import numpy as np

    if not points:
        raise ValueError("fit_tuner_cal_interp() requires at least one point")

    by_freq: dict[float, list[dict]] = defaultdict(list)
    for pt in points:
        by_freq[float(pt["freq_hz"])].append(pt)

    frequencies = []
    for freq_hz, pts in sorted(by_freq.items()):
        z_f    = complex(pts[0].get("z_f", 50.0))
        y_axis = pts[0].get("y_axis", "y_low")

        xs_all = np.array([float(p["x"]) for p in pts])
        ys_all = np.array([float(p["y"]) for p in pts])

        # ── x=0 column: magnitude and phase-offset tables ─────────────────
        # Include probe sweep points (x=0.0 exactly) and any grid x=0 column.
        # Exclude y=0 where |Γ_f|≈0 and phase is undefined.
        x0_pts = [p for p in pts
                  if abs(float(p["x"])) < 1e-3 and float(p["y"]) > 0]
        x0_pts.sort(key=lambda p: float(p["y"]))

        # Deduplicate: average gamma at identical y values
        y_buckets: dict[float, list[complex]] = defaultdict(list)
        for p in x0_pts:
            y_key = round(float(p["y"]), 4)
            y_buckets[y_key].append(complex(p["gamma"]))

        y_vals   = sorted(y_buckets.keys())
        g_means  = [sum(y_buckets[y]) / len(y_buckets[y]) for y in y_vals]
        mag_vals = [abs(g) for g in g_means]
        ph_raw   = [math.atan2(g.imag, g.real) for g in g_means]
        ph_vals  = list(np.unwrap(ph_raw))   # unwrap phase as y increases

        # Anchor y=0: |Γ_f|=0, phase = same as the first active y
        y_table      = [0.0] + [float(y) for y in y_vals]
        mag_table    = [0.0] + [float(m) for m in mag_vals]
        phase0_table = [ph_vals[0]] + [float(p) for p in ph_vals]

        # ── k: phase-rate from grid rows ──────────────────────────────────
        # A "grid row" is any y level that has ≥4 distinct x positions.
        y_groups: dict[float, list[dict]] = defaultdict(list)
        for p in pts:
            y_key = round(float(p["y"]), 4)
            y_groups[y_key].append(p)

        k_vals = []
        for yi, group in y_groups.items():
            unique_xs = set(round(float(p["x"]), 6) for p in group)
            if len(unique_xs) < 4:
                continue
            group.sort(key=lambda p: float(p["x"]))
            xs_row = np.array([float(p["x"]) for p in group])
            gams   = [complex(p["gamma"]) for p in group]
            ph_row = np.unwrap([math.atan2(g.imag, g.real) for g in gams])
            coeffs = np.polyfit(xs_row, ph_row, 1)   # slope = k
            k_vals.append(float(coeffs[0]))

        k = float(np.median(k_vals)) if k_vals else 0.0

        frequencies.append({
            "frequency_hz":   freq_hz,
            "z_f_ohm":        {"real": z_f.real, "imag": z_f.imag},
            "y_axis":         y_axis,
            "k_rad_per_unit": k,
            "y_table":        y_table,
            "mag_table":      mag_table,
            "phase0_table":   phase0_table,
            "x_bounds":       {"min": float(np.min(xs_all)), "max": float(np.max(xs_all))},
            "y_bounds":       {"min": 0.0, "max": float(np.max(ys_all))},
        })

    return {
        "schema":        "loadpull.tuner_cal_interp.v1",
        "reference_ohm": 50.0,
        "frequencies":   frequencies,
    }
