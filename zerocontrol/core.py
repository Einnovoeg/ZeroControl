from typing import Dict, Optional
from collections import namedtuple

KeyTransition = namedtuple("KeyTransition", ["key", "pressed"])

# Macro definition for button combinations
# A macro is a sequence of KeyTransition events that can be triggered
# with an optional delay between events
Macro = namedtuple("Macro", ["name", "sequence", "delay"])

# Controller button constants
ABS_X = "ABS_X"
BTN_DPAD_UP = "BTN_DPAD_UP"
BTN_DPAD_DOWN = "BTN_DPAD_DOWN"
BTN_EAST = "BTN_EAST"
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

# Per-device button remapping mappings
# Key: button constant, Value: keyboard key constant (overrides defaults)
button_remaps: Dict[str, str] = {}

# Profile storage
remap_profiles: Dict[str, Dict[str, str]] = {}  # profile_name -> {button: key}

# Default remappings (used when no per-device remap is set)
default_remaps: Dict[str, str] = {
    BTN_DPAD_UP: "KEY_UP",
    BTN_DPAD_DOWN: "KEY_DOWN",
    BTN_SOUTH: "KEY_ENTER",
    BTN_EAST: "KEY_ESC",
    BTN_WEST: "KEY_BACK",
    BTN_TL: "KEY_PAGE_UP",
    BTN_TR: "KEY_PAGE_DOWN",
    BTN_SELECT: "KEY_MENU",
    BTN_START: "KEY_HOME",
}
ABS_X = "ABS_X"
BTN_DPAD_UP = "BTN_DPAD_UP"
BTN_DPAD_DOWN = "BTN_DPAD_DOWN"
BTN_EAST = "BTN_EAST"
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


class ControllerInputMapper:
    """Maps controller input events to keyboard key transitions for the CardPuter Zero launcher."""

    # Default dead zone and hysteresis thresholds for axis events
    DEFAULT_DEAD_ZONE = 10_000
    DEFAULT_PRESS_THRESHOLD = 18_000
    DEFAULT_RELEASE_THRESHOLD = 10_000

    def __init__(self):
        # Per-device tracking of held keyboard keys
        self.held_keys: dict[str, set[str]] = {}
        # Per-device tracking of axis-derived keys (e.g., KEY_RIGHT from stick, KEY_DOWN from Y axis)
        self.held_axis_keys: dict[str, set[str]] = {}
        # Per-controller calibration: device_id -> {dead_zone, press_threshold, release_threshold}
        self.controller_thresholds: dict[str, dict[str, int]] = {}
        # Per-device button remappings: device_id -> {button: key}
        self.button_remaps: dict[str, dict[str, str]] = {}
        # Remap profiles: profile_name -> {button: key}
        self.remap_profiles: dict[str, dict[str, str]] = {}
        # Macro definitions: macro_name -> Macro
        self.macros: dict[str, Macro] = {}

    # ------------------------------------------------------------------
    # Key event handling
    # ------------------------------------------------------------------

    def handle_key_event(self, device: str, key: str, value: int) -> list[KeyTransition]:
        """Handle a discrete controller button press/release event.

        Args:
            device: The controller device identifier (e.g. "pad-1").
            key: The button constant (e.g. BTN_DPAD_UP, BTN_SOUTH, BTN_EAST).
            value: 1 for pressed, 0 for released.

        Returns:
            A list of KeyTransition objects (usually one entry).
        """
        if device not in self.held_keys:
            self.held_keys[device] = set()

        transitions: list[KeyTransition] = []

        if value == 1:
            mapped = self._map_controller_button(key, device)
            if mapped is not None:
                self.held_keys[device].add(mapped)
                transitions.append(KeyTransition(mapped, True))
        elif value == 0:
            mapped = self._map_controller_button(key, device)
            if mapped is not None:
                self.held_keys[device].discard(mapped)
                transitions.append(KeyTransition(mapped, False))

        return transitions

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

    def _get_thresholds(self, device: str) -> dict[str, int]:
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
    ) -> list[KeyTransition]:
        """Handle a controller axis event with dead zone and hysteresis for 2D navigation.

        Supports both ABS_X (horizontal) and ABS_Y (vertical) axes.

        Dead zone: values where |value| < dead_zone are ignored.
        Press threshold: |value| > press_threshold triggers key press.
        Release threshold: moving toward neutral beyond release_threshold releases the key.
        Hysteresis prevents chatter when the stick is near the threshold.

        ABS_X mapping:
          positive beyond press threshold → KEY_RIGHT
          held KEY_RIGHT is released only when value falls below release_threshold while holding

        ABS_Y mapping:
          positive beyond press threshold → KEY_DOWN
          negative beyond release threshold (value < -release_threshold) → release KEY_DOWN

        The keyboard-held state is respected: if the corresponding key is already
        held via keyboard, axis events will not additionally press it.

        Args:
            device: The controller device identifier.
            axis: The axis constant (ABS_X or ABS_Y).
            value: The raw axis value (min_val..max_val).
            min_val: Minimum possible axis value.
            max_val: Maximum possible axis value.

        Returns:
            A list of KeyTransition objects (zero or one entry).
        """
        if device not in self.held_keys:
            self.held_keys[device] = set()
        if device not in self.held_axis_keys:
            self.held_axis_keys[device] = set()

        transitions: list[KeyTransition] = []

        # Only handle left-stick axes
        if axis not in (ABS_X, "ABS_Y"):
            return transitions

        # Retrieve per-controller thresholds (with defaults fallback)
        thrs = self._get_thresholds(device)
        dead_zone = thrs["dead_zone"]
        press_threshold = thrs["press_threshold"]
        release_threshold = thrs["release_threshold"]

        # Determine axis-specific key and threshold logic
        if axis == ABS_X:
            key = KEY_RIGHT
            # ABS_X: press on positive threshold, release when below release threshold while holding
            press_above = value > press_threshold
            release_below = value < release_threshold
            in_dead_zone = abs(value) < dead_zone
        else:  # ABS_Y
            key = KEY_DOWN
            # ABS_Y: press on positive threshold, release on negative threshold
            press_above = value > press_threshold
            release_below = value < -release_threshold
            in_dead_zone = abs(value) < dead_zone

        # If keyboard already holds this key, axis events are no-ops
        if key in self.held_keys.get("keyboard", set()):
            return transitions

        currently_held = key in self.held_axis_keys[device]

        if axis == ABS_X:
            # ABS_X logic: press if above threshold and not held;
            # release if below release threshold while held
            if not currently_held and press_above:
                self.held_axis_keys[device].add(key)
                transitions.append(KeyTransition(key, True))
            elif currently_held and release_below:
                self.held_axis_keys[device].discard(key)
                transitions.append(KeyTransition(key, False))
            # If in dead zone while holding: maintain hold (hysteresis), no transition
            # If not pressing and not releasing: no transition
        else:  # ABS_Y
            if not currently_held and press_above:
                self.held_axis_keys[device].add(key)
                transitions.append(KeyTransition(key, True))
            elif currently_held and release_below:
                self.held_axis_keys[device].discard(key)
                transitions.append(KeyTransition(key, False))
            # If currently holding and within dead zone: maintain hold (no transition)

        return transitions

    # ------------------------------------------------------------------
    # Calibration

    def calibrate_dead_zone(
        self,
        device: str,
        axis: str,
        values: list[int],
        *,
        target_neutral: int = 0,
    ) -> dict[str, int]:
        """Calibrate dead zone and thresholds for a given axis on a device.

        Scans the supplied *values* (raw axis readings) and picks thresholds
        so that values near *target_neutral* are in the dead zone, and values
        clearly positive/negative cross the press/release boundaries.

        A simple heuristic is used:
        * dead_zone  = half the half-span of values near neutral
        * press_threshold  = dead_zone + margin (margin = span / 4)
        * release_threshold  = dead_zone - margin (clamped to >= 1)

        The returned dict is stored as the per-controller calibration.

        Args:
            device: The controller device identifier.
            axis: The axis being calibrated ("ABS_X" or "ABS_Y").
            values: List of raw axis readings taken while the stick was
                    gently centred, then moved to extremes.
            target_neutral: The raw value expected for stick-centre (default 0).

        Returns:
            The calibration dict {dead_zone, press_threshold, release_threshold}
            keyed under *device* for future `handle_axis_event` calls.
        """
        if not values:
            # No data — keep defaults
            return self._get_thresholds(device)

        span = max(values) - min(values)
        neutral_readings = [v for v in values if abs(v - target_neutral) < max(span // 10, 1)]
        if not neutral_readings:
            # Could not find neutral readings — keep defaults
            return self._get_thresholds(device)

        neutral_span = max(neutral_readings) - min(neutral_readings)
        dead_zone = max(1, neutral_span // 2)
        margin = max(1, (span // 4) if span > 0 else 1)
        press_threshold = dead_zone + margin
        release_threshold = max(1, dead_zone - margin)

        cal = {
            "dead_zone": dead_zone,
            "press_threshold": press_threshold,
            "release_threshold": release_threshold,
        }
        self.controller_thresholds[device] = cal
        return cal

    # ------------------------------------------------------------------
    # Save / load calibration (JSON-friendly)

    def save_thresholds(self) -> dict[str, dict[str, int]]:
        """Return the entire per-controller calibration map.

        Callers can persist this (e.g. to JSON) and later restore it with
        `load_thresholds`.
        """
        return dict(self.controller_thresholds)

    def load_thresholds(self, stored: dict[str, dict[str, int]]) -> None:
        """Replace the in-memory calibration map with *stored*.

        *stored* should be the output of a prior `save_thresholds()` call
        (or manually constructed with the same schema).
        """
        self.controller_thresholds = dict(stored)

    # ------------------------------------------------------------------
    # Button event handling
    # ------------------------------------------------------------------

    def handle_key_event(self, device: str, key: str, value: int) -> list[KeyTransition]:
        """Handle a discrete controller button press/release event.

        Args:
            device: The controller device identifier (e.g. "pad-1").
            key: The button constant (e.g. BTN_DPAD_UP, BTN_SOUTH, BTN_EAST).
            value: 1 for pressed, 0 for released.

        Returns:
            A list of KeyTransition objects (usually one entry).
        """
        if device not in self.held_keys:
            self.held_keys[device] = set()

        transitions: list[KeyTransition] = []

        if value == 1:
            mapped = self._map_controller_button(key, device)
            if mapped is not None:
                self.held_keys[device].add(mapped)
                transitions.append(KeyTransition(mapped, True))
        elif value == 0:
            mapped = self._map_controller_button(key, device)
            if mapped is not None:
                self.held_keys[device].discard(mapped)
                transitions.append(KeyTransition(mapped, False))

        return transitions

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
    # Axis event handling (left stick X and Y axes)
    # ------------------------------------------------------------------

    def handle_axis_event(
        self,
        device: str,
        axis: str,
        value: int,
        min_val: int,
        max_val: int,
    ) -> list[KeyTransition]:
        """Handle a controller axis event with dead zone and hysteresis for 2D navigation.

        Supports both ABS_X (horizontal) and ABS_Y (vertical) axes.

        Dead zone: values where |value| < dead_zone are ignored.
        Press threshold: |value| > press_threshold triggers key press.
        Release threshold: moving toward neutral beyond release_threshold releases the key.
        Hysteresis prevents chatter when the stick is near the threshold.

        ABS_X mapping:
          positive beyond press threshold → KEY_RIGHT
          held KEY_RIGHT is released only when value falls below release_threshold while holding

        ABS_Y mapping:
          positive beyond press threshold → KEY_DOWN
          negative beyond release threshold (value < -release_threshold) → release KEY_DOWN

        The keyboard-held state is respected: if the corresponding key is already
        held via keyboard, axis events will not additionally press it.

        Args:
            device: The controller device identifier.
            axis: The axis constant (ABS_X or ABS_Y).
            value: The raw axis value (min_val..max_val).
            min_val: Minimum possible axis value.
            max_val: Maximum possible axis value.

        Returns:
            A list of KeyTransition objects (zero or one entry).
        """
        if device not in self.held_keys:
            self.held_keys[device] = set()
        if device not in self.held_axis_keys:
            self.held_axis_keys[device] = set()

        transitions: list[KeyTransition] = []

        # Only handle left-stick axes
        if axis not in (ABS_X, "ABS_Y"):
            return transitions

        # Retrieve per-controller thresholds (with defaults fallback)
        thrs = self._get_thresholds(device)
        dead_zone = thrs["dead_zone"]
        press_threshold = thrs["press_threshold"]
        release_threshold = thrs["release_threshold"]

        # Determine axis-specific key and threshold logic
        if axis == ABS_X:
            key = KEY_RIGHT
            # ABS_X: press on positive threshold, release when below release threshold while holding
            press_above = value > press_threshold
            release_below = value < release_threshold
            in_dead_zone = abs(value) < dead_zone
        else:  # ABS_Y
            key = KEY_DOWN
            # ABS_Y: press on positive threshold, release on negative threshold
            press_above = value > press_threshold
            release_below = value < -release_threshold
            in_dead_zone = abs(value) < dead_zone

        # If keyboard already holds this key, axis events are no-ops
        if key in self.held_keys.get("keyboard", set()):
            return transitions

        currently_held = key in self.held_axis_keys[device]

        if axis == ABS_X:
            # ABS_X logic: press if above threshold and not held;
            # release if below release threshold while held
            if not currently_held and press_above:
                self.held_axis_keys[device].add(key)
                transitions.append(KeyTransition(key, True))
            elif currently_held and release_below:
                self.held_axis_keys[device].discard(key)
                transitions.append(KeyTransition(key, False))
            # If in dead zone while holding: maintain hold (hysteresis), no transition
            # If not pressing and not releasing: no transition
        else:  # ABS_Y
            if not currently_held and press_above:
                self.held_axis_keys[device].add(key)
                transitions.append(KeyTransition(key, True))
            elif currently_held and release_below:
                self.held_axis_keys[device].discard(key)
                transitions.append(KeyTransition(key, False))
            # If currently holding and within dead zone: maintain hold (no transition)

        return transitions

    # ------------------------------------------------------------------
    # Release device

    def release_device(self, device: str) -> list[KeyTransition]:
        """Release all keys currently held for a given controller device.

        Args:
            device: The controller device identifier (e.g. "pad-1").

        Returns:
            A list of KeyTransition objects, one per released key.
        """
        transitions: list[KeyTransition] = []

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

        # Also release any keyboard-held keys (shared state across devices)
        if "keyboard" in self.held_keys:
            for key in list(self.held_keys["keyboard"]):
                transitions.append(KeyTransition(key, False))
            self.held_keys["keyboard"].clear()

        return transitions

    # ------------------------------------------------------------------
    # Internal mapping helpers

    def _map_controller_button(self, button: str, device: str = "") -> Optional[str]:
        """Map a controller button constant to its keyboard equivalent.

        The CardPutter Zero launcher maps:
          BTN_DPAD_UP  → KEY_UP
          BTN_DPAD_DOWN → KEY_DOWN (new)
          BTN_SOUTH    → KEY_ENTER (confirm)
          BTN_EAST     → KEY_ESC (back)
          BTN_WEST     → KEY_BACK
          BTN_TL       → KEY_PAGE_UP
          BTN_TR       → KEY_PAGE_DOWN
          BTN_SELECT   → KEY_MENU
          BTN_START    → KEY_HOME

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
            BTN_DPAD_UP: KEY_UP,
            BTN_DPAD_DOWN: KEY_DOWN,
            BTN_SOUTH: KEY_ENTER,
            BTN_EAST: KEY_ESC,
            BTN_WEST: KEY_BACK,
            BTN_TL: KEY_PAGE_UP,
            BTN_TR: KEY_PAGE_DOWN,
            BTN_SELECT: KEY_MENU,
            BTN_START: KEY_HOME,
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
            pass    # ------------------------------------------------------------------
    # Macro definition/playback
    # ------------------------------------------------------------------

    def define_macro(self, name: str, button_sequence: list[str], delay: float = 0.0, device: str = "") -> None:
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
                "sequence": [{"key": t.key, "pressed": t.pressed} for t in macro.sequence],
                "delay": macro.delay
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
                sequence.append(KeyTransition(key=item["key"], pressed=item["pressed"]))
            self.macros[name] = Macro(name=name, sequence=sequence, delay=data.get("delay", 0.0))

    def clear_macros(self) -> None:
        """Clear all defined macros.
        """
        self.macros = {}
