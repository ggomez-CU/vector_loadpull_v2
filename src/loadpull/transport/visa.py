"""
VISA transport.

Used for instruments on GPIB, USB-TMC, or VXI-11.
Requires pyvisa: pip install loadpull[visa]
"""

import logging

from loadpull.core.exceptions import (
    ConfigurationError,
    ConnectionError,
    TimeoutError,
    CommandError,
)

try:
    import pyvisa
    _VISA_AVAILABLE = True
except ImportError:
    _VISA_AVAILABLE = False

_log = logging.getLogger(__name__)


class VisaTransport:

    def __init__(
        self,
        resource:          str,
        default_timeout_s: float       = 10.0,
        read_terminator:   str | None  = None,
        write_terminator:  str | None  = None,
    ):
        if not _VISA_AVAILABLE:
            raise ConfigurationError(
                "VISA transport requested but pyvisa is not installed.\n"
                "Install it with:  pip install loadpull[visa]"
            )
        self._resource        = resource
        self._default_timeout = default_timeout_s
        self._read_term       = read_terminator
        self._write_term      = write_terminator
        self._inst            = None
        self._rm              = None

    # ── Connection ────────────────────────────────────────────────────────────

    def connect(self) -> None:
        try:
            self._rm   = pyvisa.ResourceManager()
            self._inst = self._rm.open_resource(self._resource)
            self._inst.timeout = int(self._default_timeout * 1000)  # ms
            if self._read_term  is not None:
                self._inst.read_termination  = self._read_term
            if self._write_term is not None:
                self._inst.write_termination = self._write_term
        except pyvisa.errors.VisaIOError as e:
            raise ConnectionError(
                f"Failed to open VISA resource '{self._resource}' — {e}"
            ) from e

    def disconnect(self) -> None:
        if self._inst is not None:
            try:
                self._inst.close()
            except Exception:
                pass
            self._inst = None
        if self._rm is not None:
            try:
                self._rm.close()
            except Exception:
                pass
            self._rm = None

    # ── I/O ───────────────────────────────────────────────────────────────────

    def device_clear(self) -> None:
        """Send a device clear (VI_CLEAR / GPIB SDC) to reset the instrument interface."""
        if self._inst is not None:
            try:
                self._inst.clear()
            except Exception:
                pass

    def write(self, command: str) -> None:
        self._assert_connected()
        try:
            self._inst.write(command)
        except pyvisa.errors.VisaIOError as e:
            raise CommandError(f"Write failed on '{self._resource}': {e}") from e

    def query(self, command: str, timeout_s: float | None = None) -> str:
        self._assert_connected()
        self._set_timeout(timeout_s)
        try:
            return self._inst.query(command).strip()
        except pyvisa.errors.VisaIOError as e:
            if "timeout" in str(e).lower():
                timeout = timeout_s or self._default_timeout
                msg = f"TIMEOUT querying '{self._resource}' after {timeout}s  (cmd: {command!r})"
                _log.warning(msg, stack_info=True)
                raise TimeoutError(msg) from e
            raise CommandError(
                f"Query failed on '{self._resource}': {e}"
            ) from e
        finally:
            self._set_timeout(None)  # restore default

    def read(self, timeout_s: float | None = None) -> str:
        self._assert_connected()
        self._set_timeout(timeout_s)
        try:
            return self._inst.read().strip()
        except pyvisa.errors.VisaIOError as e:
            if "timeout" in str(e).lower():
                timeout = timeout_s or self._default_timeout
                msg = f"TIMEOUT reading '{self._resource}' after {timeout}s"
                if timeout > 1.0:   # suppress expected drain timeouts (< 1s)
                    _log.warning(msg, stack_info=True)
                raise TimeoutError(msg) from e
            raise CommandError(f"Read failed on '{self._resource}': {e}") from e
        finally:
            self._set_timeout(None)

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _assert_connected(self) -> None:
        if self._inst is None:
            raise ConnectionError(
                f"Not connected to '{self._resource}' — call connect() first"
            )

    def _set_timeout(self, timeout_s: float | None) -> None:
        if self._inst is not None:
            t = timeout_s if timeout_s is not None else self._default_timeout
            self._inst.timeout = int(t * 1000)

    def __repr__(self) -> str:
        return f"VisaTransport({self._resource})"
