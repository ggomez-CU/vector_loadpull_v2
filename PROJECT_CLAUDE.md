# loadpull Project — Claude Context

This file is intended to be copied into a loadpull project folder as CLAUDE.md.
It gives a Claude model everything it needs to work in a project space without
reading the app source.

---

## What this is

`loadpull` is a Python framework for running RF vector load-pull measurements.
It connects to lab instruments (VNA, tuners, power supplies, DMMs, power meters),
runs a user-written test script, and saves results to NetCDF.

The app lives at `vector_loadpull_v2/`. This folder is a **project space** —
it contains bench configs, test scripts, cal files, and run output.
Do not modify the app source from here.

---

## Project folder structure

```
my_project/
  loadpull.yaml              — project config (name, default bench, dirs)
  benches/                   — bench YAML files (one per physical lab setup)
  tests/                     — test scripts (.py)
  calfiles/                  — tuner calibration files
  runs/                      — output from completed runs (auto-created)
```

---

## Writing a test script

A test script is a `.py` file with two required functions and one optional dict.

```python
METADATA = {
    "name":   "My Test",      # shown in preflight and output
    "author": "",
}

def run(ctx: TestContext, vna: VNA, drain_supply: PowerSupply, ...):
    # measurement body

def shutdown(vna: VNA, drain_supply: PowerSupply, ...):
    # always called on exit — even if run() crashes
    # put all safe-state logic here
```

**Rules:**
- Every parameter in `run()` and `shutdown()` must be type-annotated with the
  instrument interface class. The runner uses annotations to resolve drivers.
- Parameter names must match instrument names declared in the bench YAML.
- `ctx` is optional in `run()` but not annotated (it is injected automatically).
- `shutdown()` never receives `ctx`.

---

## TestContext API

`ctx` is passed as the first argument to `run()`.

```python
# Iterate over a frequency sweep
for freq in ctx.sweep(1e9, 6e9, steps=11):
    ...

# Record a data point
ctx.record("group_name",
    freq_hz = freq,
    S11_real = sp.s11.real,
    S11_imag = sp.s11.imag,
)

# Load a tuner cal file from calfiles/
cal = ctx.cal.load("my_tuner_cal")
position = cal.to_motor_position(gamma_target, freq_hz=freq)
```

`ctx.record()` writes to a WAL (write-ahead log) that is consolidated to
`data.nc` (NetCDF4) at the end of the run. Group name becomes a variable
prefix in the NetCDF file.

---

## Available instrument interfaces

Import from these paths in your test script:

```python
from loadpull.instruments.vna.interface          import VNA
from loadpull.instruments.tuner.interface        import Tuner, TunerPosition
from loadpull.instruments.power_supply.interface import PowerSupply, SupplyReading
from loadpull.instruments.dmm.interface          import DMM
from loadpull.instruments.power_meter.interface  import PowerMeter
```

### VNA
```python
vna.set_power(dbm)
vna.set_rf_output(True / False)
vna.set_if_bandwidth(hz)
vna.measure_sparams(freq_hz)           # → SParams(freq_hz, s11, s21, s12, s22)
vna.measure_waves(freq_hz)             # → WaveParams(freq_hz, a1, b1, a2, b2)
vna.measure_sparams_sweep(start, stop, points)
vna.measure_waves_sweep(start, stop, points)
```

### Tuner
```python
tuner.move_to(TunerPosition(x, y), wait=True)
tuner.wait_until_settled(timeout_s=30.0)
tuner.get_position()                   # → TunerPosition(x, y)
tuner.get_limits()                     # → TunerLimits(x_min, x_max, y_min, y_max)
```

### PowerSupply
```python
supply.set_voltage(volts)
supply.set_current_limit(amps)
supply.set_output(True / False)
supply.measure()                       # → SupplyReading(voltage_v, current_a, power_w)
supply.measure_voltage()               # → float
supply.measure_current()               # → float
```

### DMM
```python
dmm.measure_voltage()                  # → float (V)
dmm.measure_current()                  # → float (A)
dmm.measure_resistance()               # → float (Ω)
dmm.measure_temperature()              # → float (°C)
```

### PowerMeter
```python
meter.measure(freq_hz)                 # → float (dBm)
meter.trigger()                        # optional explicit trigger
```

---

## Available drivers

| Driver key  | Instrument                        | Interface    |
|-------------|-----------------------------------|--------------|
| `ZVA`       | R&S ZVA / ZNB / ZNA               | VNA          |
| `FocusCCMT` | Focus Microwaves CCMT tuner       | Tuner        |
| `N6705C`    | Keysight N6705C power analyzer    | PowerSupply  |
| `E36232A`   | Keysight E36232A dual supply      | PowerSupply  |
| `K34400A`   | Keysight 34400-series DMM         | DMM          |
| `NRP67T`    | R&S NRP67T power sensor           | PowerMeter   |
| `HP437B`    | HP 437B power meter               | PowerMeter   |

---

## Bench YAML format

All instruments use VISA resource strings. There is no `transport`, `host`, or
`port` field — use `resource` only.

```yaml
name: My Lab Bench

instruments:
  vna:
    driver: ZVA
    resource: "TCPIP0::192.168.1.10::inst0::INSTR"   # LAN (VXI-11)
    timeout_s: 10.0

  source_tuner:
    driver: FocusCCMT
    resource: "TCPIP0::10.0.0.2::23::SOCKET"          # LAN raw socket

  drain_supply:
    driver: N6705C
    resource: "TCPIP0::192.168.1.30::5025::SOCKET"
    channel: 1              # multi-channel: each channel is a separate entry

  gate_supply:
    driver: N6705C
    resource: "TCPIP0::192.168.1.30::5025::SOCKET"    # same host, different channel
    channel: 2

  dmm:
    driver: K34400A
    resource: "GPIB1::22::INSTR"                      # GPIB (use board index, e.g. GPIB1)

  output_meter:
    driver: NRP67T
    resource: "USB0::0x0AAD::0x0158::101117::INSTR"   # USB-TMC

timing:
  seconds_per_point: 2.0    # used by preflight to estimate run duration
```

**Resource string formats:**
- LAN/VXI-11: `TCPIP0::<ip>::inst0::INSTR`
- LAN raw socket: `TCPIP0::<ip>::<port>::SOCKET`
- GPIB: `GPIB1::<address>::INSTR` (use the board index shown by `pyvisa.ResourceManager().list_resources()`)
- USB-TMC: `USB0::<vid>::<pid>::<serial>::INSTR`

Instrument names in the YAML must match parameter names in `run()` / `shutdown()`.

---

## CLI reference and data rules

- For any CLI question, read `../vector_loadpull_v2/CLI.md` first. Don't read
  the app source unless CLI.md doesn't answer it.
- Never read, open, grep, or plot measurement data or run output (`*.nc`,
  `wal.jsonl`, cal JSON/CSV/MAT, plots/images, run logs). Work from manifests
  and structure descriptions only. Never commit data to git.

---

## Running a test

**Mock run** (no hardware — works from WSL or Windows):
```bash
loadpull run tests/my_test.py --bench benches/my_bench.yaml --mock
```

**Real hardware** — must be run from **Windows Python**, not WSL, because USB
and GPIB instruments require the Windows VISA runtime (`visa32.dll`). LAN-only
benches work from either.

```powershell
# Real hardware — preflight prints report and asks to confirm
python -m loadpull run tests/my_test.py --bench benches/my_bench.yaml

# Skip confirmation prompt
python -m loadpull run tests/my_test.py --bench benches/my_bench.yaml --force
```

Output is written to `runs/<timestamp>_<test_name>/data.nc`.

**Updating loadpull** after source changes (from the project folder):
```bash
pip install -e ../vector_loadpull_v2      # WSL venv
python -m pip install -e ..\vector_loadpull_v2  # Windows
```

---

## Shutdown contract

`shutdown()` is guaranteed to run even if `run()` raises an exception.
It should always:
- Turn off RF outputs
- Ramp down voltages to zero
- Disable supply outputs

Order matters for biased devices (e.g. HEMTs): pinch off gate before
removing drain, not the other way around.

---

## Common patterns

### HEMT bias-up sequence
```python
gate.set_voltage(GATE_PINCHOFF)
gate.set_output(True)
drain.set_voltage(DRAIN_VOLTAGE)
drain.set_output(True)
gate.set_voltage(GATE_BIAS)
```

### HEMT safe shutdown
```python
vna.set_rf_output(False)
gate.set_voltage(GATE_PINCHOFF)
time.sleep(0.1)
drain.set_voltage(0.0)
time.sleep(0.1)
drain.set_output(False)
gate.set_output(False)
```

### Tuner sweep with cal
```python
from loadpull.instruments.tuner.interface import TunerPosition

cal = ctx.cal.load("load_tuner_cal")
for gamma in target_gammas:
    pos = cal.to_motor_position(gamma, freq_hz=freq)
    tuner.move_to(pos)
```
