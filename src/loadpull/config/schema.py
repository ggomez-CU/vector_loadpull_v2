"""
Pydantic models for bench YAML validation.

All validation happens at load time — missing fields or wrong types
produce clear errors before any instrument connection is attempted.
"""

from pydantic import BaseModel, field_validator, model_validator
from pydantic import ConfigDict


class InstrumentConfig(BaseModel):
    """Configuration for a single instrument entry in the bench YAML."""

    model_config = ConfigDict(extra="ignore")

    driver:    str
    resource:  str
    timeout_s: float = 10.0

    # Multi-channel supply fields
    channel: int | None = None

    # VNA port assignments
    input_port:     int | None = None   # port the DUT input is connected to
    output_port:    int | None = None   # port the DUT output is connected to
    generator_port: int | None = None   # port that drives the stimulus (defaults to input_port)

    # Custom transport terminators (non-SCPI instruments, e.g. Focus CCMT)
    read_terminator:  str | None = None
    write_terminator: str | None = None

    def address_str(self) -> str:
        return self.resource

    def address_with_channel(self) -> str:
        if self.channel is not None:
            return f"{self.resource}  ch.{self.channel}"
        return self.resource


class TimingConfig(BaseModel):
    """Timing hints used by preflight to estimate run duration."""
    seconds_per_point: float = 2.0


class BenchConfig(BaseModel):
    """Top-level bench YAML model."""

    name:        str
    instruments: dict[str, InstrumentConfig]
    timing:      TimingConfig = TimingConfig()

    # Power meter noise floor, in dBm at the meter's own input — readings
    # below this are unreliable and test scripts should fall back to a
    # VNA-based power cal instead. Same physical instrument on every
    # coupled port, so this is a single bench-wide value.
    #
    # NOTE on PM vs. VNA-cal power under mismatch: the directional couplers
    # feeding the power meters have finite directivity. Under significant
    # load mismatch, the reflected wave leaks into the meter's "forward"
    # reading, so the PM-based DUT-plane power becomes unreliable even when
    # it is well above this floor. Load-pull test scripts therefore treat
    # the VNA-cal-based power as ground truth for pin/pout/gain at any
    # non-matched impedance point (load tuner away from home), not just
    # when the PM is below this floor. See pin_source/pout_source and
    # *_pm_vna_diff_db/_disagree fields recorded by those scripts.
    power_meter_floor_dbm: float | None = None

    # Fixed external attenuator pads inserted between the VNA/meter coupler
    # and the DUT reference plane that are NOT accounted for in the
    # power/VNA cals (e.g. a pad added for device protection after cal was
    # run). Recorded to manifest.json so runs are traceable. dB, default 0.0
    # (no extra pad).
    dut_input_attenuator_db:  float = 0.0
    dut_output_attenuator_db: float = 0.0

    @field_validator("instruments")
    @classmethod
    def instruments_not_empty(cls, v):
        if not v:
            raise ValueError("Bench must declare at least one instrument")
        return v
