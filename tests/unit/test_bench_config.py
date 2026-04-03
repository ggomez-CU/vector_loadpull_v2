"""
Tests for BenchConfig YAML loading and Pydantic validation.
"""

import textwrap
from pathlib import Path

import pytest

from loadpull.config.bench import load_bench
from loadpull.config.schema import BenchConfig, InstrumentConfig
from loadpull.core.exceptions import ConfigurationError


# ── Helpers ───────────────────────────────────────────────────────────────────

def write_yaml(tmp_path: Path, content: str) -> Path:
    path = tmp_path / "bench.yaml"
    path.write_text(textwrap.dedent(content))
    return path


# ── load_bench ────────────────────────────────────────────────────────────────

def test_load_valid_bench(tmp_path):
    path = write_yaml(tmp_path, """
        name: Lab A
        instruments:
          vna:
            driver: ZVA
            resource: "TCPIP0::192.168.1.10::5025::SOCKET"
    """)
    bench = load_bench(path)
    assert bench.name == "Lab A"
    assert "vna" in bench.instruments
    assert bench.instruments["vna"].driver == "ZVA"
    assert bench.instruments["vna"].resource == "TCPIP0::192.168.1.10::5025::SOCKET"


def test_load_valid_gpib_bench(tmp_path):
    path = write_yaml(tmp_path, """
        name: Lab B
        instruments:
          supply:
            driver: N6705C
            resource: "GPIB::5::INSTR"
            channel: 1
    """)
    bench = load_bench(path)
    assert bench.instruments["supply"].resource == "GPIB::5::INSTR"
    assert bench.instruments["supply"].channel == 1


def test_load_bench_with_timing(tmp_path):
    path = write_yaml(tmp_path, """
        name: Lab C
        instruments:
          vna:
            driver: ZVA
            resource: "TCPIP0::192.168.1.10::5025::SOCKET"
        timing:
          seconds_per_point: 5.0
    """)
    bench = load_bench(path)
    assert bench.timing.seconds_per_point == 5.0


def test_load_bench_default_timeout(tmp_path):
    path = write_yaml(tmp_path, """
        name: Lab D
        instruments:
          vna:
            driver: ZVA
            resource: "TCPIP0::192.168.1.10::5025::SOCKET"
    """)
    bench = load_bench(path)
    assert bench.instruments["vna"].timeout_s == 10.0   # default


def test_load_bench_file_not_found_raises():
    with pytest.raises(ConfigurationError, match="not found"):
        load_bench("/nonexistent/bench.yaml")


def test_load_bench_invalid_yaml_raises(tmp_path):
    path = tmp_path / "bench.yaml"
    path.write_text("name: Lab\ninstruments: [this is: invalid yaml {{{{")
    with pytest.raises(ConfigurationError, match="Invalid YAML"):
        load_bench(path)


def test_load_bench_missing_name_raises(tmp_path):
    path = write_yaml(tmp_path, """
        instruments:
          vna:
            driver: ZVA
            resource: "TCPIP0::192.168.1.10::5025::SOCKET"
    """)
    with pytest.raises(ConfigurationError, match="name"):
        load_bench(path)


def test_load_bench_missing_instruments_raises(tmp_path):
    path = write_yaml(tmp_path, """
        name: Lab A
    """)
    with pytest.raises(ConfigurationError):
        load_bench(path)


def test_load_bench_missing_resource_raises(tmp_path):
    path = write_yaml(tmp_path, """
        name: Lab A
        instruments:
          vna:
            driver: ZVA
    """)
    with pytest.raises(ConfigurationError, match="resource"):
        load_bench(path)


# ── address_with_channel ──────────────────────────────────────────────────────

def test_address_str():
    cfg = InstrumentConfig(driver="ZVA", resource="TCPIP0::192.168.1.10::5025::SOCKET")
    assert cfg.address_str() == "TCPIP0::192.168.1.10::5025::SOCKET"


def test_address_str_gpib():
    cfg = InstrumentConfig(driver="N6705C", resource="GPIB::5::INSTR")
    assert cfg.address_str() == "GPIB::5::INSTR"


def test_address_with_channel():
    cfg = InstrumentConfig(driver="N6705C", resource="GPIB::5::INSTR", channel=2)
    assert "ch.2" in cfg.address_with_channel()


def test_address_without_channel():
    cfg = InstrumentConfig(driver="ZVA", resource="TCPIP0::192.168.1.10::5025::SOCKET")
    assert "ch." not in cfg.address_with_channel()


# ── Extra fields ignored ──────────────────────────────────────────────────────

def test_extra_transport_field_ignored(tmp_path):
    """Old bench YAMLs with 'transport: visa' should still load without error."""
    path = write_yaml(tmp_path, """
        name: Lab A
        instruments:
          vna:
            driver: ZVA
            transport: visa
            resource: "TCPIP0::192.168.1.10::5025::SOCKET"
    """)
    bench = load_bench(path)
    assert bench.instruments["vna"].resource == "TCPIP0::192.168.1.10::5025::SOCKET"


# ── Multi-channel shared address ──────────────────────────────────────────────

def test_two_channels_same_address(tmp_path):
    path = write_yaml(tmp_path, """
        name: Lab A
        instruments:
          drain_supply:
            driver: N6705C
            resource: "GPIB::5::INSTR"
            channel: 1
          gate_supply:
            driver: N6705C
            resource: "GPIB::5::INSTR"
            channel: 2
    """)
    bench = load_bench(path)
    assert bench.instruments["drain_supply"].channel == 1
    assert bench.instruments["gate_supply"].channel == 2
    assert bench.instruments["drain_supply"].address_str() == \
           bench.instruments["gate_supply"].address_str()
