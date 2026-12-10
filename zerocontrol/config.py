"""JSON persistence for calibration, remap profiles, and macros."""
from __future__ import annotations

import json
import os
from pathlib import Path


def default_config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(
        os.path.expanduser("~"), ".config"
    )
    return Path(base) / "zerocontrol" / "config.json"


class Config:
    """Reads and writes the ZeroControl state file."""

    def __init__(self, path: str | os.PathLike | None = None):
        self.path = Path(path) if path else default_config_path()

    def load(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def save(self, mapper) -> None:
        data = {
            "thresholds": mapper.save_thresholds(),
            "remaps": mapper.save_remap_profiles(),
            "macros": mapper.save_macros(),
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )

    def apply(self, mapper) -> None:
        data = self.load()
        if isinstance(data.get("thresholds"), dict):
            mapper.load_thresholds(data["thresholds"])
        if isinstance(data.get("remaps"), dict):
            mapper.load_remap_profiles(data["remaps"])
        if isinstance(data.get("macros"), dict):
            mapper.load_macros(data["macros"])
