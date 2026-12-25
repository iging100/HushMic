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
        # OLD_DATA_DIR too: without settings of ours those of HushMic count, and this PC may really have them
        for key, value in (("SETTINGS_FILE", path), ("OLD_DATA_DIR", os.path.join(d.name, "HushMic"))):
            self.addCleanup(setattr, config, key, getattr(config, key))
            setattr(config, key, value)
        return settings.load_settings()

    def test_missing_and_broken_files_give_defaults(self):
        for text in (None, "", "{not json", "[]", "null", "3"):
            s = self.load(text)
            self.assertEqual((s["filter"], s["enabled"]), (50, True))
            self.assertIn(s["lang"], ("he", "ar", "en", "ru"))

    def test_wrong_types_do_not_crash(self):
        s = self.load(json.dumps({"filter": ["x"], "lang": {"a": 1}, "theme": [1], "mic": 7, "enabled": 0, "adjusted": [1]}))
        self.assertEqual((s["filter"], s["mic"], s["enabled"], s["adjusted"]), (50, "", False, ""))

    def test_old_engine_settings_are_ignored(self):
        for old in ({"level": "gentle", "engine": "rnnoise", "thr": 10}, {"engine": "dpd_heavy", "level": ["x"], "grace": 5}):
            s = self.load(json.dumps(old))
            self.assertEqual(s["filter"], 50)
            self.assertFalse({"level", "engine", "thr", "grace", "retro"} & set(s))

    def test_saved_values_are_kept(self):
        s = self.load(json.dumps({"filter": 30, "lang": "ru", "theme": "dark", "mic": "{abc}"}))
        self.assertEqual((s["filter"], s["lang"], s["theme"], s["mic"]), (30, "ru", "dark", "{abc}"))

    def test_the_kept_volume(self):
        for saved, read in ((84, 84), (0, 0), (100, 100), (101, None), (-1, None), (True, None), ("84", None), (None, None), ([1], None)):
            self.assertEqual(self.load(json.dumps({"vol": saved, "vol_mic": "{abc}"}))["vol"], read)
        self.assertEqual(self.load(json.dumps({"vol_mic": 5, "two": [1]}))["vol_mic"], "")

    def test_new_install_defaults(self):
        s = self.load(None)
        self.assertEqual((s["theme"], s["filter"], s["enabled"], s["mic"]),
                         ("dark", 50, True, ""))

    def test_every_choice_survives_save_and_load(self):
        self.load(None)   # points SETTINGS_FILE at a temporary folder
        old_dir, config.DATA_DIR = config.DATA_DIR, os.path.dirname(config.SETTINGS_FILE)
        self.addCleanup(setattr, config, "DATA_DIR", old_dir)
        for choice in ({"theme": "light", "enabled": False, "lang": "en", "mic": "{abc}",
                        "filter": 12, "adjusted": "{abc}", "vol": 84, "vol_mic": "{abc}", "two": "x"},
                       {"theme": "dark", "enabled": True, "lang": "he", "mic": "",
                        "filter": 100}):
            s = settings.load_settings()
            s.update(choice)
            settings.save_settings(s)
            again = settings.load_settings()
            for k, v in choice.items():
                self.assertEqual(again[k], v, k)

    def test_slider_falls_back_to_the_middle(self):
        for bad in ("500", "-3", '"x"', "true", "null", "NaN", "Infinity", "[1]"):
            self.assertEqual(self.load('{"filter": %s}' % bad)["filter"], 50, bad)
        self.assertEqual(self.load('{"filter": 80}')["filter"], 80)


class SelfCommand(unittest.TestCase):
    def test_source_run_starts_the_entry_point(self):
        import autostart
        old, config.FROZEN = config.FROZEN, False
        self.addCleanup(setattr, config, "FROZEN", old)
        _exe, args = autostart.self_command()
        self.assertTrue(args.strip().strip('"').endswith("yetinoise.py"), args)   # not autostart.py, which does nothing


class FilterFile(unittest.TestCase):
    def build(self, engine_there=True, **s):
        with tempfile.TemporaryDirectory() as d:
            dll = os.path.join(d, "yetinoise_engine.dll")
            if engine_there:
                open(dll, "wb").close()
            old, config.ENGINE_DLL = config.ENGINE_DLL, dll
            try:
                import filters
                return filters.build_filters({"enabled": True, "filter": 50, **s}, ep={"guid": "{x}"})
            finally:
                config.ENGINE_DLL = old

    def test_slider_is_written_for_the_engine(self):
        for value, text in ((50, "0.50"), (0, "0.00"), (100, "1.00"), (7, "0.07")):
            out = self.build(filter=value)
            self.assertRegex(out, r'VSTPlugin: Library "[^"]*yetinoise_engine\.dll" Filter ' + text.replace(".", r"\.") + "\r\n")
            self.assertEqual(out.count("VSTPlugin"), 1)
            self.assertIn("Device: {x}", out)

    def test_off_and_missing_engine_load_nothing(self):
        self.assertNotIn("VSTPlugin", self.build(enabled=False))
        self.assertNotIn("VSTPlugin", self.build(engine_there=False))


if __name__ == "__main__":
    unittest.main()
