"""
Test runner and preflight system.

Responsibilities:
  1. Load a test script via importlib
  2. Validate structure (run, shutdown present; all params annotated)
  3. Preflight: cross-check instruments against bench YAML, dry-run shutdown,
     print report, optionally wait for confirmation
  4. Execute: connect instruments via ExitStack, run test, call shutdown on exit
"""

from __future__ import annotations

import importlib.util
import inspect
import logging
import sys
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType
from typing import get_type_hints

from loadpull.config.bench import load_bench
from loadpull.config.schema import BenchConfig
from loadpull.core.context import TestContext
from loadpull.core.exceptions import (
    AbortRequested,
    ConfigurationError,
    MissingInstrumentError,
    DriverInterfaceMismatchError,
    PreflightError,
)
from loadpull.core.registry import registry
from loadpull.core.results import (
    ResultWriter,
    ConsolidationThread,
    write_manifest,
    complete_manifest,
    consolidate_wal,
)
from loadpull.gui.backend import PlotBackend
from loadpull.instruments.base import Instrument

log = logging.getLogger("loadpull.runner")


# ── Test script loading ───────────────────────────────────────────────────────

def load_test(path: str | Path) -> ModuleType:
    """Load a test script by file path. Returns the module."""
    path = Path(path).resolve()

    if not path.exists():
        raise ConfigurationError(f"Test file not found: {path}")

    spec   = importlib.util.spec_from_file_location("_loadpull_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    if not hasattr(module, "run"):
        raise PreflightError(
            f"{path.name}: missing required function 'run'"
        )

    if not hasattr(module, "shutdown"):
        raise PreflightError(
            f"{path.name}: missing required function 'shutdown' — "
            f"define it explicitly, even if empty:\n\n"
            f"    def shutdown():\n        pass\n"
        )

    return module


def get_instrument_params(fn) -> dict[str, type]:
    """Return {param_name: type} for all non-ctx parameters of fn."""
    hints = get_type_hints(fn)
    return {
        name: typ
        for name, typ in hints.items()
        if name not in ("ctx", "return")
    }


def check_annotations(module: ModuleType) -> None:
    """Block if any instrument parameter in run() or shutdown() is unannotated."""
    for fn_name in ("run", "shutdown"):
        fn  = getattr(module, fn_name)
        sig = inspect.signature(fn)
        for param_name, param in sig.parameters.items():
            if param_name == "ctx":
                continue
            if param.annotation is inspect.Parameter.empty:
                raise PreflightError(
                    f"{fn_name}(): parameter '{param_name}' has no type annotation.\n"
                    f"All instrument parameters must be annotated, e.g.:\n\n"
                    f"    def {fn_name}({param_name}: SomeInstrumentType, ...)"
                )


def get_required_instruments(module: ModuleType) -> dict[str, type]:
    """Union of annotated instrument params from run() and shutdown()."""
    instruments = {}
    instruments.update(get_instrument_params(module.run))
    instruments.update(get_instrument_params(module.shutdown))
    return instruments


# ── Preflight ─────────────────────────────────────────────────────────────────

def _validate_against_bench(
    required: dict[str, type],
    bench: BenchConfig,
) -> None:
    """Block if any required instrument is missing from the bench YAML."""
    for name, interface in required.items():
        if name not in bench.instruments:
            raise MissingInstrumentError(
                f"Test requires instrument '{name}' ({interface.__name__}) "
                f"but it is not declared in bench '{bench.name}'.\n"
                f"Available instruments: {sorted(bench.instruments)}"
            )
        inst_cfg = bench.instruments[name]
        try:
            registry.validate(inst_cfg.driver, interface)
        except DriverInterfaceMismatchError as e:
            raise PreflightError(str(e)) from e


def _build_mock_instruments(
    required: dict[str, type],
    bench: BenchConfig,
) -> dict[str, Instrument]:
    """Instantiate mock instruments for dry-run / preflight."""
    from loadpull.instruments.mocks.vna import MockVNA
    from loadpull.instruments.mocks.tuner import MockTuner
    from loadpull.instruments.mocks.power_supply import MockPowerSupply
    from loadpull.instruments.mocks.dmm import MockDMM
    from loadpull.instruments.mocks.power_meter import MockPowerMeter
    from loadpull.instruments.vna.interface import VNA
    from loadpull.instruments.tuner.interface import Tuner
    from loadpull.instruments.power_supply.interface import PowerSupply
    from loadpull.instruments.dmm.interface import DMM
    from loadpull.instruments.power_meter.interface import PowerMeter

    _mock_map = {
        VNA:          MockVNA,
        Tuner:        MockTuner,
        PowerSupply:  MockPowerSupply,
        DMM:          MockDMM,
        PowerMeter:   MockPowerMeter,
    }

    mocks = {}
    for name, interface in required.items():
        mock_cls = _mock_map.get(interface)
        if mock_cls is None:
            raise PreflightError(
                f"No mock available for interface '{interface.__name__}'. "
                f"Cannot run preflight for instrument '{name}'."
            )
        inst = mock_cls()
        inst.connect()
        mocks[name] = inst

    return mocks


def _dry_run_shutdown(
    module: ModuleType,
    mocks: dict[str, Instrument],
) -> list[str]:
    """Run shutdown() with mock instruments, return recorded call sequence."""
    shutdown_params = get_instrument_params(module.shutdown)
    kwargs = {name: mocks[name] for name in shutdown_params}

    # Clear recorders so we only see shutdown calls
    for inst in kwargs.values():
        inst.recorder.clear()

    module.shutdown(**kwargs)

    # Collect calls across all instruments in order (by timestamp)
    from loadpull.instruments.mocks.base import RecordedCall
    all_calls: list[tuple[str, RecordedCall]] = []
    for inst_name, inst in kwargs.items():
        for call in inst.recorder.all_calls():
            all_calls.append((inst_name, call))

    all_calls.sort(key=lambda x: x[1].timestamp)

    lines = []
    for i, (inst_name, call) in enumerate(all_calls, 1):
        args_str = ", ".join(
            [repr(a) for a in call.args]
            + [f"{k}={repr(v)}" for k, v in call.kwargs.items()]
        )
        lines.append(f"    {i:>2}.  {inst_name}.{call.method}({args_str})")

    return lines


def _estimate_points(module: ModuleType, mocks: dict[str, Instrument], bench: BenchConfig) -> int:
    """Dry-run run() with a counting context to estimate total record() calls."""
    import contextlib
    from unittest.mock import patch, MagicMock
    from loadpull.cal.cal_store import CalStore

    class _CountingWriter:
        def __init__(self):
            self.count = 0
        def write(self, group, data):
            self.count += 1
        def write_reset(self):
            pass

    writer    = _CountingWriter()
    cal_store = CalStore(Path("."))  # dummy path for dry-run
    ctx       = TestContext(writer=writer, cal_store=cal_store, run_dir=Path("."), bench=bench)

    run_params = get_instrument_params(module.run)
    has_ctx    = "ctx" in inspect.signature(module.run).parameters

    kwargs = {name: mocks[name] for name in run_params if name in mocks}
    if has_ctx:
        kwargs["ctx"] = ctx

    # Mock cal load to return a dummy object — avoids CalFileNotFoundError
    # when the script calls ctx.cal.load() before any records are made.
    mock_cal = MagicMock()
    mock_cal.meter_to_dut_plane.return_value = 0.0
    mock_cal.coupling_factor_db.return_value = 0.0

    # Mock Touchstone in the test module if it imports it — avoids
    # FileNotFoundError when the S2P file doesn't exist yet.
    mock_touchstone = MagicMock()
    mock_touchstone.return_value.s21_db.return_value = 0.0
    mock_touchstone.return_value.s11_db.return_value = 0.0
    mock_touchstone.return_value.s_db.return_value   = 0.0

    try:
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch("time.sleep"))
            stack.enter_context(patch.object(cal_store, "load", return_value=mock_cal))
            if hasattr(module, "Touchstone"):
                stack.enter_context(patch.object(module, "Touchstone", mock_touchstone))
            module.run(**kwargs)
    except Exception as _e:
        log.debug("_estimate_points: dry-run raised %s: %s", type(_e).__name__, _e)

    return writer.count


def _probe_instruments(
    required: dict[str, type],
    bench:    BenchConfig,
    mock:     bool,
) -> dict[str, tuple[bool | None, str]]:
    """Attempt connect + identify + disconnect for each instrument.

    Returns ``{name: (reachable, detail)}`` where:
      - ``reachable`` is ``True`` / ``False`` for real instruments,
        ``None`` when running in mock mode (no probe attempted).
      - ``detail`` is the IDN string, a short error message, or ``"mock"``.
    """
    if mock:
        return {name: (None, "mock") for name in required}

    from loadpull.transport.visa import VisaTransport

    results: dict[str, tuple[bool | None, str]] = {}

    for name, _interface in required.items():
        cfg  = bench.instruments[name]
        cls  = registry.resolve(cfg.driver)

        read_term  = (cfg.read_terminator
                      if cfg.read_terminator  is not None
                      else getattr(cls, "READ_TERMINATOR",  None))
        write_term = (cfg.write_terminator
                      if cfg.write_terminator is not None
                      else getattr(cls, "WRITE_TERMINATOR", None))

        transport = VisaTransport(
            cfg.resource,
            default_timeout_s=2.0,
            read_terminator=read_term,
            write_terminator=write_term,
        )

        kwargs: dict = {}
        if cfg.channel        is not None: kwargs["channel"]        = cfg.channel
        if cfg.input_port     is not None: kwargs["input_port"]     = cfg.input_port
        if cfg.output_port    is not None: kwargs["output_port"]    = cfg.output_port
        if cfg.generator_port is not None: kwargs["generator_port"] = cfg.generator_port

        try:
            transport.connect()
            try:
                inst = cls(transport, **kwargs)
                idn  = inst.identify().strip()
                results[name] = (True, idn[:80])
            except Exception as e:
                results[name] = (False, f"IDN failed: {e}")
            finally:
                try:
                    transport.disconnect()
                except Exception:
                    pass
        except Exception as e:
            short = str(e).split("\n")[0][:80]
            results[name] = (False, short)

    return results


def _print_preflight_report(
    module:          ModuleType,
    bench:           BenchConfig,
    required:        dict[str, type],
    probe:           dict[str, tuple[bool | None, str]],
    shutdown_lines:  list[str],
    point_count:     int,
    run_dir:         Path,
    mock:            bool,
) -> None:
    name       = getattr(getattr(module, "METADATA", {}), "get", lambda k, d: d)("name", "Unknown")
    if isinstance(getattr(module, "METADATA", None), dict):
        name = module.METADATA.get("name", "Unknown")

    spp        = bench.timing.seconds_per_point
    est_secs   = point_count * spp
    est_str    = f"~{int(est_secs)}s" if est_secs < 120 else f"~{est_secs/60:.1f} min"
    mode_label = "  [MOCK — no hardware]" if mock else ""

    print()
    print("═" * 70)
    print(f"  PREFLIGHT: {name}{mode_label}")
    print(f"  Bench:     {bench.name}")
    print("═" * 70)
    print()
    print("  Instruments")
    print(f"    {'NAME':<16} {'DRIVER':<14} {'ADDRESS':<26}  CFG  REACH")
    print(f"    {'─'*16} {'─'*14} {'─'*26}  {'─'*3}  {'─'*5}")
    for inst_name, _interface in required.items():
        cfg     = bench.instruments[inst_name]
        addr    = cfg.address_with_channel()
        driver  = cfg.driver
        reachable, detail = probe.get(inst_name, (None, ""))
        if reachable is None:
            reach_mark = "—"
        elif reachable:
            reach_mark = "✓"
        else:
            reach_mark = "✗"
        print(f"    {inst_name:<16} {driver:<14} {addr:<26}  ✓    {reach_mark}")
        if reachable is False:
            print(f"    {'':56}  {detail}")
    print()
    print("  Shutdown sequence")
    if shutdown_lines:
        for line in shutdown_lines:
            print(line)
    else:
        print("    (empty — no shutdown actions)")
    print()
    print(f"  Estimated points:   {point_count}")
    print(f"  Estimated duration: {est_str}  ({spp}s/point)")
    print()
    print(f"  Output")
    print(f"    {run_dir}")
    print()
    print("═" * 55)


# ── Instrument connection ─────────────────────────────────────────────────────

def _connect_real_instruments(
    required: dict[str, type],
    bench:    BenchConfig,
) -> dict[str, Instrument]:
    """Instantiate real instrument drivers from the bench config (does not connect)."""
    # Group by address to share physical connections for multi-channel supplies
    from loadpull.transport.visa import VisaTransport

    connection_cache: dict[str, object] = {}
    instruments: dict[str, Instrument]  = {}

    for name, interface in required.items():
        cfg  = bench.instruments[name]
        cls  = registry.resolve(cfg.driver)
        addr = cfg.address_str()

        # Reuse existing transport if same address (multi-channel supplies)
        if addr not in connection_cache:
            # Bench YAML takes priority; fall back to driver-level class constant.
            read_term  = (cfg.read_terminator
                          if cfg.read_terminator  is not None
                          else getattr(cls, "READ_TERMINATOR",  None))
            write_term = (cfg.write_terminator
                          if cfg.write_terminator is not None
                          else getattr(cls, "WRITE_TERMINATOR", None))
            transport = VisaTransport(
                cfg.resource, cfg.timeout_s,
                read_terminator=read_term,
                write_terminator=write_term,
            )
            connection_cache[addr] = transport

        transport = connection_cache[addr]

        # Construct driver — forward any declared optional fields as kwargs
        kwargs = {}
        if cfg.channel        is not None: kwargs["channel"]        = cfg.channel
        if cfg.input_port     is not None: kwargs["input_port"]     = cfg.input_port
        if cfg.output_port    is not None: kwargs["output_port"]    = cfg.output_port
        if cfg.generator_port is not None: kwargs["generator_port"] = cfg.generator_port
        inst = cls(transport, **kwargs)

        instruments[name] = inst

    return instruments


# ── Main run entry point ──────────────────────────────────────────────────────

def _make_mock_bench(required: dict[str, type]) -> BenchConfig:
    """Build an in-memory BenchConfig for mock-only runs (no YAML needed).

    Uses the interface class name as the driver key and a placeholder resource
    string. Validation against the registry is skipped for synthetic benches.
    """
    from loadpull.config.schema import InstrumentConfig
    instruments = {
        name: InstrumentConfig(driver=iface.__name__, resource="MOCK::0")
        for name, iface in required.items()
    }
    return BenchConfig(name="Mock Bench (no hardware)", instruments=instruments)


def run_test(
    test_path:  str | Path,
    bench_path: str | Path | None,
    runs_dir:   Path,
    mock:       bool = False,
    force:      bool = False,
    backend:    PlotBackend | None = None,
) -> None:
    """Load, preflight, and execute a test script.

    Args:
        test_path:  Path to the test .py file.
        bench_path: Path to the bench YAML file. May be None when mock=True,
                    in which case a synthetic bench is built from the test
                    script's annotations.
        runs_dir:   Directory where run subdirectories are created.
        mock:       If True, use mock instruments (no hardware).
        force:      If True, skip preflight confirmation prompt.
    """
    test_path = Path(test_path).resolve()

    # ── Load ──────────────────────────────────────────────────────────────────
    module   = load_test(test_path)
    check_annotations(module)
    required = get_required_instruments(module)

    if mock and bench_path is None:
        bench = _make_mock_bench(required)
    else:
        bench = load_bench(Path(bench_path).resolve())
        # ── Validate ──────────────────────────────────────────────────────────
        _validate_against_bench(required, bench)

    # ── Preflight dry-run ─────────────────────────────────────────────────────
    mocks          = _build_mock_instruments(required, bench)
    shutdown_lines = _dry_run_shutdown(module, mocks)
    point_count    = _estimate_points(module, mocks, bench)

    # ── Connectivity probe (real instruments only, 2 s timeout each) ──────────
    probe = _probe_instruments(required, bench, mock)

    # ── Compute run directory path (mkdir deferred until confirmed) ───────────
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    test_name = getattr(getattr(module, "METADATA", {}), "get",
                        lambda k, d: d)("name", test_path.stem)
    if isinstance(getattr(module, "METADATA", None), dict):
        test_name = module.METADATA.get("name", test_path.stem)

    slug    = test_path.stem
    run_dir = runs_dir / f"{timestamp}_{slug}"
    plots   = getattr(module, "PLOTS", [])

    # ── Confirm ───────────────────────────────────────────────────────────────
    if backend is not None:
        spp      = bench.timing.seconds_per_point
        est_secs = point_count * spp
        est_str  = f"~{int(est_secs)}s" if est_secs < 120 else f"~{est_secs/60:.1f} min"
        info = {
            "test_name":        test_name,
            "bench_name":       bench.name,
            "mock":             mock,
            "instruments": [
                {"name":         n,
                 "driver":       bench.instruments[n].driver,
                 "address":      bench.instruments[n].address_with_channel(),
                 "reachable":    probe[n][0],
                 "reach_detail": probe[n][1]}
                for n in required
            ],
            "shutdown_lines":    shutdown_lines,
            "point_count":       point_count,
            "estimated_str":     est_str,
            "seconds_per_point": spp,
            "run_dir":           str(run_dir),
        }
        confirmed = backend.await_confirmation(info, plots)
        if not confirmed:
            print("  Aborted.")
            return
    else:
        _print_preflight_report(
            module, bench, required, probe, shutdown_lines,
            point_count, run_dir, mock,
        )
        if not force:
            answer = input("  Proceed? [y/n]: ").strip().lower()
            if answer != "y":
                print("  Aborted.")
                return

    print()

    # ── Create run directory and start backend ────────────────────────────────
    run_dir.mkdir(parents=True, exist_ok=True)

    # File log — captures all loadpull.* messages for the duration of this run
    _log_path    = run_dir / "run.log"
    _file_handler = logging.FileHandler(_log_path, encoding="utf-8")
    _file_handler.setLevel(logging.DEBUG)
    _file_handler.setFormatter(
        logging.Formatter("%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
                          datefmt="%Y-%m-%dT%H:%M:%S")
    )
    _loadpull_logger = logging.getLogger("loadpull")
    _loadpull_logger.setLevel(logging.DEBUG)
    _loadpull_logger.addHandler(_file_handler)

    if backend is not None:
        backend.start(run_dir / "wal.jsonl")

    # ── Write manifest ────────────────────────────────────────────────────────
    write_manifest(
        run_dir    = run_dir,
        test_name  = test_name,
        bench_name = bench.name,
        test_file  = str(test_path),
        bench_file = str(bench_path),
        dut_input_attenuator_db  = bench.dut_input_attenuator_db,
        dut_output_attenuator_db = bench.dut_output_attenuator_db,
    )

    # ── Connect instruments ───────────────────────────────────────────────────
    if mock:
        instruments = mocks
    else:
        print("  Connecting instruments...")
        instruments = _connect_real_instruments(required, bench)
        for name, inst in instruments.items():
            inst.connect()
            print(f"    {name:<16} ✓")
        print()

    # ── Set up results ────────────────────────────────────────────────────────
    from loadpull.cal.cal_store import CalStore

    writer       = ResultWriter(run_dir)
    consolidator = ConsolidationThread(run_dir, interval_s=60.0)
    cal_store    = CalStore(run_dir.parent.parent / "calfiles")
    should_abort = (lambda: backend.is_aborted) if backend is not None else None
    ctx          = TestContext(writer=writer, cal_store=cal_store, run_dir=run_dir,
                               should_abort=should_abort, bench=bench)

    consolidator.start()

    # ── Execute with guaranteed shutdown ─────────────────────────────────────
    run_params      = get_instrument_params(module.run)
    shutdown_params = get_instrument_params(module.shutdown)
    has_ctx         = "ctx" in inspect.signature(module.run).parameters

    try:
        print("  Running...")
        run_kwargs = {name: instruments[name] for name in run_params}
        if has_ctx:
            run_kwargs["ctx"] = ctx
        module.run(**run_kwargs)
        print()

    except AbortRequested:
        print("\n  Aborted by user.")

    except Exception as e:
        print(f"\n  ERROR: {type(e).__name__}: {e}")
        log.error("run() raised %s: %s", type(e).__name__, e)

    finally:
        # Always runs — clean exit, crash, or abort

        # Check and log instrument errors before shutdown
        for name, inst in instruments.items():
            try:
                errors = inst.check_errors()
                if errors:
                    for err in errors:
                        log.warning("instrument error [%s]: %s", name, err)
                else:
                    log.debug("instrument check_errors [%s]: no errors", name)
            except Exception as e:
                log.warning("check_errors failed for %s: %s", name, e)

        print("  Shutdown...")
        log.info("shutdown started")
        shutdown_kwargs = {name: instruments[name] for name in shutdown_params}
        try:
            module.shutdown(**shutdown_kwargs)
            log.info("shutdown complete")
            print("    ✓")
        except Exception as e:
            log.error("shutdown raised %s: %s", type(e).__name__, e)
            print(f"    WARNING: shutdown raised {type(e).__name__}: {e}")

        # Disconnect all instruments
        for name, inst in instruments.items():
            try:
                inst.disconnect()
                log.debug("disconnected %s", name)
            except Exception:
                pass

        # Final consolidation
        consolidator.stop()
        writer.close()
        print("  Finalising data...")
        count = consolidate_wal(run_dir)

        # Verify and clean up WAL
        manifest_count = count
        complete_manifest(run_dir, manifest_count)
        # Notify backend before WAL deletion so it can cache final records
        if backend is not None:
            backend.notify_complete()

        wal_path = run_dir / "wal.jsonl"
        if wal_path.exists():
            wal_path.unlink()
            print(f"    wal.jsonl → data.nc  ✓  ({count} points)")
            print(f"    wal.jsonl deleted    ✓")

        # Remove file log handler so it doesn't carry over to subsequent runs
        _loadpull_logger.removeHandler(_file_handler)
        _file_handler.close()

        print()
        print(f"  Done. Results: {run_dir}")
        print("═" * 55)

    if backend is not None:
        input("\n  Plot window open — press Enter to exit...")
        backend.stop()
