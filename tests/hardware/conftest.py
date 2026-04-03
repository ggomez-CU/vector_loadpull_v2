"""
Hardware test configuration.

Registers the --bench pytest option and provides the `connected_transport`
fixture used by all hardware tests.

Usage:
    pytest tests/hardware/ --bench benches/lab.yaml

If --bench is not supplied, all hardware tests are skipped automatically.
"""

import pytest

from loadpull.config.bench import load_bench


def pytest_addoption(parser):
    parser.addoption(
        "--bench",
        metavar="PATH",
        default=None,
        help="Path to bench YAML file for hardware tests.",
    )


@pytest.fixture(scope="session")
def bench(request):
    """Load and return the BenchConfig. Skip the session if --bench not given."""
    path = request.config.getoption("--bench")
    if path is None:
        pytest.skip("No bench file supplied — pass --bench <path> to run hardware tests")
    return load_bench(path)


@pytest.fixture(scope="session")
def connected_transport(bench):
    """
    Open and return a live VISA transport to the first instrument in the bench.
    Yields the transport; tears it down after the session.
    """
    from loadpull.transport.visa import VisaTransport

    from loadpull.core.registry import registry

    name, cfg = next(iter(bench.instruments.items()))
    cls = registry.resolve(cfg.driver)

    # Bench YAML takes priority; fall back to driver-level class constants.
    # Mirrors the same logic in runner._connect_real_instruments.
    read_term  = cfg.read_terminator  if cfg.read_terminator  is not None else getattr(cls, "READ_TERMINATOR",  None)
    write_term = cfg.write_terminator if cfg.write_terminator is not None else getattr(cls, "WRITE_TERMINATOR", None)

    transport = VisaTransport(
        cfg.resource, cfg.timeout_s,
        read_terminator=read_term,
        write_terminator=write_term,
    )

    try:
        transport.connect()
    except Exception as e:
        pytest.skip(f"Instrument '{name}' not reachable at {cfg.resource} — {e}")

    yield transport
    transport.disconnect()
