"""Point APPLaunch at ZeroControl's virtual keyboard.

APPLaunch opens exactly one keyboard when it starts and keeps that event node
for its whole life. It looks for ``keyboard_device`` in its settings, then the
``LV_LINUX_KEYBOARD_DEVICE`` environment variable, then the built-in keypad at
``/dev/input/by-path/platform-3f804000.i2c-event`` (launcher source
``cp0_lvgl_keyboard.c``; checked on the device). It does not watch for new
keyboards, so a plain uinput keyboard never reaches the launcher.

This module adds the smallest link that works without root:

* create a virtual keyboard that copies the built-in keypad's capabilities and
  also advertises every key ZeroControl can emit;
* publish a stable symlink to that keyboard in the user's home;
* write a systemd user drop-in for ``APPLaunch.service`` that sets
  ``LV_LINUX_KEYBOARD_DEVICE`` to the symlink;
* restart APPLaunch once so it opens the virtual keyboard;
* copy the built-in keypad's events into the virtual keyboard, so the physical
  keyboard keeps working while the launcher reads ZeroControl's keyboard.

On close the drop-in and symlink are removed and APPLaunch is restarted on the
built-in keypad again. No root or capability is used: every file is in the
account's own home, and APPLaunch is a systemd user service.
"""
from __future__ import annotations

import glob
import os
import select
import subprocess
import sys
import threading
import time

from .backend import KEY_NAMES, BackendUnavailable, _evdev, code_for

#: The launcher's built-in keyboard path (launcher docs, chapter 06 path rules).
BY_PATH = "/dev/input/by-path/platform-3f804000.i2c-event"
#: Variable the launcher reads when its settings file has no keyboard_device.
ENV_NAME = "LV_LINUX_KEYBOARD_DEVICE"
#: Launcher user service, restarted so it opens the keyboard again.
LAUNCHER_SERVICE = "APPLaunch.service"
HOME = os.path.expanduser("~")
#: Stable path the launcher opens. It can outlive the daemon's event node.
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
    """Run ``systemctl --user`` with the user runtime directory of this account."""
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
    """Set the launcher's keyboard variable through a systemd user drop-in."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(_DROPIN_TEXT.format(name=ENV_NAME, link=link))


def restore(link: str = LINK, path: str = DROPIN, restart=restart_launcher) -> bool:
    """Remove the link and the drop-in, then restart the launcher.

    True when something was removed. Safe to call when no link exists; the
    launcher is then only restarted, which is harmless and unfreezes a
    launcher that is still holding a dead event node.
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
    restart()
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
    """Virtual keyboard the launcher reads, with built-in keypad pass-through.

    ``emit()`` takes the same arguments as :class:`zerocontrol.backend.
    KeyboardOutput`, so the daemon does not care which one it gets.
    """

    def __init__(
        self,
        wait: float = 20.0,
        *,
        by_path: str = BY_PATH,
        link: str = LINK,
        dropin: str = DROPIN,
        restart=restart_launcher,
    ):
        self._stop = threading.Event()
        self._write_lock = threading.Lock()
        self._thread = None
        self._device = None
        self._real_path = ""
        self._active = False
        self._node = ""
        self._by_path = by_path
        self._link = link
        self._dropin = dropin
        self._restart = restart
        # Unique per process, so a second instance (a test run while the
        # service is up) never adopts the other one's event node.
        self._phys = f"zerocontrol/virtual/{os.getpid()}"
        self._codes: dict[str, int] = {}
        deadline = time.monotonic() + wait
        while True:
            try:
                self._open()
                return
            except OSError:
                # At boot the keypad can appear after this service starts.
                if time.monotonic() >= deadline:
                    raise
                time.sleep(1.0)

    # -- setup ---------------------------------------------------------

    def _open(self) -> None:
        """Create the virtual keyboard and link APPLaunch to it."""
        evdev = _evdev()
        ecodes = evdev.ecodes
        if not os.path.exists(self._by_path):
            raise OSError(f"{self._by_path} is missing")
        self._real_path = os.path.realpath(self._by_path)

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
            raise BackendUnavailable("the built-in keypad reports no keys")

        # The launcher keys must be advertised, even when the keypad itself
        # does not have them; the kernel drops events for missing codes.
        self._codes = {key: code_for(key) for key in KEY_NAMES}
        caps[ecodes.EV_KEY] = sorted(set(caps[ecodes.EV_KEY]) | set(self._codes.values()))

        uinput_error = getattr(evdev, "UInputError", OSError)
        try:
            self._device = evdev.UInput(
                caps,
                name=name,
                vendor=info.vendor,
                product=info.product,
                version=info.version,
                bustype=info.bustype,
                phys=self._phys,
            )
        except (OSError, uinput_error) as exc:
            raise BackendUnavailable(
                "cannot create a virtual keyboard: check that the uinput module is "
                f"loaded and /dev/uinput is writable ({exc})"
            ) from exc

        node = virtual_event_node(self._phys)
        if not node:
            self._device.close()
            self._device = None
            raise OSError("the virtual keyboard did not appear in /sys/class/input")
        self._node = node

        try:
            link_keyboard(node, link=self._link)
            write_dropin(link=self._link, path=self._dropin)
        except BaseException:
            # Also clean up on an interrupt, so no half-written link can make
            # APPLaunch open a node that is about to disappear.
            self._device.close()
            self._device = None
            for path in (self._link, self._dropin):
                try:
                    os.unlink(path)
                except OSError:
                    pass
            raise
        self._active = True

        self._thread = threading.Thread(
            target=self._forward, name="keypad", daemon=True
        )
        self._thread.start()
        # The running launcher still holds the built-in keypad, so restart it
        # now that its variable points at the virtual keyboard. Do it in the
        # background so the first gamepad event is not delayed by systemctl.
        threading.Thread(
            target=self._restart, name="launcher", daemon=True
        ).start()

    def _forward(self) -> None:
        """Copy built-in keypad events into the virtual keyboard.

        ``select`` wakes at least every 0.25 s to check the stop flag, so
        ``close`` can end this thread and release the keypad grab before the
        launcher restarts on the built-in keypad. ``read_loop`` blocked until
        the next key arrived and held the grab through shutdown.
        """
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
            while not self._stop.is_set():
                try:
                    ready, _, _ = select.select([device.fd], [], [], 0.25)
                except (OSError, ValueError):
                    break
                if not ready:
                    continue
                try:
                    events = list(device.read())
                except OSError:
                    break
                for event in events:
                    if self._stop.is_set():
                        break
                    if event.type == ecodes.EV_SYN:
                        if event.code == ecodes.SYN_REPORT:
                            with self._write_lock:
                                if self._device is not None:
                                    self._device.syn()
                        continue
                    if event.type in (ecodes.EV_KEY, ecodes.EV_LED, ecodes.EV_REP):
                        try:
                            with self._write_lock:
                                if self._device is not None:
                                    self._device.write_event(event)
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
        """Send one mapped key transition to the virtual keyboard."""
        if self._device is None:
            return
        code = self._codes.get(key)
        if code is None:
            code = code_for(key)
            self._codes[key] = code
        evdev = _evdev()
        with self._write_lock:
            if self._device is None:
                return
            self._device.write(evdev.ecodes.EV_KEY, code, 1 if pressed else 0)
            self._device.syn()

    def close(self) -> None:
        """Stop forwarding, restore APPLaunch, and remove the virtual keyboard.

        The restore runs even if the thread join is interrupted: leaving the
        link or drop-in behind makes APPLaunch open a dead event node on its
        next start and stops both the keyboard and the gamepad from working.
        """
        self._stop.set()
        if self._thread is not None:
            try:
                self._thread.join(timeout=1.5)
            except KeyboardInterrupt:
                pass
            self._thread = None
        try:
            if self._active:
                # Remove the drop-in before the event node goes away, so the
                # launcher restarts onto the built-in keypad, not a dead node.
                while True:
                    try:
                        restore(self._link, self._dropin, restart=self._restart)
                        break
                    except KeyboardInterrupt:
                        continue
                self._active = False
        finally:
            if self._device is not None:
                try:
                    self._device.close()
                except OSError:
                    pass
                self._device = None


def open_keyboard():
    """Open the keyboard APPLaunch reads, or a plain virtual keyboard.

    On the Cardputer Zero the built-in keypad exists, so APPLaunch is linked to
    the virtual keyboard. On other hosts, or if the link cannot be set up, the
    daemon still runs with a plain virtual keyboard that other programs read.
    """
    from . import backend

    try:
        return LauncherKeyboard()
    except (OSError, backend.BackendUnavailable) as exc:
        # A crashed earlier run can leave a link and drop-in pointing APPLaunch
        # at a dead keyboard. Put the launcher back on the built-in keypad
        # before falling back to a plain virtual keyboard.
        if os.path.lexists(LINK) or os.path.exists(DROPIN):
            restore()
        print(
            f"zerocontrol: cannot link APPLaunch to the virtual keyboard ({exc}); "
            "using a plain virtual keyboard",
            file=sys.stderr,
        )
        return backend.KeyboardOutput()
