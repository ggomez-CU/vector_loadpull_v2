"""
Framework-wide exception hierarchy.

All instrument drivers must raise these exceptions rather than
leaking transport-level errors (socket.timeout, pyvisa errors, etc.)
into test scripts.
"""


class LoadPullError(Exception):
    """Base for all loadpull framework errors."""


# ── Instrument errors ─────────────────────────────────────────────────────────

class InstrumentError(LoadPullError):
    """Base for all instrument-related errors."""


class ConnectionError(InstrumentError):
    """Failed to connect to or communicate with an instrument."""


class TimeoutError(InstrumentError):
    """Instrument did not respond within the allowed time."""


class CommandError(InstrumentError):
    """Instrument rejected or failed to execute a command."""


class InstrumentStateError(InstrumentError):
    """Method called when instrument is in an invalid state.

    Example: calling measure_sparams() before set_rf_output(True).
    """


# ── Configuration errors ──────────────────────────────────────────────────────

class ConfigurationError(LoadPullError):
    """Invalid or missing configuration (bench YAML, project config)."""


class MissingInstrumentError(ConfigurationError):
    """Test script requires an instrument not declared in the bench YAML."""


class DriverNotFoundError(ConfigurationError):
    """Driver name in bench YAML not found in the registry."""


class DriverInterfaceMismatchError(ConfigurationError):
    """Driver does not implement the interface required by the test script."""


# ── Preflight errors ──────────────────────────────────────────────────────────

class PreflightError(LoadPullError):
    """Preflight validation failed. Run did not start."""


# ── Cal errors ────────────────────────────────────────────────────────────────

class CalError(LoadPullError):
    """Base for calibration-related errors."""


class CalFileNotFoundError(CalError):
    """Requested cal file not found in calfiles/ directory."""


class CalFitError(CalError):
    """Model fitting failed during cal generation."""


# ── Run-time errors ───────────────────────────────────────────────────────────

class AbortRequested(LoadPullError):
    """Raised by ctx.record() when the user clicks Abort in the GUI.

    The runner catches this in its finally block and proceeds with the
    normal shutdown sequence.
    """
