"""
PlotBackend protocol — the only GUI type the runner ever sees.

Any live-plot implementation (Dash, Qt, Textual, ...) must satisfy
this protocol. The runner imports nothing else from the gui package.

Data contract
-------------
The WAL file (wal.jsonl) is the sole channel between the runner and
the backend. Each line is a JSON object written by ResultWriter:

    {"group": "sparams", "freq_hz": 5e9, "S11_real": ..., "S11_imag": ...}

The backend reads this file on its own polling interval. No other
shared state exists between the runner and the backend.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable


@runtime_checkable
class PlotBackend(Protocol):
    """Minimal interface all live-plot backends must implement."""

    @property
    def is_aborted(self) -> bool:
        """True if the user has requested an abort from the GUI."""
        ...

    def await_confirmation(self, info: dict, plots: list[dict]) -> bool:
        """Show the preflight report and wait for the user to confirm or cancel.

        Args:
            info:  Preflight data dict with keys: test_name, bench_name, mock,
                   instruments, shutdown_lines, point_count, estimated_str,
                   seconds_per_point, run_dir.
            plots: The PLOTS list from the test script module.

        Opens the viewer, displays the preflight report, and blocks until the
        user clicks Run or Cancel.

        Returns:
            True if the user clicked Run, False if they clicked Cancel.
        """
        ...

    def start(self, wal_path: Path) -> None:
        """Switch the viewer from preflight to running mode.

        Called after the run directory has been created and confirmed.
        The server is already running from await_confirmation().

        Implementations must return promptly — do not block here.
        """
        ...

    def stop(self) -> None:
        """Shut down the backend cleanly.

        Called in the runner's finally block. Must not raise.
        """
        ...

    def notify_complete(self) -> None:
        """Notify the backend that the test has finished.

        Called before stop(). Lets the backend update its UI to show
        a completed state before the user closes the window.
        """
        ...
