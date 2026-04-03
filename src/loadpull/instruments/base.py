"""
Base Instrument ABC.

All instrument drivers must subclass this and implement every
abstract method. The is_connected property is managed by drivers
by setting self._connected after connect() / disconnect().
"""

from abc import ABC, abstractmethod


class Instrument(ABC):

    def __init__(self):
        self._connected: bool = False

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    @abstractmethod
    def connect(self) -> None:
        """Open connection to the instrument."""

    @abstractmethod
    def disconnect(self) -> None:
        """Close connection to the instrument."""

    # ── Identity ──────────────────────────────────────────────────────────────

    @abstractmethod
    def identify(self) -> str:
        """Return the instrument identification string (e.g. *IDN? response)."""

    # ── State management ──────────────────────────────────────────────────────

    @abstractmethod
    def reset(self) -> None:
        """Return instrument to a known default state."""

    @abstractmethod
    def clear(self) -> None:
        """Clear the instrument error queue and status registers."""

    @abstractmethod
    def check_errors(self) -> list[str]:
        """Query and return any pending error messages from the instrument.

        Returns an empty list if no errors are present.
        """

    # ── Context manager support ───────────────────────────────────────────────

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.disconnect()
        return False  # never suppress exceptions

    # ── Properties ────────────────────────────────────────────────────────────

    @property
    def is_connected(self) -> bool:
        return self._connected

    def __repr__(self) -> str:
        status = "connected" if self._connected else "disconnected"
        return f"{self.__class__.__name__}({status})"
