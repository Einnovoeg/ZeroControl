"""Linux evdev/uinput backend for ZeroControl.

python-evdev is imported lazily so this module can be imported (and the rest
of the package exercised) on hosts without it. The daemon itself only runs on
Linux, where a gamepad and /dev/uinput are available.
"""
from __future__ import annotations

import importlib
from dataclasses import dataclass


class BackendUnavailable(RuntimeError):
    """Raised when python-evdev is missing or an input device cannot be used."""


def _evdev():
    try:
        return importlib.import_module("evdev")
    except ImportError as exc:  # pragma: no cover - depends on the host
        raise BackendUnavailable(
            "python-evdev is required: install it with 'pip install evdev' on the Cardputer Zero"
        ) from exc


@dataclass(frozen=True)
class InputEvent:
    """Platform-neutral event passed to :class:`~zerocontrol.daemon.ZeroControlDaemon`."""

    kind: str  # "key" or "abs"
    code: str  # constant name, e.g. "BTN_SOUTH" or "ABS_X"
    value: int
    min: int = 0
    max: int = 0


# Buttons that identify a device as a gamepad during auto-discovery.
GAMEPAD_BUTTONS = ("BTN_SOUTH", "BTN_EAST", "BTN_DPAD_UP")

# Key names the mapper can emit; the virtual keyboard must advertise them.
KEY_NAMES = (
    "KEY_ENTER",
    "KEY_ESC",
    "KEY_RIGHT",
    "KEY_UP",
    "KEY_DOWN",
    "KEY_LEFT",
    "KEY_BACK",
    "KEY_BACKSPACE",
    "KEY_PAGE_UP",
    "KEY_PAGE_DOWN",
    "KEY_MENU",
    "KEY_TAB",
    "KEY_SPACE",
    "KEY_HOME",
    "KEY_END",
    "KEY_DELETE",
)

# python-evdev spells these two Linux names without the second underscore.
# The app keeps its own spelling; this table is the only place that knows the
# difference.
CODE_ALIASES = {
    "KEY_PAGE_UP": "KEY_PAGEUP",
    "KEY_PAGE_DOWN": "KEY_PAGEDOWN",
}

_CODE_NAMES: "dict[tuple[int, int], str] | None" = None


#: Some pads label their face buttons by console letter instead of by
#: position. Measured on an Xbox Wireless Controller on this device: the face
#: buttons arrive as BTN_A, BTN_B, BTN_X and BTN_Y, so fold them onto the
#: positional names the mapper uses.
BUTTON_ALIASES = {
    "BTN_A": "BTN_SOUTH",
    "BTN_B": "BTN_EAST",
    "BTN_X": "BTN_NORTH",
    "BTN_Y": "BTN_WEST",
    "BTN_GAMEPAD": "BTN_SOUTH",
}


def canonical_button(name: str) -> str:
    """Fold a console-style button name (``BTN_X``) onto its position name."""
    return BUTTON_ALIASES.get(name, name)


def code_for(name: str) -> int:
    """Resolve a constant name such as ``BTN_SOUTH`` to its evdev code."""
    evdev = _evdev()
    try:
        return getattr(evdev.ecodes, CODE_ALIASES.get(name, name))
    except AttributeError as exc:
        raise BackendUnavailable(f"unknown evdev code: {name}") from exc


def _code_name(ev_type: int, code: int) -> str:
    """Reverse lookup: (event type, code) -> constant name such as ``KEY_ENTER``."""
    global _CODE_NAMES
    evdev = _evdev()
    if _CODE_NAMES is None:
        names: dict[tuple[int, int], str] = {}
        for name in dir(evdev.ecodes):
            value = getattr(evdev.ecodes, name, None)
            if not isinstance(value, int):
                continue
            if name.startswith(("KEY_", "BTN_")):
                names[(evdev.ecodes.EV_KEY, value)] = name
            elif name.startswith("ABS_"):
                names[(evdev.ecodes.EV_ABS, value)] = name
        _CODE_NAMES = names
    name = _CODE_NAMES.get((ev_type, code), str(code))
    if ev_type == evdev.ecodes.EV_KEY:
        return canonical_button(name)
    return name


class DeviceReader:
    """A discovered gamepad; ``read()`` returns a batch of :class:`InputEvent`."""

    def __init__(self, device, path: str):
        self._device = device
        self.path = path
        self._axis_ranges: dict[int, tuple[int, int]] = {}
        # Map raw trigger axis codes to the canonical ABS_BRAKE (LT) and
        # ABS_GAS (RT) names the mapper understands.
        self._trigger_axes = self._detect_trigger_axes()

    def _detect_trigger_axes(self) -> dict[int, str]:
        """Find the codes this pad uses for LT and RT, if it has triggers.

        Bluetooth Xbox pads (hid-microsoft) report the triggers as
        ABS_BRAKE/ABS_GAS and put the right stick on ABS_Z/ABS_RZ. Pads on
        the USB xpad layout are the other way round: right stick on
        ABS_RX/ABS_RY and triggers on ABS_Z/ABS_RZ. Both layouts are folded
        onto ABS_BRAKE (LT) and ABS_GAS (RT) here so the mapper sees one form.
        """
        evdev = _evdev()
        try:
            caps = self._device.capabilities()
        except OSError:
            return {}
        abs_codes = set(caps.get(evdev.ecodes.EV_ABS, ()))
        names = {
            _code_name(evdev.ecodes.EV_ABS, code) for code in abs_codes
        }
        mapping: dict[int, str] = {}
        if "ABS_BRAKE" in names:
            mapping[code_for("ABS_BRAKE")] = "ABS_BRAKE"
        if "ABS_GAS" in names:
            mapping[code_for("ABS_GAS")] = "ABS_GAS"
        if mapping:
            return mapping
        has_right_stick = "ABS_RX" in names or "ABS_RY" in names
        if has_right_stick and "ABS_Z" in names and "ABS_RZ" in names:
            mapping[code_for("ABS_Z")] = "ABS_BRAKE"
            mapping[code_for("ABS_RZ")] = "ABS_GAS"
        return mapping

    def _axis_range(self, code: int) -> tuple[int, int]:
        """(min, max) for an ABS code, looked up once per device."""
        if code not in self._axis_ranges:
            info = self._device.absinfo(code)
            self._axis_ranges[code] = (
                getattr(info, "min", 0),
                getattr(info, "max", 0),
            )
        return self._axis_ranges[code]

    @property
    def fd(self) -> int:
        return self._device.fd

    @property
    def name(self) -> str:
        return self._device.name

    def read(self) -> list[InputEvent]:
        evdev = _evdev()
        events: list[InputEvent] = []
        for event in self._device.read():
            if event.type == evdev.ecodes.EV_KEY:
                name = _code_name(evdev.ecodes.EV_KEY, event.code)
                # Pads with analog trigger axes also list BTN_TL2/BTN_TR2 in
                # their capabilities. Use the axes only, so one physical
                # trigger does not press the mapped key twice.
                if self._trigger_axes and name in ("BTN_TL2", "BTN_TR2"):
                    continue
                events.append(InputEvent("key", name, event.value))
            elif event.type == evdev.ecodes.EV_ABS:
                name = self._trigger_axes.get(
                    event.code, _code_name(evdev.ecodes.EV_ABS, event.code)
                )
                low, high = self._axis_range(event.code)
                events.append(InputEvent("abs", name, event.value, low, high))
        return events

    def close(self) -> None:
        self._device.close()


def discover_gamepads(
    paths: list[str] | None = None, exclude=()
) -> list[DeviceReader]:
    """Open every gamepad, or the explicit *paths* when they are given.

    *exclude* holds paths that are already open; they are skipped without
    being opened again, which lets the daemon rescan for hotplugged devices.
    """
    evdev = _evdev()
    skip = set(exclude)
    if paths:
        opened: list[DeviceReader] = []
        try:
            for path in paths:
                if path in skip:
                    continue
                opened.append(DeviceReader(evdev.InputDevice(path), path))
        except OSError as exc:
            for device in opened:
                device.close()
            raise BackendUnavailable(f"cannot open input device: {exc}") from exc
        return opened

    wanted = {code_for(name) for name in GAMEPAD_BUTTONS}
    found: list[DeviceReader] = []
    for path in evdev.list_devices():
        if path in skip:
            continue
        try:
            device = evdev.InputDevice(path)
        except OSError:
            continue
        try:
            buttons = set(device.capabilities().get(evdev.ecodes.EV_KEY, ()))
        except OSError:
            device.close()
            continue
        if wanted & buttons:
            found.append(DeviceReader(device, path))
        else:
            device.close()
    return found


class KeyboardOutput:
    """uinput virtual keyboard that plays the mapped key transitions."""

    def __init__(self, name: str = "ZeroControl virtual keyboard"):
        evdev = _evdev()
        self._ev_key = evdev.ecodes.EV_KEY
        self._codes = {key: code_for(key) for key in KEY_NAMES}
        uinput_error = getattr(evdev, "UInputError", OSError)
        try:
            self._device = evdev.UInput(
                {self._ev_key: list(self._codes.values())}, name=name
            )
        except (OSError, uinput_error) as exc:
            raise BackendUnavailable(
                "cannot create a virtual keyboard: check that the uinput module is "
                f"loaded and /dev/uinput is writable ({exc})"
            ) from exc

    def emit(self, key: str, pressed: bool) -> None:
        if key not in self._codes:
            self._codes[key] = code_for(key)
        self._device.write(self._ev_key, self._codes[key], 1 if pressed else 0)
        self._device.syn()

    def close(self) -> None:
        self._device.close()
