import contextlib
import io
import os
import tempfile
import unittest
from unittest import mock

from zerocontrol import __main__ as entry
from zerocontrol import backend, instance, launcher
from zerocontrol.instance import InstanceLock


class InstanceLockTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "zerocontrol.lock")

    def test_second_lock_is_refused_until_first_is_released(self):
        first = InstanceLock(self.path)
        second = InstanceLock(self.path)
        self.assertTrue(first.acquire())
        self.assertFalse(second.acquire())
        self.assertFalse(second.held)
        first.release()
        self.assertFalse(first.held)
        self.assertTrue(second.acquire())
        second.release()

    def test_release_is_idempotent(self):
        lock = InstanceLock(self.path)
        lock.release()
        self.assertTrue(lock.acquire())
        lock.release()
        lock.release()
        self.assertFalse(lock.held)

    def test_lock_file_holds_pid(self):
        lock = InstanceLock(self.path)
        self.assertTrue(lock.acquire())
        self.addCleanup(lock.release)
        with open(self.path, encoding="ascii") as handle:
            self.assertEqual(handle.read().strip(), str(os.getpid()))


class EntryPointLockTests(unittest.TestCase):
    """The launcher app entry must exit, not start a second daemon.

    APPLaunch runs as a systemd user service, so its child processes carry an
    INVOCATION_ID. The old wrapper skipped its guard when that variable was
    set, which let the app entry start a second daemon and break the launcher.
    """

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "zerocontrol.lock")

    def test_main_exits_before_discovery_or_keyboard_when_lock_is_held(self):
        holder = InstanceLock(self.path)
        self.assertTrue(holder.acquire())
        self.addCleanup(holder.release)
        stderr = io.StringIO()
        with mock.patch.object(instance, "LOCK", self.path), mock.patch.object(
            backend, "discover_gamepads"
        ) as discover, mock.patch.object(
            launcher, "open_keyboard"
        ) as open_keyboard, contextlib.redirect_stderr(stderr):
            rc = entry.main([])
        self.assertEqual(rc, 0)
        discover.assert_not_called()
        open_keyboard.assert_not_called()
        self.assertIn("already running", stderr.getvalue())

    def test_list_does_not_take_the_lock(self):
        holder = InstanceLock(self.path)
        self.assertTrue(holder.acquire())
        self.addCleanup(holder.release)
        with mock.patch.object(instance, "LOCK", self.path), mock.patch.object(
            backend, "discover_gamepads", return_value=[]
        ):
            rc = entry.main(["--list"])
        self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
