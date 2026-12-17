import unittest

from zerocontrol.core import (
    ABS_HAT0X,
    ABS_HAT0Y,
    ABS_X,
    ABS_Y,
    BTN_DPAD_DOWN,
    BTN_DPAD_LEFT,
    BTN_DPAD_RIGHT,
    BTN_DPAD_UP,
    BTN_EAST,
    BTN_NORTH,
    BTN_SELECT,
    BTN_SOUTH,
    BTN_START,
    BTN_TL,
    BTN_TR,
    BTN_WEST,
    KEY_BACK,
    KEY_BACKSPACE,
    KEY_DOWN,
    KEY_ENTER,
    KEY_ESC,
    KEY_LEFT,
    KEY_MENU,
    KEY_PAGE_DOWN,
    KEY_PAGE_UP,
    KEY_RIGHT,
    KEY_UP,
    ControllerInputMapper,
    KeyTransition,
)

STICK = (-32_768, 32_767)


class ButtonMapTests(unittest.TestCase):
    def setUp(self):
        self.mapper = ControllerInputMapper()

    def test_dpad_sends_arrow_keys(self):
        cases = [
            (BTN_DPAD_UP, KEY_UP),
            (BTN_DPAD_DOWN, KEY_DOWN),
            (BTN_DPAD_LEFT, KEY_LEFT),
            (BTN_DPAD_RIGHT, KEY_RIGHT),
        ]
        for button, key in cases:
            with self.subTest(button=button):
                self.assertEqual(
                    self.mapper.handle_key_event("pad-1", button, 1),
                    [KeyTransition(key, True)],
                )
                self.assertEqual(
                    self.mapper.handle_key_event("pad-1", button, 0),
                    [KeyTransition(key, False)],
                )

    def test_face_and_shoulder_buttons(self):
        cases = [
            (BTN_SOUTH, KEY_ENTER),
            (BTN_EAST, KEY_ESC),
            (BTN_NORTH, KEY_BACKSPACE),
            (BTN_WEST, KEY_MENU),
            (BTN_START, KEY_ENTER),
            (BTN_SELECT, KEY_BACK),
            (BTN_TL, KEY_PAGE_UP),
            (BTN_TR, KEY_PAGE_DOWN),
        ]
        for button, key in cases:
            with self.subTest(button=button):
                self.assertEqual(
                    self.mapper.handle_key_event("pad-1", button, 1),
                    [KeyTransition(key, True)],
                )

    def test_unknown_button_is_ignored(self):
        self.assertEqual(self.mapper.handle_key_event("pad-1", "BTN_UNKNOWN", 1), [])


class AxisTests(unittest.TestCase):
    def setUp(self):
        self.mapper = ControllerInputMapper()

    def test_left_stick_uses_dead_zone_and_hysteresis(self):
        self.assertEqual(
            self.mapper.handle_axis_event("pad-1", ABS_X, 20_000, *STICK),
            [KeyTransition(KEY_RIGHT, True)],
        )
        self.assertEqual(
            self.mapper.handle_axis_event("pad-1", ABS_X, 16_000, *STICK),
            [],
        )
        self.assertEqual(
            self.mapper.handle_axis_event("pad-1", ABS_X, 8_000, *STICK),
            [KeyTransition(KEY_RIGHT, False)],
        )

    def test_every_stick_direction_sends_its_arrow_key(self):
        cases = [
            (ABS_X, 20_000, KEY_RIGHT),
            (ABS_X, -20_000, KEY_LEFT),
            (ABS_Y, 20_000, KEY_DOWN),
            (ABS_Y, -20_000, KEY_UP),
        ]
        for axis, value, key in cases:
            with self.subTest(axis=axis, value=value):
                mapper = ControllerInputMapper()
                self.assertEqual(
                    mapper.handle_axis_event("pad-1", axis, value, *STICK),
                    [KeyTransition(key, True)],
                )
                self.assertEqual(
                    mapper.handle_axis_event("pad-1", axis, 0, *STICK),
                    [KeyTransition(key, False)],
                )

    def test_reversing_the_stick_releases_one_direction_and_presses_the_other(self):
        self.mapper.handle_axis_event("pad-1", ABS_X, 20_000, *STICK)
        self.assertEqual(
            self.mapper.handle_axis_event("pad-1", ABS_X, -20_000, *STICK),
            [KeyTransition(KEY_RIGHT, False), KeyTransition(KEY_LEFT, True)],
        )

    def test_thresholds_follow_the_reported_axis_range(self):
        # A pad whose axes report 0..255 (neutral 127) steers like a full-range
        # stick instead of never leaving the dead zone.
        self.assertEqual(
            self.mapper.handle_axis_event("pad-1", ABS_X, 200, 0, 255),
            [KeyTransition(KEY_RIGHT, True)],
        )
        # About 40% deflection: past the release threshold but short of the
        # press threshold, so the held key stays down.
        self.assertEqual(
            self.mapper.handle_axis_event("pad-1", ABS_X, 178, 0, 255),
            [],
        )
        self.assertEqual(
            self.mapper.handle_axis_event("pad-1", ABS_Y, 20, 0, 255),
            [KeyTransition(KEY_UP, True)],
        )
        # An axis with no width cannot be interpreted; it is ignored.
        self.assertEqual(self.mapper.handle_axis_event("pad-1", ABS_X, 0, 0, 0), [])

    def test_hat_dpad_sends_arrow_keys(self):
        cases = [
            (ABS_HAT0X, 1, KEY_RIGHT),
            (ABS_HAT0X, -1, KEY_LEFT),
            (ABS_HAT0Y, 1, KEY_DOWN),
            (ABS_HAT0Y, -1, KEY_UP),
        ]
        for axis, value, key in cases:
            with self.subTest(axis=axis, value=value):
                mapper = ControllerInputMapper()
                down = mapper.handle_axis_event("pad", axis, value, -1, 1)
                self.assertEqual(
                    [(t.key, t.pressed) for t in down], [(key, True)]
                )
                up = mapper.handle_axis_event("pad", axis, 0, -1, 1)
                self.assertEqual(
                    [(t.key, t.pressed) for t in up], [(key, False)]
                )

    def test_two_axes_pressing_the_same_key_do_not_cancel_each_other(self):
        # Stick right and hat right are both KEY_RIGHT.
        self.assertEqual(
            self.mapper.handle_axis_event("pad-1", ABS_X, 20_000, *STICK),
            [KeyTransition(KEY_RIGHT, True)],
        )
        self.assertEqual(
            self.mapper.handle_axis_event("pad-1", ABS_HAT0X, 1, -1, 1),
            [],
        )
        self.assertEqual(
            self.mapper.handle_axis_event("pad-1", ABS_X, 0, *STICK),
            [],
        )
        self.assertEqual(
            self.mapper.handle_axis_event("pad-1", ABS_HAT0X, 0, -1, 1),
            [KeyTransition(KEY_RIGHT, False)],
        )

    def test_unknown_axis_is_ignored(self):
        self.assertEqual(
            self.mapper.handle_axis_event("pad-1", "ABS_Z", 20_000, 0, 255), []
        )


class RepeatTests(unittest.TestCase):
    def setUp(self):
        self.mapper = ControllerInputMapper()
        self.mapper.repeat_delay = 0.4
        self.mapper.repeat_interval = 0.1

    def test_held_direction_repeats_then_stops_on_release(self):
        mapper = self.mapper
        self.assertEqual(
            mapper.handle_axis_event("pad-1", ABS_X, 20_000, *STICK, now=10.0),
            [KeyTransition(KEY_RIGHT, True)],
        )
        self.assertAlmostEqual(mapper.next_repeat_in(now=10.3), 0.1)
        self.assertEqual(mapper.repeats(now=10.3), [])
        self.assertEqual(mapper.repeats(now=10.4), [KeyTransition(KEY_RIGHT, True)])
        self.assertEqual(mapper.repeats(now=10.44), [])
        self.assertEqual(mapper.repeats(now=10.51), [KeyTransition(KEY_RIGHT, True)])

        self.assertEqual(
            mapper.handle_axis_event("pad-1", ABS_X, 0, *STICK, now=10.6),
            [KeyTransition(KEY_RIGHT, False)],
        )
        self.assertIsNone(mapper.next_repeat_in(now=10.6))
        self.assertEqual(mapper.repeats(now=60.0), [])

    def test_dpad_repeats_but_confirm_does_not(self):
        mapper = self.mapper
        mapper.repeat_delay = 0.0
        mapper.handle_key_event("pad-1", BTN_DPAD_UP, 1, now=0.0)
        self.assertEqual(mapper.repeats(now=0.0), [KeyTransition(KEY_UP, True)])
        self.assertEqual(mapper.repeats(now=0.05), [])

        # Enter is one-shot: holding it must not fire it again.
        mapper.handle_key_event("pad-1", BTN_SOUTH, 1, now=0.2)
        self.assertEqual(mapper.repeats(now=1.0), [KeyTransition(KEY_UP, True)])

        mapper.handle_key_event("pad-1", BTN_DPAD_UP, 0, now=1.1)
        self.assertIsNone(mapper.next_repeat_in(now=1.1))

    def test_disconnect_releases_all_held_keys_and_stops_repeats(self):
        self.mapper.handle_key_event("pad-1", BTN_DPAD_UP, 1, now=0.0)
        self.mapper.handle_axis_event("pad-1", ABS_X, 20_000, *STICK, now=0.0)
        released = self.mapper.release_device("pad-1")
        self.assertCountEqual(
            released,
            [KeyTransition(KEY_UP, False), KeyTransition(KEY_RIGHT, False)],
        )
        self.assertIsNone(self.mapper.next_repeat_in(now=0.0))
        self.assertEqual(self.mapper.repeats(now=10.0), [])

    def test_disconnect_releases_held_button(self):
        self.mapper.handle_key_event("pad-1", BTN_SOUTH, 1)
        self.assertEqual(
            self.mapper.release_device("pad-1"), [KeyTransition(KEY_ENTER, False)]
        )

    def test_other_device_keys_are_not_released(self):
        self.mapper.handle_key_event("pad-1", BTN_EAST, 1)
        self.mapper.handle_key_event("pad-2", BTN_SOUTH, 1)
        self.mapper.release_device("pad-1")
        self.assertEqual(
            self.mapper.release_device("pad-2"), [KeyTransition(KEY_ENTER, False)]
        )


if __name__ == "__main__":
    unittest.main()
