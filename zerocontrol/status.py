"""On-device status screen for the ZeroControl app entry.

ZeroControl is a background service and has no graphical window. Its APPLaunch
desktop entry runs ``zerocontrol --status`` inside APPLaunch's built-in terminal
page (``Terminal=true``). This screen shows whether the service is running,
which gamepad is connected, and the default key map. It never starts the
daemon and never touches the launcher link or gamepad devices.

The APPLaunch terminal page is 45 columns by 10 rows (7x15 px glyphs in a
320x150 px area), so every line below stays short enough to fit without
wrapping or scrolling.
"""
from __future__ import annotations

import shutil
import subprocess
import sys

from . import backend

#: Columns in APPLaunch's terminal page (320 px / 7 px per glyph).
MAX_COLUMNS = 45


def service_state() -> str:
    """Return ``running``, ``stopped``, or ``unknown`` if systemctl is unusable."""
    if shutil.which("systemctl") is None:
        return "unknown"
    try:
        result = subprocess.run(
            ["systemctl", "is-active", "--quiet", "zerocontrol.service"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return "running" if result.returncode == 0 else "stopped"


def gamepad_names() -> list[str] | None:
    """Names of detected gamepads, or None when evdev is unavailable."""
    try:
        devices = backend.discover_gamepads()
    except backend.BackendUnavailable:
        return None
    names: list[str] = []
    try:
        for device in devices:
            try:
                names.append(device.name)
            finally:
                device.close()
    except OSError:
        pass
    return names


def status_lines(service: str, pads: list[str] | None) -> list[str]:
    """Lines for the status screen, sized to fit APPLaunch's terminal."""
    if pads is None:
        pad_text = "unknown"
    elif not pads:
        pad_text = "none connected"
    else:
        pad_text = ", ".join(pads)
    if len(pad_text) > MAX_COLUMNS - 5:
        pad_text = pad_text[: MAX_COLUMNS - 8] + "..."
    return [
        "ZeroControl",
        f"Service: {service}",
        f"Pad: {pad_text}",
        "",
        "dpad/stick: arrows  A/START: Enter",
        "B: Esc  X: Backspace  Y: Menu",
        "SELECT: Back  LB/RB: PgUp/PgDn",
        "",
        "Press any key to close",
    ]


def show(out=None, wait: bool | None = None) -> int:
    """Print the status screen; in a terminal, wait for one key press."""
    out = sys.stdout if out is None else out
    for line in status_lines(service_state(), gamepad_names()):
        print(line, file=out, flush=True)
    if wait is None:
        try:
            wait = sys.stdin.isatty()
        except (AttributeError, OSError, ValueError):
            wait = False
    if wait:
        try:
            sys.stdin.read(1)
        except (OSError, KeyboardInterrupt, ValueError):
            pass
    return 0
