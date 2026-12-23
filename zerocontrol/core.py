"""Map gamepad buttons and axes to keyboard keys."""
from __future__ import annotations

import time
from collections import namedtuple

from .config import Config, DEFAULT_CONTROLS, KEY_CHOICES

KeyTransition = namedtuple("KeyTransition", ["key", "pressed"])

# Controller button and axis constants
ABS_X = "ABS_X"
ABS_Y = "ABS_Y"
#: D-pads that report as a hat switch instead of four buttons. An Xbox
#: Wireless Controller does exactly that on this device (measured).
ABS_HAT0X = "ABS_HAT0X"
ABS_HAT0Y = "ABS_HAT0Y"
#: Analog trigger axes. Bluetooth Xbox pads report LT/RT as ABS_BRAKE and
#: ABS_GAS; USB xpad pads report them as ABS_Z and ABS_RZ (translated by the
#: backend to the same two names).
ABS_BRAKE = "ABS_BRAKE"
ABS_GAS = "ABS_GAS"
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
#: Digital lower-trigger buttons, sent by pads that do not use analog axes.
BTN_TL2 = "BTN_TL2"
BTN_TR2 = "BTN_TR2"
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
KEY_TAB = "KEY_TAB"
KEY_SPACE = "KEY_SPACE"
KEY_HOME = "KEY_HOME"
KEY_END = "KEY_END"
KEY_DELETE = "KEY_DELETE"

#: Pad button -> logical control in the settings file.
BUTTON_CONTROLS = {
    BTN_SOUTH: "a",
    BTN_EAST: "b",
    BTN_NORTH: "x",
    BTN_WEST: "y",
    BTN_TL: "lb",
    BTN_TR: "rb",
    BTN_TL2: "lt",
    BTN_TR2: "rt",
    BTN_SELECT: "select",
    BTN_START: "start",
    BTN_DPAD_UP: "dpad_up",
    BTN_DPAD_DOWN: "dpad_down",
    BTN_DPAD_LEFT: "dpad_left",
    BTN_DPAD_RIGHT: "dpad_right",
}

#: Axis direction -> logical control in the settings file.
#: Trigger axis -> logical control in the settings file.
TRIGGER_AXES = {
    ABS_BRAKE: "lt",
    ABS_GAS: "rt",
}

AXIS_CONTROLS = {
    (ABS_X, 1): "stick_right",
    (ABS_X, -1): "stick_left",
    (ABS_Y, 1): "stick_down",
    (ABS_Y, -1): "stick_up",
    (ABS_HAT0X, 1): "dpad_right",
    (ABS_HAT0X, -1): "dpad_left",
    (ABS_HAT0Y, 1): "dpad_down",
    (ABS_HAT0Y, -1): "dpad_up",
}

#: Default pad button -> keyboard key.
BUTTON_KEYS = {
    button: DEFAULT_CONTROLS[control] for button, control in BUTTON_CONTROLS.items()
}

#: Keys that repeat while the button or direction stays held.
REPEATING_KEYS = frozenset({KEY_UP, KEY_DOWN, KEY_LEFT, KEY_RIGHT})

#: Axes that steer: the left stick and a d-pad reported as a hat switch.
STEERING_AXES = (ABS_X, ABS_Y, ABS_HAT0X, ABS_HAT0Y)

#: Default axis direction -> keyboard key. evdev reports "up" as negative ABS_Y.
AXIS_DIRECTION_KEYS = {
    direction: DEFAULT_CONTROLS[control]
    for direction, control in AXIS_CONTROLS.items()
}


class ControllerInputMapper:
    """Turns controller events into keyboard key transitions."""

    # Thresholds as a fraction of the stick's half-range, so they mean the
    # same thing on a pad reporting -32768..32767 and one reporting 0..255.
    DEFAULT_DEAD_ZONE = 0.30
    DEFAULT_PRESS_THRESHOLD = 0.55
    DEFAULT_RELEASE_THRESHOLD = 0.30
    #: How far past the release threshold the press threshold sits.
    HYSTERESIS = 0.25

    # Hold-to-repeat: wait this long, then repeat this often.
    DEFAULT_REPEAT_DELAY = 0.40
    DEFAULT_REPEAT_INTERVAL = 0.12

    # Triggers are one-way axes (rest at 0, full at max). Use a fixed pair of
    # thresholds with hysteresis so a trigger held halfway does not chatter.
    TRIGGER_PRESS_THRESHOLD = 0.50
    TRIGGER_RELEASE_THRESHOLD = 0.30

    def __init__(self, config: Config | None = None):
        # Keys held down by buttons, one set per device.
        self.held_keys: dict[str, set[str]] = {}
        # Keys held down by axes, one set per device.
        self.held_axis_keys: dict[str, set[str]] = {}
        # Deflection direction each axis is in (+1 or -1), per device.
        self.axis_state: dict[str, dict[str, int]] = {}
        # Repeat schedule: device_id -> {key: monotonic time of next press}
        self._repeat_due: dict[str, dict[str, float]] = {}
        # Trigger state: device_id -> {axis name: True while pressed}.
        self.trigger_active: dict[str, dict[str, bool]] = {}
        self._install_config(config or Config())

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------

    def _install_config(self, config: Config) -> None:
        controls = dict(DEFAULT_CONTROLS)
        for key, value in getattr(config, "controls", {}).items():
            if key in DEFAULT_CONTROLS and value in KEY_CHOICES:
                controls[key] = value
        # The trigger axes look up their key here; button_keys also carries
        # LT/RT for pads that send BTN_TL2/BTN_TR2 instead of analog axes.
        self.control_keys = controls
        self.button_keys = {
            button: controls[control]
            for button, control in BUTTON_CONTROLS.items()
        }
        self.axis_direction_keys = {
            direction: controls[control]
            for direction, control in AXIS_CONTROLS.items()
        }
        self.dead_zone = float(config.dead_zone)
        self.repeat_delay = float(config.repeat_delay)
        self.repeat_interval = float(config.repeat_interval)
        self.repeat_enabled = bool(config.repeat)
        self.stick_enabled = bool(config.stick)

    def apply_config(self, config: Config) -> list[KeyTransition]:
        """Switch to *config* and release keys held under the old mapping.

        The returned transitions release any held key before the new map is
        used, so a key cannot stay down when its control is remapped.
        """
        released = self.release_all()
        self._install_config(config)
        return released

    # ------------------------------------------------------------------
    # Button events
    # ------------------------------------------------------------------

    def handle_key_event(
        self, device: str, key: str, value: int, *, now: float | None = None
    ) -> list[KeyTransition]:
        """Handle a button press or release. *value* is 1 for press, 0 for release."""
        held = self.held_keys.setdefault(device, set())
        mapped = self.button_keys.get(key)
        if mapped is None or value not in (0, 1):
            return []
        now = time.monotonic() if now is None else now

        if value == 1:
            held.add(mapped)
            if self.repeat_enabled and mapped in REPEATING_KEYS:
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

        A direction presses once the deflection reaches the press threshold and
        releases below the dead zone. The gap is the hysteresis that stops a
        stick resting near the threshold from chattering. Held direction keys
        repeat through :meth:`repeats`.
        """
        if axis in TRIGGER_AXES:
            return self._handle_trigger_axis(
                device, axis, value, min_val, max_val
            )
        if axis not in STEERING_AXES:
            return []
        if axis in (ABS_X, ABS_Y) and not self.stick_enabled:
            deflection = 0.0
        else:
            deflection = self._deflection(value, min_val, max_val)
        if deflection is None:
            return []
        held_axis = self.held_axis_keys.setdefault(device, set())
        state = self.axis_state.setdefault(device, {})
        repeats = self._repeat_due.setdefault(device, {})

        press = min(0.95, self.dead_zone + self.HYSTERESIS)
        release = self.dead_zone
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
        # KEY_RIGHT, or a user can map them to the same key), so the held keys
        # are the union over all axes.
        wanted = {
            self.axis_direction_keys[(held, sign)]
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
            if self.repeat_enabled and key in REPEATING_KEYS:
                repeats[key] = now + self.repeat_delay
            transitions.append(KeyTransition(key, True))
        return transitions

    def _handle_trigger_axis(
        self,
        device: str,
        axis: str,
        value: int,
        min_val: int,
        max_val: int,
    ) -> list[KeyTransition]:
        """Turn an analog trigger position into a press or release edge.

        A trigger rests at its minimum and rises to its maximum, so the level
        is normalised to 0.0..1.0. The press and release thresholds differ so
        a trigger held near the middle keeps its state instead of bouncing.
        """
        span = max_val - min_val
        if span <= 0:
            return []
        level = max(0.0, min(1.0, (value - min_val) / span))
        active = self.trigger_active.setdefault(device, {})
        was_down = active.get(axis, False)
        if not was_down and level >= self.TRIGGER_PRESS_THRESHOLD:
            pressed = True
        elif was_down and level <= self.TRIGGER_RELEASE_THRESHOLD:
            pressed = False
        else:
            return []
        active[axis] = pressed
        key = self.control_keys[TRIGGER_AXES[axis]]
        held = self.held_keys.setdefault(device, set())
        if pressed:
            held.add(key)
        else:
            held.discard(key)
        return [KeyTransition(key, pressed)]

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
        if not self.repeat_enabled:
            return []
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
        if not self.repeat_enabled:
            return None
        now = time.monotonic() if now is None else now
        due = [at for schedule in self._repeat_due.values() for at in schedule.values()]
        if not due:
            return None
        return max(0.0, min(due) - now)

    # ------------------------------------------------------------------
    # Disconnect and config reload
    # ------------------------------------------------------------------

    def release_all(self) -> list[KeyTransition]:
        """Release every key held for every device."""
        devices = (
            set(self.held_keys)
            | set(self.held_axis_keys)
            | set(self.axis_state)
            | set(self.trigger_active)
            | set(self._repeat_due)
        )
        transitions: list[KeyTransition] = []
        for device in sorted(devices):
            transitions.extend(self.release_device(device))
        return transitions

    def release_device(self, device: str) -> list[KeyTransition]:
        """Release every key held for *device* (e.g. when the pad disconnects)."""
        transitions: list[KeyTransition] = []
        self._repeat_due.pop(device, None)
        self.trigger_active.pop(device, None)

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
