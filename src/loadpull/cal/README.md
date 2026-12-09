# Calibration (`loadpull.cal`)

This module covers everything related to calibration files: tuner position
solving and power-reference correction. It does not cover bench config,
test-script structure, or the runner — see the top-level `CLAUDE.md` /
`PROJECT_CLAUDE.md` for that.

---

## Overview

There are three kinds of cal file, all stored as JSON in `calfiles/` and
loaded with `ctx.cal.load(name)`. `CalStore.load()` picks the right class
based on the `"schema"` field in the file.

| Cal type        | Schema                  | Class         | Converts                                   |
|------------------|-------------------------|---------------|---------------------------------------------|
| Tuner cal (2D)   | `loadpull.tuner_cal_2d.v1` | `TunerCal2D`  | target Γ (50 Ω) → tuner motor `(x, y)` |
| Power cal        | `loadpull.power_cal.v1`    | `PowerCal`    | coupler power-meter reading (dBm) → DUT-plane power (dBm) |
| VNA power cal    | `loadpull.vna_power_cal.v1`| `VnaPowerCal` | VNA port power reading (dBm) → DUT-plane power (dBm) |

**Tuner cal** answers "where do I move the tuner to present this impedance?"
**Power cal** and **VNA power cal** both answer "what power is actually at
the DUT reference plane?" — power cal from a coupler power meter, VNA power
cal from the VNA's own a/b-wave readings. The VNA power cal exists because
power meters have a noise floor (~ -28 dBm at the DUT plane); below that, the
VNA's own power readings (corrected by the VNA power cal) take over. **Test
scripts decide when to switch** between meter and VNA — the cal classes
themselves don't know about each other.

Typical generation order for a new bench:
1. Tuner cal(s) (`calibrate_tuner_2d.py` style scripts) — one per tuner.
2. Power cal(s) (`power_cal_input.py` / `power_cal_output.py` style) — one
   per coupler/meter, against a reference power meter at the DUT plane.
3. VNA power cal(s) (`vna_power_cal_input.py` / `_output.py`) — built *on
   top of* the matching power cal, extending coverage below the meter floor.

All three are accumulated with `ctx.cal.record(name, **kwargs)` during a run
and written out with `ctx.cal.fit_and_save_*(name, ...)` at the end.

---

## Tuner cal (`tuner_cal_2d.py`)

**File:** `loadpull.tuner_cal_2d.v1`. **Class:** `TunerCal2D`.

### What's stored
For each calibration frequency:
- `z_f_ohm` — the tuner's "device reference" impedance at that frequency
  (used to convert a 50 Ω target Γ into the tuner's natural Γ_f).
- `y_axis` — `"y_low"` or `"y_high"`, i.e. which slabline probe was used to
  build this frequency's grid (Focus tuners have two probes covering
  different frequency ranges).
- `x_bounds` / `y_bounds` — motor travel limits for this grid.
- `grid_points` — raw measured `(x, y) → Γ_f` pairs from a full sweep of the
  tuner. **No parametric model is fitted** — the raw grid is stored as-is.

### How a target Γ becomes a motor position (`to_motor_position`)
1. Pick the calibration frequency closest to the requested `freq_hz`
   (`_nearest_freq` — no interpolation across frequency).
2. Convert the target Γ (50 Ω reference) into the tuner's device-reference
   Γ_f via `_gamma_normalize`, using that frequency's `z_f_ohm`.
3. Solve for `(x, y)` with `_solve_2d`:
   - Build polar interpolants `|Γ_f|(x,y)` and `∠Γ_f(x,y)` over the measured
     grid (cached on first use per frequency). Phase is unwrapped along X
     within each Y row, then the rows are chain-aligned vertically so no two
     adjacent Y levels differ by a spurious 2π — this avoids a failure mode
     where the optimizer lands 180° off on the Smith chart.
   - Seed search: take the 5 measured grid points closest (in Cartesian
     Γ_f space) to the target, and run Nelder-Mead from each, minimizing
     Cartesian distance between the interpolated Γ_f and the target.
   - Best result is clamped to `x_bounds` / `y_bounds` and returned as a
     `TunerPosition` (on the `y_low` or `y_high` axis per `y_axis`).

### Generating one
`fit_tuner_cal_2d(points)` just reorganizes raw `ctx.cal.record(...)` points
(keys: `freq_hz, x, y, y_axis, gamma, z_f`) into the grid-points-per-frequency
format above — there's no fitting step. Saved via `ctx.cal.fit_and_save_2d(name)`.

---

## Power cal (`power_cal.py`)

**File:** `loadpull.power_cal.v1`. **Class:** `PowerCal`.

Corrects an in-line coupler power meter (e.g. HP437B) reading to the DUT
reference plane:

```
P_DUT_dBm = P_meter_dBm + coupling_factor_dB(freq_hz, meter_dbm)
```

### What's stored
Per calibration frequency:
- `power_points` — list of `(meter_dbm, coupling_db)` pairs, one per power
  level swept during cal (`coupling_db` = mean of `ref_dut_dBm − meter_dBm`
  across `N_SAMPLES` repeats, where `ref_dut_dBm` comes from a second,
  reference power meter — e.g. NRP67T — already corrected to the DUT plane
  via a known attenuator's S21).
- `high_extrap_db` — mean coupling from the **top 3 power levels'** raw
  samples, used as the correction for any meter reading above the
  calibrated range (extrapolation by clamping to the high-power behavior,
  which is typically flattest).
- `linearity_slope` / `fit_error` — diagnostic: slope of `(meter + coupling)`
  vs `meter` across power levels. If it deviates from 1.0 by more than 5%,
  a `linearity_warning` is recorded (informational only — doesn't block use).

### How a meter reading is corrected (`meter_to_dut_plane` / `coupling_factor_db`)
1. **Frequency:** linear interpolation between the two bracketing
   calibration frequencies (clamped to the nearest endpoint outside the
   calibrated range — *no* extrapolation in frequency).
2. **Power level**, at each bracketing frequency:
   - If `meter_dbm` is above the highest calibrated power point → use
     `high_extrap_db` (clamped high-power correction).
   - Otherwise → `np.interp` over the calibrated `(meter_dbm, coupling_db)`
     points (which also clamps below the lowest point).
3. Interpolate the two frequency results linearly in frequency.

### Generating one
`fit_power_cal(points, meter_name=...)` groups raw points by
`(freq_hz, vna_power_dbm)`, averages `meter_dbm` and `coupling_db` (=
`ref_dbm − meter_dbm`) over the `N_SAMPLES` repeats at each level, computes
`high_extrap_db` from the top-3 levels, and checks linearity. Saved via
`ctx.cal.fit_and_save_power(name, meter_name=...)`.

---

## VNA power cal (`vna_power_cal.py`)

**File:** `loadpull.vna_power_cal.v1`. **Class:** `VnaPowerCal`.

Corrects the VNA's own a/b-wave power readings
(`vna.measure_input_power_dbm()` / `measure_output_power_dbm()`) to the DUT
reference plane:

```
P_DUT_dBm = vna_port_dBm + correction_dB(freq_hz, vna_port_dBm)
```

This exists to extend power measurement **below the coupler power meter's
noise floor** (~ -28 dBm at the DUT plane for the HP437B in this setup). The
VNA's a/b-wave receivers have a much lower noise floor than a thermistor power
meter, so once cross-calibrated against the meter at power levels the meter
*can* read accurately, the VNA can stand in for the meter at lower powers.

### What's stored
Per calibration frequency:
- `power_points` — list of `(vna_port_dbm, correction_db)` pairs.
  `correction_db` = mean of `ref_dut_dBm − vna_port_dBm` across `N_SAMPLES`
  repeats, where `ref_dut_dBm` is the **already-`PowerCal`-corrected**
  coupler meter reading at the *same* power level (the VNA cal is built
  *on top of* a power cal — it has no independent reference).
- `vna_port` — which VNA port this cal applies to (metadata; the test script
  is responsible for reading the matching port).
- `noise_floor_dbm` — metadata only, recording the meter floor this cal was
  built to extend below. **`VnaPowerCal` does not use this for anything** —
  it's stored for the test script's switching logic (see below).

### How a VNA reading is corrected (`vna_to_dut_plane` / `correction_db`)
Same two-stage interpolation as `PowerCal`:
1. Frequency: linear interpolation between bracketing calibration
   frequencies, clamped at the ends.
2. Power level, at each bracketing frequency: `np.interp` over
   `(vna_port_dbm, correction_db)` — clamped to the nearest fitted
   correction above/below the calibrated range (no high-power special case
   like `PowerCal`'s `high_extrap_db`).

### Generating one
The cal script sweeps the **same power range covered by the power cal**
(typically the meter's usable range, e.g. -25 to 0 dBm), recording at each
level both `vna.measure_*_power_dbm(freq)` and the power-cal-corrected meter
reading. `fit_vna_power_cal(points, vna_port=, noise_floor_dbm=, meter_name=)`
groups by `(freq_hz, rounded vna_port_dbm)`, averages, and stores. Saved via
`ctx.cal._store.fit_and_save_vna_power(name, vna_port=, noise_floor_dbm=,
meter_name=)` — note this is **not** exposed on `ctx.cal` directly, only on
the underlying `CalStore` (`ctx.cal._store`).

---

## Power-source switching logic (test script responsibility)

Neither `PowerCal` nor `VnaPowerCal` knows about the other. A test script
that wants the extended low-power range (see `tests/thru/thru_test.py` in a
project folder) does roughly:

```python
input_cal  = ctx.cal.load("power_cal_input")
vna_in_cal = ctx.cal.load("vna_power_cal_input")   # may not exist — wrap in try/except

raw_meter_dbm = input_meter.measure(freq)
corr_meter_dbm = input_cal.meter_to_dut_plane(raw_meter_dbm, freq)
corr_vna_dbm   = vna_in_cal.vna_to_dut_plane(vna.measure_input_power_dbm(freq), freq)

if raw_meter_dbm >= POWER_METER_FLOOR_DBM:
    pin_dbm = corr_meter_dbm   # meter still in its valid range
else:
    pin_dbm = corr_vna_dbm     # below meter floor — use VNA cal instead
```

**Important:** the floor comparison (`raw_meter_dbm >= POWER_METER_FLOOR_DBM`)
is against the **raw, uncorrected meter reading**, not `corr_meter_dbm`. The
floor (`POWER_METER_FLOOR_DBM`, e.g. -28 dBm) is defined in the meter's own
units because that's where the thermistor's noise floor physically lives —
applying the DUT-plane coupling correction first would shift the comparison
by the coupling factor and give the wrong switch point.

---

## `CalStore` / `ctx.cal` API summary

```python
ctx.cal.load(name)                          # → TunerCal2D | PowerCal | VnaPowerCal
ctx.cal.record(name, **kwargs)              # accumulate a raw point (any cal type)
ctx.cal.fit_and_save_2d(name)               # tuner cal -> calfiles/<name>.json
ctx.cal.fit_and_save_power(name, meter_name="")          # power cal
ctx.cal._store.fit_and_save_vna_power(                    # VNA power cal
    name, vna_port=1, noise_floor_dbm=-20.0, meter_name="")
```

`name` is the cal file's stem (no `.json`), resolved against the project's
`calfiles/` directory. `ctx.cal.record()` just appends to an in-memory list
per `name`; nothing is written to disk until the matching `fit_and_save_*`
call.

---

## Archived implementations

`tuner_cal.py` (1D parametric model) and `tuner_cal_interp.py` (interpolated
model, non-2D) are earlier tuner-cal approaches, superseded by
`tuner_cal_2d.py`. Their `fit_and_save()` / `fit_and_save_interp()` entry
points are no longer wired into `CalStore` — kept for reference only.
