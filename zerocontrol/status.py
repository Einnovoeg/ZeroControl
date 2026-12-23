"""Status helpers and app entry for ZeroControl.

ZeroControl is a background service and has no graphical window. Its APPLaunch
desktop entry runs ``zerocontrol --status`` inside APPLaunch's built-in terminal
page (``Terminal=true``). In a terminal that opens the interactive settings
screen; without a terminal it prints a short status snapshot and exits. It
never starts the daemon and never touches the launcher link or gamepad devices.

The APPLaunch terminal page is 45 columns by 10 rows (7x15 px glyphs in a
320x150 px area), so every line stays short enough to fit without wrapping.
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


def pad_text(pads: list[str] | None, max_width: int | None = None) -> str:
    """Show connected pads in one short piece of text."""
    if pads is None:
        text = "unknown"
    elif not pads:
        text = "none"
    else:
        text = ", ".join(pads)
    if max_width is not None and len(text) > max_width:
        text = text[: max(0, max_width - 3)] + "..."
    return text


def status_lines(service: str, pads: list[str] | None) -> list[str]:
    """Lines for the non-interactive status snapshot."""
    return [
        "ZeroControl",
        f"Service: {service}",
        f"Pad: {pad_text(pads, MAX_COLUMNS - 5)}",
        "Open the app in APPLaunch to change settings.",
    ]


def _is_terminal(stream) -> bool:
    try:
        return bool(stream.isatty())
    except (AttributeError, OSError, ValueError):
        return False


def show(out=None, wait: bool | None = None) -> int:
    """Open the settings screen in a terminal, else print the status snapshot."""
    out = sys.stdout if out is None else out
    if wait is None:
        wait = _is_terminal(sys.stdin) and _is_terminal(out)
    if wait:
        from . import settings

        return settings.run(out=out)
    for line in status_lines(service_state(), gamepad_names()):
        print(line, file=out, flush=True)
    return 0
