import unittest

from zerocontrol.core import (
    ABS_X,
    BTN_DPAD_UP,
    BTN_EAST,
    BTN_SOUTH,
    EV_KEY,
    KEY_ENTER,
    KEY_ESC,
    KEY_RIGHT,
    KEY_UP,
    ControllerInputMapper,
    KeyTransition,
)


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
            self.mapper.handle_axis_event("pad-1", ABS_X, 20_000, -32_768, 32_767),
            [KeyTransition(KEY_RIGHT, True)],
        )
        self.assertEqual(
            self.mapper.handle_axis_event("pad-1", ABS_X, 16_000, -32_768, 32_767),
            [],
        )
        self.assertEqual(
            self.mapper.handle_axis_event("pad-1", ABS_X, 8_000, -32_768, 32_767),
            [KeyTransition(KEY_RIGHT, False)],
        )

    def test_keyboard_and_controller_holds_do_not_release_each_other(self):
        self.assertEqual(
            self.mapper.handle_keyboard_event(KEY_RIGHT, 1),
            [KeyTransition(KEY_RIGHT, True)],
        )
        self.assertEqual(
            self.mapper.handle_axis_event("pad-1", ABS_X, 20_000, -32_768, 32_767),
            [],
        )
        self.assertEqual(self.mapper.handle_keyboard_event(KEY_RIGHT, 0), [])
        self.assertEqual(self.mapper.release_device("pad-1"), [KeyTransition(KEY_RIGHT, False)])

    def test_disconnect_releases_held_controller_buttons(self):
        self.mapper.handle_key_event("pad-1", BTN_SOUTH, 1)
        self.assertEqual(
            self.mapper.release_device("pad-1"),
            [KeyTransition(KEY_ENTER, False)],
        )


if __name__ == "__main__":
    unittest.main()
