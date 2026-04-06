"""
Tests for DashBackend — figure builders, filter helper, protocol compliance,
and lifecycle (start/abort/notify_complete).

The Dash server is never actually started. threading.Thread, _wait_for_server,
and webbrowser.open are patched out in any test that calls start().
"""

import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock

import plotly.graph_objects as go

from loadpull.gui.backend import PlotBackend
from loadpull.gui.dash_backend import DashBackend


# ── Shared fixtures ───────────────────────────────────────────────────────────

SPARAMS_RECORDS = [
    {"group": "sparams", "freq_hz": 1e9, "S11_real": -0.5, "S11_imag":  0.30, "S21_real": 0.80},
    {"group": "sparams", "freq_hz": 2e9, "S11_real": -0.4, "S11_imag":  0.20, "S21_real": 0.70},
    {"group": "sparams", "freq_hz": 3e9, "S11_real": -0.3, "S11_imag":  0.10, "S21_real": 0.60},
]

DC_RECORDS = [
    {"group": "dc", "Vds": 3.0, "Ids": 0.10},
    {"group": "dc", "Vds": 3.0, "Ids": 0.12},
]

MIXED_RECORDS = SPARAMS_RECORDS + DC_RECORDS


# ── Protocol compliance ───────────────────────────────────────────────────────

def test_satisfies_plot_backend_protocol():
    assert isinstance(DashBackend(), PlotBackend)


# ── Initial state ─────────────────────────────────────────────────────────────

def test_is_aborted_starts_false():
    assert DashBackend().is_aborted is False


def test_complete_starts_false():
    assert DashBackend()._complete is False


def test_app_starts_none_before_start():
    assert DashBackend()._app is None


# ── notify_complete ───────────────────────────────────────────────────────────

def test_notify_complete_sets_flag():
    b = DashBackend()
    b.notify_complete()
    assert b._complete is True


# ── _filter ───────────────────────────────────────────────────────────────────

def test_filter_no_group_returns_all_with_key():
    result = DashBackend._filter(MIXED_RECORDS, {}, "freq_hz")
    # only sparams records have freq_hz
    assert len(result) == 3


def test_filter_group_restricts_records():
    result = DashBackend._filter(MIXED_RECORDS, {"group": "dc"}, "Vds")
    assert len(result) == 2
    assert all(r["group"] == "dc" for r in result)


def test_filter_excludes_records_missing_required_key():
    result = DashBackend._filter(SPARAMS_RECORDS, {}, "S11_real", "nonexistent")
    assert len(result) == 0


def test_filter_multiple_required_keys():
    result = DashBackend._filter(SPARAMS_RECORDS, {}, "S11_real", "S21_real")
    assert len(result) == 3


def test_filter_empty_records():
    assert DashBackend._filter([], {}, "freq_hz") == []


# ── _figure_line ──────────────────────────────────────────────────────────────

def test_figure_line_returns_figure():
    b   = DashBackend()
    fig = b._figure_line({"x": "freq_hz", "y": ["S11_real"]}, SPARAMS_RECORDS)
    assert isinstance(fig, go.Figure)


def test_figure_line_one_trace_per_y_field():
    b   = DashBackend()
    fig = b._figure_line(
        {"x": "freq_hz", "y": ["S11_real", "S21_real"]},
        SPARAMS_RECORDS,
    )
    assert len(fig.data) == 2


def test_figure_line_trace_lengths_match_records():
    b   = DashBackend()
    fig = b._figure_line({"x": "freq_hz", "y": ["S11_real"]}, SPARAMS_RECORDS)
    assert len(fig.data[0].x) == 3
    assert len(fig.data[0].y) == 3


def test_figure_line_y_as_string():
    b   = DashBackend()
    fig = b._figure_line({"x": "freq_hz", "y": "S11_real"}, SPARAMS_RECORDS)
    assert len(fig.data) == 1


def test_figure_line_empty_records_no_traces():
    b   = DashBackend()
    fig = b._figure_line({"x": "freq_hz", "y": ["S11_real"]}, [])
    assert len(fig.data) == 0


def test_figure_line_missing_x_field_produces_no_trace():
    b   = DashBackend()
    fig = b._figure_line({"x": "missing_field", "y": ["S11_real"]}, SPARAMS_RECORDS)
    assert len(fig.data) == 0


# ── _figure_smith ─────────────────────────────────────────────────────────────

def test_figure_smith_returns_figure():
    b   = DashBackend()
    fig = b._figure_smith({"data": "S11"}, SPARAMS_RECORDS)
    assert isinstance(fig, go.Figure)


def test_figure_smith_has_scattersmith_trace():
    b   = DashBackend()
    fig = b._figure_smith({"data": "S11"}, SPARAMS_RECORDS)
    assert len(fig.data) == 1
    assert isinstance(fig.data[0], go.Scattersmith)


def test_figure_smith_data_length():
    b   = DashBackend()
    fig = b._figure_smith({"data": "S11"}, SPARAMS_RECORDS)
    assert len(fig.data[0].real) == 3
    assert len(fig.data[0].imag) == 3


def test_figure_smith_explicit_real_imag_keys():
    records = [{"re": 0.1, "im": -0.2}, {"re": 0.3, "im": 0.1}]
    b   = DashBackend()
    fig = b._figure_smith({"real": "re", "imag": "im"}, records)
    assert len(fig.data[0].real) == 2


def test_figure_smith_empty_records_no_trace():
    b   = DashBackend()
    fig = b._figure_smith({"data": "S11"}, [])
    assert len(fig.data) == 0


# ── _figure_polar ─────────────────────────────────────────────────────────────

POLAR_RECORDS = [
    {"group": "polar", "Pout_dBm": 20.0, "phase_deg": 45.0},
    {"group": "polar", "Pout_dBm": 22.0, "phase_deg": 90.0},
    {"group": "polar", "Pout_dBm": 18.0, "phase_deg": 135.0},
]


def test_figure_polar_returns_figure():
    b   = DashBackend()
    fig = b._figure_polar({"r": "Pout_dBm", "theta": "phase_deg"}, POLAR_RECORDS)
    assert isinstance(fig, go.Figure)


def test_figure_polar_has_scatterpolar_trace():
    b   = DashBackend()
    fig = b._figure_polar({"r": "Pout_dBm", "theta": "phase_deg"}, POLAR_RECORDS)
    assert isinstance(fig.data[0], go.Scatterpolar)


def test_figure_polar_data_length():
    b   = DashBackend()
    fig = b._figure_polar({"r": "Pout_dBm", "theta": "phase_deg"}, POLAR_RECORDS)
    assert len(fig.data[0].r) == 3


def test_figure_polar_empty_records_no_trace():
    b   = DashBackend()
    fig = b._figure_polar({"r": "Pout_dBm", "theta": "phase_deg"}, [])
    assert len(fig.data) == 0


# ── _figure_contour ───────────────────────────────────────────────────────────

def _contour_records(n: int) -> list[dict]:
    """Generate n scattered (x, y, z) records."""
    import math
    return [
        {"group": "contour", "tx": float(i), "ty": float(i % 3), "PAE": math.sin(i)}
        for i in range(n)
    ]


def test_figure_contour_returns_figure():
    b   = DashBackend()
    fig = b._figure_contour({"x": "tx", "y": "ty", "z": "PAE"}, _contour_records(4))
    assert isinstance(fig, go.Figure)


def test_figure_contour_scatter_mode_few_points():
    b   = DashBackend()
    fig = b._figure_contour({"x": "tx", "y": "ty", "z": "PAE"}, _contour_records(4))
    # fewer than 9 points → colour-coded scatter
    assert isinstance(fig.data[0], go.Scatter)


def test_figure_contour_scatter_has_colorscale():
    b   = DashBackend()
    fig = b._figure_contour({"x": "tx", "y": "ty", "z": "PAE"}, _contour_records(4))
    assert fig.data[0].marker.colorscale is not None


def test_figure_contour_gridded_mode_many_points():
    scipy = pytest.importorskip("scipy")
    b     = DashBackend()
    fig   = b._figure_contour({"x": "tx", "y": "ty", "z": "PAE"}, _contour_records(12))
    types = {type(t) for t in fig.data}
    # with scipy: a Contour trace + a Scatter overlay
    assert go.Contour in types


def test_figure_contour_empty_records_no_trace():
    b   = DashBackend()
    fig = b._figure_contour({"x": "tx", "y": "ty", "z": "PAE"}, [])
    assert len(fig.data) == 0


# ── _make_figure dispatch ─────────────────────────────────────────────────────

@pytest.mark.parametrize("plot_type,expected_trace", [
    ("line",    go.Scatter),
    ("smith",   go.Scattersmith),
    ("polar",   go.Scatterpolar),
])
def test_make_figure_dispatches_correctly(plot_type, expected_trace):
    specs = {
        "line":  {"type": "line",  "x": "freq_hz", "y": ["S11_real"]},
        "smith": {"type": "smith", "data": "S11"},
        "polar": {"type": "polar", "r": "Pout_dBm", "theta": "phase_deg"},
    }
    records = {
        "line":  SPARAMS_RECORDS,
        "smith": SPARAMS_RECORDS,
        "polar": POLAR_RECORDS,
    }
    b   = DashBackend()
    fig = b._make_figure(specs[plot_type], records[plot_type])
    assert isinstance(fig, go.Figure)
    assert isinstance(fig.data[0], expected_trace)


def test_make_figure_unknown_type_falls_back_to_line():
    b   = DashBackend()
    fig = b._make_figure({"type": "unknown", "x": "freq_hz", "y": ["S11_real"]},
                         SPARAMS_RECORDS)
    assert isinstance(fig, go.Figure)


# ── await_confirmation() lifecycle ───────────────────────────────────────────

PREFLIGHT_INFO = {
    "test_name": "Smoke Test", "bench_name": "Mock Bench", "mock": True,
    "instruments": [{"name": "vna", "driver": "ZVA", "address": "MOCK::0"}],
    "shutdown_lines": [], "point_count": 10, "estimated_str": "~20s",
    "seconds_per_point": 2.0, "run_dir": "/tmp/run",
}


def test_await_confirmation_builds_app_and_opens_browser():
    b = DashBackend()

    def fake_wait(self):
        # simulate Run click immediately
        b._confirmed = True
        b._confirmation_event.set()

    with patch("threading.Thread") as mock_thread, \
         patch.object(DashBackend, "_wait_for_server", fake_wait), \
         patch("webbrowser.open") as mock_browser:

        mock_thread.return_value = MagicMock()
        result = b.await_confirmation(PREFLIGHT_INFO, [])

    assert b._app is not None
    assert result is True
    mock_browser.assert_called_once()


def test_await_confirmation_cancel_returns_false():
    b = DashBackend()

    def fake_wait(self):
        b._confirmed = False
        b._confirmation_event.set()

    with patch("threading.Thread") as mock_thread, \
         patch.object(DashBackend, "_wait_for_server", fake_wait), \
         patch("webbrowser.open"):

        mock_thread.return_value = MagicMock()
        result = b.await_confirmation(PREFLIGHT_INFO, [])

    assert result is False


def test_await_confirmation_launches_server_thread():
    b = DashBackend()

    def fake_wait(self):
        b._confirmation_event.set()

    with patch("threading.Thread") as mock_thread, \
         patch.object(DashBackend, "_wait_for_server", fake_wait), \
         patch("webbrowser.open"):

        instance = MagicMock()
        mock_thread.return_value = instance
        b.await_confirmation(PREFLIGHT_INFO, [])

    instance.start.assert_called_once()


def test_start_sets_wal_path(tmp_path):
    wal = tmp_path / "wal.jsonl"
    b   = DashBackend()
    b.start(wal)
    assert b._wal_path == wal


def test_stop_does_not_raise():
    b = DashBackend()
    b.stop()  # no-op — must not raise


# ── Abort flag ────────────────────────────────────────────────────────────────

def test_abort_flag_set_directly():
    b = DashBackend()
    b._aborted = True
    assert b.is_aborted is True
