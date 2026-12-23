import os
import tempfile
import threading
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


class LauncherCloseTests(unittest.TestCase):
    """Shutdown must restore the launcher even if a stop signal interrupts it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.link = os.path.join(tmp.name, "share", "zerocontrol", "keyboard")
        self.dropin = os.path.join(
            tmp.name,
            "config",
            "systemd",
            "user",
            "APPLaunch.service.d",
            "zz-zerocontrol.conf",
        )

    def make_keyboard(self, thread=None, device=None, restart=None):
        keyboard = object.__new__(launcher.LauncherKeyboard)
        keyboard._stop = threading.Event()
        keyboard._thread = thread
        keyboard._active = True
        keyboard._link = self.link
        keyboard._dropin = self.dropin
        keyboard._restart = restart or (lambda: None)
        keyboard._device = device
        return keyboard

    def test_close_restores_launcher_when_thread_join_is_interrupted(self):
        launcher.link_keyboard("/dev/input/event7", self.link)
        launcher.write_dropin(self.link, self.dropin)
        restarts = []

        class InterruptingThread:
            def join(self, timeout=None):
                raise KeyboardInterrupt

        class FakeDevice:
            closed = False

            def close(self):
                self.closed = True

        device = FakeDevice()
        keyboard = self.make_keyboard(
            thread=InterruptingThread(),
            device=device,
            restart=lambda: restarts.append(True),
        )

        keyboard.close()

        self.assertFalse(os.path.lexists(self.link))
        self.assertFalse(os.path.exists(self.dropin))
        self.assertEqual(restarts, [True])
        self.assertTrue(device.closed)
        self.assertIsNone(keyboard._device)

    def test_close_retries_restore_when_restart_is_interrupted(self):
        launcher.link_keyboard("/dev/input/event7", self.link)
        launcher.write_dropin(self.link, self.dropin)
        calls = []

        def restart():
            calls.append(True)
            if len(calls) == 1:
                raise KeyboardInterrupt

        keyboard = self.make_keyboard(restart=restart)

        keyboard.close()

        self.assertFalse(os.path.lexists(self.link))
        self.assertFalse(os.path.exists(self.dropin))
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
