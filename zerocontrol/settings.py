"""Interactive settings screen inside APPLaunch's terminal page.

The screen is a small 45-column, 9-row terminal UI. It looks like a compact
gamepad control panel: a framed header, a status LED for the service, a pad
line, coloured button icons for every control, a selection marker, and block
gauges for the numeric options.

Key handling stays separate from drawing. ``SettingsState`` is the model and
returns both plain lines (for tests and non-terminal output) and styled lines
(ANSI SGR colours for the interactive screen). Up/Down moves, Left/Right
changes a value, Enter opens a section or moves forward, and Esc/Backspace goes
back. Every change is saved at once to the config file; the running daemon
reloads it within its next rescan.
"""
from __future__ import annotations

import os
import re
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

#: Rows of the list that fit between the header and the hint line.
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

#: Width inside the two side borders of the frame.
INNER_WIDTH = MAX_COLUMNS - 4
#: Width of the text area between ``│ `` and `` │``.
CONTENT_WIDTH = MAX_COLUMNS - 4
APP_VERSION = "1.0.0"

# ---------------------------------------------------------------------------
# Terminal styling
# ---------------------------------------------------------------------------

RESET = "\x1b[0m"
BOLD = "\x1b[1m"
FRAME = "\x1b[90m"  # bright black / grey border
GREEN = "\x1b[32m"
BRIGHT_GREEN = "\x1b[1;32m"
RED = "\x1b[31m"
BRIGHT_RED = "\x1b[1;31m"
YELLOW = "\x1b[33m"
BRIGHT_YELLOW = "\x1b[1;33m"
BLUE = "\x1b[34m"
BRIGHT_BLUE = "\x1b[1;34m"
CYAN = "\x1b[36m"
BRIGHT_CYAN = "\x1b[1;36m"
MAGENTA = "\x1b[35m"
BRIGHT_MAGENTA = "\x1b[1;35m"
WHITE = "\x1b[37m"
BRIGHT_WHITE = "\x1b[1;37m"

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def strip_ansi(text: str) -> str:
    """Remove SGR escape codes so width checks see only visible characters."""
    return ANSI_RE.sub("", text)


def _paint(text: str, style: str = "") -> str:
    """Wrap *text* in a style, leaving empty or unstyled text unchanged."""
    if not text or not style:
        return text
    return f"{style}{text}{RESET}"


def _fit(text: str, width: int, align: str = "left") -> str:
    """Clip or pad *text* to exactly *width* plain characters."""
    if len(text) > width:
        text = text[:width]
    gap = width - len(text)
    if gap <= 0:
        return text
    if align == "right":
        return " " * gap + text
    if align == "center":
        left = gap // 2
        return " " * left + text + " " * (gap - left)
    return text + " " * gap


class _Row:
    """One line built from plain and styled segments side by side."""

    def __init__(self) -> None:
        self.plain = ""
        self.styled = ""

    def add(self, text: str, style: str = "") -> "_Row":
        if not text:
            return self
        self.plain += text
        self.styled += _paint(text, style)
        return self

    def field(self, text: str, width: int, align: str = "left", style: str = "") -> "_Row":
        plain = _fit(text, width, align)
        self.plain += plain
        self.styled += _paint(plain, style)
        return self

    def result(self) -> tuple[str, str]:
        return self.plain, self.styled


# ---------------------------------------------------------------------------
# Friendly display labels and icons
# ---------------------------------------------------------------------------

#: Friendly key labels with a small symbol where one makes the list easier
#: to scan. The config file keeps the technical KEY_* names.
KEY_DISPLAY = {
    "KEY_ENTER": "⏎ Enter",
    "KEY_ESC": "⎋ Esc",
    "KEY_BACK": "◀ Back",
    "KEY_BACKSPACE": "⌫ Backspace",
    "KEY_TAB": "Tab",
    "KEY_MENU": "≡ Menu",
    "KEY_SPACE": "Space",
    "KEY_UP": "▲ Up",
    "KEY_DOWN": "▼ Down",
    "KEY_LEFT": "◀ Left",
    "KEY_RIGHT": "▶ Right",
    "KEY_PAGE_UP": "Page Up",
    "KEY_PAGE_DOWN": "Page Down",
    "KEY_HOME": "⌂ Home",
    "KEY_END": "End",
    "KEY_DELETE": "Delete",
}

#: Control -> (icon, colour) for the Controls screen. Face buttons mirror the
#: Xbox colours, shoulders and triggers get their own badges, and the d-pad
#: and stick use arrow glyphs so the list reads like a controller.
CONTROL_ICONS = {
    "a": ("(A)", BRIGHT_GREEN),
    "b": ("(B)", BRIGHT_RED),
    "x": ("(X)", BRIGHT_BLUE),
    "y": ("(Y)", BRIGHT_YELLOW),
    "lb": ("[LB]", BRIGHT_CYAN),
    "rb": ("[RB]", BRIGHT_CYAN),
    "lt": ("[LT]", BRIGHT_MAGENTA),
    "rt": ("[RT]", BRIGHT_MAGENTA),
    "select": ("[≡]", BRIGHT_YELLOW),
    "start": ("[▶]", BRIGHT_GREEN),
    "dpad_up": ("▲", BRIGHT_CYAN),
    "dpad_down": ("▼", BRIGHT_CYAN),
    "dpad_left": ("◀", BRIGHT_CYAN),
    "dpad_right": ("▶", BRIGHT_CYAN),
    "stick_up": ("◉↑", BRIGHT_GREEN),
    "stick_down": ("◉↓", BRIGHT_GREEN),
    "stick_left": ("◉←", BRIGHT_GREEN),
    "stick_right": ("◉→", BRIGHT_GREEN),
}

#: Main menu -> (icon, colour, short description).
MAIN_ICONS = {
    "Controls": ("⊕", BRIGHT_GREEN, "Button map"),
    "Options": ("≡", BRIGHT_CYAN, "Stick & timing"),
    "Reset defaults": ("⌂", BRIGHT_YELLOW, "Restore defaults"),
    "Exit": ("⎋", BRIGHT_RED, "Back to launcher"),
}

#: Options screen -> (icon, colour).
OPTION_ICONS = {
    "dead_zone": ("◎", BRIGHT_CYAN),
    "repeat_delay": ("◔", BRIGHT_YELLOW),
    "repeat_interval": ("◕", BRIGHT_YELLOW),
    "repeat": ("↔", BRIGHT_GREEN),
    "stick": ("⊕", BRIGHT_GREEN),
}

#: Option ranges used to draw the block gauges.
OPTION_RANGES = {
    "dead_zone": (DEAD_ZONE_MIN, DEAD_ZONE_MAX),
    "repeat_delay": (REPEAT_DELAY_MIN, REPEAT_DELAY_MAX),
    "repeat_interval": (REPEAT_INTERVAL_MIN, REPEAT_INTERVAL_MAX),
}

SERVICE_LABELS = {
    "running": ("●", "LIVE", BRIGHT_GREEN),
    "stopped": ("○", "OFF", BRIGHT_RED),
    "unknown": ("○", "?", FRAME),
}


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
        return "Up/Down move  Left/Right set  Esc back"

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------

    def _top_border(self) -> tuple[str, str]:
        row = _Row()
        if self.view == "main":
            left = "╭─ ZeroControl "
            right = f" v{APP_VERSION} ─╮"
            row.add("╭─ ", FRAME)
            row.add("ZeroControl", BRIGHT_GREEN)
            row.add(" ", FRAME)
            gap = MAX_COLUMNS - len(left) - len(right)
            row.add("─" * max(0, gap), FRAME)
            row.add(" v" + APP_VERSION + " ", FRAME)
            row.add("─╮", FRAME)
        else:
            section = "Controls" if self.view == "controls" else "Options"
            counter = f"{self.index + 1}/{len(self.items())}"
            left = f"╭─ ZeroControl  {section} "
            right = f" {counter} ─╮"
            row.add("╭─ ", FRAME)
            row.add("ZeroControl", BRIGHT_GREEN)
            row.add("  ", FRAME)
            row.add(section, BRIGHT_CYAN)
            row.add(" ", FRAME)
            gap = MAX_COLUMNS - len(left) - len(right)
            row.add("─" * max(0, gap), FRAME)
            row.add(" " + counter + " ", BRIGHT_YELLOW)
            row.add("─╮", FRAME)
        return row.result()

    def _status_content(self) -> _Row:
        """The service LED and the connected pad for the second row."""
        content = _Row()
        dot, label, style = SERVICE_LABELS.get(
            self.service, SERVICE_LABELS["unknown"]
        )
        content.add(dot, style)
        content.add(" ")
        content.add(self.service or "unknown", style)
        content.add("  ")
        if self.pads:
            content.add("◉", BRIGHT_CYAN)
            content.add(" ")
            available = CONTENT_WIDTH - len(content.plain)
            content.add(pad_text(self.pads, available))
        else:
            content.add("○", FRAME)
            content.add(" ")
            if self.pads is None:
                content.add("Pad: unknown")
            else:
                content.add("No pad - connect a controller")
        return content

    def _wrap(self, content: _Row, accent: bool = False) -> tuple[str, str]:
        """Put *content* between the side borders, padded to the full width.

        Callers keep content at or below CONTENT_WIDTH plain columns; the gap
        between the content and the right border is filled with blank cells.
        A selected row gets a bright green left edge bar instead of the frame
        border, so the selection is easy to see even without a background bar.
        """
        row = _Row()
        row.add("▌" if accent else "│", BRIGHT_GREEN if accent else FRAME)
        row.add(" ")
        row.plain += content.plain
        row.styled += content.styled
        gap = INNER_WIDTH - len(content.plain)
        if gap > 0:
            row.add(" " * gap)
        row.add(" ")
        row.add("│", FRAME)
        return row.result()

    def _item_row(self, index: int, label: str, selected: bool) -> tuple[str, str]:
        """A list row with icon, label and right-aligned value."""
        content = _Row()
        marker = "▶" if selected else " "
        content.add(marker, BRIGHT_GREEN if selected else FRAME)
        content.add(" ")

        if self.view == "controls":
            icon, icon_style = CONTROL_ICONS[CONTROLS[index][0]]
            value = KEY_DISPLAY.get(self._item_value(index), self._item_value(index))
            content.field(icon, 4, "left", icon_style)
            content.add(" ")
            content.field(label, LABEL_WIDTH, "left", BRIGHT_GREEN if selected else WHITE)
            content.add(" ")
            content.field(value, CONTENT_WIDTH - 1 - 1 - 4 - 1 - LABEL_WIDTH - 1, "right",
                          BRIGHT_WHITE if selected else WHITE)
            return self._wrap(content, accent=selected)

        if self.view == "options":
            row = OPTION_ROWS[index][0]
            icon, icon_style = OPTION_ICONS[row]
            content.field(icon, 4, "left", icon_style)
            content.add(" ")
            content.field(label, LABEL_WIDTH, "left", BRIGHT_GREEN if selected else WHITE)
            content.add(" ")
            value_style = BRIGHT_WHITE if selected else WHITE
            value_width = CONTENT_WIDTH - 1 - 1 - 4 - 1 - LABEL_WIDTH - 1
            if row in OPTION_RANGES:
                low, high = OPTION_RANGES[row]
                value = self._item_value(index)
                current = {
                    "dead_zone": self.config.dead_zone,
                    "repeat_delay": self.config.repeat_delay,
                    "repeat_interval": self.config.repeat_interval,
                }[row]
                fraction = max(0.0, min(1.0, (current - low) / (high - low)))
                # Nine cells for the gauge, one gap, then a 7-cell value.
                gauge_width = value_width - 8
                filled = int(round(fraction * gauge_width))
                if current > low and filled == 0:
                    filled = 1
                content.add("■" * filled, BRIGHT_CYAN)
                content.add("□" * (gauge_width - filled), FRAME)
                content.add(" ")
                content.field(value, 7, "right", value_style)
            else:
                on = bool(self.config.repeat if row == "repeat" else self.config.stick)
                pill = "[ ON  ]" if on else "[ OFF ]"
                style = BRIGHT_GREEN if on else FRAME
                content.field(pill, value_width, "center", style)
            return self._wrap(content, accent=selected)

        # Main menu: icon, label and a short description.
        icon, icon_style, description = MAIN_ICONS.get(
            label, ("•", WHITE, "")
        )
        content.field(icon, 4, "left", icon_style)
        content.add(" ")
        content.field(label, LABEL_WIDTH, "left", BRIGHT_GREEN if selected else WHITE)
        remaining = CONTENT_WIDTH - 1 - 1 - 4 - 1 - LABEL_WIDTH - 1
        content.add(" ")
        content.field(description, remaining, "left", FRAME)
        return self._wrap(content, accent=selected)

    def _summary_row(self) -> tuple[str, str] | None:
        if self.view != "main":
            return None
        content = _Row()
        content.add(" ")
        content.add(" ")
        content.field(
            f"{len(CONTROLS)} controls  ·  dead zone {self.config.dead_zone:.2f}",
            CONTENT_WIDTH - 2,
            "left",
            FRAME,
        )
        return self._wrap(content)

    def _hint_row(self) -> tuple[str, str]:
        content = _Row()
        hint = self.message or self._hint()
        if self.message:
            style = BRIGHT_RED if self.message.startswith("Cannot") else BRIGHT_GREEN
            content.add(" ✓ ", style)
            content.add(self.message, style)
        elif self.confirm_reset:
            content.add(" ! ", BRIGHT_YELLOW)
            content.add(hint, BRIGHT_YELLOW)
        else:
            content.add(" " + hint, FRAME)
        return self._wrap(content)

    def _compose(self) -> list[tuple[str, str]]:
        """Build the screen as (plain, styled) pairs; plain lines are 45 cols."""
        rows: list[tuple[str, str]] = []
        rows.append(self._top_border())
        rows.append(self._wrap(self._status_content()))

        items = self.items()
        if self.view == "main":
            for index, label in enumerate(items):
                rows.append(self._item_row(index, label, index == self.index))
            summary = self._summary_row()
            if summary is not None:
                rows.append(summary)
        else:
            start = max(0, min(self.index - ITEMS_SHOWN // 2, len(items) - ITEMS_SHOWN))
            for offset in range(ITEMS_SHOWN):
                index = start + offset
                if index >= len(items):
                    rows.append(self._wrap(_Row()))
                    continue
                rows.append(
                    self._item_row(index, items[index], index == self.index)
                )
        rows.append(self._hint_row())
        bottom = _Row()
        bottom.add("╰" + "─" * (MAX_COLUMNS - 2) + "╯", FRAME)
        rows.append(bottom.result())
        return rows

    def lines(self) -> list[str]:
        """Plain 45-column lines (used by tests and non-terminal output)."""
        return [plain for plain, _styled in self._compose()]

    def styled_lines(self) -> list[str]:
        """Lines with ANSI colour codes for the interactive terminal screen."""
        return [styled for _plain, styled in self._compose()]


def _draw(out, state: SettingsState) -> None:
    screen = "\x1b[?25l\x1b[2J\x1b[H" + "\x1b[0m\r\n".join(state.styled_lines())
    screen += RESET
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
            out.write("\x1b[?25h" + RESET)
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
