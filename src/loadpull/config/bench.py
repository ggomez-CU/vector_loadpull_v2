"""
BenchConfig loader.

Reads a bench YAML file, validates it against the Pydantic schema,
and returns a BenchConfig instance. Raises ConfigurationError with a
clear message on any validation failure.
"""

from pathlib import Path

import yaml
from pydantic import ValidationError

from loadpull.config.schema import BenchConfig
from loadpull.core.exceptions import ConfigurationError


def load_bench(path: str | Path) -> BenchConfig:
    """Load and validate a bench YAML file.

    Args:
        path: Path to the bench YAML file.

    Returns:
        Validated BenchConfig instance.

    Raises:
        ConfigurationError: If the file is missing, invalid YAML,
                            or fails schema validation.
    """
    path = Path(path).resolve()

    if not path.exists():
        raise ConfigurationError(f"Bench file not found: {path}")

    try:
        raw = yaml.safe_load(path.read_text())
    except yaml.YAMLError as e:
        raise ConfigurationError(
            f"Invalid YAML in bench file '{path.name}': {e}"
        ) from e

    if not isinstance(raw, dict):
        raise ConfigurationError(
            f"Bench file '{path.name}' must be a YAML mapping, got {type(raw).__name__}"
        )

    try:
        return BenchConfig.model_validate(raw)
    except ValidationError as e:
        # Format pydantic errors into readable messages
        lines = [f"Bench file '{path.name}' failed validation:"]
        for err in e.errors():
            loc = " → ".join(str(x) for x in err["loc"])
            lines.append(f"  {loc}: {err['msg']}")
        raise ConfigurationError("\n".join(lines)) from e
