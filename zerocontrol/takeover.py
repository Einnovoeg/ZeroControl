"""Point APPLaunch at a virtual keyboard that ZeroControl owns.

APPLaunch opens exactly one keyboard when it starts and keeps that event node
for its whole life, so a plain uinput keyboard never reaches it. It looks for
``keyboard_device`` in its settings, then ``LV_LINUX_KEYBOARD_DEVICE``, then
``/dev/input/by-path/platform-3f804000.i2c-event`` (launcher source,
``cp0_lvgl_keyboard.c``; checked on hardware).

ZeroControl takes the environment route: it publishes a stable symlink of its
own, sets ``LV_LINUX_KEYBOARD_DEVICE`` to it in a systemd user drop-in for
APPLaunch, and restarts the launcher once. It also grabs the real keypad and
forwards its events, so the built-in keyboard keeps working.

No root and no capability is needed: the drop-in and the symlink are both in
the user's own home. A capability route cannot work on this image.
``/usr/bin/python3.13`` carries the ``cap_net_raw`` file capability, and an
exec of a file with file capabilities clears the ambient set
(capabilities(7)), so ``AmbientCapabilities=`` never reaches a Python daemon.
A bounding set that leaves ``cap_net_raw`` out makes that exec fail with
EPERM. Both were measured on the device.
"""
from __future__ import annotations

import os
import threading
import time

from .backend import KEY_NAMES, BackendUnavailable, _evdev, code_for

#: The launcher's keyboard device (launcher docs, chapter 06 path rules).
BY_PATH = "/dev/input/by-path/platform-3f804000.i2c-event"
#: Variable the launcher reads when its settings file has no keyboard_device.
ENV_NAME = "LV_LINUX_KEYBOARD_DEVICE"
#: Launcher user service, restarted so it opens the keyboard again.
LAUNCHER_SERVICE = "APPLaunch.service"
HOME = os.path.expanduser("~")
#: Stable path the launcher opens. It outlives the daemon's event node.
LINK = os.path.join(HOME, ".local", "share", "zerocontrol", "keyboard")
#: Drop-in that sets the variable for APPLaunch only.
DROPIN = os.path.join(
    HOME, ".config", "systemd", "user", "APPLaunch.service.d", "zz-zerocontrol.conf"
)

_DROPIN_TEXT = """\
# Written by zerocontrol. It points APPLaunch at the keyboard ZeroControl
# creates, so gamepad input reaches the launcher. Removed when the service
# stops; the launcher then opens the built-in keypad again.
[Service]
Environment="{name}={link}"
"""


def virtual_event_node(phys: str = "zerocontrol/virtual", timeout: float = 3.0) -> str:
    """Path of the event node this program created, or "" if it never appeared.

    The kernel gives uinput devices the next free event number, and
    python-evdev's own ``UInput.device.path`` was wrong by one on the device
    (it named the next node, so the launcher opened a path that did not exist
    yet). ``phys`` is set by us and is unique, so the node is found through
    sysfs instead of guessed.
    """
    import glob

    deadline = time.monotonic() + timeout
    while True:
        for phys_path in glob.glob("/sys/class/input/event*/device/phys"):
            try:
                with open(phys_path, encoding="utf-8") as handle:
                    if handle.read().strip() != phys:
                        continue
            except OSError:
                continue
            node = "/dev/input/" + phys_path.split("/")[4]
            if os.path.exists(node):
                return node
        if time.monotonic() >= deadline:
            return ""
        time.sleep(0.1)


def _systemctl(*args: str) -> bool:
    import subprocess

    env = dict(os.environ)
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    try:
        result = subprocess.run(
            ["systemctl", "--user", *args],
            env=env,
            timeout=15,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def restart_launcher() -> bool:
    """Restart APPLaunch so it opens the keyboard again. True on success."""
    reloaded = _systemctl("daemon-reload")
    restarted = _systemctl("restart", "--no-block", LAUNCHER_SERVICE)
    return reloaded and restarted


def link_keyboard(target: str, link: str = LINK) -> None:
    """Make *link* a symlink to *target*, replacing an old one."""
    os.makedirs(os.path.dirname(link), exist_ok=True)
    if os.path.lexists(link):
        os.unlink(link)
    os.symlink(target, link)


def write_dropin(link: str = LINK, path: str = DROPIN) -> None:
    """Set the launcher's keyboard variable through a drop-in."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(_DROPIN_TEXT.format(name=ENV_NAME, link=link))


def restore(link: str = LINK, path: str = DROPIN) -> bool:
    """Remove the link and the drop-in, then restart the launcher.

    True when something was removed. Safe to call when nothing was taken
    over; it then only restarts the launcher, which is harmless and unfreezes
    a launcher that is still holding a dead event node.
    """
    removed = False
    if os.path.lexists(link):
        try:
            os.unlink(link)
            removed = True
        except OSError:
            pass
    if os.path.exists(path):
        try:
            os.unlink(path)
            removed = True
        except OSError:
            pass
        try:
            os.rmdir(os.path.dirname(path))
        except OSError:
            pass
    restart_launcher()
    return removed


def _code_numbers(entries) -> set[int]:
    """Event codes from an evdev capability list; some versions use tuples."""
    numbers = set()
    for entry in entries:
        if isinstance(entry, int):
            numbers.add(entry)
        elif isinstance(entry, tuple) and entry:
            numbers.add(entry[0])
    return numbers


class LauncherKeyboard:
    """Virtual keyboard the launcher reads, with keypad pass-through.

    ``emit()`` takes the same arguments as :class:`zerocontrol.backend.
    KeyboardOutput`, so the daemon does not care which one it gets.
    """

    def __init__(self, wait: float = 20.0):
        self._stop = threading.Event()
        self._thread = None
        self._device = None
        self._real_path = ""
        self._active = False
        self._node = ""
        # Unique per process, so a second instance (a test run while the
        # service is up) never adopts the other one's event node.
        self._phys = f"zerocontrol/virtual/{os.getpid()}"
        self._codes: dict[str, int] = {}
        deadline = time.monotonic() + wait
        while True:
            try:
                self._open()
                return
            except (OSError, BackendUnavailable):
                # At boot the keypad can appear after this service starts.
                if time.monotonic() >= deadline:
                    raise
                time.sleep(1.0)

    # -- setup ---------------------------------------------------------
    def _open(self) -> None:
        evdev = _evdev()
        ecodes = evdev.ecodes
        if not os.path.exists(BY_PATH):
            raise OSError(f"{BY_PATH} is missing")
        self._real_path = os.path.realpath(BY_PATH)

        source = evdev.InputDevice(self._real_path)
        try:
            name = source.name
            info = source.info
            source_caps = source.capabilities(verbose=False, absinfo=False)
        finally:
            source.close()

        caps: dict[int, list[int]] = {}
        for kind in (ecodes.EV_KEY, ecodes.EV_LED, ecodes.EV_REP):
            codes = sorted(_code_numbers(source_caps.get(kind, [])))
            if codes:
                caps[kind] = codes
        if ecodes.EV_KEY not in caps:
            raise BackendUnavailable("the keypad reports no keys")

        # The launcher keys must be advertised, even when the keypad itself
        # does not have them; the kernel drops events for missing codes.
        self._codes = {key: code_for(key) for key in KEY_NAMES}
        caps[ecodes.EV_KEY] = sorted(set(caps[ecodes.EV_KEY]) | set(self._codes.values()))

        self._device = evdev.UInput(
            caps,
            name=name,
            vendor=info.vendor,
            product=info.product,
            version=info.version,
            bustype=info.bustype,
            phys=self._phys,
        )

        node = virtual_event_node(self._phys)
        if not node:
            self._device.close()
            self._device = None
            raise OSError("the virtual keyboard did not appear in /sys/class/input")
        self._node = node

        try:
            link_keyboard(node)
            write_dropin()
        except OSError:
            self._device.close()
            self._device = None
            raise
        self._active = True

        self._thread = threading.Thread(target=self._forward, name="keypad", daemon=True)
        self._thread.start()
        # The running launcher still holds the real keypad, so restart it now
        # that its variable points at the virtual keyboard.
        threading.Thread(target=restart_launcher, name="launcher", daemon=True).start()

    def _forward(self) -> None:
        """Copy real keypad events into the virtual keyboard."""
        evdev = _evdev()
        ecodes = evdev.ecodes
        try:
            device = evdev.InputDevice(self._real_path)
        except OSError:
            return
        try:
            device.grab()  # exclusive, so a key is not delivered twice
        except OSError:
            pass  # forward anyway; another reader may have the grab
        try:
            for event in device.read_loop():
                if self._stop.is_set():
                    break
                if event.type == ecodes.EV_SYN:
                    if event.code == ecodes.SYN_REPORT:
                        self._device.syn()
                    continue
                if event.type in (ecodes.EV_KEY, ecodes.EV_LED, ecodes.EV_REP):
                    try:
                        self._device.write_event(event)
                    except OSError:
                        pass
        except OSError:
            pass
        finally:
            try:
                device.ungrab()
            except OSError:
                pass
            device.close()

    # -- output --------------------------------------------------------
    @property
    def device_path(self) -> str:
        """Event node of the virtual keyboard, or "" before setup."""
        return self._node

    def emit(self, key: str, pressed: bool) -> None:
        if self._device is None:
            return
        code = self._codes.get(key)
        if code is None:
            code = code_for(key)
            self._codes[key] = code
        self._device.write(_evdev().ecodes.EV_KEY, code, 1 if pressed else 0)
        self._device.syn()

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        if self._active:
            # Remove the drop-in before the event node goes away, so the
            # launcher restarts onto the built-in keypad, not a dead node.
            restore()
            self._active = False
        if self._device is not None:
            self._device.close()
            self._device = None
