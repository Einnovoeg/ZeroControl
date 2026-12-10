import os
import shutil
import tempfile
import unittest
from unittest import mock

from zerocontrol import takeover


class LauncherHookTests(unittest.TestCase):
    """The launcher must always be able to get the built-in keypad back."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.link = os.path.join(self.tmp, "share", "keyboard")
        self.dropin = os.path.join(
            self.tmp, "config", "systemd", "user", "APPLaunch.service.d", "zz.conf"
        )
        patcher = mock.patch.object(takeover, "restart_launcher", return_value=True)
        self.restart = patcher.start()
        self.addCleanup(patcher.stop)

    def test_link_and_dropin_point_at_the_virtual_keyboard(self):
        takeover.link_keyboard("/dev/input/event7", self.link)
        takeover.write_dropin(self.link, self.dropin)
        self.assertEqual(os.readlink(self.link), "/dev/input/event7")
        with open(self.dropin, encoding="utf-8") as handle:
            body = handle.read()
        self.assertIn("[Service]", body)
        self.assertIn(
            f'Environment="{takeover.ENV_NAME}={self.link}"', body
        )
        self.restart.assert_not_called()

    def test_restore_removes_both_and_restarts_the_launcher(self):
        takeover.link_keyboard("/dev/input/event7", self.link)
        takeover.write_dropin(self.link, self.dropin)
        self.assertTrue(takeover.restore(self.link, self.dropin))
        self.assertFalse(os.path.lexists(self.link))
        self.assertFalse(os.path.exists(self.dropin))
        self.assertFalse(os.path.isdir(os.path.dirname(self.dropin)))
        self.restart.assert_called_once()

    def test_restore_with_nothing_installed_still_restarts(self):
        self.assertFalse(takeover.restore(self.link, self.dropin))
        self.restart.assert_called_once()

    def test_link_replaces_an_old_target(self):
        takeover.link_keyboard("/dev/input/event3", self.link)
        takeover.link_keyboard("/dev/input/event7", self.link)
        self.assertEqual(os.readlink(self.link), "/dev/input/event7")


if __name__ == "__main__":
    unittest.main()
