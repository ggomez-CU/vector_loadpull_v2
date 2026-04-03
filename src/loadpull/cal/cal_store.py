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

        Returns a TunerCal instance.
        """
        from loadpull.cal.tuner_cal import TunerCal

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

        data = json.loads(path.read_text())
        return TunerCal.from_dict(data)

    def record(self, name: str, **kwargs) -> None:
        """Accumulate a raw cal measurement point under name."""
        self._pending.setdefault(name, []).append(kwargs)

    def fit_and_save(self, name: str) -> Path:
        """Fit accumulated points for name and save to calfiles/.

        Returns the path of the saved cal file.
        """
        from loadpull.cal.tuner_cal import fit_tuner_cal

        points = self._pending.get(name)
        if not points:
            raise ValueError(
                f"No recorded points for cal '{name}'. "
                f"Call ctx.cal.record('{name}', ...) before fit_and_save()."
            )

        self._dir.mkdir(parents=True, exist_ok=True)
        cal_data = fit_tuner_cal(points)
        path     = self._dir / f"{name}.json"
        path.write_text(json.dumps(cal_data, indent=2))
        self._pending.pop(name, None)
        return path
