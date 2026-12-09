# loadpull CLI reference

Single source of truth for the command line. If a command or flag changes in
`src/loadpull/cli.py`, update this file in the same commit
(`tests/unit/test_cli_doc.py` fails if a command or option is missing here).

`loadpull <cmd>` and `python -m loadpull <cmd>` are equivalent.
Use `loadpull <cmd> --help` for the built-in help text.

---

## Setup

### Activate the Windows venv (do this first, from anywhere)
```
C:\Users\grgo8200\Documents\GitHub\vector_loadpull_v2\.venv-win\Scripts\activate
```

### Install / reinstall the package
```
cd C:\Users\grgo8200\Documents\GitHub\vector_loadpull_v2
pip install -e .
```
Needed once, or when `pyproject.toml` changes. Source edits are picked up
automatically (editable install). Project folders use the same venv.

### Real hardware vs mock
- Real hardware (USB/GPIB): run from **Windows Python** (needs the Windows VISA runtime).
- `--mock`: no hardware, runs anywhere.

---

## loadpull init

Scaffold a new project folder (`benches/`, `tests/`, `calfiles/`, `runs/`,
`loadpull.yaml`, example bench + test).

```
loadpull init <project_name>
```

| Argument / flag | Meaning |
|---|---|
| `NAME` | Folder to create. Fails if it already exists. |

Example:
```
loadpull init hemt_project
cd hemt_project
loadpull run tests/example_test.py --mock
```

---

## loadpull run

Run a test script against a bench: preflight report → confirm → run →
guaranteed `shutdown()` → write results.

```
loadpull run <test.py> [--bench <bench.yaml>] [options]
```

| Argument / flag | Meaning |
|---|---|
| `TEST_FILE` | Path to the test script (`.py`). |
| `--bench`, `-b` | Bench YAML. Required unless `--mock`. |
| `--mock` | Use mock instruments, no hardware. |
| `--force`, `-f` | Skip the "Proceed? [y/n]" preflight prompt. |
| `--runs-dir` | Output directory for runs (default `runs`). |
| `--gui` | Open the live plot in a browser. |
| `--verbose`, `-v` | Show server logs (GUI mode). |

Examples:
```
loadpull run tests/thru/thru_test.py --bench benches/lab2to4GHz.yaml
loadpull run tests/thru/thru_test.py --bench benches/lab2to4GHz.yaml --gui
loadpull run tests/thru/thru_test.py --mock --force
```

Output: `runs/<UTC timestamp>_<test name>/` containing `data.nc`,
`manifest.json`, `run.log`, `test_source.py`. While running, records go to
`wal.jsonl` (crash-safe log), which is converted to `data.nc` and deleted at the end.

---

## loadpull archive

Zip the current project folder into `<project>_<timestamp>.zip` next to it.
Run from inside a project folder (one containing `loadpull.yaml`). Unfinished
runs (with `wal.jsonl`) are converted to `data.nc` first.

```
loadpull archive [--clean]
```

| Flag | Meaning |
|---|---|
| `--clean` | After zipping, ask to delete the original project folder. |

---

## Tests and smoke checks (from the framework root)

```
python -m pytest tests/unit tests/integration -q     # no hardware
python -m pytest tests/hardware/ -v                  # REAL hardware — user only
python -m loadpull run tests/visual/smoke_plot.py --mock --gui
```
