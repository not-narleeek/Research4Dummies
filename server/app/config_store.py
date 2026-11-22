"""App configuration paths (allow R4D_CONFIG_DIR / R4D_DATA_DIR overrides)."""

import json
import os
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("R4D_CONFIG_DIR", Path.home() / ".config" / "r4d"))
DATA_DIR = Path(os.environ.get("R4D_DATA_DIR", Path.home() / ".local" / "share" / "r4d"))
CONFIG_FILE = CONFIG_DIR / "config.json"


def read_config() -> dict:
    try:
        return json.loads(CONFIG_FILE.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def write_config(cfg: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2))
