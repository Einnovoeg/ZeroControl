import os
import unittest

from zerocontrol.backend import InputEvent
from zerocontrol.core import (
    KEY_DOWN,
    KEY_ENTER,
    KEY_RIGHT,
    KEY_UP,
    ControllerInputMapper,
)
from zerocontrol.daemon import ZeroControlDaemon


class RecordingOutput:
    def __init__(self):
        self.events = []

    def emit(self, key, pressed):
        self.events.append((key, pressed))


class FakeDevice:
    """Stands in for backend.DeviceReader, fed by a real pipe."""

    def __init__(self, fd, path, batches, on_exhausted=None):
        self._fd = fd
        self._batches = list(batches)
        self._on_exhausted = on_exhausted
        self.path = path
        self.closed = False

    @property
    def fd(self):
        return self._fd

    @property
    def name(self):
        return "Fake pad"

    def read(self):
        if not self._batches:
            if self._on_exhausted is not None:
                self._on_exhausted()
            raise OSError("device gone")
        return self._batches.pop(0)

    def close(self):
        self.closed = True
        os.close(self._fd)


class FakeDiscovery:
    """Discovery callable whose results the test queues round by round."""

    def __init__(self, rounds=()):
        self.rounds = [list(round_) for round_ in rounds]
        self.calls = []

    def push(self, *factories):
        self.rounds.append(list(factories))

    def __call__(self, exclude=()):
        self.calls.append(set(exclude))
        factories = self.rounds.pop(0) if self.rounds else []
        return [factory() for factory in factories]


class ZeroControlDaemonTests(unittest.TestCase):
    def setUp(self):
        self.output = RecordingOutput()
        self.daemon = self.make_daemon()

    def make_daemon(self, **kwargs):
        daemon = ZeroControlDaemon(
            mapper=ControllerInputMapper(), output=self.output, **kwargs
        )
        self.addCleanup(daemon.close)
        return daemon

    def test_button_press_and_release_emit_mapped_keys(self):
        pressed = self.daemon.dispatch("pad-1", InputEvent("key", "BTN_SOUTH", 1))
        released = self.daemon.dispatch("pad-1", InputEvent("key", "BTN_SOUTH", 0))
        self.assertEqual([(t.key, t.pressed) for t in pressed], [(KEY_ENTER, True)])
        self.assertEqual([(t.key, t.pressed) for t in released], [(KEY_ENTER, False)])
        self.assertEqual(
            self.output.events, [(KEY_ENTER, True), (KEY_ENTER, False)]
        )

    def test_axis_outside_dead_zone_emits_direction_key(self):
        self.daemon.dispatch(
            "pad-1", InputEvent("abs", "ABS_X", 20_000, -32_768, 32_767)
        )
        self.assertEqual(self.output.events, [(KEY_RIGHT, True)])

    def test_axis_inside_dead_zone_is_silent(self):
        self.daemon.dispatch(
            "pad-1", InputEvent("abs", "ABS_Y", 5_000, -32_768, 32_767)
        )
        self.assertEqual(self.output.events, [])

    def test_vertical_axis_sends_up_and_down(self):
        self.daemon.dispatch(
            "pad-1", InputEvent("abs", "ABS_Y", 20_000, -32_768, 32_767)
        )
        self.daemon.dispatch(
            "pad-1", InputEvent("abs", "ABS_Y", -20_000, -32_768, 32_767)
        )
        self.assertEqual(
            self.output.events, [(KEY_DOWN, True), (KEY_DOWN, False), (KEY_UP, True)]
        )

    def test_unknown_event_kind_is_ignored(self):
        self.assertEqual(
            self.daemon.dispatch("pad-1", InputEvent("syn", "SYN_REPORT", 0)), []
        )
        self.assertEqual(self.output.events, [])

    def test_release_device_releases_every_held_key(self):
        self.daemon.dispatch("pad-1", InputEvent("key", "BTN_DPAD_UP", 1))
        self.daemon.dispatch(
            "pad-1", InputEvent("abs", "ABS_X", 20_000, -32_768, 32_767)
        )
        self.output.events.clear()
        self.daemon.release("pad-1")
        self.assertCountEqual(
            self.output.events, [(KEY_UP, False), (KEY_RIGHT, False)]
        )

    def test_run_dispatches_events_and_drops_disconnected_device(self):
        read_fd, write_fd = os.pipe()
        device = FakeDevice(read_fd, "pad-1", [[InputEvent("key", "BTN_SOUTH", 1)]])
        self.daemon.add(device)
        try:
            os.write(write_fd, b"x")
            self.daemon.run(timeout=1)
        finally:
            os.close(write_fd)

        self.assertEqual(
            self.output.events, [(KEY_ENTER, True), (KEY_ENTER, False)]
        )
        self.assertTrue(device.closed)

    def test_run_returns_when_no_devices_are_registered(self):
        self.daemon.run(timeout=1)

    def test_run_repeats_a_direction_that_is_held(self):
        read_fd, write_fd = os.pipe()
        self.addCleanup(os.close, write_fd)
        # Repeats due immediately, so one loop pass is enough to see one.
        self.daemon.mapper.repeat_delay = 0.0
        self.daemon.mapper.repeat_interval = 0.0
        device = FakeDevice(
            read_fd,
            "pad-1",
            [[InputEvent("abs", "ABS_X", 20_000, -32_768, 32_767)]],
            on_exhausted=self.daemon.stop,
        )
        self.daemon.add(device)
        os.write(write_fd, b"x")

        self.daemon.run(timeout=0.05)

        self.assertEqual(
            self.output.events,
            [(KEY_RIGHT, True), (KEY_RIGHT, True), (KEY_RIGHT, False)],
        )

    def test_run_picks_up_a_device_plugged_in_after_start(self):
        read_fd, write_fd = os.pipe()
        self.addCleanup(os.close, write_fd)
        discovery = FakeDiscovery([[]])  # nothing attached when the loop starts
        # rescan_interval=0 forces a rescan on every loop pass, so the test
        # does not depend on wall-clock timing.
        self.daemon = self.make_daemon(discovery=discovery, rescan_interval=0)
        device = FakeDevice(
            read_fd,
            "pad-late",
            [[InputEvent("key", "BTN_SOUTH", 1)]],
            on_exhausted=self.daemon.stop,
        )
        discovery.push(lambda: device)
        os.write(write_fd, b"x")

        self.daemon.run(timeout=0.05)

        self.assertEqual(
            self.output.events, [(KEY_ENTER, True), (KEY_ENTER, False)]
        )
        self.assertTrue(device.closed)
        self.assertGreaterEqual(len(discovery.calls), 2)
        self.assertEqual(discovery.calls[0], set())

    def test_rescan_does_not_register_a_device_that_is_already_open(self):
        read_fd, write_fd = os.pipe()
        self.addCleanup(os.close, write_fd)
        duplicate_read, duplicate_write = os.pipe()
        self.addCleanup(os.close, duplicate_write)
        discovery = FakeDiscovery()
        self.daemon = self.make_daemon(discovery=discovery, rescan_interval=0)
        first = FakeDevice(
            read_fd,
            "pad-1",
            [[InputEvent("key", "BTN_SOUTH", 1)]],
            on_exhausted=self.daemon.stop,
        )
        duplicate = FakeDevice(duplicate_read, "pad-1", [])
        discovery.push(lambda: first)
        discovery.push(lambda: duplicate)
        os.write(write_fd, b"x")

        self.daemon.run(timeout=0.05)

        # The second scan saw the pad as open and closed the extra handle
        # instead of registering the same path twice.
        self.assertGreaterEqual(len(discovery.calls), 2)
        self.assertTrue(duplicate.closed)
        self.assertEqual(
            self.output.events, [(KEY_ENTER, True), (KEY_ENTER, False)]
        )
        self.assertEqual(self.daemon._selector.get_map(), {})

    def test_rescan_opens_a_path_again_after_it_disappears(self):
        first_read, first_write = os.pipe()
        self.addCleanup(os.close, first_write)
        second_read, second_write = os.pipe()
        self.addCleanup(os.close, second_write)
        discovery = FakeDiscovery()
        self.daemon = self.make_daemon(discovery=discovery, rescan_interval=0)
        first = FakeDevice(first_read, "pad-1", [[InputEvent("key", "BTN_SOUTH", 1)]])
        replugged = FakeDevice(
            second_read,
            "pad-1",
            [[InputEvent("key", "BTN_SOUTH", 1)]],
            on_exhausted=self.daemon.stop,
        )
        discovery.push(lambda: first)
        discovery.push()  # scanned while the pad is still tracked
        discovery.push(lambda: replugged)
        os.write(first_write, b"x")
        os.write(second_write, b"x")

        self.daemon.run(timeout=0.05)

        # After the pad was dropped its path is no longer excluded, so the
        # scan that follows reopens the same event node and maps it again.
        self.assertTrue(first.closed)
        self.assertGreaterEqual(len(discovery.calls), 3)
        self.assertEqual(discovery.calls[2], set())
        self.assertEqual(
            self.output.events,
            [(KEY_ENTER, True), (KEY_ENTER, False), (KEY_ENTER, True),
             (KEY_ENTER, False)],
        )


if __name__ == "__main__":
    unittest.main()
