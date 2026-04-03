"""
MockInstrument base class with automatic call recording.

Every method call on any mock is automatically recorded via
__getattribute__ interception — mock authors never need to
add recording boilerplate to individual methods.

The CallRecorder is used by:
  - Preflight: to print the shutdown sequence with exact values
  - Integration tests: to assert call sequences and argument values
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass
class RecordedCall:
    """A single recorded method call."""
    method:    str
    args:      tuple
    kwargs:    dict
    result:    object = None
    timestamp: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )


class CallRecorder:
    """Records all calls made to a mock instrument."""

    def __init__(self):
        self._calls: list[RecordedCall] = []

    def record(
        self,
        method: str,
        args:   tuple,
        kwargs: dict,
        result: object,
    ) -> None:
        self._calls.append(RecordedCall(method, args, kwargs, result))

    def calls_to(self, method: str) -> list[RecordedCall]:
        """All recorded calls to the named method."""
        return [c for c in self._calls if c.method == method]

    def was_called(self, method: str) -> bool:
        """True if the method was called at least once."""
        return any(c.method == method for c in self._calls)

    def call_sequence(self) -> list[str]:
        """Ordered list of method names that were called."""
        return [c.method for c in self._calls]

    def all_calls(self) -> list[RecordedCall]:
        return list(self._calls)

    def clear(self) -> None:
        self._calls.clear()


class MockInstrument:
    """
    Base for all mock instruments.

    Intercepts every public, non-dunder method call via __getattribute__,
    records it in the CallRecorder, then delegates to the real implementation.

    Subclasses implement the same ABCs as real drivers. The recording
    is completely transparent — subclass authors write normal methods.
    """

    def __init__(self):
        # Use object.__setattr__ to avoid triggering our own __getattribute__
        object.__setattr__(self, "_recorder", CallRecorder())
        object.__setattr__(self, "_state", "disconnected")

    def __getattribute__(self, name: str):
        attr = object.__getattribute__(self, name)

        # Only intercept public, callable, non-dunder methods
        if (
            callable(attr)
            and not name.startswith("_")
            and not isinstance(attr, property)
        ):
            recorder = object.__getattribute__(self, "_recorder")

            def recorded(*args, **kwargs):
                result = attr(*args, **kwargs)
                recorder.record(name, args, kwargs, result)
                return result

            return recorded

        return attr

    @property
    def recorder(self) -> CallRecorder:
        return object.__getattribute__(self, "_recorder")
