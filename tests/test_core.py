import unittest

from zerocontrol.core import (
    ABS_X,
    ABS_Y,
    BTN_DPAD_UP,
    BTN_EAST,
    BTN_SOUTH,
    EV_KEY,
    KEY_DOWN,
    KEY_ENTER,
    KEY_ESC,
    KEY_LEFT,
    KEY_RIGHT,
    KEY_UP,
    ControllerInputMapper,
    KeyTransition,
)

STICK = (-32_768, 32_767)


class ControllerInputMapperTests(unittest.TestCase):
    def setUp(self):
        self.mapper = ControllerInputMapper()

    def test_dpad_up_becomes_launcher_up_key(self):
        self.assertEqual(
            self.mapper.handle_key_event("pad-1", BTN_DPAD_UP, 1),
            [KeyTransition(KEY_UP, True)],
        )
        self.assertEqual(
            self.mapper.handle_key_event("pad-1", BTN_DPAD_UP, 0),
            [KeyTransition(KEY_UP, False)],
        )

    def test_face_buttons_map_to_confirm_and_back(self):
        self.assertEqual(
            self.mapper.handle_key_event("pad-1", BTN_SOUTH, 1),
            [KeyTransition(KEY_ENTER, True)],
        )
        self.assertEqual(
            self.mapper.handle_key_event("pad-1", BTN_EAST, 1),
            [KeyTransition(KEY_ESC, True)],
        )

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

    def test_stick_covers_all_four_directions(self):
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
        # A pad whose axes report 0..255 (neutral 127) navigates like a
        # full-range stick instead of never leaving the dead zone.
        mapper = ControllerInputMapper()
        self.assertEqual(
            mapper.handle_axis_event("pad-1", ABS_X, 200, 0, 255),
            [KeyTransition(KEY_RIGHT, True)],
        )
        # About 40% deflection on this axis: past the 30% release threshold
        # but short of the 55% press threshold, so the held key stays down.
        self.assertEqual(
            mapper.handle_axis_event("pad-1", ABS_X, 178, 0, 255),
            [],
        )
        self.assertEqual(
            mapper.handle_axis_event("pad-1", ABS_Y, 20, 0, 255),
            [KeyTransition(KEY_UP, True)],
        )
        # An axis with no width cannot be interpreted; it is ignored.
        self.assertEqual(mapper.handle_axis_event("pad-1", ABS_X, 0, 0, 0), [])

    def test_held_direction_repeats_then_stops_on_release(self):
        mapper = self.mapper
        mapper.repeat_delay = 0.4
        mapper.repeat_interval = 0.1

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

    def test_dpad_holds_repeat_but_confirm_does_not(self):
        mapper = self.mapper
        mapper.repeat_delay = 0.0
        mapper.repeat_interval = 0.1

        mapper.handle_key_event("pad-1", BTN_DPAD_UP, 1, now=0.0)
        self.assertEqual(mapper.repeats(now=0.0), [KeyTransition(KEY_UP, True)])
        self.assertEqual(mapper.repeats(now=0.05), [])
        self.assertEqual(mapper.repeats(now=0.1), [KeyTransition(KEY_UP, True)])

        # Confirm is a one-shot: holding it must not fire it again.
        mapper.handle_key_event("pad-1", BTN_SOUTH, 1, now=0.2)
        self.assertEqual(mapper.repeats(now=1.0), [KeyTransition(KEY_UP, True)])

        mapper.handle_key_event("pad-1", BTN_DPAD_UP, 0, now=1.1)
        self.assertIsNone(mapper.next_repeat_in(now=1.1))

    def test_disconnect_stops_repeats(self):
        self.mapper.handle_axis_event("pad-1", ABS_Y, -20_000, *STICK, now=0.0)
        self.assertIsNotNone(self.mapper.next_repeat_in(now=0.0))
        self.assertEqual(
            self.mapper.release_device("pad-1"), [KeyTransition(KEY_UP, False)]
        )
        self.assertIsNone(self.mapper.next_repeat_in(now=0.0))
        self.assertEqual(self.mapper.repeats(now=10.0), [])

    def test_keyboard_and_controller_holds_do_not_release_each_other(self):
        self.assertEqual(
            self.mapper.handle_keyboard_event(KEY_RIGHT, 1),
            [KeyTransition(KEY_RIGHT, True)],
        )
        self.assertEqual(
            self.mapper.handle_axis_event("pad-1", ABS_X, 20_000, *STICK),
            [],
        )
        self.assertEqual(self.mapper.handle_keyboard_event(KEY_RIGHT, 0), [])
        self.assertEqual(
            self.mapper.release_device("pad-1"), [KeyTransition(KEY_RIGHT, False)]
        )

    def test_disconnect_releases_held_controller_buttons(self):
        self.mapper.handle_key_event("pad-1", BTN_SOUTH, 1)
        self.assertEqual(
            self.mapper.release_device("pad-1"),
            [KeyTransition(KEY_ENTER, False)],
        )


if __name__ == "__main__":
    unittest.main()
