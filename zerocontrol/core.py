"""Map gamepad buttons and axes to keyboard keys."""
from __future__ import annotations

import time
from collections import namedtuple

KeyTransition = namedtuple("KeyTransition", ["key", "pressed"])

# Controller button and axis constants
ABS_X = "ABS_X"
ABS_Y = "ABS_Y"
#: D-pads that report as a hat switch instead of four buttons. An Xbox
#: Wireless Controller does exactly that on this device (measured).
ABS_HAT0X = "ABS_HAT0X"
ABS_HAT0Y = "ABS_HAT0Y"
BTN_DPAD_LEFT = "BTN_DPAD_LEFT"
BTN_DPAD_RIGHT = "BTN_DPAD_RIGHT"
BTN_DPAD_UP = "BTN_DPAD_UP"
BTN_DPAD_DOWN = "BTN_DPAD_DOWN"
BTN_EAST = "BTN_EAST"
BTN_NORTH = "BTN_NORTH"
BTN_WEST = "BTN_WEST"
BTN_SOUTH = "BTN_SOUTH"
BTN_TL = "BTN_TL"
BTN_TR = "BTN_TR"
BTN_SELECT = "BTN_SELECT"
BTN_START = "BTN_START"

# Keyboard key constants
KEY_ENTER = "KEY_ENTER"
KEY_ESC = "KEY_ESC"
KEY_RIGHT = "KEY_RIGHT"
KEY_UP = "KEY_UP"
KEY_DOWN = "KEY_DOWN"
KEY_LEFT = "KEY_LEFT"
KEY_BACK = "KEY_BACK"
KEY_BACKSPACE = "KEY_BACKSPACE"
KEY_PAGE_UP = "KEY_PAGE_UP"
KEY_PAGE_DOWN = "KEY_PAGE_DOWN"
KEY_MENU = "KEY_MENU"

#: Pad button -> keyboard key.
BUTTON_KEYS = {
    BTN_SOUTH: KEY_ENTER,
    BTN_EAST: KEY_ESC,
    BTN_NORTH: KEY_BACKSPACE,
    BTN_WEST: KEY_MENU,
    BTN_START: KEY_ENTER,
    BTN_SELECT: KEY_BACK,
    BTN_TL: KEY_PAGE_UP,
    BTN_TR: KEY_PAGE_DOWN,
    BTN_DPAD_UP: KEY_UP,
    BTN_DPAD_DOWN: KEY_DOWN,
    BTN_DPAD_LEFT: KEY_LEFT,
    BTN_DPAD_RIGHT: KEY_RIGHT,
}

#: Keys that repeat while the button or direction stays held.
REPEATING_KEYS = frozenset({KEY_UP, KEY_DOWN, KEY_LEFT, KEY_RIGHT})

#: Axes that steer: the left stick and a d-pad reported as a hat switch.
STEERING_AXES = (ABS_X, ABS_Y, ABS_HAT0X, ABS_HAT0Y)

#: Axis direction -> keyboard key. evdev reports "up" as negative ABS_Y.
AXIS_DIRECTION_KEYS = {
    (ABS_X, 1): KEY_RIGHT,
    (ABS_X, -1): KEY_LEFT,
    (ABS_Y, 1): KEY_DOWN,
    (ABS_Y, -1): KEY_UP,
    (ABS_HAT0X, 1): KEY_RIGHT,
    (ABS_HAT0X, -1): KEY_LEFT,
    (ABS_HAT0Y, 1): KEY_DOWN,
    (ABS_HAT0Y, -1): KEY_UP,
}


class ControllerInputMapper:
    """Turns controller events into keyboard key transitions."""

    # Thresholds as a fraction of the stick's half-range, so they mean the
    # same thing on a pad reporting -32768..32767 and one reporting 0..255.
    DEFAULT_DEAD_ZONE = 0.30
    DEFAULT_PRESS_THRESHOLD = 0.55
    DEFAULT_RELEASE_THRESHOLD = 0.30

    # Hold-to-repeat: wait this long, then repeat this often.
    DEFAULT_REPEAT_DELAY = 0.40
    DEFAULT_REPEAT_INTERVAL = 0.12

    def __init__(self):
        self.repeat_delay = self.DEFAULT_REPEAT_DELAY
        self.repeat_interval = self.DEFAULT_REPEAT_INTERVAL
        # Keys held down by buttons, one set per device.
        self.held_keys: dict[str, set[str]] = {}
        # Keys held down by axes, one set per device.
        self.held_axis_keys: dict[str, set[str]] = {}
        # Deflection direction each axis is in (+1 or -1), per device.
        self.axis_state: dict[str, dict[str, int]] = {}
        # Repeat schedule: device_id -> {key: monotonic time of next press}
        self._repeat_due: dict[str, dict[str, float]] = {}

    # ------------------------------------------------------------------
    # Button events
    # ------------------------------------------------------------------

    def handle_key_event(
        self, device: str, key: str, value: int, *, now: float | None = None
    ) -> list[KeyTransition]:
        """Handle a button press or release. *value* is 1 for press, 0 for release."""
        held = self.held_keys.setdefault(device, set())
        mapped = BUTTON_KEYS.get(key)
        if mapped is None or value not in (0, 1):
            return []
        now = time.monotonic() if now is None else now

        if value == 1:
            held.add(mapped)
            if mapped in REPEATING_KEYS:
                self._repeat_due.setdefault(device, {})[mapped] = now + self.repeat_delay
            return [KeyTransition(mapped, True)]

        held.discard(mapped)
        self._repeat_due.get(device, {}).pop(mapped, None)
        return [KeyTransition(mapped, False)]

    # ------------------------------------------------------------------
    # Stick and d-pad axes
    # ------------------------------------------------------------------

    def handle_axis_event(
        self,
        device: str,
        axis: str,
        value: int,
        min_val: int,
        max_val: int,
        *,
        now: float | None = None,
    ) -> list[KeyTransition]:
        """Handle a stick or d-pad axis event.

        The raw *value* is placed inside the range reported by the device: the
        neutral point is the middle of ``min_val..max_val`` and a full
        deflection is ±1.0. Thresholds are fractions of that deflection, so a
        pad with narrow or off-centre axes behaves like any other.

        A direction presses once the deflection reaches ``press_threshold`` and
        releases below ``release_threshold``. The gap is the hysteresis that
        stops a stick resting near the threshold from chattering. Held
        directions repeat through :meth:`repeats`.
        """
        if axis not in STEERING_AXES:
            return []
        held_axis = self.held_axis_keys.setdefault(device, set())
        state = self.axis_state.setdefault(device, {})
        repeats = self._repeat_due.setdefault(device, {})

        deflection = self._deflection(value, min_val, max_val)
        if deflection is None:
            return []

        press, release = self.DEFAULT_PRESS_THRESHOLD, self.DEFAULT_RELEASE_THRESHOLD
        now = time.monotonic() if now is None else now
        current = state.get(axis)
        if deflection >= press:
            state[axis] = 1
        elif deflection <= -press:
            state[axis] = -1
        elif current is not None and deflection * current >= release:
            state[axis] = current  # still inside the band: keep holding
        else:
            state.pop(axis, None)

        # Two axes can press the same key (stick right and hat right are both
        # KEY_RIGHT), so the held keys are the union over all axes.
        wanted = {
            AXIS_DIRECTION_KEYS[(held, sign)]
            for held, sign in state.items()
            if held in STEERING_AXES
        }

        transitions: list[KeyTransition] = []
        for key in sorted(held_axis - wanted):
            held_axis.discard(key)
            repeats.pop(key, None)
            transitions.append(KeyTransition(key, False))
        for key in sorted(wanted - held_axis):
            held_axis.add(key)
            repeats[key] = now + self.repeat_delay
            transitions.append(KeyTransition(key, True))
        return transitions

    @staticmethod
    def _deflection(value: int, min_val: int, max_val: int) -> float | None:
        """Position of *value* within ``min_val..max_val`` as -1.0 .. 1.0."""
        centre = (min_val + max_val) / 2
        half = (max_val - min_val) / 2
        if half <= 0:
            return None
        return max(-1.0, min(1.0, (value - centre) / half))

    # ------------------------------------------------------------------
    # Hold-to-repeat
    # ------------------------------------------------------------------

    def repeats(self, now: float | None = None) -> list[KeyTransition]:
        """Presses for direction keys held long enough to repeat."""
        now = time.monotonic() if now is None else now
        transitions: list[KeyTransition] = []
        for due in self._repeat_due.values():
            for key, at in list(due.items()):
                if at > now:
                    continue
                due[key] = now + self.repeat_interval
                transitions.append(KeyTransition(key, True))
        return transitions

    def next_repeat_in(self, now: float | None = None) -> float | None:
        """Seconds until the next repeat is due, or None when nothing repeats."""
        now = time.monotonic() if now is None else now
        due = [at for schedule in self._repeat_due.values() for at in schedule.values()]
        if not due:
            return None
        return max(0.0, min(due) - now)

    # ------------------------------------------------------------------
    # Disconnect
    # ------------------------------------------------------------------

    def release_device(self, device: str) -> list[KeyTransition]:
        """Release every key held for *device* (e.g. when the pad disconnects)."""
        transitions: list[KeyTransition] = []
        self._repeat_due.pop(device, None)

        if device in self.held_keys:
            for key in list(self.held_keys[device]):
                transitions.append(KeyTransition(key, False))
            self.held_keys[device].clear()

        if device in self.held_axis_keys:
            for key in list(self.held_axis_keys[device]):
                transitions.append(KeyTransition(key, False))
            self.held_axis_keys[device].clear()
        # An unplugged pad must not leave a remembered stick direction behind.
        self.axis_state.pop(device, None)

        return transitions
