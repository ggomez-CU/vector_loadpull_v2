"""
VNA port-power calibration for low-power measurement.

Calibrates VNA.measure_input_power_dbm() / measure_output_power_dbm()
readings against a reference power meter at DUT-plane power levels of
approximately -20 to -10 dBm (meter reading).  Below the coupled-port
power meter noise floor, the correction fitted here allows the VNA to
substitute for the power meter.

Cal recording schema (one point per (freq, source_power_level) setting):

    ctx.cal.record(
        "vna_pwr_cal",
        freq_hz      = freq_hz,
        vna_port_dbm = vna.measure_input_power_dbm(freq_hz),
        ref_dut_dbm  = power_cal.meter_to_dut_plane(meter.read_dbm(), freq_hz),
    )

The ref_dut_dbm must already be corrected to the DUT plane (e.g. via
PowerCal.meter_to_dut_plane) — VnaPowerCal does not carry a PowerCal
dependency internally.

Interpolation mirrors PowerCal:
  - Within range: linear interpolation in vna_port_dbm
  - Above range:  clamp to highest fitted correction
  - Below range:  clamp to lowest fitted correction
"""

from __future__ import annotations

from dataclasses import dataclass


# ── Model ─────────────────────────────────────────────────────────────────────

@dataclass
class VnaPowerPoint:
    vna_port_dbm:  float   # mean VNA port reading at this power level
    correction_db: float   # mean (ref_dut_dbm - vna_port_dbm)
    n_samples:     int
    std_db:        float


@dataclass
class VnaFreqPoint:
    frequency_hz:  float
    power_points:  list[VnaPowerPoint]  # sorted by vna_port_dbm ascending
    std_db:        float                # std of correction_db across all levels


class VnaPowerCal:
    """Loaded VNA power cal ready for port-reading → DUT-plane conversion."""

    def __init__(
        self,
        freq_points:     list[VnaFreqPoint],
        vna_port:        int,
        noise_floor_dbm: float,
        meter_name:      str = "",
    ):
        self._pts            = sorted(freq_points, key=lambda p: p.frequency_hz)
        self.vna_port        = vna_port
        self.noise_floor_dbm = noise_floor_dbm
        self.meter_name      = meter_name
        self._freqs          = [p.frequency_hz for p in self._pts]

    def vna_to_dut_plane(self, vna_port_dbm: float, freq_hz: float) -> float:
        """Convert a VNA port power reading to DUT-plane power (dBm)."""
        return vna_port_dbm + self.correction_db(freq_hz, vna_port_dbm)

    def correction_db(self, freq_hz: float, vna_port_dbm: float) -> float:
        """Interpolated correction (dB) at freq_hz and vna_port_dbm."""
        import numpy as np
        freqs = self._freqs

        if freq_hz <= freqs[0]:
            return self._corr_at_freq_pt(self._pts[0], vna_port_dbm)
        if freq_hz >= freqs[-1]:
            return self._corr_at_freq_pt(self._pts[-1], vna_port_dbm)

        idx  = int(np.searchsorted(freqs, freq_hz))
        f_lo = freqs[idx - 1]
        f_hi = freqs[idx]
        c_lo = self._corr_at_freq_pt(self._pts[idx - 1], vna_port_dbm)
        c_hi = self._corr_at_freq_pt(self._pts[idx],     vna_port_dbm)
        t    = (freq_hz - f_lo) / (f_hi - f_lo)
        return c_lo + t * (c_hi - c_lo)

    def _corr_at_freq_pt(self, freq_pt: VnaFreqPoint, vna_port_dbm: float) -> float:
        import numpy as np
        readings     = [pp.vna_port_dbm  for pp in freq_pt.power_points]
        corrections  = [pp.correction_db for pp in freq_pt.power_points]
        # np.interp clamps at both ends — correct for both above and below range
        return float(np.interp(vna_port_dbm, readings, corrections))

    @classmethod
    def from_dict(cls, data: dict) -> VnaPowerCal:
        pts = [
            VnaFreqPoint(
                frequency_hz = f["frequency_hz"],
                power_points = [
                    VnaPowerPoint(
                        vna_port_dbm  = pp["vna_port_dbm"],
                        correction_db = pp["correction_db"],
                        n_samples     = pp.get("n_samples", 1),
                        std_db        = pp.get("std_db", 0.0),
                    )
                    for pp in f["power_points"]
                ],
                std_db = f.get("std_db", 0.0),
            )
            for f in data["frequencies"]
        ]
        return cls(
            freq_points     = pts,
            vna_port        = data.get("vna_port", 1),
            noise_floor_dbm = data.get("noise_floor_dbm", -20.0),
            meter_name      = data.get("meter_name", ""),
        )


# ── Fitting ───────────────────────────────────────────────────────────────────

def fit_vna_power_cal(
    points:          list[dict],
    vna_port:        int   = 1,
    noise_floor_dbm: float = -20.0,
    meter_name:      str   = "",
) -> dict:
    """Fit VNA port-power correction per (frequency, VNA power level).

    Each point must have keys:
        freq_hz       — CW frequency in Hz
        vna_port_dbm  — VNA.measure_input_power_dbm() or measure_output_power_dbm()
        ref_dut_dbm   — reference DUT-plane power (already corrected via PowerCal)

    noise_floor_dbm: meter reading below which the VNA cal should be used.
        Stored as metadata only — the test script controls switching logic.
    """
    import numpy as np
    from collections import defaultdict

    if not points:
        raise ValueError("fit_vna_power_cal() requires at least one point")

    required = {"freq_hz", "vna_port_dbm", "ref_dut_dbm"}
    missing  = required - points[0].keys()
    if missing:
        raise ValueError(
            f"fit_vna_power_cal() missing keys in points: {missing}. "
            "Each point needs freq_hz, vna_port_dbm, ref_dut_dbm."
        )

    # Group by (freq_hz, rounded vna_port_dbm) to merge repeated measurements
    by_freq_level: dict[tuple, list] = defaultdict(list)
    for pt in points:
        key = (float(pt["freq_hz"]), round(float(pt["vna_port_dbm"]), 1))
        by_freq_level[key].append(pt)

    all_freqs = sorted(set(k[0] for k in by_freq_level))

    frequencies = []
    for freq_hz in all_freqs:
        levels = sorted(set(k[1] for k in by_freq_level if k[0] == freq_hz))

        power_points_data = []
        for level in levels:
            pts       = by_freq_level[(freq_hz, level)]
            vna_vals  = np.array([float(p["vna_port_dbm"]) for p in pts])
            ref_vals  = np.array([float(p["ref_dut_dbm"])  for p in pts])
            corr_vals = ref_vals - vna_vals
            power_points_data.append({
                "vna_port_dbm":  float(np.mean(vna_vals)),
                "correction_db": float(np.mean(corr_vals)),
                "n_samples":     len(pts),
                "std_db":        float(np.std(corr_vals, ddof=0)),
            })

        power_points_data.sort(key=lambda p: p["vna_port_dbm"])

        all_corr = np.array([p["correction_db"] for p in power_points_data])
        std_db   = float(np.std(all_corr, ddof=0))

        frequencies.append({
            "frequency_hz": freq_hz,
            "power_points": power_points_data,
            "std_db":       std_db,
        })

    return {
        "schema":          "loadpull.vna_power_cal.v1",
        "vna_port":        vna_port,
        "noise_floor_dbm": noise_floor_dbm,
        "meter_name":      meter_name,
        "frequencies":     frequencies,
    }
