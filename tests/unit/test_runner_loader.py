"""
Tests for the test script loader and preflight validation logic.

Uses tmp_path to write temporary test scripts to disk — no real
instruments are ever used.
"""

import textwrap
from pathlib import Path

import pytest

from loadpull.core.runner import (
    load_test,
    check_annotations,
    get_required_instruments,
    get_instrument_params,
)
from loadpull.core.exceptions import PreflightError, ConfigurationError
from loadpull.instruments.vna.interface import VNA
from loadpull.instruments.tuner.interface import Tuner
from loadpull.instruments.power_supply.interface import PowerSupply


# ── Helpers ───────────────────────────────────────────────────────────────────

def write_test(tmp_path: Path, source: str) -> Path:
    """Write a test script to a temp file and return its path."""
    path = tmp_path / "test_script.py"
    path.write_text(textwrap.dedent(source))
    return path


# ── load_test ─────────────────────────────────────────────────────────────────

def test_load_test_valid(tmp_path):
    path = write_test(tmp_path, """
        def run(ctx):
            pass
        def shutdown():
            pass
    """)
    module = load_test(path)
    assert hasattr(module, "run")
    assert hasattr(module, "shutdown")


def test_load_test_missing_run_raises(tmp_path):
    path = write_test(tmp_path, """
        def shutdown():
            pass
    """)
    with pytest.raises(PreflightError, match="missing required function 'run'"):
        load_test(path)


def test_load_test_missing_shutdown_raises(tmp_path):
    path = write_test(tmp_path, """
        def run(ctx):
            pass
    """)
    with pytest.raises(PreflightError, match="missing required function 'shutdown'"):
        load_test(path)


def test_load_test_missing_file_raises(tmp_path):
    with pytest.raises(ConfigurationError, match="not found"):
        load_test(tmp_path / "nonexistent.py")


def test_load_test_returns_module_with_metadata(tmp_path):
    path = write_test(tmp_path, """
        METADATA = {"name": "My Test"}
        def run(ctx):
            pass
        def shutdown():
            pass
    """)
    module = load_test(path)
    assert module.METADATA["name"] == "My Test"


# ── check_annotations ─────────────────────────────────────────────────────────

def test_check_annotations_passes_when_all_annotated(tmp_path):
    path = write_test(tmp_path, """
        from loadpull.instruments.vna.interface import VNA
        from loadpull.instruments.power_supply.interface import PowerSupply
        from loadpull import TestContext

        def run(ctx: TestContext, vna: VNA, supply: PowerSupply):
            pass

        def shutdown(vna: VNA, supply: PowerSupply):
            pass
    """)
    module = load_test(path)
    check_annotations(module)   # should not raise


def test_check_annotations_ctx_not_required_to_be_annotated(tmp_path):
    path = write_test(tmp_path, """
        from loadpull.instruments.vna.interface import VNA

        def run(ctx, vna: VNA):
            pass

        def shutdown(vna: VNA):
            pass
    """)
    module = load_test(path)
    check_annotations(module)   # ctx is exempt


def test_check_annotations_unannotated_instrument_raises(tmp_path):
    path = write_test(tmp_path, """
        from loadpull.instruments.vna.interface import VNA

        def run(ctx, vna: VNA, mystery):
            pass

        def shutdown(vna: VNA):
            pass
    """)
    module = load_test(path)
    with pytest.raises(PreflightError, match="'mystery'"):
        check_annotations(module)


def test_check_annotations_unannotated_shutdown_param_raises(tmp_path):
    path = write_test(tmp_path, """
        from loadpull.instruments.vna.interface import VNA

        def run(ctx, vna: VNA):
            pass

        def shutdown(vna: VNA, mystery):
            pass
    """)
    module = load_test(path)
    with pytest.raises(PreflightError, match="shutdown"):
        check_annotations(module)


# ── get_required_instruments ──────────────────────────────────────────────────

def test_get_required_instruments_union_of_run_and_shutdown(tmp_path):
    path = write_test(tmp_path, """
        from loadpull.instruments.vna.interface import VNA
        from loadpull.instruments.tuner.interface import Tuner
        from loadpull.instruments.power_supply.interface import PowerSupply

        def run(ctx, vna: VNA, tuner: Tuner, supply: PowerSupply):
            pass

        def shutdown(vna: VNA, supply: PowerSupply):
            # tuner not in shutdown — only 2 instruments needed here
            pass
    """)
    module = load_test(path)
    required = get_required_instruments(module)
    assert set(required.keys()) == {"vna", "tuner", "supply"}
    assert required["vna"] is VNA
    assert required["tuner"] is Tuner
    assert required["supply"] is PowerSupply


def test_get_required_instruments_empty_shutdown(tmp_path):
    path = write_test(tmp_path, """
        from loadpull.instruments.vna.interface import VNA

        def run(ctx, vna: VNA):
            pass

        def shutdown():
            pass
    """)
    module = load_test(path)
    required = get_required_instruments(module)
    assert set(required.keys()) == {"vna"}


def test_get_required_instruments_no_instruments(tmp_path):
    path = write_test(tmp_path, """
        def run(ctx):
            pass
        def shutdown():
            pass
    """)
    module = load_test(path)
    required = get_required_instruments(module)
    assert required == {}


def test_get_instrument_params_excludes_ctx_and_return():
    from loadpull.instruments.vna.interface import VNA
    from loadpull import TestContext

    def run(ctx: TestContext, vna: VNA) -> None:
        pass

    params = get_instrument_params(run)
    assert "ctx" not in params
    assert "return" not in params
    assert "vna" in params
    assert params["vna"] is VNA


# ── _validate_against_bench ───────────────────────────────────────────────────

def test_validate_against_bench_passes_when_all_present(tmp_path):
    from loadpull.core.runner import _validate_against_bench
    from loadpull.config.schema import BenchConfig, InstrumentConfig

    required = {"vna": VNA}
    bench = BenchConfig(
        name="Test Bench",
        instruments={
            "vna": InstrumentConfig(
                driver="ZVA",
                resource="TCPIP0::192.168.1.1::5025::SOCKET",
            )
        }
    )

    # Register ZVA as a VNA driver for this test
    from loadpull.core.registry import registry
    registry.register("ZVA", type("ZVA", (VNA,), {
        "connect": lambda s: None,
        "disconnect": lambda s: None,
        "identify": lambda s: "",
        "reset": lambda s: None,
        "clear": lambda s: None,
        "check_errors": lambda s: [],
        "set_power": lambda s, v: None,
        "set_rf_output": lambda s, v: None,
        "set_if_bandwidth": lambda s, v: None,
        "measure_sparams_sweep": lambda s, *a: None,
        "measure_waves_sweep": lambda s, *a: None,
        "measure_sparams": lambda s, f: None,
        "measure_waves": lambda s, f: None,
    }))

    _validate_against_bench(required, bench)   # should not raise


def test_validate_against_bench_missing_instrument_raises():
    from loadpull.core.runner import _validate_against_bench
    from loadpull.config.schema import BenchConfig, InstrumentConfig
    from loadpull.core.exceptions import MissingInstrumentError

    required = {"vna": VNA, "tuner": Tuner}
    bench = BenchConfig(
        name="Test Bench",
        instruments={
            "vna": InstrumentConfig(
                driver="ZVA",
                resource="TCPIP0::192.168.1.1::5025::SOCKET",
            )
        }
    )

    with pytest.raises(MissingInstrumentError, match="tuner"):
        _validate_against_bench(required, bench)
