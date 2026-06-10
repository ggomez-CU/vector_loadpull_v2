"""
Power calibration — 2D coupling factor model.

Converts an in-line coupler meter reading (HP437B) to DUT-plane power:
    P_DUT_dBm = P_meter_dBm + coupling_factor_dB(freq_hz, meter_dbm)

Fitted per (frequency, power level) from a sweep measured simultaneously
by the coupler meter and a reference meter (NRP67T) at the DUT plane.

For meter readings above the calibrated power range, the coupling factor
is the mean of the top-3 power levels (all raw samples combined).
For meter readings below the calibrated range, the lowest power point
value is used (clamped).
"""

from __future__ import annotations

from dataclasses import dataclass


# ── Model ─────────────────────────────────────────────────────────────────────

@dataclass
class PowerPoint:
    meter_dbm:   float   # mean HP437B reading at this power level
    coupling_db: float   # mean (ref_dut_plane − meter) at this power level
    n_samples:   int
    std_db:      float   # std of (ref − meter) across samples


@dataclass
class FreqPoint:
    frequency_hz:    float
    power_points:    list[PowerPoint]   # sorted by meter_dbm ascending
    high_extrap_db:  float              # mean coupling from top-3 power levels
    high_extrap_n:   int                # total samples used for high_extrap
    std_db:          float              # std of coupling_db across all power points
    linearity_slope: float


class PowerCal:
    """Loaded 2D power cal file ready for meter-to-DUT-plane conversion."""

    def __init__(self, freq_points: list[FreqPoint], meter_name: str):
        self._pts       = sorted(freq_points, key=lambda p: p.frequency_hz)
        self.meter_name = meter_name
        self._freqs     = [p.frequency_hz for p in self._pts]

    def meter_to_dut_plane(self, meter_dbm: float, freq_hz: float) -> float:
        """Convert a coupler meter reading to DUT-plane power (dBm)."""
        return meter_dbm + self.coupling_factor_db(freq_hz, meter_dbm)

    def coupling_factor_db(self, freq_hz: float, meter_dbm: float) -> float:
        """2D interpolated coupling factor (dB) at freq_hz and meter_dbm."""
        import numpy as np
        freqs = self._freqs

        if freq_hz <= freqs[0]:
            return self._cf_at_freq_pt(self._pts[0], meter_dbm)
        if freq_hz >= freqs[-1]:
            return self._cf_at_freq_pt(self._pts[-1], meter_dbm)

        idx   = int(np.searchsorted(freqs, freq_hz))
        f_lo  = freqs[idx - 1]
        f_hi  = freqs[idx]
        cf_lo = self._cf_at_freq_pt(self._pts[idx - 1], meter_dbm)
        cf_hi = self._cf_at_freq_pt(self._pts[idx],     meter_dbm)
        t = (freq_hz - f_lo) / (f_hi - f_lo)
        return cf_lo + t * (cf_hi - cf_lo)

    def _cf_at_freq_pt(self, freq_pt: FreqPoint, meter_dbm: float) -> float:
        import numpy as np
        meters    = [pp.meter_dbm   for pp in freq_pt.power_points]
        couplings = [pp.coupling_db for pp in freq_pt.power_points]
        if meter_dbm > meters[-1]:
            return freq_pt.high_extrap_db
        return float(np.interp(meter_dbm, meters, couplings))

    @classmethod
    def from_dict(cls, data: dict) -> PowerCal:
        pts = [
            FreqPoint(
                frequency_hz    = f["frequency_hz"],
                power_points    = [
                    PowerPoint(
                        meter_dbm   = pp["meter_dbm"],
                        coupling_db = pp["coupling_db"],
                        n_samples   = pp.get("n_samples", 1),
                        std_db      = pp.get("std_db", 0.0),
                    )
                    for pp in f["power_points"]
                ],
                high_extrap_db  = f["high_extrap_db"],
                high_extrap_n   = f.get("high_extrap_n", 0),
                std_db          = f.get("std_db", 0.0),
                linearity_slope = f.get("linearity_slope", 1.0),
            )
            for f in data["frequencies"]
        ]
        return cls(pts, meter_name=data.get("meter_name", ""))


# ── Fitting ───────────────────────────────────────────────────────────────────

def fit_power_cal(points: list[dict], meter_name: str = "") -> dict:
    """Fit 2D coupling factor per (frequency, power level).

    Points must have keys: freq_hz, vna_power_dbm, meter_dbm, ref_dbm.
    ref_dbm must already be corrected to the DUT plane.
    """
    import numpy as np
    from collections import defaultdict

    if not points:
        raise ValueError("fit_power_cal() requires at least one point")

    if "vna_power_dbm" not in points[0]:
        raise ValueError(
            "fit_power_cal() requires 'vna_power_dbm' in each cal point. "
            "Add vna_power_dbm=power to ctx.cal.record() calls."
        )

    # Group by (freq_hz, vna_power_dbm)
    by_freq_power: dict[tuple, list] = defaultdict(list)
    for pt in points:
        key = (float(pt["freq_hz"]), float(pt["vna_power_dbm"]))
        by_freq_power[key].append(pt)

    all_freqs = sorted(set(k[0] for k in by_freq_power))

    frequencies = []
    for freq_hz in all_freqs:
        power_levels = sorted(set(k[1] for k in by_freq_power if k[0] == freq_hz))

        power_points_data = []
        for vna_power in power_levels:
            pts    = by_freq_power[(freq_hz, vna_power)]
            meters = np.array([float(p["meter_dbm"]) for p in pts])
            refs   = np.array([float(p["ref_dbm"])   for p in pts])
            diffs  = refs - meters
            power_points_data.append({
                "vna_power_dbm": vna_power,
                "meter_dbm":     float(np.mean(meters)),
                "coupling_db":   float(np.mean(diffs)),
                "n_samples":     len(pts),
                "std_db":        float(np.std(diffs, ddof=0)),
            })

        # Sort by mean meter_dbm ascending for interpolation
        power_points_data.sort(key=lambda p: p["meter_dbm"])

        # High-end extrapolation: mean of top-3 power levels, all raw samples
        top3_powers  = [p["vna_power_dbm"] for p in power_points_data[-3:]]
        high_samples = [
            float(pt["ref_dbm"]) - float(pt["meter_dbm"])
            for vna_power in top3_powers
            for pt in by_freq_power[(freq_hz, vna_power)]
        ]
        high_extrap_db = float(np.mean(high_samples))

        # Linearity check: slope of ref vs meter across power levels
        all_meters    = np.array([p["meter_dbm"]   for p in power_points_data])
        all_couplings = np.array([p["coupling_db"] for p in power_points_data])
        std_db        = float(np.std(all_couplings, ddof=0))

        if len(all_meters) >= 2 and np.ptp(all_meters) > 0.01:
            slope, _ = np.polyfit(all_meters, all_meters + all_couplings, 1)
        else:
            slope = 1.0

        fit_error = {}
        if abs(slope - 1.0) > 0.05:
            fit_error["linearity_warning"] = (
                f"slope={slope:.3f} deviates from 1.0 by "
                f"{abs(slope - 1.0) * 100:.1f}% — meter may be non-linear"
            )

        frequencies.append({
            "frequency_hz":    freq_hz,
            "power_points":    power_points_data,
            "high_extrap_db":  high_extrap_db,
            "high_extrap_n":   len(high_samples),
            "std_db":          std_db,
            "linearity_slope": float(slope),
            "fit_error":       fit_error,
        })

    return {
        "schema":      "loadpull.power_cal.v1",
        "meter_name":  meter_name,
        "frequencies": frequencies,
    }
