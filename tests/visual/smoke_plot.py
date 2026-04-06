"""
Visual smoke test — synthetic load-pull data, no hardware.

Generates a complete set of fake measurement data covering all four
plot types (line, Smith, polar, contour) and runs the full pipeline:
runner → WAL writer → DashBackend → browser.

Usage:
    loadpull run tests/visual/smoke_plot.py --mock --gui --force

The browser opens automatically. Press Enter in the terminal when done.
"""

import math
import time

from loadpull import TestContext
from loadpull.instruments.vna.interface          import VNA
from loadpull.instruments.tuner.interface        import Tuner, TunerPosition
from loadpull.instruments.power_supply.interface import PowerSupply
from loadpull.instruments.power_meter.interface  import PowerMeter

METADATA = {
    "name":   "Visual Smoke Test",
    "author": "synthetic",
}

PLOTS = [
    {
        "title":    "S-Parameters vs Frequency",
        "type":     "line",
        "x":        "freq_hz",
        "x_scale":  1e9,
        "x_label":  "Frequency (GHz)",
        "y_label":  "dB",
        "dB_pairs": [["S11_real", "S11_imag"], ["S21_real", "S21_imag"]],
        "group":    "sparams",
    },
    {
        "title":  "Load Gamma (Smith)",
        "type":   "smith",
        "data":   "gamma",
        "domain": "gamma",
        "group":  "loadpull",
    },
    {
        "title":   "Output Power vs Phase",
        "type":    "line",
        "x":       "phase_deg",
        "x_label": "Phase (deg)",
        "y":       ["Pout_dBm"],
        "y_label": "dBm",
        "group":   "loadpull",
    },
    {
        "title":  "PAE Contour (Smith)",
        "type":   "smith_contour",
        "x":      "gamma_real",
        "y":      "gamma_imag",
        "z":      "PAE",
        "domain": "gamma",
        "group":  "contour",
    },
]


def run(
    ctx:          TestContext,
    vna:          VNA,
    load_tuner:   Tuner,
    drain_supply: PowerSupply,
    output_meter: PowerMeter,
):
    # ── S-parameter frequency sweep ───────────────────────────────────────────
    for freq in ctx.sweep([1e9, 2e9, 3e9, 4e9, 5e9, 6e9]):
        f = freq / 6e9  # normalised 0→1
        ctx.record("sparams",
            freq_hz  = freq,
            S11_real =  0.5 + 0.3 * math.sin(f * math.pi),
            S11_imag =  0.1 * math.cos(f * math.pi),
            S21_real =  0.8 - 0.4 * f,
            S21_imag = -0.1 * math.sin(f * math.pi),
        )
        time.sleep(0.1)

    # ── Load-pull gamma sweep — Smith + polar ─────────────────────────────────
    n_points  = 16
    r_values  = [0.2, 0.4, 0.6]
    for r in r_values:
        for i in range(n_points):
            theta  = 2 * math.pi * i / n_points
            g_real = r * math.cos(theta)
            g_imag = r * math.sin(theta)
            Pout   = 20.0 + 5.0 * r - 2.0 * (g_real ** 2)
            phase  = math.degrees(theta)
            ctx.record("loadpull",
                gamma_real = g_real,
                gamma_imag = g_imag,
                Pout_dBm   = Pout,
                phase_deg  = phase,
            )
            time.sleep(0.05)

    # ── PAE contour grid ──────────────────────────────────────────────────────
    grid_steps = 7
    for ix in range(grid_steps):
        for iy in range(grid_steps):
            gx  = -0.6 + 1.2 * ix / (grid_steps - 1)
            gy  = -0.6 + 1.2 * iy / (grid_steps - 1)
            mag = math.sqrt(gx**2 + gy**2)
            if mag > 0.85:
                continue  # stay inside Smith chart boundary
            PAE = 40.0 * math.exp(-3.0 * mag**2) + 5.0 * gx
            ctx.record("contour",
                gamma_real = gx,
                gamma_imag = gy,
                PAE        = PAE,
            )
            time.sleep(0.02)


def shutdown(
    vna:          VNA,
    load_tuner:   Tuner,
    drain_supply: PowerSupply,
    output_meter: PowerMeter,
):
    pass  # no hardware to safe-state
