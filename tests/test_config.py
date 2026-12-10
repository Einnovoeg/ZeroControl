import tempfile
import unittest
from pathlib import Path

from zerocontrol.config import Config
from zerocontrol.core import (
    BTN_SOUTH,
    KEY_HOME,
    ControllerInputMapper,
)


class ConfigTests(unittest.TestCase):
    def test_save_and_apply_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            mapper = ControllerInputMapper()
            mapper.map_button("pad-1", BTN_SOUTH, KEY_HOME)
            mapper.calibrate_dead_zone("pad-1", "ABS_X", [-30_000, -100, 0, 80, 30_000])
            mapper.define_macro("home", [BTN_SOUTH])

            Config(path).save(mapper)

            restored = ControllerInputMapper()
            Config(path).apply(restored)

            self.assertEqual(
                restored.save_remap_profiles()["pad-1"][BTN_SOUTH], KEY_HOME
            )
            self.assertEqual(
                restored.save_thresholds()["pad-1"],
                mapper.save_thresholds()["pad-1"],
            )
            self.assertEqual(
                restored.trigger_macro("pad-1", "home"),
                mapper.trigger_macro("pad-1", "home"),
            )

    def test_missing_file_yields_empty_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(Config(Path(tmp) / "absent.json").load(), {})

    def test_non_object_json_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text("[1, 2, 3]", encoding="utf-8")
            self.assertEqual(Config(path).load(), {})

    def test_corrupt_file_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text("{not json", encoding="utf-8")
            self.assertEqual(Config(path).load(), {})


if __name__ == "__main__":
    unittest.main()
