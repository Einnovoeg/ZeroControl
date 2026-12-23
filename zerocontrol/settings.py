"""Interactive settings screen inside APPLaunch's terminal page.

The screen renders 9 lines of at most 45 characters. Up/Down moves, Left/Right
changes a value, Enter opens a section or moves forward, and Esc/Backspace goes
back. Every change is saved at once to the config file; the running daemon
reloads it within its next rescan.
"""
from __future__ import annotations

import os
import select
import signal
import sys
import termios
import time

from .config import (
    CONTROLS,
    DEAD_ZONE_MAX,
    DEAD_ZONE_MIN,
    DEAD_ZONE_STEP,
    KEY_CHOICES,
    REPEAT_DELAY_MAX,
    REPEAT_DELAY_MIN,
    REPEAT_DELAY_STEP,
    REPEAT_INTERVAL_MAX,
    REPEAT_INTERVAL_MIN,
    REPEAT_INTERVAL_STEP,
    Config,
    ConfigStore,
)
from .status import MAX_COLUMNS, gamepad_names, pad_text, service_state

#: Rows of the list that fit between the title block and the hint line.
ITEMS_SHOWN = 5
MAIN_ITEMS = ("Controls", "Options", "Reset defaults", "Exit")
OPTION_ROWS = (
    ("dead_zone", "Dead zone"),
    ("repeat_delay", "Repeat delay"),
    ("repeat_interval", "Repeat interval"),
    ("repeat", "Hold repeat"),
    ("stick", "Left stick"),
)
LABEL_WIDTH = 16


def _step(value: float, direction: int, step: float, low: float, high: float) -> float:
    value = round(value + direction * step, 2)
    return round(max(low, min(high, value)), 2)


def parse_escape(sequence: bytes) -> str:
    """Turn the bytes after an ESC byte into a key token."""
    if sequence in (b"[A", b"OA"):
        return "up"
    if sequence in (b"[B", b"OB"):
        return "down"
    if sequence in (b"[C", b"OC"):
        return "right"
    if sequence in (b"[D", b"OD"):
        return "left"
    if sequence == b"[5~":
        return "pgup"
    if sequence == b"[6~":
        return "pgdn"
    return "esc"


def decode_byte(data: bytes) -> str:
    """Turn one plain input byte into a key token."""
    if data in (b"\r", b"\n"):
        return "enter"
    if data in (b"\x7f", b"\x08"):
        return "back"
    if data in (b"q", b"Q"):
        return "q"
    return "other"


class SettingsState:
    """View state and key handling for the settings screen (no terminal I/O)."""

    def __init__(
        self,
        store: ConfigStore | None = None,
        config: Config | None = None,
        service: str = "unknown",
        pads: list[str] | None = None,
    ):
        self.store = store if store is not None else ConfigStore()
        self.config = config if config is not None else self.store.load()
        self.service = service
        self.pads = pads
        self.view = "main"
        self.index = 0
        self.message: str | None = None
        self.confirm_reset = False

    def refresh_status(self, service: str, pads: list[str] | None) -> None:
        self.service = service
        self.pads = pads

    def items(self) -> tuple[str, ...]:
        if self.view == "controls":
            return tuple(label for _key, label in CONTROLS)
        if self.view == "options":
            return tuple(label for _key, label in OPTION_ROWS)
        return MAIN_ITEMS

    def _save(self) -> None:
        try:
            self.store.save(self.config)
        except OSError:
            self.message = "Cannot save settings"
        else:
            self.message = "Saved"

    def _change(self, direction: int) -> None:
        if self.view == "controls":
            control = CONTROLS[self.index][0]
            current = self.config.controls.get(control, KEY_CHOICES[0])
            try:
                position = KEY_CHOICES.index(current)
            except ValueError:
                position = 0
            position = (position + direction) % len(KEY_CHOICES)
            self.config.controls[control] = KEY_CHOICES[position]
            self._save()
            return

        row = OPTION_ROWS[self.index][0]
        config = self.config
        if row == "dead_zone":
            config.dead_zone = _step(
                config.dead_zone, direction, DEAD_ZONE_STEP, DEAD_ZONE_MIN, DEAD_ZONE_MAX
            )
        elif row == "repeat_delay":
            config.repeat_delay = _step(
                config.repeat_delay,
                direction,
                REPEAT_DELAY_STEP,
                REPEAT_DELAY_MIN,
                REPEAT_DELAY_MAX,
            )
        elif row == "repeat_interval":
            config.repeat_interval = _step(
                config.repeat_interval,
                direction,
                REPEAT_INTERVAL_STEP,
                REPEAT_INTERVAL_MIN,
                REPEAT_INTERVAL_MAX,
            )
        elif row == "repeat":
            config.repeat = not config.repeat
        elif row == "stick":
            config.stick = not config.stick
        self._save()

    def handle_key(self, key: str) -> bool:
        """Apply a key token. Return False when the screen should close."""
        self.message = None
        items = self.items()

        if self.view == "main":
            if self.confirm_reset:
                if key == "enter":
                    self.config = Config()
                    self._save()
                    self.message = "Defaults restored"
                    self.confirm_reset = False
                elif key in ("esc", "back", "q"):
                    self.confirm_reset = False
                return True
            if key == "up":
                self.index = (self.index - 1) % len(items)
            elif key == "down":
                self.index = (self.index + 1) % len(items)
            elif key == "enter":
                if self.index == 0:
                    self.view, self.index = "controls", 0
                elif self.index == 1:
                    self.view, self.index = "options", 0
                elif self.index == 2:
                    self.confirm_reset = True
                else:
                    return False
            elif key in ("esc", "back", "q"):
                return False
            return True

        if key == "up":
            self.index = (self.index - 1) % len(items)
        elif key == "down":
            self.index = (self.index + 1) % len(items)
        elif key in ("esc", "back"):
            self.view, self.index = "main", 0
        elif key in ("left", "right", "enter"):
            self._change(-1 if key == "left" else 1)
        return True

    def _item_value(self, index: int) -> str | None:
        if self.view == "controls":
            control = CONTROLS[index][0]
            return self.config.controls.get(control, "")
        if self.view == "options":
            row = OPTION_ROWS[index][0]
            config = self.config
            if row == "dead_zone":
                return f"{config.dead_zone:.2f}"
            if row == "repeat_delay":
                return f"{config.repeat_delay:.2f} s"
            if row == "repeat_interval":
                return f"{config.repeat_interval:.2f} s"
            if row == "repeat":
                return "On" if config.repeat else "Off"
            if row == "stick":
                return "On" if config.stick else "Off"
        return None

    def _hint(self) -> str:
        if self.view == "main":
            if self.confirm_reset:
                return "Enter: reset all  Esc: cancel"
            return "Up/Down move  Enter open  Esc exit"
        return "Up/Down move  Left/Right change  Esc back"

    def lines(self) -> list[str]:
        """Render the screen as at most 9 lines of at most 45 characters."""
        items = self.items()
        if self.view == "main":
            title = "ZeroControl"
        else:
            title = f"ZeroControl  {self.view.title()} {self.index + 1}/{len(items)}"
        service = self.service or "unknown"
        prefix = f"Svc: {service}  Pad: "
        pad = pad_text(self.pads, MAX_COLUMNS - len(prefix))
        lines = [
            title[:MAX_COLUMNS],
            (prefix + pad)[:MAX_COLUMNS],
            "",
        ]

        start = max(0, min(self.index - ITEMS_SHOWN // 2, len(items) - ITEMS_SHOWN))
        for offset in range(ITEMS_SHOWN):
            index = start + offset
            if index >= len(items):
                lines.append("")
                continue
            marker = "> " if index == self.index else "  "
            value = self._item_value(index)
            if value is None:
                lines.append((marker + items[index])[:MAX_COLUMNS])
            else:
                lines.append(
                    (f"{marker}{items[index]:<{LABEL_WIDTH}}{value}")[:MAX_COLUMNS]
                )
        lines.append((self.message or self._hint())[:MAX_COLUMNS])
        return lines


def _draw(out, state: SettingsState) -> None:
    screen = "\x1b[?25l\x1b[2J\x1b[H" + "\r\n".join(state.lines())
    try:
        out.write(screen)
        out.flush()
    except (OSError, ValueError):
        pass


def _read_escape(fd: int) -> str:
    sequence = b""
    while len(sequence) < 6:
        try:
            ready = select.select([fd], [], [], 0.04)[0]
        except (OSError, ValueError):
            break
        if not ready:
            break
        try:
            data = os.read(fd, 1)
        except OSError:
            break
        if not data:
            break
        sequence += data
        if data in (b"~", b"A", b"B", b"C", b"D", b"H", b"F"):
            break
    return parse_escape(sequence)


def read_key(fd: int) -> str | None:
    """Read one key token from *fd*; None on end of input."""
    while True:
        try:
            data = os.read(fd, 1)
        except InterruptedError:
            continue
        except OSError:
            return None
        if not data:
            return None
        break
    if data == b"\x1b":
        return _read_escape(fd)
    return decode_byte(data)


def run(store: ConfigStore | None = None, out=None) -> int:
    """Open the settings screen. Without a terminal, print it once and exit."""
    out = sys.stdout if out is None else out
    store = ConfigStore() if store is None else store
    state = SettingsState(
        store=store, service=service_state(), pads=gamepad_names()
    )

    try:
        fd = sys.stdin.fileno()
    except (AttributeError, OSError, ValueError):
        fd = -1
    try:
        interactive = (
            fd >= 0 and os.isatty(fd) and out.fileno() >= 0 and os.isatty(out.fileno())
        )
    except (AttributeError, OSError, ValueError):
        interactive = False
    if not interactive:
        for line in state.lines():
            print(line, file=out, flush=True)
        return 0

    old_attrs = termios.tcgetattr(fd)
    new_attrs = termios.tcgetattr(fd)
    new_attrs[1] &= ~termios.OPOST
    new_attrs[3] &= ~(termios.ECHO | termios.ICANON)
    new_attrs[6][termios.VMIN] = 1
    new_attrs[6][termios.VTIME] = 0
    termios.tcsetattr(fd, termios.TCSADRAIN, new_attrs)

    def _terminate(*_args):
        raise KeyboardInterrupt

    old_handlers = {}
    for name in ("SIGTERM", "SIGHUP"):
        sig = getattr(signal, name, None)
        if sig is not None:
            try:
                old_handlers[sig] = signal.signal(sig, _terminate)
            except (OSError, ValueError):
                pass
    try:
        next_refresh = time.monotonic() + 2.0
        while True:
            _draw(out, state)
            timeout = max(0.0, next_refresh - time.monotonic())
            try:
                ready = select.select([fd], [], [], timeout)[0]
            except InterruptedError:
                continue
            if ready:
                key = read_key(fd)
                if key is None or not state.handle_key(key):
                    break
            elif time.monotonic() >= next_refresh:
                state.refresh_status(service_state(), gamepad_names())
                next_refresh = time.monotonic() + 2.0
    except KeyboardInterrupt:
        pass
    finally:
        try:
            out.write("\x1b[?25h")
            out.flush()
        except (OSError, ValueError):
            pass
        try:
            termios.tcsetattr(fd, termios.TCSADRAIN, old_attrs)
        except (OSError, termios.error):
            pass
        for sig, handler in old_handlers.items():
            try:
                signal.signal(sig, handler)
            except (OSError, ValueError):
                pass
    return 0
