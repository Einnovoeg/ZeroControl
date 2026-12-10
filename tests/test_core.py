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

    def test_dpad_up_switches_to_the_next_item(self):
        # The home screen has no vertical movement, so d-pad up presses the key
        # that moves the selection instead of KEY_UP, which does nothing there.
        self.assertEqual(
            self.mapper.handle_key_event("pad-1", BTN_DPAD_UP, 1),
            [KeyTransition(KEY_LEFT, True)],
        )
        self.assertEqual(
            self.mapper.handle_key_event("pad-1", BTN_DPAD_UP, 0),
            [KeyTransition(KEY_LEFT, False)],
        )

    def test_face_buttons_launch_and_step_back(self):
        self.assertEqual(
            self.mapper.handle_key_event("pad-1", BTN_SOUTH, 1),
            [KeyTransition(KEY_ENTER, True)],
        )
        # B steps to the previous item. KEY_ESC is never a default, because the
        # home screen ignores it and a dead button is what this map avoids.
        self.assertEqual(
            self.mapper.handle_key_event("pad-1", BTN_EAST, 1),
            [KeyTransition(KEY_RIGHT, True)],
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

    def test_every_stick_direction_reaches_the_launcher(self):
        # Up and down repeat LEFT and RIGHT, because the home screen has no
        # vertical key. No direction is dead.
        cases = [
            (ABS_X, 20_000, KEY_RIGHT),
            (ABS_X, -20_000, KEY_LEFT),
            (ABS_Y, 20_000, KEY_RIGHT),
            (ABS_Y, -20_000, KEY_LEFT),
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
        # 20 on 0..255 is far below neutral, so this is "up", which presses the
        # key that moves to the next item.
        self.assertEqual(
            mapper.handle_axis_event("pad-1", ABS_Y, 20, 0, 255),
            [KeyTransition(KEY_LEFT, True)],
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
        self.assertEqual(mapper.repeats(now=0.0), [KeyTransition(KEY_LEFT, True)])
        self.assertEqual(mapper.repeats(now=0.05), [])
        self.assertEqual(mapper.repeats(now=0.1), [KeyTransition(KEY_LEFT, True)])

        # Confirm is a one-shot: holding it must not fire it again.
        mapper.handle_key_event("pad-1", BTN_SOUTH, 1, now=0.2)
        self.assertEqual(mapper.repeats(now=1.0), [KeyTransition(KEY_LEFT, True)])

        mapper.handle_key_event("pad-1", BTN_DPAD_UP, 0, now=1.1)
        self.assertIsNone(mapper.next_repeat_in(now=1.1))

    def test_disconnect_stops_repeats(self):
        self.mapper.handle_axis_event("pad-1", ABS_Y, -20_000, *STICK, now=0.0)
        self.assertIsNotNone(self.mapper.next_repeat_in(now=0.0))
        self.assertEqual(
            self.mapper.release_device("pad-1"), [KeyTransition(KEY_LEFT, False)]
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

    def test_one_axis_does_not_release_the_key_the_other_holds(self):
        # Up (ABS_Y negative) and right (ABS_X positive) both press launcher
        # keys, and they share LEFT/RIGHT, so pushing diagonally must not let
        # one axis cancel the key the other axis holds.
        self.assertEqual(
            self.mapper.handle_axis_event("pad-1", ABS_Y, -20_000, *STICK),
            [KeyTransition(KEY_LEFT, True)],
        )
        self.assertEqual(
            self.mapper.handle_axis_event("pad-1", ABS_X, 20_000, *STICK),
            [KeyTransition(KEY_RIGHT, True)],
        )
        # Letting go of Y releases only the key Y held; the key X holds stays.
        self.assertEqual(
            self.mapper.handle_axis_event("pad-1", ABS_Y, 0, *STICK),
            [KeyTransition(KEY_LEFT, False)],
        )
        self.assertEqual(
            self.mapper.handle_axis_event("pad-1", ABS_X, 0, *STICK),
            [KeyTransition(KEY_RIGHT, False)],
        )

    def test_disconnect_releases_held_controller_buttons(self):
        self.mapper.handle_key_event("pad-1", BTN_SOUTH, 1)
        self.assertEqual(
            self.mapper.release_device("pad-1"),
            [KeyTransition(KEY_ENTER, False)],
        )


if __name__ == "__main__":
    unittest.main()


class HatDpadTests(unittest.TestCase):
    """An Xbox pad reports its d-pad as ABS_HAT0X/ABS_HAT0Y, not as buttons."""

    def test_hat_right_presses_right_and_returns(self):
        from zerocontrol.core import ABS_HAT0X, KEY_RIGHT

        mapper = ControllerInputMapper()
        down = mapper.handle_axis_event("pad", ABS_HAT0X, 1, -1, 1)
        self.assertEqual([(t.key, t.pressed) for t in down], [(KEY_RIGHT, True)])
        up = mapper.handle_axis_event("pad", ABS_HAT0X, 0, -1, 1)
        self.assertEqual([(t.key, t.pressed) for t in up], [(KEY_RIGHT, False)])

    def test_hat_up_presses_left(self):
        from zerocontrol.core import ABS_HAT0Y, KEY_LEFT

        mapper = ControllerInputMapper()
        events = mapper.handle_axis_event("pad", ABS_HAT0Y, -1, -1, 1)
        self.assertEqual([(t.key, t.pressed) for t in events], [(KEY_LEFT, True)])
