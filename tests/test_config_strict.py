from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from config import ConfigError, load_defaults, set_setting  # noqa: E402


class ConfigStrictTests(unittest.TestCase):
    def test_invalid_bool_is_rejected(self):
        config = load_defaults()
        with self.assertRaises(ConfigError):
            set_setting(config, "外观.图片", "maybe")
        self.assertTrue(config["appearance"]["images"])

    def test_valid_bool_words_still_work(self):
        config = load_defaults()
        set_setting(config, "外观.图片", "否")
        self.assertFalse(config["appearance"]["images"])
        set_setting(config, "外观.图片", "on")
        self.assertTrue(config["appearance"]["images"])


if __name__ == "__main__":
    unittest.main()
