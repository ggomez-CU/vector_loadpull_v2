"""
Focus Microwaves CCMT (Compact Coaxial Mechanical Tuner) driver.

Communicates via a telnet-style ASCII protocol over TCP (default port 23)
using VISA SOCKET transport. The controller terminates every response with
the prompt string 'CCMT->' and echoes commands back at the start of each
response. Two axes are used: A1 (x) and A3 (y).

YAML bench config example:
    source_tuner:
      driver: FocusCCMT
      resource: "TCPIP0::10.0.0.2::23::SOCKET"
      timeout_s: 10.0
"""

from __future__ import annotations

import re
import time

from loadpull.core.exceptions import TimeoutError
from loadpull.core.registry import registry
from loadpull.instruments.tuner.interface import Tuner, TunerLimits, TunerPosition

# Matches axis rows from CONFIG? table: "#N\tMotor\tInit\tTop\t..."
_AXIS_RE = re.compile(r'^#(\d+)\t\d+\t\d+\t(\d+)\t', re.MULTILINE)


class FocusCCMT(Tuner):

    # Transport defaults — used by the runner when not overridden in bench YAML.
    READ_TERMINATOR  = "CCMT->"
    WRITE_TERMINATOR = "\r\n"

    def __init__(self, transport):
        super().__init__()
        self._t = transport

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def connect(self) -> None:
        self._t.connect()
        # Consume the initial CCMT-> prompt sent on connection.
        self._t.read()
        self._connected = True

    def disconnect(self) -> None:
        self._t.disconnect()
        self._connected = False

    # ── Identity / state ──────────────────────────────────────────────────────

    def identify(self) -> str:
        """Return the Model line from CONFIG? (VER is not a valid command)."""
        resp = self._query("CONFIG?").strip()
        for line in resp.split("\r\n"):
            if line.strip().startswith("Model:"):
                return line.strip()
        return resp.split("\r\n")[0] if resp else ""

    def reset(self) -> None:
        """Home the tuner."""
        self._query("INIT")
        self.wait_until_settled(timeout_s=120.0)

    def clear(self) -> None:
        pass  # No error queue on Focus CCMT

    def check_errors(self) -> list[str]:
        return []

    # ── Transport helper ──────────────────────────────────────────────────────

    def _query(self, command: str) -> str:
        """Send command and return its response, discarding any unsolicited data.

        The controller echoes each command at the start of its response.
        After a move the controller may push an async status update before
        responding to the next command — this method drains those and returns
        only the response whose first line matches the command we sent.
        """
        self._t.write(command)
        for _ in range(8):
            resp       = self._t.read().strip()
            first_line = resp.split("\r\n")[0].strip()
            if first_line == command.strip():
                return resp
        return resp   # return whatever arrived last

    # ── Motion ────────────────────────────────────────────────────────────────

    def move_to(self, position: TunerPosition, wait: bool = True) -> None:
        resp = self._query(f"POS A1={position.x:.0f} A3={position.y:.0f}")
        if "Result=-1" in resp:
            raise RuntimeError(f"POS command rejected by controller: {resp!r}")
        if wait:
            self.wait_until_settled()

    def wait_until_settled(self, timeout_s: float = 30.0) -> None:
        """Poll STATUS? until settled or timeout."""
        deadline = time.monotonic() + timeout_s
        status   = ""
        while time.monotonic() < deadline:
            status = self._query("STATUS?").strip()
            upper  = status.upper().replace(" ", "")
            if "RESULT=0" in upper and "BUSY" not in upper and "MOVING" not in upper:
                return
            time.sleep(0.2)
        raise TimeoutError(
            f"Tuner did not settle within {timeout_s}s — last status: {status!r}"
        )

    # ── State ─────────────────────────────────────────────────────────────────

    def get_position(self) -> TunerPosition:
        """Query position. Response: 'POS: A1=<x> A2=<y> A3=<z>'"""
        resp = self._query("POS?").strip()
        m = re.search(r'A1=(\d+).*?A3=(\d+)', resp, re.DOTALL)
        if not m:
            raise RuntimeError(f"Cannot parse POS? response: {resp!r}")
        return TunerPosition(x=float(m.group(1)), y=float(m.group(2)))

    def get_limits(self) -> TunerLimits:
        """Parse axis limits from CONFIG? table. Uses axes 1 (x) and 3 (y)."""
        resp = self._query("CONFIG?").strip()
        axes: dict[int, float] = {
            int(m.group(1)): float(m.group(2))
            for m in _AXIS_RE.finditer(resp)
        }
        if 1 not in axes or 3 not in axes:
            raise RuntimeError(
                f"Cannot parse axis limits from CONFIG? response: {resp!r}"
            )
        return TunerLimits(
            x_min=0.0, x_max=axes[1],
            y_min=0.0, y_max=axes[3],
        )


registry.register("FocusCCMT", FocusCCMT)
