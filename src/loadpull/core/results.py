"""
Results layer.

WAL (Write-Ahead Log): every ctx.record() call appends one JSON line
to wal.jsonl. This is the crash-safe source of truth.

NetCDF consolidation: a background thread periodically reads the WAL
and rebuilds data.nc. On clean exit a final consolidation runs and
wal.jsonl is deleted.

Manifest: manifest.json records run metadata. Presence of wal.jsonl
with a manifest missing completed_at indicates an incomplete run.
"""

from __future__ import annotations

import json
import shutil
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import xarray as xr


# ── Manifest ──────────────────────────────────────────────────────────────────

def write_manifest(
    run_dir:     Path,
    test_name:   str,
    bench_name:  str,
    test_file:   str,
    bench_file:  str,
    dut_input_attenuator_db:  float = 0.0,
    dut_output_attenuator_db: float = 0.0,
) -> None:
    # Snapshot the test script as it existed at run time, so later edits to
    # the source file don't change what this run is understood to have run.
    test_source = None
    test_path   = Path(test_file)
    if test_path.is_file():
        test_source = "test_source.py"
        shutil.copy2(test_path, run_dir / test_source)

    manifest = {
        "test_name":   test_name,
        "bench_name":  bench_name,
        "test_file":   test_file,
        "bench_file":  bench_file,
        "test_source": test_source,
        "started_at":  datetime.now(timezone.utc).isoformat(),
        "completed_at": None,
        "status":      "running",
        "point_count": 0,
        "dut_input_attenuator_db":  dut_input_attenuator_db,
        "dut_output_attenuator_db": dut_output_attenuator_db,
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))


def complete_manifest(run_dir: Path, point_count: int) -> None:
    path = run_dir / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["completed_at"] = datetime.now(timezone.utc).isoformat()
    manifest["status"]       = "complete"
    manifest["point_count"]  = point_count
    path.write_text(json.dumps(manifest, indent=2))


# ── WAL writer ────────────────────────────────────────────────────────────────

class ResultWriter:
    """
    Appends measurement records to wal.jsonl.

    Each record is one JSON object per line:
        {"group": "sparams", "freq_hz": 5e9, "S11_real": -0.1, "S11_imag": 0.05, ...}

    Complex values are automatically split into _real and _imag fields.
    """

    def __init__(self, run_dir: Path):
        self._path        = run_dir / "wal.jsonl"
        self._point_count = 0
        self._lock        = threading.Lock()
        self._fh          = self._path.open("a", buffering=1)  # line-buffered

    def write_reset(self) -> None:
        """Write a plot-reset sentinel to the WAL.

        The Dash backend discards all records before the most recent sentinel,
        so the live plots show only data collected after the reset.
        Sentinels are stripped from the NetCDF output.
        """
        with self._lock:
            self._fh.write(json.dumps({"__plot_reset__": True}) + "\n")

    def write(self, group: str, data: dict) -> None:
        row = {"group": group}
        for key, value in data.items():
            if isinstance(value, complex):
                row[f"{key}_real"] = value.real
                row[f"{key}_imag"] = value.imag
            elif isinstance(value, np.complexfloating):
                row[f"{key}_real"] = float(value.real)
                row[f"{key}_imag"] = float(value.imag)
            elif isinstance(value, np.floating):
                row[key] = float(value)
            elif isinstance(value, np.integer):
                row[key] = int(value)
            else:
                row[key] = value

        with self._lock:
            self._fh.write(json.dumps(row) + "\n")
            self._point_count += 1

    def close(self) -> None:
        with self._lock:
            self._fh.flush()
            self._fh.close()

    @property
    def point_count(self) -> int:
        return self._point_count


# ── NetCDF consolidation ──────────────────────────────────────────────────────

def consolidate_wal(run_dir: Path) -> int:
    """Read wal.jsonl and write data.nc. Returns number of records written."""
    wal_path = run_dir / "wal.jsonl"
    nc_path  = run_dir / "data.nc"

    if not wal_path.exists():
        return 0

    records: list[dict] = []
    with wal_path.open() as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                # Truncated last line from power loss — skip it
                continue

    if not records:
        return 0

    # Strip plot-reset sentinels — they are only used by the live GUI
    records = [r for r in records if "__plot_reset__" not in r]

    # Group records by measurement group
    groups: dict[str, list[dict]] = {}
    for rec in records:
        g = rec.get("group", "default")
        groups.setdefault(g, []).append({k: v for k, v in rec.items() if k != "group"})

    # Build one xarray Dataset per group, merge into a single Dataset
    datasets = {}
    for group, rows in groups.items():
        keys = {k for row in rows for k in row}
        data_vars = {}
        for key in keys:
            values = [row.get(key, float("nan")) for row in rows]
            data_vars[f"{group}__{key}"] = xr.Variable(f"{group}__index", values)
        datasets[group] = xr.Dataset(data_vars)

    combined = xr.merge(list(datasets.values()))
    combined.to_netcdf(nc_path)
    return len(records)


# ── Background consolidation thread ──────────────────────────────────────────

class ConsolidationThread(threading.Thread):
    """
    Periodically consolidates wal.jsonl → data.nc in the background.

    Runs every interval_s seconds while the test is running.
    Stopped by calling stop(), which triggers a final consolidation.
    """

    def __init__(self, run_dir: Path, interval_s: float = 60.0):
        super().__init__(daemon=True, name="wal-consolidator")
        self._run_dir    = run_dir
        self._interval   = interval_s
        self._stop_event = threading.Event()

    def run(self) -> None:
        while not self._stop_event.wait(timeout=self._interval):
            try:
                consolidate_wal(self._run_dir)
            except Exception:
                pass  # never crash the background thread

    def stop(self) -> None:
        self._stop_event.set()
        self.join(timeout=10.0)
