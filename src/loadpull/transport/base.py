"""
Transport protocol definition.

A Transport handles raw string I/O with an instrument.
It knows nothing about SCPI semantics — that is the driver's concern.
"""

from typing import Protocol, runtime_checkable


@runtime_checkable
class Transport(Protocol):

    def connect(self) -> None:
        """Open the physical connection."""
        ...

    def disconnect(self) -> None:
        """Close the physical connection."""
        ...

    def write(self, command: str) -> None:
        """Send a command string. No response expected."""
        ...

    def query(self, command: str, timeout_s: float | None = None) -> str:
        """Send a command and return the response string.

        Args:
            command:   SCPI command string.
            timeout_s: Override the default timeout for this call only.
                       Pass None to use the instrument's default timeout.
        """
        ...

    def read(self, timeout_s: float | None = None) -> str:
        """Read a response without sending a command first.

        Args:
            timeout_s: Override the default timeout for this call only.
        """
        ...
