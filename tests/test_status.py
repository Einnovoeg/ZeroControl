import io
import unittest
from unittest import mock

from zerocontrol import __main__ as entry
from zerocontrol import backend, status


class StatusLineTests(unittest.TestCase):
    def test_lines_fit_applaunch_terminal_width(self):
        lines = status.status_lines("running", ["Xbox Wireless Controller"])
        self.assertEqual(lines[0], "ZeroControl")
        self.assertIn("Service: running", lines)
        self.assertIn("Pad: Xbox Wireless Controller", lines)
        self.assertEqual(lines[-1], "Press any key to close")
        for line in lines:
            self.assertLessEqual(len(line), status.MAX_COLUMNS, line)

    def test_missing_or_unknown_pad_is_explained(self):
        self.assertIn("Pad: none connected", status.status_lines("stopped", []))
        self.assertIn("Pad: unknown", status.status_lines("unknown", None))

    def test_long_pad_names_are_shortened(self):
        lines = status.status_lines("running", ["A very long gamepad name " * 3])
        pad_line = next(line for line in lines if line.startswith("Pad: "))
        self.assertLessEqual(len(pad_line), status.MAX_COLUMNS)
        self.assertTrue(pad_line.endswith("..."))

    def test_show_prints_status_without_waiting_when_asked(self):
        out = io.StringIO()
        with mock.patch.object(status, "service_state", return_value="running"), \
                mock.patch.object(status, "gamepad_names", return_value=[]):
            rc = status.show(out=out, wait=False)
        self.assertEqual(rc, 0)
        text = out.getvalue()
        self.assertIn("ZeroControl", text)
        self.assertIn("Service: running", text)

    def test_show_waits_for_one_key_in_a_terminal(self):
        out = io.StringIO()
        stdin = mock.Mock()
        stdin.read.return_value = "q"
        with mock.patch.object(status, "service_state", return_value="running"), \
                mock.patch.object(status, "gamepad_names", return_value=[]), \
                mock.patch.object(status.sys, "stdin", stdin):
            status.show(out=out, wait=True)
        stdin.read.assert_called_once_with(1)

    def test_show_returns_after_an_interrupt_while_waiting(self):
        out = io.StringIO()
        stdin = mock.Mock()
        stdin.read.side_effect = KeyboardInterrupt
        with mock.patch.object(status, "service_state", return_value="running"), \
                mock.patch.object(status, "gamepad_names", return_value=[]), \
                mock.patch.object(status.sys, "stdin", stdin):
            self.assertEqual(status.show(out=out, wait=True), 0)


class GamepadNameTests(unittest.TestCase):
    def test_names_are_read_and_devices_are_closed(self):
        class StubDevice:
            def __init__(self, name):
                self.name = name
                self.closed = False

            def close(self):
                self.closed = True

        device = StubDevice("Xbox Wireless Controller")
        with mock.patch.object(
            backend, "discover_gamepads", return_value=[device]
        ):
            self.assertEqual(status.gamepad_names(), ["Xbox Wireless Controller"])
        self.assertTrue(device.closed)

    def test_missing_evdev_reports_unknown(self):
        with mock.patch.object(
            backend,
            "discover_gamepads",
            side_effect=backend.BackendUnavailable("no evdev"),
        ):
            self.assertIsNone(status.gamepad_names())


class StatusEntryTests(unittest.TestCase):
    def test_status_flag_never_takes_the_lock_or_opens_the_keyboard(self):
        with mock.patch.object(status, "show", return_value=0) as show, \
                mock.patch.object(backend, "discover_gamepads") as discover, \
                mock.patch.object(entry, "_run") as run:
            rc = entry.main(["--status"])
        self.assertEqual(rc, 0)
        show.assert_called_once_with()
        discover.assert_not_called()
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
