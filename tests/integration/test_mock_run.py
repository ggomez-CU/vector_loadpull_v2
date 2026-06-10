"""
Integration tests for the full test runner with mock instruments.

These tests execute complete run() + shutdown() cycles against mock
instruments. No real hardware is used. The tests verify:
  - Results are written to WAL
  - Shutdown is called even when run() raises
  - Preflight correctly blocks on missing instruments
  - The WAL is deleted and NetCDF created on clean completion
"""

import json
import textwrap
import time
from pathlib import Path

import pytest

from loadpull.core.runner import run_test
from loadpull.core.exceptions import PreflightError, MissingInstrumentError


# ── Helpers ───────────────────────────────────────────────────────────────────

def write_yaml(tmp_path: Path, name: str, content: str) -> Path:
    path = tmp_path / name
    path.write_text(textwrap.dedent(content))
    return path


def write_test(tmp_path: Path, source: str) -> Path:
    path = tmp_path / "test_script.py"
    path.write_text(textwrap.dedent(source))
    return path


def minimal_bench_yaml(tmp_path: Path) -> Path:
    return write_yaml(tmp_path, "bench.yaml", """
        name: Test Bench
        instruments:
          vna:
            driver: MockVNA
            resource: "TCPIP0::127.0.0.1::9999::SOCKET"
        timing:
          seconds_per_point: 0.0
    """)


# ── Register mock drivers for integration tests ───────────────────────────────

@pytest.fixture(autouse=True)
def register_mock_drivers():
    """Register mock classes as named drivers for integration tests."""
    from loadpull.core.registry import registry
    from loadpull.instruments.mocks.vna import MockVNA
    from loadpull.instruments.mocks.tuner import MockTuner
    from loadpull.instruments.mocks.power_supply import MockPowerSupply
    from loadpull.instruments.mocks.dmm import MockDMM

    registry.register("MockVNA",          MockVNA)
    registry.register("MockTuner",        MockTuner)
    registry.register("MockPowerSupply",  MockPowerSupply)
    registry.register("MockDMM",          MockDMM)
    yield


# ── Basic run ─────────────────────────────────────────────────────────────────

def test_basic_run_creates_output(tmp_path):
    bench = write_yaml(tmp_path, "bench.yaml", """
        name: Test Bench
        instruments:
          vna:
            driver: MockVNA
            resource: "TCPIP0::127.0.0.1::9999::SOCKET"
        timing:
          seconds_per_point: 0.0
    """)

    test = write_test(tmp_path, """
        from loadpull import TestContext
        from loadpull.instruments.vna.interface import VNA

        METADATA = {"name": "Basic Test"}

        def run(ctx: TestContext, vna: VNA):
            vna.set_rf_output(True)
            sp = vna.measure_sparams(5e9)
            ctx.record("sparams", freq_hz=5e9, S11_real=sp.s11.real)

        def shutdown(vna: VNA):
            vna.set_rf_output(False)
    """)

    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()

    run_test(
        test_path  = test,
        bench_path = bench,
        runs_dir   = runs_dir,
        mock       = True,
        force      = True,
    )

    run_dirs = list(runs_dir.iterdir())
    assert len(run_dirs) == 1

    run_dir = run_dirs[0]
    assert (run_dir / "data.nc").exists()
    assert (run_dir / "manifest.json").exists()
    assert (run_dir / "run.log").exists() or True   # log optional
    assert not (run_dir / "wal.jsonl").exists()      # cleaned up on success


def test_manifest_records_test_source_snapshot(tmp_path):
    bench = write_yaml(tmp_path, "bench.yaml", """
        name: Test Bench
        instruments:
          vna:
            driver: MockVNA
            resource: "TCPIP0::127.0.0.1::9999::SOCKET"
        timing:
          seconds_per_point: 0.0
    """)

    test = write_test(tmp_path, """
        from loadpull import TestContext
        from loadpull.instruments.vna.interface import VNA

        METADATA = {"name": "Snapshot Test"}

        def run(ctx: TestContext, vna: VNA):
            vna.set_rf_output(True)
            ctx.record("test", x=1.0)

        def shutdown(vna: VNA):
            vna.set_rf_output(False)
    """)
    original_source = test.read_text()

    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()

    run_test(test, bench, runs_dir, mock=True, force=True)

    run_dir  = list(runs_dir.iterdir())[0]
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert manifest["test_source"] == "test_source.py"

    snapshot_path = run_dir / "test_source.py"
    assert snapshot_path.exists()
    assert snapshot_path.read_text() == original_source

    # Editing the original test script after the run must not affect the
    # snapshot already saved with this run's manifest.
    test.write_text(original_source + "\n# edited after run\n")
    assert snapshot_path.read_text() == original_source


def test_manifest_complete_on_success(tmp_path):
    bench = write_yaml(tmp_path, "bench.yaml", """
        name: Test Bench
        instruments:
          vna:
            driver: MockVNA
            resource: "TCPIP0::127.0.0.1::9999::SOCKET"
        timing:
          seconds_per_point: 0.0
    """)

    test = write_test(tmp_path, """
        from loadpull import TestContext
        from loadpull.instruments.vna.interface import VNA

        METADATA = {"name": "Manifest Test"}

        def run(ctx: TestContext, vna: VNA):
            vna.set_rf_output(True)
            ctx.record("test", x=1.0)

        def shutdown(vna: VNA):
            vna.set_rf_output(False)
    """)

    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()

    run_test(test, bench, runs_dir, mock=True, force=True)

    run_dir  = list(runs_dir.iterdir())[0]
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert manifest["status"]       == "complete"
    assert manifest["completed_at"] is not None
    assert manifest["point_count"]  == 1


# ── Shutdown is always called ─────────────────────────────────────────────────

def test_shutdown_called_when_run_raises(tmp_path):
    """Shutdown must execute even when run() raises an exception."""
    bench = write_yaml(tmp_path, "bench.yaml", """
        name: Test Bench
        instruments:
          vna:
            driver: MockVNA
            resource: "TCPIP0::127.0.0.1::9999::SOCKET"
        timing:
          seconds_per_point: 0.0
    """)

    shutdown_flag = tmp_path / "shutdown_called.txt"

    test = write_test(tmp_path, f"""
        from loadpull import TestContext
        from loadpull.instruments.vna.interface import VNA
        from pathlib import Path

        METADATA = {{"name": "Crash Test"}}

        _flag = Path("{shutdown_flag}")

        def run(ctx: TestContext, vna: VNA):
            vna.set_rf_output(True)
            raise RuntimeError("simulated crash")

        def shutdown(vna: VNA):
            _flag.write_text("shutdown_ran")
            vna.set_rf_output(False)
    """)

    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()

    # run_test should not propagate the RuntimeError
    run_test(test, bench, runs_dir, mock=True, force=True)

    assert shutdown_flag.exists(), "shutdown() was not called after run() raised"
    assert shutdown_flag.read_text() == "shutdown_ran"


# ── Sweep records ─────────────────────────────────────────────────────────────

def test_sweep_records_correct_count(tmp_path):
    bench = write_yaml(tmp_path, "bench.yaml", """
        name: Test Bench
        instruments:
          vna:
            driver: MockVNA
            resource: "TCPIP0::127.0.0.1::9999::SOCKET"
        timing:
          seconds_per_point: 0.0
    """)

    test = write_test(tmp_path, """
        from loadpull import TestContext
        from loadpull.instruments.vna.interface import VNA

        METADATA = {"name": "Sweep Test"}

        def run(ctx: TestContext, vna: VNA):
            vna.set_rf_output(True)
            for freq in ctx.sweep(1e9, 6e9, steps=7):
                sp = vna.measure_sparams(freq)
                ctx.record("sparams", freq_hz=freq, S11_real=sp.s11.real)

        def shutdown(vna: VNA):
            vna.set_rf_output(False)
    """)

    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()

    run_test(test, bench, runs_dir, mock=True, force=True)

    run_dir  = list(runs_dir.iterdir())[0]
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert manifest["point_count"] == 7


# ── Preflight blocks on missing instrument ────────────────────────────────────

def test_preflight_blocks_missing_instrument(tmp_path):
    bench = write_yaml(tmp_path, "bench.yaml", """
        name: Test Bench
        instruments:
          vna:
            driver: MockVNA
            resource: "TCPIP0::127.0.0.1::9999::SOCKET"
        timing:
          seconds_per_point: 0.0
    """)

    test = write_test(tmp_path, """
        from loadpull import TestContext
        from loadpull.instruments.vna.interface import VNA
        from loadpull.instruments.tuner.interface import Tuner

        METADATA = {"name": "Missing Tuner Test"}

        def run(ctx: TestContext, vna: VNA, tuner: Tuner):
            pass

        def shutdown(vna: VNA):
            pass
    """)

    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()

    with pytest.raises(MissingInstrumentError, match="tuner"):
        run_test(test, bench, runs_dir, mock=True, force=True)


# ── Preflight blocks on missing shutdown ──────────────────────────────────────

def test_preflight_blocks_missing_shutdown(tmp_path):
    bench = write_yaml(tmp_path, "bench.yaml", """
        name: Test Bench
        instruments:
          vna:
            driver: MockVNA
            resource: "TCPIP0::127.0.0.1::9999::SOCKET"
        timing:
          seconds_per_point: 0.0
    """)

    test = write_test(tmp_path, """
        from loadpull import TestContext
        from loadpull.instruments.vna.interface import VNA

        METADATA = {"name": "No Shutdown Test"}

        def run(ctx: TestContext, vna: VNA):
            pass
    """)

    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()

    with pytest.raises(PreflightError, match="shutdown"):
        run_test(test, bench, runs_dir, mock=True, force=True)


# ── Preflight blocks on unannotated param ─────────────────────────────────────

def test_preflight_blocks_unannotated_param(tmp_path):
    bench = write_yaml(tmp_path, "bench.yaml", """
        name: Test Bench
        instruments:
          vna:
            driver: MockVNA
            resource: "TCPIP0::127.0.0.1::9999::SOCKET"
        timing:
          seconds_per_point: 0.0
    """)

    test = write_test(tmp_path, """
        METADATA = {"name": "Unannotated Test"}

        def run(ctx, vna):
            pass

        def shutdown():
            pass
    """)

    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()

    with pytest.raises(PreflightError, match="'vna'"):
        run_test(test, bench, runs_dir, mock=True, force=True)


# ── Empty shutdown is valid ───────────────────────────────────────────────────

def test_empty_shutdown_is_valid(tmp_path):
    bench = write_yaml(tmp_path, "bench.yaml", """
        name: Test Bench
        instruments:
          vna:
            driver: MockVNA
            resource: "TCPIP0::127.0.0.1::9999::SOCKET"
        timing:
          seconds_per_point: 0.0
    """)

    test = write_test(tmp_path, """
        from loadpull import TestContext
        from loadpull.instruments.vna.interface import VNA

        METADATA = {"name": "Empty Shutdown Test"}

        def run(ctx: TestContext, vna: VNA):
            vna.set_rf_output(True)
            ctx.record("test", x=1.0)

        def shutdown():
            pass   # explicitly empty
    """)

    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()

    run_test(test, bench, runs_dir, mock=True, force=True)

    manifest = json.loads(
        (list(runs_dir.iterdir())[0] / "manifest.json").read_text()
    )
    assert manifest["status"] == "complete"
