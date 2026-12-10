"""Map controller input to Cardputer Zero launcher key transitions."""
from __future__ import annotations

import time
from collections import namedtuple
from typing import Dict, Optional

KeyTransition = namedtuple("KeyTransition", ["key", "pressed"])

# Macro definition for button combinations
# A macro is a sequence of KeyTransition events that can be triggered
# with an optional delay between events
Macro = namedtuple("Macro", ["name", "sequence", "delay"])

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
EV_KEY = "EV_KEY"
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
KEY_PAGE_UP = "KEY_PAGE_UP"
KEY_PAGE_DOWN = "KEY_PAGE_DOWN"
KEY_MENU = "KEY_MENU"
KEY_HOME = "KEY_HOME"

#: Launcher keys that repeat while the stick or d-pad keeps them held.
REPEATING_KEYS = frozenset({KEY_UP, KEY_DOWN, KEY_LEFT, KEY_RIGHT})

#: Axes that steer the launcher. The stick comes as ABS_X/ABS_Y and a d-pad
#: that is a hat switch comes as ABS_HAT0X/ABS_HAT0Y.
STEERING_AXES = (ABS_X, ABS_Y, ABS_HAT0X, ABS_HAT0Y)

#: Axis direction → launcher key. evdev reports "up" as negative ABS_Y.
#:
#: The APPLaunch home screen only acts on LEFT, RIGHT and ENTER, so the stick
#: has no vertical key: up presses KEY_LEFT (next item) and down presses
#: KEY_RIGHT (previous item), the same as the horizontal directions. Other
#: launcher pages and apps that read KEY_UP / KEY_DOWN lose those from the
#: stick, which is why both keys stay available for remaps.
AXIS_DIRECTION_KEYS = {
    (ABS_X, 1): KEY_RIGHT,
    (ABS_X, -1): KEY_LEFT,
    (ABS_Y, 1): KEY_RIGHT,
    (ABS_Y, -1): KEY_LEFT,
    (ABS_HAT0X, 1): KEY_RIGHT,
    (ABS_HAT0X, -1): KEY_LEFT,
    (ABS_HAT0Y, 1): KEY_RIGHT,
    (ABS_HAT0Y, -1): KEY_LEFT,
}

class ControllerInputMapper:
    """Maps controller input events to keyboard key transitions for the CardPuter Zero launcher."""

    # Thresholds as a fraction of the stick's half-range, so they mean the
    # same thing on a pad reporting -32768..32767 and one reporting 0..255.
    DEFAULT_DEAD_ZONE = 0.30
    DEFAULT_PRESS_THRESHOLD = 0.55
    DEFAULT_RELEASE_THRESHOLD = 0.30

    # Hold-to-repeat: wait this long, then repeat this often.
    DEFAULT_REPEAT_DELAY = 0.40
    DEFAULT_REPEAT_INTERVAL = 0.12

    def __init__(self):
        # Per-device tracking of held keyboard keys
        self.held_keys: dict[str, set[str]] = {}
        # Keys the axes are currently holding down, one set per device.
        self.held_axis_keys: dict[str, set[str]] = {}
        # Direction each axis is deflected in (+1 or -1), one entry per device.
        # Kept per axis so that both axes may press the same launcher key, which
        # they do now: up and left both press KEY_LEFT.
        self.axis_state: dict[str, dict[str, int]] = {}
        # Per-controller calibration: device_id -> {dead_zone, press_threshold, release_threshold}
        self.controller_thresholds: dict[str, dict[str, float]] = {}
        # Per-device button remappings: device_id -> {button: key}
        self.button_remaps: dict[str, dict[str, str]] = {}
        # Remap profiles: profile_name -> {button: key}
        self.remap_profiles: dict[str, dict[str, str]] = {}
        # Macro definitions: macro_name -> Macro
        self.macros: dict[str, Macro] = {}
        # Repeat schedule: device_id -> {key: monotonic time the next press is due}
        self._repeat_due: dict[str, dict[str, float]] = {}
        self.repeat_delay = self.DEFAULT_REPEAT_DELAY
        self.repeat_interval = self.DEFAULT_REPEAT_INTERVAL

    # ------------------------------------------------------------------
    # Key event handling
    # ------------------------------------------------------------------

    def handle_key_event(
        self, device: str, key: str, value: int, *, now: float | None = None
    ) -> list[KeyTransition]:
        """Handle a discrete controller button press/release event.

        Args:
            device: The controller device identifier (e.g. "pad-1").
            key: The button constant (e.g. BTN_DPAD_UP, BTN_SOUTH, BTN_EAST).
            value: 1 for pressed, 0 for released.
            now: Clock reading used for repeat scheduling (defaults to
                ``time.monotonic()``).

        Returns:
            A list of KeyTransition objects (usually one entry).
        """
        held = self.held_keys.setdefault(device, set())
        mapped = self._map_controller_button(key, device)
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

    def handle_keyboard_event(self, key: str, value: int) -> list[KeyTransition]:
        """Handle a direct keyboard event.

        Args:
            key: The keyboard key constant (e.g. KEY_ENTER, KEY_ESC, KEY_RIGHT, KEY_DOWN).
            value: 1 for pressed, 0 for released.

        Returns:
            A list of KeyTransition objects (usually one entry).
        """
        transitions: list[KeyTransition] = []

        if value == 1:
            self.held_keys.setdefault("keyboard", set()).add(key)
            transitions.append(KeyTransition(key, True))
        # value == 0 is intentionally absorbed here; release_device()
        # manages the key state so controller/keyboard interactions work correctly.

        return transitions

    # ------------------------------------------------------------------
    # Get per-controller thresholds (with fallback to defaults)
    # ------------------------------------------------------------------

    def _get_thresholds(self, device: str) -> dict[str, float]:
        """Return the calibration thresholds for *device*, falling back to defaults."""
        if device in self.controller_thresholds:
            return self.controller_thresholds[device]
        # First-time use for this device — store defaults and return them
        self.controller_thresholds[device] = {
            "dead_zone": self.DEFAULT_DEAD_ZONE,
            "press_threshold": self.DEFAULT_PRESS_THRESHOLD,
            "release_threshold": self.DEFAULT_RELEASE_THRESHOLD,
        }
        return self.controller_thresholds[device]

    # ------------------------------------------------------------------
    # Axis event handling (left stick X and Y axes)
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
        """Handle a controller axis event for 2D navigation.

        The raw *value* is first placed inside the axis range reported by the
        device: the neutral point is the middle of ``min_val..max_val`` and a
        full deflection is ±1.0. Thresholds are fractions of that deflection,
        so a pad with narrow or non-zero-centred axes behaves like any other.

        Each direction is handled independently:

          ABS_X or ABS_HAT0X positive → KEY_RIGHT, negative → KEY_LEFT
          ABS_Y or ABS_HAT0Y positive → KEY_RIGHT, negative → KEY_LEFT

        There is no vertical key because the APPLaunch home screen ignores
        KEY_UP and KEY_DOWN; see ``AXIS_DIRECTION_KEYS``.

        A direction presses once the deflection reaches ``press_threshold``
        and releases below ``release_threshold``; the gap is the hysteresis
        that stops a stick resting near the threshold from chattering. Held
        directions are re-pressed by :meth:`repeats` (hold-to-repeat), which
        works even when the stick sits perfectly still and no further events
        arrive. Keyboard-held keys are left alone.

        Args:
            device: The controller device identifier.
            axis: The axis constant (ABS_X or ABS_Y).
            value: The raw axis value (min_val..max_val).
            min_val: Minimum possible axis value, as reported by the device.
            max_val: Maximum possible axis value, as reported by the device.
            now: Clock reading used for repeat scheduling.

        Returns:
            A list of KeyTransition objects (at most two: a release and a press).
        """
        if axis not in STEERING_AXES:
            return []
        self.held_keys.setdefault(device, set())
        held_axis = self.held_axis_keys.setdefault(device, set())
        state = self.axis_state.setdefault(device, {})
        repeats = self._repeat_due.setdefault(device, {})

        deflection = self._deflection(value, min_val, max_val)
        if deflection is None:
            return []

        thrs = self._get_thresholds(device)
        keyboard_held = self.held_keys.get("keyboard", set())
        now = time.monotonic() if now is None else now

        # Decide this axis's direction, with hysteresis so a stick resting near
        # the threshold does not chatter.
        press, release = thrs["press_threshold"], thrs["release_threshold"]
        current = state.get(axis)
        if deflection >= press:
            state[axis] = 1
        elif deflection <= -press:
            state[axis] = -1
        elif current is not None and deflection * current >= release:
            state[axis] = current  # still inside the band: keep holding
        else:
            state.pop(axis, None)

        # Both axes may now press the same key (up and left are both KEY_LEFT),
        # so the keys to hold are the union over the axes. Tracking the union
        # stops one axis from releasing the key the other one holds.
        wanted = {
            AXIS_DIRECTION_KEYS[(held, sign)]
            for held, sign in state.items()
            if held in STEERING_AXES
        } - keyboard_held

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
    def _deflection(value: int, min_val: int, max_val: int) -> Optional[float]:
        """Position of *value* within ``min_val..max_val`` as -1.0 .. 1.0.

        Returns None for a range without width, where no neutral point exists.
        """
        centre = (min_val + max_val) / 2
        half = (max_val - min_val) / 2
        if half <= 0:
            return None
        return max(-1.0, min(1.0, (value - centre) / half))

    # ------------------------------------------------------------------
    # Hold-to-repeat
    # ------------------------------------------------------------------

    def repeats(self, now: float | None = None) -> list[KeyTransition]:
        """Presses for navigation keys held long enough to repeat.

        Autorepeat is sent as repeated presses with a single release when the
        control is let go, the same way a keyboard reports a held arrow key.
        Call it from the event loop: with a still stick no further input
        events arrive, so the loop's clock is what drives the repeat.
        """
        now = time.monotonic() if now is None else now
        transitions: list[KeyTransition] = []
        for due in self._repeat_due.values():
            for key, at in list(due.items()):
                if at > now:
                    continue
                due[key] = now + self.repeat_interval
                transitions.append(KeyTransition(key, True))
        return transitions

    def next_repeat_in(self, now: float | None = None) -> Optional[float]:
        """Seconds until the next repeat is due, or None when nothing repeats."""
        now = time.monotonic() if now is None else now
        due = [at for schedule in self._repeat_due.values() for at in schedule.values()]
        if not due:
            return None
        return max(0.0, min(due) - now)

    # ------------------------------------------------------------------
    # Calibration
    # ------------------------------------------------------------------

    def calibrate_dead_zone(
        self,
        device: str,
        axis: str,
        values: list[int],
        *,
        target_neutral: int = 0,
        min_val: int = -32_768,
        max_val: int = 32_767,
    ) -> dict[str, float]:
        """Calibrate dead zone and thresholds for a given axis on a device.

        Scans the supplied *values* (raw axis readings) and picks thresholds
        relative to the axis range, so values near *target_neutral* land in
        the dead zone and a full deflection always counts as pressed.

        The heuristic is:
        * dead_zone = largest resting deflection seen, plus a small margin
        * press_threshold = dead_zone plus a third of the remaining travel
        * release_threshold = dead_zone

        The returned dict is stored as the per-controller calibration.

        Args:
            device: The controller device identifier.
            axis: The axis being calibrated (ABS_X or ABS_Y).
            values: List of raw axis readings taken while the stick was
                    gently centred, then moved to extremes.
            target_neutral: The raw value expected for stick-centre (default 0).
            min_val: Minimum axis value, as reported by the device.
            max_val: Maximum axis value, as reported by the device.

        Returns:
            The calibration dict {dead_zone, press_threshold, release_threshold}
            keyed under *device* for future `handle_axis_event` calls.
        """
        if not values:
            # No data — keep defaults
            return self._get_thresholds(device)

        deflections = [
            d
            for d in (self._deflection(v, min_val, max_val) for v in values)
            if d is not None
        ]
        if not deflections:
            return self._get_thresholds(device)

        neutral = self._deflection(target_neutral, min_val, max_val) or 0.0
        span = max(deflections) - min(deflections)
        resting = [
            abs(d - neutral)
            for d in deflections
            if abs(d - neutral) <= max(span / 10, 0.02)
        ]
        if not resting:
            # Could not find neutral readings — keep defaults
            return self._get_thresholds(device)

        dead_zone = min(0.9, max(0.05, max(resting) + 0.05))
        press_threshold = min(0.95, dead_zone + (1.0 - dead_zone) / 3)

        cal = {
            "dead_zone": dead_zone,
            "press_threshold": press_threshold,
            "release_threshold": dead_zone,
        }
        self.controller_thresholds[device] = cal
        return cal

    # ------------------------------------------------------------------
    # Save / load calibration (JSON-friendly)
    # ------------------------------------------------------------------

    def save_thresholds(self) -> dict[str, dict[str, float]]:
        """Return the entire per-controller calibration map.

        Callers can persist this (e.g. to JSON) and later restore it with
        `load_thresholds`.
        """
        return dict(self.controller_thresholds)

    def load_thresholds(self, stored: dict[str, dict[str, float]]) -> None:
        """Replace the in-memory calibration map with *stored*.

        *stored* should be the output of a prior `save_thresholds()` call
        (or manually constructed with the same schema).
        """
        self.controller_thresholds = dict(stored)

    # ------------------------------------------------------------------
    # Release device
    # ------------------------------------------------------------------

    def release_device(self, device: str) -> list[KeyTransition]:
        """Release all keys currently held for a given controller device.

        Args:
            device: The controller device identifier (e.g. "pad-1").

        Returns:
            A list of KeyTransition objects, one per released key.
        """
        transitions: list[KeyTransition] = []
        self._repeat_due.pop(device, None)

        # Release held keys for this specific device
        if device in self.held_keys:
            for key in list(self.held_keys[device]):
                transitions.append(KeyTransition(key, False))
            self.held_keys[device].clear()

        # Release axis-held keys for this device
        if device in self.held_axis_keys:
            for key in list(self.held_axis_keys[device]):
                transitions.append(KeyTransition(key, False))
            self.held_axis_keys[device].clear()
        # An unplugged pad must not leave a remembered stick direction behind.
        self.axis_state.pop(device, None)

        # Also release any keyboard-held keys (shared state across devices)
        if "keyboard" in self.held_keys:
            for key in list(self.held_keys["keyboard"]):
                transitions.append(KeyTransition(key, False))
            self.held_keys["keyboard"].clear()

        return transitions

    # ------------------------------------------------------------------
    # Internal mapping helpers
    # ------------------------------------------------------------------

    def _map_controller_button(self, button: str, device: str = "") -> Optional[str]:
        """Map a controller button constant to its keyboard equivalent.

        The APPLaunch home screen acts on three keys only: KEY_LEFT and
        KEY_RIGHT switch items on press, and KEY_ENTER launches the current
        app on release. KEY_UP, KEY_DOWN, KEY_ESC, KEY_BACK, KEY_MENU,
        KEY_HOME and the page keys do nothing there.

        Every default therefore lands on one of those three keys, so no button
        is dead on the home screen:
          BTN_SOUTH, BTN_NORTH, BTN_START → KEY_ENTER (launch)
          BTN_WEST, BTN_TL, BTN_SELECT    → KEY_LEFT  (next item)
          BTN_EAST, BTN_TR                → KEY_RIGHT (previous item)
          BTN_DPAD_LEFT, BTN_DPAD_UP      → KEY_LEFT
          BTN_DPAD_RIGHT, BTN_DPAD_DOWN   → KEY_RIGHT

        A pad that names its face buttons BTN_A, BTN_B, BTN_X and BTN_Y is
        translated to the positional names first, in
        :func:`zerocontrol.backend.canonical_button`, so those buttons work too.

        Per-device remappings set via `map_button()` take priority over these defaults.

        Args:
            button: The controller button constant.
            device: The controller device identifier, or "" for global remaps.
        """
        # Check per-device remappings first
        mapped = self._remap_button_for_device(button, device)
        if mapped is not None:
            return mapped

        # Fall back to default mappings
        mapping: dict[str, str] = {
            BTN_SOUTH: KEY_ENTER,
            BTN_NORTH: KEY_ENTER,
            BTN_START: KEY_ENTER,
            BTN_WEST: KEY_LEFT,
            BTN_TL: KEY_LEFT,
            BTN_SELECT: KEY_LEFT,
            BTN_EAST: KEY_RIGHT,
            BTN_TR: KEY_RIGHT,
            BTN_DPAD_LEFT: KEY_LEFT,
            BTN_DPAD_UP: KEY_LEFT,
            BTN_DPAD_RIGHT: KEY_RIGHT,
            BTN_DPAD_DOWN: KEY_RIGHT,
        }
        return mapping.get(button)

    def _remap_button_for_device(self, button: str, device: str) -> Optional[str]:
        """Check per-device button remappings.

        Args:
            button: The controller button constant (e.g. BTN_SOUTH).
            device: The device identifier (e.g. "pad-1"), or "" for global remaps.

        Returns:
            Mapped keyboard key constant, or None if not remapped.
        """
        if device and device in self.button_remaps:
            if button in self.button_remaps[device]:
                return self.button_remaps[device][button]
        if "" in self.button_remaps and button in self.button_remaps.get("", {}):
            # Global remaps (empty device key)
            return self.button_remaps[""].get(button)
        return None

    def map_button(self, device: str, button: str, key: str) -> None:
        """Remap a controller button to a different keyboard key for a specific device.

        Args:
            device: The controller device identifier (e.g. "pad-1").
            button: The controller button constant (e.g. BTN_SOUTH).
            key: The keyboard key constant to map to (e.g. KEY_SPACE).

        Example:
            mapper.map_button("pad-1", "BTN_SOUTH", "KEY_SPACE")  # Confirm → space
        """
        if device not in self.button_remaps:
            self.button_remaps[device] = {}
        self.button_remaps[device][button] = key

    def unmap_button(self, device: str, button: str) -> None:
        """Remove a button remapping for a device.

        Args:
            device: The controller device identifier.
            button: The controller button constant to unmap.
        """
        if device in self.button_remaps and button in self.button_remaps[device]:
            del self.button_remaps[device][button]
            # Clean up empty device entries
            if not self.button_remaps[device]:
                del self.button_remaps[device]

    def save_remap_profiles(self) -> Dict[str, Dict[str, str]]:
        """Return all per-device remappings for persistence.

        Returns a dict keyed by device ID, each value being the remap dict
        for that device. Callers can persist this (e.g. to JSON) and later
        restore it with `load_remap_profiles`.
        """
        return dict(self.button_remaps)

    def load_remap_profiles(self, stored: Dict[str, Dict[str, str]]) -> None:
        """Replace the in-memory remapping map with *stored*.

        *stored* should be the output of a prior `save_remap_profiles()` call
        (or manually constructed with the same schema).
        """
        self.button_remaps = dict(stored)

    def apply_remap_profile(self, profile_name: str, device: str) -> None:
        """Apply a saved remap profile to a device.

        Args:
            profile_name: Name of the profile to apply (matches keys from
                saved remap profiles).
            device: The device identifier to apply the profile to.
        """
        if profile_name in self.remap_profiles:
            if device not in self.button_remaps:
                self.button_remaps[device] = {}
            self.button_remaps[device] = dict(self.remap_profiles[profile_name])

    def save_remap_profile(self, profile_name: str) -> None:
        """Save the current remappings as a named profile.

        Args:
            profile_name: Name to assign to this profile save.
        """
        self.remap_profiles[profile_name] = dict(self.button_remaps)

    def load_remap_profile(self, profile_name: str) -> None:
        """Load a saved remap profile into memory.

        Args:
            profile_name: Name of the profile to load.
        """
        if profile_name in self.remap_profiles:
            self.button_remaps = dict(self.remap_profiles[profile_name])

    def clear_remap_profile(self, profile_name: str) -> None:
        """Clear a saved remap profile.

        Args:
            profile_name: Name of the profile to clear.
        """
        if profile_name in self.remap_profiles:
            del self.remap_profiles[profile_name]
            # Also clear from memory if currently loaded
            # (caller can re-assign self.button_remaps as needed)

    # ------------------------------------------------------------------
    # Macro definition/playback
    # ------------------------------------------------------------------

    def define_macro(
        self, name: str, button_sequence: list[str], delay: float = 0.0, device: str = ""
    ) -> None:
        """Define a macro from a sequence of controller button constants.

        Args:
            name: Name of the macro to create.
            button_sequence: List of button constants (e.g. ["BTN_SOUTH", "BTN_EAST"]).
            delay: Delay in seconds between each key event in the sequence.
            device: The controller device identifier (e.g. "pad-1").

        Example:
            mapper.define_macro("quick_turn", ["BTN_EAST", "BTN_WEST"], 0.1)

        The macro stores mapped keyboard key transitions, so remappings
        set via `map_button()` are respected at definition time.
        """
        mapped_sequence = []
        for btn in button_sequence:
            mapped = self._map_controller_button(btn, device)
            if mapped is not None:
                mapped_sequence.append(KeyTransition(mapped, True))
        self.macros[name] = Macro(name=name, sequence=mapped_sequence, delay=delay)

    def trigger_macro(self, device: str, name: str) -> list[KeyTransition]:
        """Play back a defined macro for a given device.

        Args:
            device: The controller device identifier (e.g. "pad-1").
            name: The macro name to trigger.

        Returns:
            A list of KeyTransition objects representing the full macro sequence.

        Example:
            mapper.trigger_macro("pad-1", "quick_turn")
            # Returns [KeyTransition(KEY_ESC, True), KeyTransition(KEY_BACK, True)]

        Note: This returns the key transitions; the caller is responsible for
        actually sending them via `handle_key_event` or similar.
        """
        if name not in self.macros:
            return []

        macro = self.macros[name]
        transitions = []
        for transition in macro.sequence:
            # Use _map_controller_button with device for remap awareness
            mapped = self._map_controller_button(transition.key, device)
            if mapped is not None:
                t = KeyTransition(mapped, transition.pressed)
                transitions.append(t)
            else:
                transitions.append(transition)

        return transitions

    def save_macros(self) -> dict[str, dict[str, list[dict[str, bool]]]]:
        """Return all defined macros for persistence.

        Returns a dict suitable for JSON serialization. Callers can persist this
        (e.g. to JSON) and later restore it with `load_macros`.
        """
        result = {}
        for name, macro in self.macros.items():
            result[name] = {
                "sequence": [
                    {"key": t.key, "pressed": t.pressed} for t in macro.sequence
                ],
                "delay": macro.delay,
            }
        return result

    def load_macros(self, stored: dict[str, dict[str, list[dict[str, bool]]]]) -> None:
        """Replace the in-memory macro map with *stored*.

        *stored* should be the output of a prior `save_macros()` call
        (or manually constructed with the same schema).
        """
        self.macros = {}
        for name, data in stored.items():
            sequence = []
            for item in data.get("sequence", []):
                sequence.append(
                    KeyTransition(key=item["key"], pressed=item["pressed"])
                )
            self.macros[name] = Macro(
                name=name, sequence=sequence, delay=data.get("delay", 0.0)
            )

    def clear_macros(self) -> None:
        """Clear all defined macros."""
        self.macros = {}
