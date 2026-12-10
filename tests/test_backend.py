import types
import unittest
from unittest import mock

from zerocontrol import backend


class StubDevice:
    """Minimal stand-in for evdev.InputDevice."""

    def __init__(self, path, buttons):
        self.path = path
        self.name = f"stub {path}"
        self.fd = -1
        self._buttons = list(buttons)
        self.closed = False

    def capabilities(self):
        return {1: list(self._buttons)}  # 1 == EV_KEY

    def absinfo(self, code):
        return types.SimpleNamespace(min=-32768, max=32767)

    def close(self):
        self.closed = True


class StubEvdev:
    """Just enough of the evdev module for discovery."""

    def __init__(self, devices):
        codes = {name: index for index, name in enumerate(backend.GAMEPAD_BUTTONS, 0x130)}
        codes.update({name: index for index, name in enumerate(backend.KEY_NAMES, 28)})
        self.ecodes = types.SimpleNamespace(EV_KEY=1, EV_ABS=3, **codes)
        self._devices = {device.path: device for device in devices}
        self.opened = []

    def list_devices(self):
        return list(self._devices)

    def InputDevice(self, path):
        self.opened.append(path)
        if path not in self._devices:
            raise OSError(f"no such device: {path}")
        return self._devices[path]


class DiscoverGamepadsTests(unittest.TestCase):
    def setUp(self):
        self.pad = StubDevice("/dev/input/event3", [0x130])
        self.power_button = StubDevice("/dev/input/event0", [116])
        self.evdev = StubEvdev([self.power_button, self.pad])
        patcher = mock.patch.object(backend, "_evdev", lambda: self.evdev)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_auto_discovery_returns_gamepads_only(self):
        found = backend.discover_gamepads()
        self.assertEqual([device.path for device in found], ["/dev/input/event3"])
        self.assertTrue(self.power_button.closed)

    def test_auto_discovery_skips_excluded_paths_without_opening_them(self):
        found = backend.discover_gamepads(exclude={"/dev/input/event3"})
        self.assertEqual(found, [])
        self.assertNotIn("/dev/input/event3", self.evdev.opened)

    def test_explicit_paths_honour_exclude(self):
        found = backend.discover_gamepads(
            ["/dev/input/event3"], exclude={"/dev/input/event3"}
        )
        self.assertEqual(found, [])
        self.assertEqual(self.evdev.opened, [])

    def test_missing_explicit_path_raises(self):
        with self.assertRaises(backend.BackendUnavailable):
            backend.discover_gamepads(["/dev/input/event9"])


try:
    import evdev  # noqa: F401  # present on Linux and in CI, absent on a Mac

    HAVE_EVDEV = True
except ImportError:
    HAVE_EVDEV = False


@unittest.skipUnless(HAVE_EVDEV, "python-evdev is not installed")
class RealEvdevCodeTests(unittest.TestCase):
    """Names must resolve against the real evdev module, not against the stub.

    StubEvdev invents every name the code asks for, which hid a real failure:
    evdev spells the page keys KEY_PAGEUP and KEY_PAGEDOWN, so building the
    virtual keyboard raised and the daemon never started on the device.
    """

    def test_every_emitted_key_resolves(self):
        for name in backend.KEY_NAMES:
            with self.subTest(name=name):
                self.assertIsInstance(backend.code_for(name), int)

    def test_every_gamepad_button_resolves(self):
        for name in backend.GAMEPAD_BUTTONS:
            with self.subTest(name=name):
                self.assertIsInstance(backend.code_for(name), int)


if __name__ == "__main__":
    unittest.main()


class CanonicalButtonTests(unittest.TestCase):
    """A pad that labels its buttons BTN_A..BTN_Y must reach the mapper's rules.

    Measured on an Xbox Wireless Controller on the device: X and Y arrived as
    BTN_X and BTN_Y and did nothing, because the mapper speaks evdev's
    positional names.
    """

    def test_console_names_fold_onto_position_names(self):
        self.assertEqual(backend.canonical_button("BTN_A"), "BTN_SOUTH")
        self.assertEqual(backend.canonical_button("BTN_B"), "BTN_EAST")
        self.assertEqual(backend.canonical_button("BTN_X"), "BTN_NORTH")
        self.assertEqual(backend.canonical_button("BTN_Y"), "BTN_WEST")

    def test_position_names_and_others_pass_through(self):
        for name in ("BTN_SOUTH", "BTN_DPAD_UP", "BTN_TL", "KEY_ENTER"):
            self.assertEqual(backend.canonical_button(name), name)

    def test_every_alias_targets_a_mapped_button(self):
        from zerocontrol.core import ControllerInputMapper

        mapper = ControllerInputMapper()
        for alias, target in backend.BUTTON_ALIASES.items():
            self.assertIsNotNone(
                mapper._map_controller_button(target), f"{alias} has no rule"
            )
