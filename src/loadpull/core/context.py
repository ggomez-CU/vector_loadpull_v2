"""
TestContext — the ctx object passed to run() in every test script.

Provides:
  ctx.record(group, **kwargs)    — write a measurement to the WAL
  ctx.sweep(...)                 — iterable sweep with progress tracking
  ctx.log.info/warning/error()   — structured logging
  ctx.cal.load/record/fit_and_save() — cal file access
  ctx.plot.switch()              — switch live plot layout mid-test
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from loadpull.core.results import ResultWriter
    from loadpull.cal.cal_store import CalStore
    from loadpull.config.schema import BenchConfig


# ── Logging sub-object ────────────────────────────────────────────────────────

class _Log:
    """ctx.log — structured log with severity levels."""

    def __init__(self, logger: logging.Logger):
        self._logger = logger

    def info(self, msg: str) -> None:
        self._logger.info(msg)

    def warning(self, msg: str) -> None:
        self._logger.warning(msg)

    def error(self, msg: str) -> None:
        self._logger.error(msg)


# ── Cal sub-object ────────────────────────────────────────────────────────────

class _Cal:
    """ctx.cal — cal file read and write access."""

    def __init__(self, cal_store: CalStore):
        self._store = cal_store

    def load(self, name: str):
        """Load a cal file by name from the project calfiles/ directory.

        Returns a TunerCal instance ready for inverse solve.
        """
        return self._store.load(name)

    def record(self, name: str, **kwargs) -> None:
        """Record a raw cal measurement point.

        Used in cal generation test scripts. Points are accumulated
        until fit_and_save() is called.
        """
        self._store.record(name, **kwargs)

    def fit_and_save_2d(self, name: str) -> None:
        """Fit accumulated points using the 2D grid method and save to calfiles/."""
        self._store.fit_and_save_2d(name)

    def fit_and_save_power(self, name: str, meter_name: str = "") -> None:
        """Fit accumulated power cal points and save to calfiles/."""
        self._store.fit_and_save_power(name, meter_name=meter_name)


# ── Plot sub-object ───────────────────────────────────────────────────────────

class _Plot:
    """ctx.plot — live plot control (no-op stub; layout switching is handled
    by the 'group' field in the plot spec rather than a runtime switch)."""

    def switch(self, layout_name: str) -> None:
        pass


# ── Sweep helper ──────────────────────────────────────────────────────────────

class _SweepIterator:
    """Iterable returned by ctx.sweep(). Tracks progress."""

    def __init__(
        self,
        points:    np.ndarray,
        ctx:       TestContext,
        stack_idx: int,
    ):
        self._points    = points
        self._ctx       = ctx
        self._stack_idx = stack_idx
        self._index     = 0

    def __iter__(self) -> Iterator:
        return self

    def __next__(self):
        if self._index >= len(self._points):
            self._ctx._sweep_stack.pop()
            raise StopIteration
        value = self._points[self._index]
        self._index += 1
        self._ctx._sweep_stack[self._stack_idx] = (self._index, len(self._points))
        self._ctx._sweep_progress()
        return float(value)

    def __len__(self) -> int:
        return len(self._points)


# ── TestContext ───────────────────────────────────────────────────────────────

class TestContext:

    def __init__(
        self,
        writer:       ResultWriter,
        cal_store:    CalStore,
        run_dir:      Path,
        should_abort: Callable[[], bool] | None = None,
        bench:        BenchConfig | None = None,
    ):
        self._writer       = writer
        self._run_dir      = run_dir
        self._should_abort = should_abort
        self._sweep_stack: list[tuple[int, int]] = []

        self.log   = _Log(logging.getLogger("loadpull.test"))
        self.cal   = _Cal(cal_store)
        self.plot  = _Plot()
        self.bench = bench

    # ── Results ───────────────────────────────────────────────────────────────

    def record(self, group: str, **kwargs) -> None:
        """Write one measurement row to the WAL.

        Args:
            group:   Name of the measurement group (e.g. "sparams", "dc_bias").
                     Used to organise data in the final NetCDF dataset.
            **kwargs: Measurement values. Complex values are accepted and
                      will be split into real/imag pairs in the WAL.

        Raises:
            AbortRequested: if the user has clicked Abort in the GUI.

        Example:
            ctx.record("sparams", freq_hz=5e9, S11=sp.s11, S21=sp.s21)
        """
        if self._should_abort is not None and self._should_abort():
            from loadpull.core.exceptions import AbortRequested
            raise AbortRequested("Aborted by user")
        self._writer.write(group, kwargs)

    def plot_reset(self) -> None:
        """Clear the live plots.

        Writes a sentinel to the WAL so the Dash backend discards all
        previously plotted records and starts a fresh display. Useful
        between sub-sweeps (e.g. between each tuner arc) to avoid the
        live view accumulating data from all arcs at once.

        Has no effect on the final NetCDF output — all data is still saved.
        """
        self._writer.write_reset()

    # ── Sweep ─────────────────────────────────────────────────────────────────

    def sweep(self, *args, steps: int | None = None) -> _SweepIterator:
        """Return an iterable sweep that tracks progress.

        Two call signatures:

            ctx.sweep(start, stop, steps=N)   — linear, N evenly spaced points
            ctx.sweep([1e9, 3e9, 5.5e9, ...]) — user-defined point list

        Examples:
            for freq in ctx.sweep(1e9, 6e9, steps=11): ...
            for freq in ctx.sweep([1e9, 2.4e9, 5e9, 6e9]): ...
        """
        if len(args) == 1 and hasattr(args[0], "__iter__"):
            points = np.array(args[0], dtype=float)
        elif len(args) == 2:
            start, stop = args
            n = int(steps) if steps is not None else 2
            points = np.linspace(start, stop, n)
        elif len(args) == 3:
            start, stop, n = args
            points = np.linspace(start, stop, int(n))
        else:
            raise TypeError(
                "ctx.sweep() expects ctx.sweep(start, stop, steps=N) "
                "or ctx.sweep([list of points])"
            )

        stack_idx = len(self._sweep_stack)
        self._sweep_stack.append((0, len(points)))
        return _SweepIterator(points, self, stack_idx)

    # ── Internal ──────────────────────────────────────────────────────────────

    def _sweep_progress(self) -> None:
        """Called by _SweepIterator on each step to update progress display."""
        parts = [f"{i:>{len(str(t))}}/{t}" for i, t in self._sweep_stack]
        print("  [" + "][".join(parts) + "]", end="\r", flush=True)
