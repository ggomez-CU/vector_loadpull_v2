"""
Tests for ResultWriter (WAL) and NetCDF consolidation.
"""

import json
from pathlib import Path

import numpy as np
import pytest

from loadpull.core.results import (
    ResultWriter,
    consolidate_wal,
    write_manifest,
    complete_manifest,
)


# ── ResultWriter ──────────────────────────────────────────────────────────────

def test_writer_creates_wal_file(tmp_path):
    writer = ResultWriter(tmp_path)
    writer.write("sparams", {"freq_hz": 5e9, "S11_real": -0.1})
    writer.close()
    assert (tmp_path / "wal.jsonl").exists()


def test_writer_appends_valid_json_lines(tmp_path):
    writer = ResultWriter(tmp_path)
    writer.write("sparams", {"freq_hz": 1e9, "S11_real": -0.1})
    writer.write("sparams", {"freq_hz": 2e9, "S11_real": -0.2})
    writer.close()

    lines = (tmp_path / "wal.jsonl").read_text().strip().splitlines()
    assert len(lines) == 2
    row = json.loads(lines[0])
    assert row["group"] == "sparams"
    assert row["freq_hz"] == pytest.approx(1e9)


def test_writer_splits_complex_values(tmp_path):
    writer = ResultWriter(tmp_path)
    writer.write("sparams", {"S11": -0.1 + 0.05j})
    writer.close()

    lines = (tmp_path / "wal.jsonl").read_text().strip().splitlines()
    row   = json.loads(lines[0])
    assert "S11_real" in row
    assert "S11_imag" in row
    assert row["S11_real"] == pytest.approx(-0.1)
    assert row["S11_imag"] == pytest.approx(0.05)
    assert "S11" not in row


def test_writer_splits_numpy_complex(tmp_path):
    writer = ResultWriter(tmp_path)
    val    = np.complex128(-0.1 + 0.05j)
    writer.write("sparams", {"S11": val})
    writer.close()

    row = json.loads((tmp_path / "wal.jsonl").read_text().strip())
    assert row["S11_real"] == pytest.approx(-0.1)
    assert row["S11_imag"] == pytest.approx(0.05)


def test_writer_converts_numpy_float(tmp_path):
    writer = ResultWriter(tmp_path)
    writer.write("dc", {"V": np.float64(3.3)})
    writer.close()

    row = json.loads((tmp_path / "wal.jsonl").read_text().strip())
    assert isinstance(row["V"], float)
    assert row["V"] == pytest.approx(3.3)


def test_writer_converts_numpy_int(tmp_path):
    writer = ResultWriter(tmp_path)
    writer.write("pos", {"x": np.int32(1000)})
    writer.close()

    row = json.loads((tmp_path / "wal.jsonl").read_text().strip())
    assert isinstance(row["x"], int)
    assert row["x"] == 1000


def test_writer_point_count(tmp_path):
    writer = ResultWriter(tmp_path)
    for i in range(5):
        writer.write("test", {"i": i})
    writer.close()
    assert writer.point_count == 5


def test_writer_multiple_groups(tmp_path):
    writer = ResultWriter(tmp_path)
    writer.write("sparams", {"S11_real": -0.1})
    writer.write("dc_bias", {"V_drain": 3.0})
    writer.write("sparams", {"S11_real": -0.2})
    writer.close()

    lines = (tmp_path / "wal.jsonl").read_text().strip().splitlines()
    groups = [json.loads(l)["group"] for l in lines]
    assert groups == ["sparams", "dc_bias", "sparams"]


# ── consolidate_wal ───────────────────────────────────────────────────────────

def test_consolidate_creates_netcdf(tmp_path):
    writer = ResultWriter(tmp_path)
    for freq in np.linspace(1e9, 6e9, 5):
        writer.write("sparams", {"freq_hz": freq, "S11_real": -0.1, "S11_imag": 0.05})
    writer.close()

    count = consolidate_wal(tmp_path)
    assert count == 5
    assert (tmp_path / "data.nc").exists()


def test_consolidate_returns_correct_count(tmp_path):
    writer = ResultWriter(tmp_path)
    for i in range(11):
        writer.write("test", {"i": float(i)})
    writer.close()

    count = consolidate_wal(tmp_path)
    assert count == 11


def test_consolidate_no_wal_returns_zero(tmp_path):
    count = consolidate_wal(tmp_path)
    assert count == 0


def test_consolidate_handles_truncated_last_line(tmp_path):
    wal = tmp_path / "wal.jsonl"
    wal.write_text(
        '{"group": "test", "x": 1.0}\n'
        '{"group": "test", "x": 2.0}\n'
        '{"group": "test", "x": 3'   # truncated — power loss simulation
    )
    count = consolidate_wal(tmp_path)
    assert count == 2   # truncated line skipped


def test_consolidate_netcdf_readable(tmp_path):
    import xarray as xr

    writer = ResultWriter(tmp_path)
    for i in range(3):
        writer.write("sparams", {"freq_hz": float(i * 1e9), "S21_real": float(i * 0.1)})
    writer.close()

    consolidate_wal(tmp_path)
    ds = xr.open_dataset(tmp_path / "data.nc")
    assert "sparams/freq_hz" in ds or any("freq_hz" in v for v in ds.data_vars)
    ds.close()


# ── Manifest ──────────────────────────────────────────────────────────────────

def test_write_manifest_creates_file(tmp_path):
    write_manifest(
        run_dir    = tmp_path,
        test_name  = "My Test",
        bench_name = "Lab A",
        test_file  = "tests/my_test.py",
        bench_file = "benches/lab_a.yaml",
    )
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["test_name"]  == "My Test"
    assert manifest["bench_name"] == "Lab A"
    assert manifest["status"]     == "running"
    assert manifest["completed_at"] is None


def test_write_manifest_copies_test_source(tmp_path):
    test_file = tmp_path / "src_dir" / "my_test.py"
    test_file.parent.mkdir()
    test_file.write_text("METADATA = {'name': 'My Test'}\n")

    run_dir = tmp_path / "run_dir"
    run_dir.mkdir()

    write_manifest(
        run_dir    = run_dir,
        test_name  = "My Test",
        bench_name = "Lab A",
        test_file  = str(test_file),
        bench_file = "benches/lab_a.yaml",
    )

    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert manifest["test_source"] == "test_source.py"
    assert (run_dir / "test_source.py").read_text() == test_file.read_text()


def test_write_manifest_handles_missing_test_file(tmp_path):
    write_manifest(
        run_dir    = tmp_path,
        test_name  = "My Test",
        bench_name = "Lab A",
        test_file  = "tests/my_test.py",
        bench_file = "benches/lab_a.yaml",
    )
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["test_source"] is None
    assert not (tmp_path / "test_source.py").exists()


def test_write_manifest_test_source_immutable_after_edit(tmp_path):
    test_file = tmp_path / "my_test.py"
    test_file.write_text("VERSION = 1\n")

    run_dir = tmp_path / "run_dir"
    run_dir.mkdir()

    write_manifest(
        run_dir    = run_dir,
        test_name  = "My Test",
        bench_name = "Lab A",
        test_file  = str(test_file),
        bench_file = "benches/lab_a.yaml",
    )

    test_file.write_text("VERSION = 2\n")

    snapshot = (run_dir / "test_source.py").read_text()
    assert "VERSION = 1" in snapshot
    assert "VERSION = 2" not in snapshot


def test_complete_manifest_updates_status(tmp_path):
    write_manifest(
        run_dir    = tmp_path,
        test_name  = "My Test",
        bench_name = "Lab A",
        test_file  = "tests/my_test.py",
        bench_file = "benches/lab_a.yaml",
    )
    complete_manifest(tmp_path, point_count=42)

    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["status"]       == "complete"
    assert manifest["point_count"]  == 42
    assert manifest["completed_at"] is not None
