"""
Tuner calibration test script.

Sweeps the tuner through a grid of (x, y) motor positions at each frequency,
measures S-parameters, and fits the tuner model. Saves a cal file to calfiles/.

Run with:
    loadpull run examples/calibrate_tuner.py --bench benches/lab_a.yaml
"""

import time

from loadpull import TestContext
from loadpull.instruments.vna.interface import VNA
from loadpull.instruments.tuner.interface import Tuner, TunerPosition

# ── Metadata ──────────────────────────────────────────────────────────────────

METADATA = {
    "name":        "Tuner Calibration",
    "description": "Collect tuner cal data and fit model",
    "author":      "",
}

PLOTS = [
    {
        "title": "Gamma Magnitude vs Y",
        "type":  "line",
        "x":     "y_pos",
        "y":     ["gamma_mag"],
    },
    {
        "title": "Gamma (Smith)",
        "type":  "smith",
        "data":  "gamma",
    },
]

# ── Cal grid ──────────────────────────────────────────────────────────────────

# Frequencies to calibrate at
CAL_FREQUENCIES = [1e9, 2e9, 3e9, 4e9, 5e9, 6e9]

# Y sweep (magnitude)
Y_START   = 6000.0
Y_STOP    = 8655.0
Y_STEP    = 200.0

# X positions per Y (phase)
X_POSITIONS = [0.0, 600.0, 1200.0, 1800.0, 2400.0, 3000.0,
               3600.0, 4200.0, 4800.0, 5400.0]

RF_POWER  = -20.0  # dBm (low power for cal)
SETTLE_S  = 0.3    # seconds to wait after tuner move

# Name used for ctx.cal.record() and ctx.cal.fit_and_save()
CAL_NAME  = "source_tuner_cal"

# ── Test body ─────────────────────────────────────────────────────────────────

def run(ctx: TestContext, vna: VNA, source_tuner: Tuner):

    vna.set_power(RF_POWER)
    vna.set_rf_output(True)

    # Anchor measurement at (0, 0) per frequency to get z_f
    anchors: dict[float, complex] = {}
    for freq in CAL_FREQUENCIES:
        source_tuner.move_to(TunerPosition(x=0.0, y=0.0))
        time.sleep(SETTLE_S)
        sp = vna.measure_sparams(freq)
        anchors[freq] = sp.s11   # gamma_50 at open position

    # Full grid sweep
    y_positions = []
    y = Y_START
    while y <= Y_STOP + 1.0:
        y_positions.append(y)
        y += Y_STEP

    for freq in CAL_FREQUENCIES:
        z_f = _gamma_to_z(anchors[freq])

        for y_pos in y_positions:
            for x_pos in X_POSITIONS:
                source_tuner.move_to(TunerPosition(x=x_pos, y=y_pos))
                time.sleep(SETTLE_S)

                sp       = vna.measure_sparams(freq)
                gamma_50 = sp.s11
                gamma_f  = _normalize_gamma(gamma_50, z_f)

                ctx.record("cal_points",
                    freq_hz   = freq,
                    x_pos     = x_pos,
                    y_pos     = y_pos,
                    gamma_mag = abs(gamma_f),
                    gamma_real = gamma_f.real,
                    gamma_imag = gamma_f.imag,
                )

                ctx.cal.record(CAL_NAME,
                    freq_hz = freq,
                    x       = x_pos,
                    y       = y_pos,
                    gamma   = gamma_f,
                    z_f     = z_f,
                )

    # Fit and save
    ctx.cal.fit_and_save(CAL_NAME)


# ── Shutdown ──────────────────────────────────────────────────────────────────

def shutdown(vna: VNA):
    vna.set_rf_output(False)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _gamma_to_z(gamma: complex, z0: float = 50.0) -> complex:
    """Convert reflection coefficient to impedance."""
    return z0 * (1.0 + gamma) / (1.0 - gamma)


def _normalize_gamma(gamma_50: complex, z_f: complex, z0: float = 50.0) -> complex:
    """Convert gamma from 50-ohm reference to device-reference."""
    z_l = z0 * (1.0 + gamma_50) / (1.0 - gamma_50)
    return (z_l - z_f) / (z_l + z_f.conjugate())
