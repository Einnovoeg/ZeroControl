import os
import tempfile
import unittest

from zerocontrol import launcher


class LauncherFilesTests(unittest.TestCase):
    """The launcher link is only a symlink and a systemd user drop-in."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.link = os.path.join(self.root, "share", "zerocontrol", "keyboard")
        self.dropin = os.path.join(
            self.root,
            "config",
            "systemd",
            "user",
            "APPLaunch.service.d",
            "zz-zerocontrol.conf",
        )

    def test_link_keyboard_creates_and_replaces_link(self):
        launcher.link_keyboard("/dev/input/event7", self.link)
        self.assertTrue(os.path.islink(self.link))
        self.assertEqual(os.readlink(self.link), "/dev/input/event7")
        launcher.link_keyboard("/dev/input/event8", self.link)
        self.assertEqual(os.readlink(self.link), "/dev/input/event8")

    def test_write_dropin_sets_launcher_keyboard_variable(self):
        launcher.write_dropin(self.link, self.dropin)
        with open(self.dropin, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("[Service]", text)
        self.assertIn(f'Environment="LV_LINUX_KEYBOARD_DEVICE={self.link}"', text)

    def test_restore_removes_link_and_dropin_then_restarts_launcher(self):
        launcher.link_keyboard("/dev/input/event7", self.link)
        launcher.write_dropin(self.link, self.dropin)
        restarts = []
        removed = launcher.restore(
            self.link, self.dropin, restart=lambda: restarts.append(True)
        )
        self.assertTrue(removed)
        self.assertFalse(os.path.lexists(self.link))
        self.assertFalse(os.path.exists(self.dropin))
        self.assertEqual(restarts, [True])

    def test_restore_without_files_only_restarts_launcher(self):
        restarts = []
        removed = launcher.restore(
            self.link, self.dropin, restart=lambda: restarts.append(True)
        )
        self.assertFalse(removed)
        self.assertEqual(restarts, [True])


if __name__ == "__main__":
    unittest.main()
