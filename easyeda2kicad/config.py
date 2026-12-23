"""Layered settings for project-mode imports.

Priority, lowest to highest:
  built-in defaults -> user config -> project config -> CLI flags

User config:    ~/.config/easyeda2kicad/config.toml  (or $XDG_CONFIG_HOME)
Project config: <project>/easyeda2kicad.toml

Neither file is ever created automatically.
"""

from __future__ import annotations

# Global imports
import copy
import logging
import os
from pathlib import Path
from typing import Any

PROJECT_CONFIG_NAME = "easyeda2kicad.toml"

DEFAULTS: dict[str, Any] = {
    "library": {
        # Paths are relative to the KiCad project directory
        "sym_lib": "lib/lib_sym/0_imported.kicad_sym",
        "fp_lib": "lib/lib_fp/0_imported.pretty",
        "model_dir": "lib/3d_models",
        "svg_dir": "lib/svgs",
        "register_tables": True,
    },
    "defaults": {
        # When no --symbol/--footprint/--3d/--svg is given, import everything
        "full": True,
        "overwrite": False,
        "use_cache": False,
    },
    # Extra symbol properties; --custom-field values override these
    "custom_fields": {},
}


def user_config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "easyeda2kicad" / "config.toml"


def _load_toml(path: Path) -> dict[str, Any]:
    try:
        import tomllib  # Python 3.11+
    except ModuleNotFoundError:
        logging.warning(f"Python 3.11+ is needed to read {path}; ignoring config file")
        return {}
    try:
        with open(path, "rb") as fh:
            data: dict[str, Any] = tomllib.load(fh)
            return data
    except (OSError, tomllib.TOMLDecodeError) as err:
        logging.warning(f"Could not read config {path}: {err}")
        return {}


def _merge(base: dict[str, Any], override: dict[str, Any]) -> None:
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value


def load_settings(
    project_dir: Path | None = None, extra_config: Path | None = None
) -> dict[str, Any]:
    """Return merged settings. `extra_config` (from --config) wins over the
    project file."""
    settings = copy.deepcopy(DEFAULTS)
    candidates = [user_config_path()]
    if project_dir is not None:
        candidates.append(project_dir / PROJECT_CONFIG_NAME)
    if extra_config is not None:
        candidates.append(extra_config)
    for path in candidates:
        if path.is_file():
            logging.debug(f"Loading config {path}")
            _merge(settings, _load_toml(path))
    return settings
