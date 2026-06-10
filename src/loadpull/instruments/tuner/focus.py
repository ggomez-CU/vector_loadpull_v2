"""
Focus Microwaves CCMT (Compact Coaxial Mechanical Tuner) driver.

Communicates via a telnet-style ASCII protocol over TCP (default port 23)
using VISA SOCKET transport. The controller terminates every response with
the prompt string 'CCMT->' and echoes commands back at the start of each
response.

Three axes (CCMT 1808):
  A1 (x)      — probe insertion depth.  Controls |Γ|: deeper = higher magnitude.
  A2 (y_low)  — below-cutoff carriage.  Controls phase at frequencies below the
                 slabline cutoff. Roughly proportional to Γ phase at low freqs.
  A3 (y_high) — above-cutoff carriage.  Controls phase at frequencies above the
                 slabline cutoff. Roughly proportional to Γ phase at high freqs.

Only one Y carriage is electrically active per frequency band. The inactive
carriage should be parked at 0.

YAML bench config example:
    source_tuner:
      driver: FocusCCMT
      resource: "TCPIP0::10.0.0.2::23::SOCKET"
      timeout_s: 10.0
"""

from __future__ import annotations

import functools
import logging
import re
import time

from loadpull.core.exceptions import TimeoutError
from loadpull.core.registry import registry
from loadpull.instruments.tuner.interface import Tuner, TunerLimits, TunerPosition

_log = logging.getLogger(__name__)


def _retry(n: int = 3, delay: float = 0.2):
    """Retry decorator — retries on any exception up to n times."""
    def deco(fn):
        @functools.wraps(fn)
        def wrap(*args, **kwargs):
            last: Exception | None = None
            for _ in range(n):
                try:
                    return fn(*args, **kwargs)
                except Exception as e:
                    last = e
                    time.sleep(delay)
            raise last  # type: ignore[misc]
        return wrap
    return deco


class FocusCCMT(Tuner):

    READ_TERMINATOR  = "CCMT->"
    WRITE_TERMINATOR = "\r\n"

    def __init__(self, transport):
        super().__init__()
        self._t          = transport
        self._axis_limits:   dict[int, float] = {}
        self._step_size:     float            = 1.0
        self._crossover_hz:  float | None     = None

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def connect(self) -> None:
        self._t.connect()
        self._preset()       # _preset starts with _clearbuffer
        info = self._config_info()
        self._axis_limits  = info["axis_limits"]
        self._step_size    = info["step_um"]
        cross = info.get("crossover_mhz")
        self._crossover_hz = cross * 1e6 if cross is not None else None
        _log.info("config: sn=%s  step=%.1f µm  crossover=%s MHz  limits=%s",
                  info.get("sn"), info.get("step_um"),
                  f"{cross:.1f}" if cross is not None else "NOT FOUND",
                  self._axis_limits)
        self._connected    = True

    def disconnect(self) -> None:
        self._t.disconnect()
        self._connected = False

    # ── Identity ──────────────────────────────────────────────────────────────

    def identify(self) -> str:
        try:
            ret = self._query("CONFIG?")
            return ret.splitlines()[0].strip() if ret else ""
        except Exception:
            return "Unknown Config."

    def reset(self) -> None:
        """Home the tuner (INIT moves all axes to 0)."""
        self._preset()

    def clear(self) -> None:
        pass

    def check_errors(self) -> list[str]:
        return []

    # ── Low-level transport ───────────────────────────────────────────────────

    def _clearbuffer(self) -> None:
        """Drain any unsolicited data sitting in the receive buffer.

        Uses a very short timeout so an empty buffer returns quickly without
        filling the log with spurious timeout warnings.
        """
        try:
            self._t.read(timeout_s=0.2)
        except Exception:
            pass

    @_retry(n=3, delay=0.1)
    def _write(self, cmd: str) -> None:
        self._t.write(cmd)

    @_retry(n=3, delay=0.2)
    def _query(self, cmd: str) -> str:
        self._t.write(cmd)
        return self._t.read()

    # ── Internal init ─────────────────────────────────────────────────────────

    def _preset(self) -> None:
        """Clear buffer, send INIT, wait for the controller to be ready."""
        self._clearbuffer()
        self._write("INIT")
        self.wait_until_settled(timeout_s=120.0)
        self._clearbuffer()

    # ── Status ────────────────────────────────────────────────────────────────

    def _status_code(self) -> int:
        """Return numeric status (0 = ready). Treats comms errors as not-ready.

        Uses a direct write + short-timeout read rather than the retry-wrapped
        _query — status polling has its own retry loop in wait_until_settled,
        so per-attempt retries would multiply the timeout (n × transport_timeout)
        while the tuner is busy homing or moving.
        """
        try:
            self._t.write("STATUS?")
            ret = self._t.read(timeout_s=0.5)
        except Exception:
            return 1
        m = re.search(r"(?:STATUS|Result)\s*[:=]\s*0x([0-9A-Fa-f]+)", ret)
        return int(m.group(1), 16) if m else 1

    def wait_until_settled(self, timeout_s: float = 120.0, poll_s: float = 0.25) -> None:
        """Poll STATUS? until ready or timeout.

        Logs a warning every 30 s while waiting. Does not issue any move
        commands — only STATUS? is polled.
        """
        deadline     = time.monotonic() + timeout_s
        next_warn_at = time.monotonic() + 30.0

        while time.monotonic() < deadline:
            code = self._status_code()
            if code == 0:
                return
            # Drain any async pushes from the controller
            self._clearbuffer()

            now = time.monotonic()
            if now >= next_warn_at:
                elapsed = timeout_s - (deadline - now)
                _log.warning("tuner still settling after %.0fs (status=0x%02X)", elapsed, code)
                next_warn_at = now + 30.0

            time.sleep(poll_s)

        raise TimeoutError(
            f"Tuner did not settle within {timeout_s}s (last status=0x{self._status_code():02X})"
        )

    # ── Motion ────────────────────────────────────────────────────────────────

    def move_to(self, position: TunerPosition, wait: bool = True) -> None:
        """Move all three axes in one command, skipping axes within step tolerance."""
        cur    = self._raw_position()
        limits = self.get_limits()

        # Clamp to limits
        x      = max(limits.x_min,      min(limits.x_max,      position.x))
        y_low  = max(limits.y_low_min,  min(limits.y_low_max,  position.y_low))
        y_high = max(limits.y_high_min, min(limits.y_high_max, position.y_high))

        # Use current position for axes whose requested move is below step threshold
        if abs(x      - cur.x)      < self._step_size: x      = cur.x
        if abs(y_low  - cur.y_low)  < self._step_size: y_low  = cur.y_low
        if abs(y_high - cur.y_high) < self._step_size: y_high = cur.y_high

        resp = self._query(
            f"POS 1 {x:.0f} 2 {y_low:.0f} 3 {y_high:.0f}"
        )
        if "Result=-1" in resp or "Error" in resp:
            raise RuntimeError(f"POS command rejected: {resp!r}")

        if wait:
            self.wait_until_settled()

    # ── State ─────────────────────────────────────────────────────────────────

    def _parse_position(self, ret: str) -> TunerPosition:
        """Parse a POS? response string into a TunerPosition."""
        m1 = re.search(r"A1=(\d+)", ret) or re.search(r"#1\t1\t(\d+)", ret)
        m2 = re.search(r"A2=(\d+)", ret) or re.search(r"#2\t2\t(\d+)", ret)
        m3 = re.search(r"A3=(\d+)", ret) or re.search(r"#3\t3\t(\d+)", ret)
        if not m1 or not m2 or not m3:
            raise RuntimeError(f"Cannot parse POS? response: {ret!r}")
        return TunerPosition(
            x      = float(m1.group(1)),
            y_low  = float(m2.group(1)),
            y_high = float(m3.group(1)),
        )

    def _raw_position(self) -> TunerPosition:
        """Query position without waiting for settle — for internal use only."""
        return self._parse_position(self._query("POS?"))

    def get_position(self) -> TunerPosition:
        """Wait for settled, then query position."""
        self.wait_until_settled()
        return self._parse_position(self._query("POS?"))

    def get_limits(self) -> TunerLimits:
        if not self._axis_limits:
            info = self._config_info()
            self._axis_limits = info["axis_limits"]
            self._step_size   = info["step_um"]
        if not all(a in self._axis_limits for a in (1, 2, 3)):
            raise RuntimeError(
                f"Could not determine axis limits. Parsed: {self._axis_limits}"
            )
        return TunerLimits(
            x_min=0.0,      x_max=self._axis_limits[1],
            y_low_min=0.0,  y_low_max=self._axis_limits[2],
            y_high_min=0.0, y_high_max=self._axis_limits[3],
        )

    def get_crossover_hz(self) -> float | None:
        """Return the slabline crossover frequency in Hz, or None if not reported."""
        return self._crossover_hz

    # ── Config parsing ────────────────────────────────────────────────────────

    def _config_info(self) -> dict:
        """Query CONFIG? and parse serial, step size, crossover, and axis limits."""
        cfg = self._query("CONFIG?")

        m_sn    = re.search(r"SN#\s*:?\s*([\w-]+)", cfg, re.IGNORECASE)
        m_step  = re.search(r"Step\s*Size\s*[:=]\s*([\d.]+)", cfg, re.IGNORECASE)
        m_cross = re.search(r"CrossOver\s*:?\s*([\d.]+)\s*MHz", cfg, re.IGNORECASE)

        axis_limits = self._parse_axis_limits(cfg)

        return {
            "sn":            m_sn.group(1)           if m_sn    else None,
            "step_um":       float(m_step.group(1))  if m_step  else 1.0,
            "crossover_mhz": float(m_cross.group(1)) if m_cross else None,
            "axis_limits":   axis_limits,
        }

    @staticmethod
    def _parse_axis_limits(config_text: str) -> dict[int, float]:
        """Parse axis travel limits from CONFIG? response.

        Tries header-driven table first (Axis + Limit columns), then falls
        back to legacy A1=/A2=/A3= tokens.
        """
        def _norm(s: str) -> str:
            return re.sub(r"[^a-z0-9]+", "", s.lower())

        lines = [ln.strip() for ln in config_text.splitlines() if ln.strip()]

        # ── Header-driven table ───────────────────────────────────────────────
        for i, ln in enumerate(lines):
            cols = re.split(r"\s+", ln)
            keys = [_norm(c) for c in cols]
            if any(k.startswith("axis") for k in keys) and "limit" in keys:
                axis_idx  = next(j for j, k in enumerate(keys) if k.startswith("axis"))
                limit_idx = next(j for j, k in enumerate(keys) if k == "limit")
                out: dict[int, float] = {}
                for row in lines[i + 1:]:
                    parts = re.split(r"\s+", row)
                    if len(parts) <= max(axis_idx, limit_idx):
                        continue
                    m_ax  = re.search(r"#?(\d+)", parts[axis_idx])
                    m_lim = re.match(r"(\d+)", parts[limit_idx])
                    if m_ax and m_lim:
                        out[int(m_ax.group(1))] = float(m_lim.group(1))
                if out:
                    return out

        # ── Legacy A1=/A2=/A3= tokens ─────────────────────────────────────────
        out = {}
        for tag, num in (("A1", 1), ("A2", 2), ("A3", 3)):
            m = re.search(rf"{tag}=(\d+)", config_text)
            if m:
                out[num] = float(m.group(1))
        return out


registry.register("FocusCCMT", FocusCCMT)
