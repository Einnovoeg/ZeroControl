import os
import tempfile
import unittest
from unittest import mock

from zerocontrol import takeover


class RestoreLinkTests(unittest.TestCase):
    """The launcher link must always be able to go back to the real keypad."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))
        self.link = os.path.join(self.tmp, "by-path")
        os.symlink("../event3", self.link)
        self.state_dir = os.path.join(self.tmp, "state")
        os.makedirs(self.state_dir)
        self.state = os.path.join(self.state_dir, "keypad-target")
        for name, value in (
            ("BY_PATH", self.link),
            ("STATE_DIR", self.state_dir),
            ("STATE_TARGET", self.state),
        ):
            patcher = mock.patch.object(takeover, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _write_state(self, target):
        with open(self.state, "w", encoding="utf-8") as handle:
            handle.write(target)

    def test_restore_points_link_back_and_clears_state(self):
        self._write_state("../event3")
        os.unlink(self.link)
        os.symlink("../event7", self.link)  # left on a dead virtual device
        self.assertTrue(takeover.restore_link())
        self.assertEqual(os.readlink(self.link), "../event3")
        self.assertFalse(os.path.exists(self.state))

    def test_restore_without_recorded_target_does_nothing(self):
        self.assertFalse(takeover.restore_link())
        self.assertEqual(os.readlink(self.link), "../event3")

    def test_restore_twice_is_safe(self):
        self._write_state("../event3")
        self.assertTrue(takeover.restore_link())
        self.assertFalse(takeover.restore_link())


if __name__ == "__main__":
    unittest.main()
