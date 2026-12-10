"""Feed the launcher by taking over its keyboard device.

APPLaunch opens exactly one keyboard when it starts and keeps that event node
for its whole life, so a plain uinput keyboard never reaches it. This was
measured on hardware: the launcher held only ``/dev/input/event3`` and the
screen did not move.

The store app ``cardputer-remote`` solves the same problem, so this module
follows its published approach:

1. create a uinput keyboard that copies the real keypad's name, ids and
   capabilities,
2. re-point ``/dev/input/by-path/platform-3f804000.i2c-event`` at it,
3. grab the real keypad and forward its events, so the built-in keyboard keeps
   working,
4. put the link back on exit, and restart the launcher so it re-opens the real
   keypad.

Step 2 needs write access to ``/dev/input/by-path``, which the packaged service
gets from ``AmbientCapabilities=CAP_DAC_OVERRIDE``.
"""
from __future__ import annotations

import os
import threading
import time

from .backend import KEY_NAMES, BackendUnavailable, _evdev, code_for

#: The one keyboard APPLaunch reads (launcher docs, chapter 06 path rules).
BY_PATH = "/dev/input/by-path/platform-3f804000.i2c-event"
#: Remembers the real symlink target across runs, so a crash can be undone.
STATE_DIR = os.path.join(os.path.expanduser("~"), ".local", "state", "zerocontrol")
STATE_TARGET = os.path.join(STATE_DIR, "keypad-target")
#: Launcher user service, restarted so it opens the real keypad again.
LAUNCHER_SERVICE = "APPLaunch.service"
LAUNCHER_UID = 1000


def _read_target() -> str:
    try:
        with open(STATE_TARGET, encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        return ""


def _point_link_at(target: str) -> bool:
    """Make BY_PATH a symlink to *target*. True when the link now points there."""
    try:
        os.unlink(BY_PATH)
        os.symlink(target, BY_PATH)
        return True
    except OSError:
        return False


def restore_link() -> bool:
    """Point BY_PATH back at the real keypad. True when it moved.

    Safe to call when nothing was taken over: it then does nothing. The
    service runs this from ``ExecStopPost`` so a crash or a stop never leaves
    the launcher pointing at a device that no longer exists.
    """
    target = _read_target()
    if not target:
        return False
    if not _point_link_at(target):
        return False
    try:
        os.unlink(STATE_TARGET)
    except OSError:
        pass
    return True


def _recover_stale_link() -> None:
    """Undo a link left on a dead virtual device by an earlier crash."""
    target = _read_target()
    if not target or not os.path.islink(BY_PATH):
        return
    if os.readlink(BY_PATH) != target:
        _point_link_at(target)


def restart_launcher() -> bool:
    """Restart APPLaunch for UID 1000 so it re-opens the keyboard. True on success."""
    import subprocess

    env = dict(os.environ, XDG_RUNTIME_DIR=f"/run/user/{LAUNCHER_UID}")
    try:
        result = subprocess.run(
            ["systemctl", "--user", "restart", "--no-block", LAUNCHER_SERVICE],
            env=env,
            timeout=10,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


class LauncherKeyboard:
    """Virtual keyboard the launcher reads, with keypad pass-through.

    ``emit()`` takes the same arguments as :class:`zerocontrol.backend.
    KeyboardOutput`, so the daemon does not care which one it gets.
    """

    def __init__(self, by_path: str = BY_PATH, wait: float = 20.0):
        self._by_path = by_path
        self._stop = threading.Event()
        self._thread = None
        self._device = None
        self._original = ""
        self._real_path = ""
        self._swapped = False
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
        _recover_stale_link()
        if not os.path.islink(self._by_path):
            raise OSError(f"{self._by_path} is not a symlink")
        self._original = os.readlink(self._by_path)
        self._real_path = os.path.realpath(self._by_path)

        source = evdev.InputDevice(self._real_path)
        try:
            name = source.name
            info = source.info
            source_caps = source.capabilities(verbose=False)
        finally:
            source.close()

        caps: dict[int, list[int]] = {}
        for kind in (ecodes.EV_KEY, ecodes.EV_LED, ecodes.EV_REP):
            codes = sorted(
                {code for code, _ in source_caps.get(kind, []) if isinstance(code, int)}
            )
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
            phys="zerocontrol/virtual",
        )

        os.makedirs(STATE_DIR, exist_ok=True)
        with open(STATE_TARGET, "w", encoding="utf-8") as handle:
            handle.write(self._original)

        virtual = self._device.device.path
        if not _point_link_at(f"../{os.path.basename(virtual)}"):
            self._device.close()
            self._device = None
            raise OSError(f"cannot re-point {self._by_path} (needs CAP_DAC_OVERRIDE)")
        self._swapped = True

        self._thread = threading.Thread(target=self._forward, name="keypad", daemon=True)
        self._thread.start()
        # The running launcher still holds the real keypad, so restart it now
        # that the link points at the virtual keyboard.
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
            pass  # fall back to forwarding without exclusivity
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
        return getattr(self._device.device, "path", "") if self._device else ""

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
        if self._swapped:
            restore_link()
            self._swapped = False
            restart_launcher()
        if self._device is not None:
            self._device.close()
            self._device = None
