"""
Live plot window — shown during a test run.

Reads from the WAL JSONL file periodically and updates matplotlib plots.
Provides Pause and Abort controls.

Plot layouts are defined in the test script's PLOTS list:
    PLOTS = [
        {"title": "S-Parameters", "type": "line",  "x": "freq_hz", "y": ["S11_real"]},
        {"title": "Load Gamma",   "type": "smith",  "data": "gamma"},
        {"title": "Power",        "type": "polar",  "r": "S21_mag", "theta": "S21_phase"},
        {"title": "Heatmap",      "type": "contour","x": "tuner_x", "y": "tuner_y", "z": "S21_real"},
    ]
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import numpy as np

from PySide6.QtCore    import Qt, QTimer, Signal, QObject
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout,
    QHBoxLayout, QPushButton, QLabel, QSizePolicy,
)
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure


# ── Signals bridge (thread-safe updates) ──────────────────────────────────────

class _PlotSignals(QObject):
    data_updated = Signal()
    run_complete = Signal()


# ── Individual plot panels ────────────────────────────────────────────────────

class _PlotPanel(QWidget):
    """One matplotlib axes embedded in a Qt widget."""

    def __init__(self, layout_spec: dict, parent=None):
        super().__init__(parent)
        self._spec = layout_spec
        self._fig  = Figure(figsize=(4, 3), tight_layout=True)
        self._ax   = self._fig.add_subplot(111)
        self._canvas = FigureCanvas(self._fig)
        self._canvas.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(4, 4, 4, 4)
        vbox.addWidget(self._canvas)

        self._setup_axes()

    def _setup_axes(self) -> None:
        plot_type = self._spec.get("type", "line")
        title     = self._spec.get("title", "")
        self._ax.set_title(title, fontsize=9)

        if plot_type == "smith":
            self._ax.set_xlim(-1.1, 1.1)
            self._ax.set_ylim(-1.1, 1.1)
            self._ax.set_aspect("equal")
            self._ax.axhline(0, color="gray", linewidth=0.5)
            self._ax.axvline(0, color="gray", linewidth=0.5)
            # Unit circle
            theta = np.linspace(0, 2 * np.pi, 300)
            self._ax.plot(np.cos(theta), np.sin(theta), "k-", linewidth=0.8)
            self._ax.set_xlabel("Re(Γ)")
            self._ax.set_ylabel("Im(Γ)")

        elif plot_type == "polar":
            self._fig.clear()
            self._ax = self._fig.add_subplot(111, projection="polar")
            self._ax.set_title(self._spec.get("title", ""), fontsize=9)

        elif plot_type == "contour":
            self._ax.set_xlabel(self._spec.get("x", "x"))
            self._ax.set_ylabel(self._spec.get("y", "y"))

        else:  # line
            self._ax.set_xlabel(self._spec.get("x", ""))
            y_fields = self._spec.get("y", [])
            if isinstance(y_fields, list) and y_fields:
                self._ax.set_ylabel(", ".join(y_fields))
            elif isinstance(y_fields, str):
                self._ax.set_ylabel(y_fields)
            self._ax.grid(True, alpha=0.3)

    def update_data(self, records: list[dict]) -> None:
        """Replot with latest records."""
        if not records:
            return

        plot_type = self._spec.get("type", "line")

        try:
            if plot_type == "smith":
                self._update_smith(records)
            elif plot_type == "polar":
                self._update_polar(records)
            elif plot_type == "contour":
                self._update_contour(records)
            else:
                self._update_line(records)

            self._canvas.draw_idle()
        except Exception:
            pass  # never crash the GUI on bad data

    def _update_line(self, records: list[dict]) -> None:
        x_key    = self._spec.get("x", "")
        y_fields = self._spec.get("y", [])
        if isinstance(y_fields, str):
            y_fields = [y_fields]

        xs = [r[x_key] for r in records if x_key in r]
        self._ax.cla()
        self._setup_axes()
        for y_key in y_fields:
            ys = [r[y_key] for r in records if y_key in r and x_key in r]
            if xs and ys:
                self._ax.plot(xs[:len(ys)], ys, label=y_key, linewidth=1.2)
        if y_fields:
            self._ax.legend(fontsize=7)

    def _update_smith(self, records: list[dict]) -> None:
        data_key = self._spec.get("data", "")
        real_key = f"{data_key}_real" if data_key else self._spec.get("real", "")
        imag_key = f"{data_key}_imag" if data_key else self._spec.get("imag", "")

        xs = [r[real_key] for r in records if real_key in r]
        ys = [r[imag_key] for r in records if imag_key in r]

        self._ax.cla()
        self._setup_axes()
        if xs and ys:
            self._ax.plot(xs, ys, "o", markersize=3, alpha=0.7)

    def _update_polar(self, records: list[dict]) -> None:
        r_key     = self._spec.get("r", "")
        theta_key = self._spec.get("theta", "")
        rs        = [r[r_key]     for r in records if r_key     in r]
        thetas    = [r[theta_key] for r in records if theta_key in r]

        self._ax.cla()
        if rs and thetas:
            thetas_rad = [t * np.pi / 180.0 for t in thetas]
            self._ax.plot(thetas_rad, rs, "o", markersize=3, alpha=0.7)

    def _update_contour(self, records: list[dict]) -> None:
        x_key = self._spec.get("x", "")
        y_key = self._spec.get("y", "")
        z_key = self._spec.get("z", "")

        xs = [r[x_key] for r in records if all(k in r for k in (x_key, y_key, z_key))]
        ys = [r[y_key] for r in records if all(k in r for k in (x_key, y_key, z_key))]
        zs = [r[z_key] for r in records if all(k in r for k in (x_key, y_key, z_key))]

        self._ax.cla()
        self._setup_axes()
        if len(xs) >= 4:
            try:
                self._ax.tricontourf(xs, ys, zs, levels=10, cmap="viridis")
            except Exception:
                self._ax.scatter(xs, ys, c=zs, cmap="viridis", s=20)


# ── Live plot window ──────────────────────────────────────────────────────────

class LivePlotWindow(QMainWindow):
    """
    Main live plot window shown during a test run.

    Reads wal.jsonl every poll_interval_ms milliseconds and updates plots.
    Provides Pause and Abort buttons.
    """

    def __init__(
        self,
        wal_path:        Path,
        plots:           list[dict],
        poll_interval_ms: int = 2000,
    ):
        super().__init__()
        self._wal_path   = wal_path
        self._plots      = plots
        self._records:   list[dict] = []
        self._paused     = False
        self._aborted    = False
        self._signals    = _PlotSignals()
        self._active_layout = None  # current layout name filter

        self.setWindowTitle("loadpull — live plot")
        self.resize(1000, 700)

        self._build_ui(plots)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll_wal)
        self._timer.start(poll_interval_ms)

        self._signals.data_updated.connect(self._refresh_plots)
        self._signals.run_complete.connect(self._on_run_complete)

    # ── UI construction ───────────────────────────────────────────────────────

    def _build_ui(self, plots: list[dict]) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)

        # Status bar
        status_row = QHBoxLayout()
        self._status_label = QLabel("Running...")
        self._point_label  = QLabel("Points: 0")
        status_row.addWidget(self._status_label)
        status_row.addStretch()
        status_row.addWidget(self._point_label)
        root.addLayout(status_row)

        # Plot grid
        self._panels: list[_PlotPanel] = []
        plot_row = QHBoxLayout()
        for spec in plots:
            panel = _PlotPanel(spec)
            self._panels.append(panel)
            plot_row.addWidget(panel)
        root.addLayout(plot_row)

        # Controls
        ctrl_row = QHBoxLayout()
        ctrl_row.addStretch()

        self._pause_btn = QPushButton("Pause")
        self._pause_btn.setMinimumWidth(80)
        self._pause_btn.clicked.connect(self._toggle_pause)

        self._abort_btn = QPushButton("Abort")
        self._abort_btn.setMinimumWidth(80)
        self._abort_btn.setStyleSheet("QPushButton { color: red; }")
        self._abort_btn.clicked.connect(self._on_abort)

        ctrl_row.addWidget(self._pause_btn)
        ctrl_row.addWidget(self._abort_btn)
        root.addLayout(ctrl_row)

    # ── WAL polling ───────────────────────────────────────────────────────────

    def _poll_wal(self) -> None:
        if self._paused:
            return
        if not self._wal_path.exists():
            return

        records = []
        try:
            with self._wal_path.open() as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            records.append(json.loads(line))
                        except json.JSONDecodeError:
                            pass
        except OSError:
            return

        self._records = records
        self._signals.data_updated.emit()

    def _refresh_plots(self) -> None:
        records = self._records
        if self._active_layout:
            records = [r for r in records if r.get("group") == self._active_layout]

        for panel in self._panels:
            panel.update_data(records)

        self._point_label.setText(f"Points: {len(self._records)}")

    # ── Controls ──────────────────────────────────────────────────────────────

    def _toggle_pause(self) -> None:
        self._paused = not self._paused
        self._pause_btn.setText("Resume" if self._paused else "Pause")
        self._status_label.setText("Paused" if self._paused else "Running...")

    def _on_abort(self) -> None:
        self._aborted = True
        self._status_label.setText("Aborting...")
        self._abort_btn.setEnabled(False)

    def _on_run_complete(self) -> None:
        self._timer.stop()
        self._status_label.setText("Complete")
        self._pause_btn.setEnabled(False)
        self._abort_btn.setEnabled(False)
        self._poll_wal()   # final refresh

    # ── Public API ────────────────────────────────────────────────────────────

    def switch_layout(self, layout_name: str) -> None:
        """Called by ctx.plot.switch() to filter plots by group name."""
        self._active_layout = layout_name

    @property
    def is_paused(self) -> bool:
        return self._paused

    @property
    def is_aborted(self) -> bool:
        return self._aborted

    def notify_complete(self) -> None:
        """Called by the runner when the test finishes."""
        self._signals.run_complete.emit()


# ── Launch helper (called from runner if GUI enabled) ─────────────────────────

def launch_live_plot(
    wal_path: Path,
    plots:    list[dict],
) -> tuple[QApplication, LivePlotWindow]:
    """Create and show the live plot window. Returns (app, window)."""
    app    = QApplication.instance() or QApplication([])
    window = LivePlotWindow(wal_path=wal_path, plots=plots)
    window.show()
    return app, window
