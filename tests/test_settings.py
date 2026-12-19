"""Tests for src\\settings.py: a damaged or hand-edited settings.json must never stop the program from starting.
Run:  python -m unittest discover tests"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import config  # noqa: E402
import settings  # noqa: E402


class LoadSettings(unittest.TestCase):
    def load(self, text):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        path = os.path.join(d.name, "settings.json")
        if text is not None:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        old, config.SETTINGS_FILE = config.SETTINGS_FILE, path
        self.addCleanup(setattr, config, "SETTINGS_FILE", old)
        return settings.load_settings()

    def test_missing_and_broken_files_give_defaults(self):
        for text in (None, "", "{not json", "[]", "null", "3"):
            s = self.load(text)
            self.assertEqual((s["level"], s["enabled"]), (config.DEFAULT_LEVEL, True))
            self.assertIn(s["lang"], ("he", "ar", "en", "ru"))

    def test_wrong_types_do_not_crash(self):
        s = self.load(json.dumps({"level": ["x"], "lang": {"a": 1}, "theme": [1], "mic": 7, "enabled": 0}))
        self.assertEqual((s["level"], s["mic"], s["enabled"]), (config.DEFAULT_LEVEL, "", False))

    def test_old_level_names_are_mapped(self):
        s = self.load(json.dumps({"level": "gentle"}))
        self.assertEqual((s["level"], s["thr"]), ("custom", 0))   # the old gentle level never muted
        self.assertEqual(self.load(json.dumps({"level": "low"}))["level"], "custom")
        for old in ("high", "normal", "strong"):
            self.assertEqual(self.load(json.dumps({"level": old}))["level"], "recommended")

    def test_saved_values_are_kept(self):
        s = self.load(json.dumps({"level": "custom", "lang": "ru", "theme": "dark", "mic": "{abc}",
                                  "thr": 60, "grace": 30, "retro": 4}))
        self.assertEqual((s["level"], s["lang"], s["theme"], s["mic"]), ("custom", "ru", "dark", "{abc}"))
        self.assertEqual((s["thr"], s["grace"], s["retro"]), (60, 30, 4))

    def test_new_install_defaults(self):
        s = self.load(None)
        self.assertEqual((s["studio"], s["theme"], s["level"], s["enabled"], s["mic"]),
                         (True, "dark", "recommended", True, ""))

    def test_every_choice_survives_save_and_load(self):
        self.load(None)   # points SETTINGS_FILE at a temporary folder
        old_dir, config.DATA_DIR = config.DATA_DIR, os.path.dirname(config.SETTINGS_FILE)
        self.addCleanup(setattr, config, "DATA_DIR", old_dir)
        for choice in ({"studio": False, "theme": "light", "enabled": False, "lang": "en", "mic": "{abc}",
                        "level": "custom", "thr": 55, "grace": 12, "retro": 3},
                       {"studio": True, "theme": "dark", "enabled": True, "lang": "he", "mic": "",
                        "level": "recommended"}):
            s = settings.load_settings()
            s.update(choice)
            settings.save_settings(s)
            again = settings.load_settings()
            for k, v in choice.items():
                self.assertEqual(again[k], v, k)

    def test_slider_values_are_limited(self):
        s = self.load(json.dumps({"thr": 500, "grace": -3, "retro": "x"}))
        self.assertEqual((s["thr"], s["grace"], s["retro"]), (99, 0, config.CUSTOM_DEFAULT["retro"]))


class CustomChunk(unittest.TestCase):
    def test_recommended_uses_the_default_values(self):
        import base64
        import filters
        text = filters.build_filters({"enabled": True, "level": "recommended", "thr": 10, "grace": 1, "retro": 9},
                                     ep={"guid": "{x}"})
        d = config.CUSTOM_DEFAULT
        self.assertIn(filters.rnn_chunk(d["thr"], d["grace"], d["retro"]), text)
        xml = base64.b64decode(filters.rnn_chunk(d["thr"], d["grace"], d["retro"])).decode("latin-1")
        self.assertIn('id="vad_grace_period" value="30.0"', xml)
        self.assertIn('id="vad_retroactive_grace_period" value="3.0"', xml)
        self.assertIn('id="vad_threshold" value="0.8', xml)

    def test_custom_uses_the_slider_values(self):
        import filters
        s = {"enabled": True, "level": "custom", "thr": 10, "grace": 1, "retro": 9}
        self.assertIn(filters.rnn_chunk(10, 1, 9), filters.build_filters(s, ep={"guid": "{x}"}))

    def test_values_are_written(self):
        import base64
        import filters
        xml = base64.b64decode(filters.rnn_chunk(60, 30, 4)).decode("latin-1")
        self.assertIn('id="vad_grace_period" value="30.0"', xml)
        self.assertIn('id="vad_retroactive_grace_period" value="4.0"', xml)
        self.assertIn('id="vad_threshold" value="0.6', xml)


if __name__ == "__main__":
    unittest.main()
