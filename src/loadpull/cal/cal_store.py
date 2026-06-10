"""
CalStore — manages cal file discovery, loading, and accumulation.

Cal files live in the project calfiles/ directory.
Each cal file is a JSON file produced by the tuner cal fitting math.
"""

from __future__ import annotations

import json
from pathlib import Path

from loadpull.core.exceptions import CalFileNotFoundError


class CalStore:

    def __init__(self, calfiles_dir: Path):
        self._dir              = Path(calfiles_dir)
        self._pending: dict[str, list[dict]] = {}  # name → accumulated raw points

    def load(self, name: str):
        """Load a cal file by name (without .json extension).

        Returns a TunerCal2D or PowerCal instance depending on the file schema.
        """
        # Accept name with or without extension
        if name.endswith(".json"):
            path = self._dir / name
        else:
            path = self._dir / f"{name}.json"

        if not path.exists():
            available = [p.stem for p in self._dir.glob("*.json")]
            raise CalFileNotFoundError(
                f"Cal file '{name}' not found in {self._dir}.\n"
                f"Available: {sorted(available)}"
            )

        data   = json.loads(path.read_text())
        schema = data.get("schema", "")
        if "tuner_cal_2d" in schema:
            from loadpull.cal.tuner_cal_2d import TunerCal2D
            return TunerCal2D.from_dict(data)
        if "vna_power_cal" in schema:
            from loadpull.cal.vna_power_cal import VnaPowerCal
            return VnaPowerCal.from_dict(data)
        if "power_cal" in schema:
            from loadpull.cal.power_cal import PowerCal
            return PowerCal.from_dict(data)
        raise ValueError(
            f"Unrecognised cal schema '{schema}' in {path.name}. "
            f"Expected 'loadpull.tuner_cal_2d.v1', 'loadpull.power_cal.v1', "
            f"or 'loadpull.vna_power_cal.v1'."
        )

    def record(self, name: str, **kwargs) -> None:
        """Accumulate a raw cal measurement point under name."""
        self._pending.setdefault(name, []).append(kwargs)

    def fit_and_save_2d(self, name: str) -> Path:
        """Fit accumulated points for name using the 2D grid method and save to calfiles/.

        Returns the path of the saved cal file.
        """
        from loadpull.cal.tuner_cal_2d import fit_tuner_cal_2d

        points = self._pending.get(name)
        if not points:
            raise ValueError(
                f"No recorded points for cal '{name}'. "
                f"Call ctx.cal.record('{name}', ...) before fit_and_save_2d()."
            )

        self._dir.mkdir(parents=True, exist_ok=True)
        cal_data = fit_tuner_cal_2d(points)
        path     = self._dir / f"{name}.json"
        path.write_text(json.dumps(cal_data, indent=2))
        self._pending.pop(name, None)
        return path

    def fit_and_save_power(self, name: str, meter_name: str = "") -> Path:
        """Fit accumulated points for name as a power coupling cal and save to calfiles/.

        Returns the path of the saved cal file.
        """
        from loadpull.cal.power_cal import fit_power_cal

        points = self._pending.get(name)
        if not points:
            raise ValueError(
                f"No recorded points for cal '{name}'. "
                f"Call ctx.cal.record('{name}', ...) before fit_and_save_power()."
            )

        self._dir.mkdir(parents=True, exist_ok=True)
        cal_data = fit_power_cal(points, meter_name=meter_name)
        path     = self._dir / f"{name}.json"
        path.write_text(json.dumps(cal_data, indent=2))
        self._pending.pop(name, None)
        return path

    def fit_and_save_vna_power(
        self,
        name:            str,
        vna_port:        int   = 1,
        noise_floor_dbm: float = -20.0,
        meter_name:      str   = "",
    ) -> Path:
        """Fit accumulated points as a VNA port-power cal and save to calfiles/.

        Points must have been recorded with keys: freq_hz, vna_port_dbm, ref_dut_dbm.
        Returns the path of the saved cal file.
        """
        from loadpull.cal.vna_power_cal import fit_vna_power_cal

        points = self._pending.get(name)
        if not points:
            raise ValueError(
                f"No recorded points for cal '{name}'. "
                f"Call ctx.cal.record('{name}', ...) before fit_and_save_vna_power()."
            )

        self._dir.mkdir(parents=True, exist_ok=True)
        cal_data = fit_vna_power_cal(
            points,
            vna_port        = vna_port,
            noise_floor_dbm = noise_floor_dbm,
            meter_name      = meter_name,
        )
        path = self._dir / f"{name}.json"
        path.write_text(json.dumps(cal_data, indent=2))
        self._pending.pop(name, None)
        return path

    # ── Archived implementations ──────────────────────────────────────────────
    # fit_and_save()       — 1D parametric model (tuner_cal.py)    archived
    # fit_and_save_interp() — interp model (tuner_cal_interp.py)   archived
