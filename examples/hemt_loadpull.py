"""
HEMT load-pull test — source and load tuner sweep.

Sweeps frequency and tuner grid, records S-parameters and DC bias
at each point. Uses tuner cal files to move to target gamma positions.
"""

import time

from loadpull import TestContext
from loadpull.instruments.vna.interface import VNA
from loadpull.instruments.tuner.interface import Tuner
from loadpull.instruments.power_supply.interface import PowerSupply
from loadpull.instruments.dmm.interface import DMM

# ── Metadata ──────────────────────────────────────────────────────────────────

METADATA = {
    "name":        "HEMT Load Pull",
    "description": "Passive source/load tuner sweep with DC bias",
    "author":      "",
    "version":     "1.0",
}

PLOTS = [
    {
        "title": "S21 vs Frequency",
        "type":  "line",
        "x":     "freq_hz",
        "y":     ["S21_real", "S21_imag"],
    },
    {
        "title": "Load Gamma (Smith)",
        "type":  "smith",
        "data":  "load_gamma",
    },
]

# ── Constants ─────────────────────────────────────────────────────────────────

DRAIN_VOLTAGE   =  3.0    # V
GATE_PINCHOFF   = -2.0    # V
GATE_BIAS       = -0.5    # V
RF_POWER        = -10.0   # dBm
IF_BW           =  1000.0 # Hz

FREQ_START      = 1e9     # Hz
FREQ_STOP       = 6e9     # Hz
FREQ_STEPS      = 11

# Tuner target gammas (in 50-ohm reference plane)
TARGET_GAMMAS = [
    0.0 + 0.0j,
    0.5 + 0.0j,
    0.5 + 0.5j,
    0.0 + 0.5j,
   -0.5 + 0.0j,
]

# ── Bias helpers ──────────────────────────────────────────────────────────────

def bias_up(
    drain: PowerSupply,
    gate:  PowerSupply,
) -> None:
    """Bring up HEMT bias in safe order."""
    gate.set_voltage(GATE_PINCHOFF)
    gate.set_current_limit(0.05)
    gate.set_output(True)
    time.sleep(0.05)
    drain.set_voltage(DRAIN_VOLTAGE)
    drain.set_current_limit(0.2)
    drain.set_output(True)
    time.sleep(0.05)
    gate.set_voltage(GATE_BIAS)


# ── Test body ─────────────────────────────────────────────────────────────────

def run(
    ctx:          TestContext,
    vna:          VNA,
    source_tuner: Tuner,
    load_tuner:   Tuner,
    drain_supply: PowerSupply,
    gate_supply:  PowerSupply,
    dmm:          DMM,
):
    # Load tuner cal files
    source_cal = ctx.cal.load("source_tuner_cal")
    load_cal   = ctx.cal.load("load_tuner_cal")

    # Bias up
    bias_up(drain_supply, gate_supply)

    # Configure VNA
    vna.set_if_bandwidth(IF_BW)
    vna.set_power(RF_POWER)
    vna.set_rf_output(True)

    for freq in ctx.sweep(FREQ_START, FREQ_STOP, steps=FREQ_STEPS):

        # Move source tuner to conjugate match (position 0,0 for simplicity)
        from loadpull.instruments.tuner.interface import TunerPosition
        source_tuner.move_to(TunerPosition(x=0.0, y_low=0.0, y_high=0.0))

        for gamma_target in TARGET_GAMMAS:

            # Convert gamma to motor position via cal
            position = load_cal.to_motor_position(gamma_target, freq_hz=freq)
            load_tuner.move_to(position)

            # Measure
            sp      = vna.measure_sparams(freq)
            dc      = drain_supply.measure()
            i_drain = dmm.measure_current()

            ctx.record("loadpull",
                freq_hz       = freq,
                load_gamma_real = gamma_target.real,
                load_gamma_imag = gamma_target.imag,
                S11_real      = sp.s11.real,
                S11_imag      = sp.s11.imag,
                S21_real      = sp.s21.real,
                S21_imag      = sp.s21.imag,
                S12_real      = sp.s12.real,
                S12_imag      = sp.s12.imag,
                S22_real      = sp.s22.real,
                S22_imag      = sp.s22.imag,
                V_drain       = dc.voltage_v,
                I_drain       = dc.current_a,
                P_dc          = dc.power_w,
                I_drain_dmm   = i_drain,
            )


# ── Shutdown ──────────────────────────────────────────────────────────────────

def shutdown(
    vna:          VNA,
    drain_supply: PowerSupply,
    gate_supply:  PowerSupply,
):
    """Safe shutdown for biased HEMT."""
    vna.set_rf_output(False)
    gate_supply.set_voltage(GATE_PINCHOFF)   # pinch off gate first
    time.sleep(0.1)
    drain_supply.set_voltage(0.0)            # drain off
    time.sleep(0.1)
    drain_supply.set_output(False)
    gate_supply.set_output(False)
