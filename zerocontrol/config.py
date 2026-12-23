"""User settings for ZeroControl: control map, dead zone and repeat options.

The app's settings screen writes this file and the running daemon loads it
again within one rescan interval, so changes apply without a restart.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

#: Logical controls and the labels shown on the settings screen.
CONTROLS: tuple[tuple[str, str], ...] = (
    ("a", "A"),
    ("b", "B"),
    ("x", "X"),
    ("y", "Y"),
    ("lb", "LB"),
    ("rb", "RB"),
    ("lt", "LT"),
    ("rt", "RT"),
    ("select", "Select"),
    ("start", "Start"),
    ("dpad_up", "D-pad up"),
    ("dpad_down", "D-pad down"),
    ("dpad_left", "D-pad left"),
    ("dpad_right", "D-pad right"),
    ("stick_up", "Stick up"),
    ("stick_down", "Stick down"),
    ("stick_left", "Stick left"),
    ("stick_right", "Stick right"),
)

DEFAULT_CONTROLS = {
    "a": "KEY_ENTER",
    "b": "KEY_ESC",
    "x": "KEY_BACKSPACE",
    "y": "KEY_MENU",
    "lb": "KEY_PAGE_UP",
    "rb": "KEY_PAGE_DOWN",
    "lt": "KEY_HOME",
    "rt": "KEY_END",
    "select": "KEY_BACK",
    "start": "KEY_ENTER",
    "dpad_up": "KEY_UP",
    "dpad_down": "KEY_DOWN",
    "dpad_left": "KEY_LEFT",
    "dpad_right": "KEY_RIGHT",
    "stick_up": "KEY_UP",
    "stick_down": "KEY_DOWN",
    "stick_left": "KEY_LEFT",
    "stick_right": "KEY_RIGHT",
}

#: Keys a user can assign. Must match backend.KEY_NAMES so the virtual
#: keyboard advertises every choice.
KEY_CHOICES = (
    "KEY_ENTER",
    "KEY_ESC",
    "KEY_BACK",
    "KEY_BACKSPACE",
    "KEY_TAB",
    "KEY_MENU",
    "KEY_SPACE",
    "KEY_UP",
    "KEY_DOWN",
    "KEY_LEFT",
    "KEY_RIGHT",
    "KEY_PAGE_UP",
    "KEY_PAGE_DOWN",
    "KEY_HOME",
    "KEY_END",
    "KEY_DELETE",
)

# Bounds and steps for the options screen.
DEAD_ZONE_MIN, DEAD_ZONE_MAX, DEAD_ZONE_STEP = 0.05, 0.80, 0.05
REPEAT_DELAY_MIN, REPEAT_DELAY_MAX, REPEAT_DELAY_STEP = 0.05, 2.00, 0.05
REPEAT_INTERVAL_MIN, REPEAT_INTERVAL_MAX, REPEAT_INTERVAL_STEP = 0.04, 0.60, 0.02


def config_path() -> str:
    """Path of the settings file: ``$ZEROCONTROL_CONFIG`` or the XDG config dir."""
    override = os.environ.get("ZEROCONTROL_CONFIG")
    if override:
        return override
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(
        os.path.expanduser("~"), ".config"
    )
    return os.path.join(base, "zerocontrol", "config.json")


def _number(value, default: float, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    value = float(value)
    if value != value:  # NaN
        return default
    return round(max(low, min(high, value)), 2)


def _flag(value, default: bool) -> bool:
    return value if isinstance(value, bool) else default


@dataclass
class Config:
    """Current settings. The defaults match the documented key map."""

    controls: dict[str, str] = field(
        default_factory=lambda: dict(DEFAULT_CONTROLS)
    )
    dead_zone: float = 0.30
    repeat_delay: float = 0.40
    repeat_interval: float = 0.12
    repeat: bool = True
    stick: bool = True

    def copy(self) -> "Config":
        return Config(
            dict(self.controls),
            self.dead_zone,
            self.repeat_delay,
            self.repeat_interval,
            self.repeat,
            self.stick,
        )

    def to_dict(self) -> dict:
        return {
            "version": 1,
            "controls": {key: self.controls[key] for key, _label in CONTROLS},
            "dead_zone": round(float(self.dead_zone), 2),
            "repeat_delay": round(float(self.repeat_delay), 2),
            "repeat_interval": round(float(self.repeat_interval), 2),
            "repeat": bool(self.repeat),
            "stick": bool(self.stick),
        }

    @classmethod
    def from_dict(cls, data) -> "Config":
        """Build a valid config from parsed JSON; bad fields use the defaults."""
        config = cls()
        if not isinstance(data, dict):
            return config
        raw_controls = data.get("controls")
        if isinstance(raw_controls, dict):
            for key, _label in CONTROLS:
                value = raw_controls.get(key)
                if value in KEY_CHOICES:
                    config.controls[key] = value
        config.dead_zone = _number(
            data.get("dead_zone"), config.dead_zone, DEAD_ZONE_MIN, DEAD_ZONE_MAX
        )
        config.repeat_delay = _number(
            data.get("repeat_delay"),
            config.repeat_delay,
            REPEAT_DELAY_MIN,
            REPEAT_DELAY_MAX,
        )
        config.repeat_interval = _number(
            data.get("repeat_interval"),
            config.repeat_interval,
            REPEAT_INTERVAL_MIN,
            REPEAT_INTERVAL_MAX,
        )
        config.repeat = _flag(data.get("repeat"), config.repeat)
        config.stick = _flag(data.get("stick"), config.stick)
        return config


class ConfigStore:
    """Read and write the settings file, with change detection for the daemon."""

    def __init__(self, path: str | None = None):
        self.path = path or config_path()
        self._stamp = self._stat()

    def _stat(self):
        try:
            info = os.stat(self.path)
        except OSError:
            return None
        return (info.st_mtime_ns, info.st_size)

    def load(self) -> Config:
        """Load settings; a missing or broken file gives the defaults."""
        self._stamp = self._stat()
        try:
            with open(self.path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return Config()
        return Config.from_dict(data)

    def load_if_changed(self) -> Config | None:
        """Return the new settings if the file changed since the last load."""
        if self._stat() == self._stamp:
            return None
        return self.load()

    def save(self, config: Config) -> None:
        """Write settings atomically so the daemon never reads a half file."""
        directory = os.path.dirname(self.path) or "."
        os.makedirs(directory, exist_ok=True)
        temp = f"{self.path}.tmp"
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(config.to_dict(), handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temp, self.path)
        self._stamp = self._stat()
