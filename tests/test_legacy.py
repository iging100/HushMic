"""Tests for src\\legacy.py: HushMic 1.0.8 becomes YetiNoise without losing the user's choices.
Run:  python -m unittest discover tests"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import config  # noqa: E402
import eapo_cfg  # noqa: E402
import legacy  # noqa: E402
import settings  # noqa: E402

OLD = {"enabled": False, "level": "custom", "lang": "ru", "skip_version": "", "theme": "light", "mic": "{abc}",
       "engine": "rnnoise", "thr": 40, "grace": 30, "retro": 3}   # as 1.0.8 writes it


class MoveIn(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = tmp.name
        new = os.path.join(self.d, "YetiNoise")
        old = os.path.join(self.d, "HushMic")
        os.makedirs(os.path.join(old, "update"))
        for k, v in dict(DATA_DIR=new, SETTINGS_FILE=os.path.join(new, "settings.json"), OLD_DATA_DIR=old,
                         OLD_TASK_FILE=os.path.join(self.d, "task")).items():
            p = mock.patch.object(config, k, v)
            p.start()
            self.addCleanup(p.stop)
        self.calls = []
        for name in ("set_autostart", "_schtasks"):
            p = mock.patch.object(legacy, name, lambda *a, n=name: self.calls.append((n, *a)))
            p.start()
            self.addCleanup(p.stop)

    def put(self, *path, text):
        with open(os.path.join(self.d, *path), "w", encoding="utf-8") as f:
            f.write(text)

    def test_choices_are_kept_and_old_engine_values_ignored(self):
        self.put("HushMic", "settings.json", text=json.dumps(OLD))
        legacy.move_in()
        s = settings.load_settings()
        self.assertEqual((s["enabled"], s["lang"], s["theme"], s["mic"], s["filter"]), (False, "ru", "light", "{abc}", 50))

    def test_setup_sees_the_old_choices_before_the_first_start(self):
        self.put("HushMic", "settings.json", text=json.dumps(OLD))
        s = settings.load_settings()
        self.assertEqual((s["enabled"], s["mic"]), (False, "{abc}"))
        self.assertFalse(os.path.exists(config.SETTINGS_FILE))   # reading does not count as moving in

    def test_new_settings_are_never_overwritten(self):
        self.put("HushMic", "settings.json", text=json.dumps(OLD))
        legacy.move_in()
        self.put("YetiNoise", "settings.json", text='{"lang": "ar", "filter": 80}')
        legacy.move_in()
        s = settings.load_settings()
        self.assertEqual((s["lang"], s["filter"]), ("ar", 80))

    def test_autostart_new_before_old_is_removed(self):
        self.put("task", text="x")
        legacy.move_in()
        self.assertEqual(self.calls, [("set_autostart", True), ("_schtasks", "/delete", "/tn", "HushMic", "/f")])

    def test_autostart_that_was_off_stays_off(self):
        with mock.patch.object(legacy.winreg, "OpenKey", side_effect=OSError):
            legacy.move_in()
        self.assertEqual(self.calls, [])

    def test_old_download_is_removed_and_a_new_pc_gets_nothing(self):
        self.put("HushMic", "update", "HushMic-Setup.exe", text="x")
        legacy.move_in()
        self.assertFalse(os.path.exists(os.path.join(self.d, "HushMic", "update")))
        self.assertFalse(os.path.exists(config.SETTINGS_FILE))


class OldFilter(unittest.TestCase):
    def test_only_one_filter_is_left(self):
        for text in ('VSTPlugin: Library "x\\hushmic_dpd.dll"', 'VSTPlugin: Library "x\\rnnoise_stereo.dll"', "# noise blocking is off"):
            for include in (True, False):
                with self.subTest(text=text, include=include), tempfile.TemporaryDirectory() as d:
                    for name, body in (("HushMic.txt", text), ("config.txt", "Preamp: -1 dB\r\nInclude: HushMic.txt\r\n")):
                        with open(os.path.join(d, name), "w", encoding="utf-8", newline="") as f:
                            f.write(body)
                    eapo_cfg.ensure_main_config(d, include)
                    with open(os.path.join(d, "config.txt"), encoding="utf-8") as f:
                        self.assertEqual(f.read().splitlines(), ["Preamp: -1 dB"] + ["Include: YetiNoise.txt"] * include)
                    self.assertEqual(os.listdir(d), ["config.txt"])


class Installer(unittest.TestCase):
    """Names that must never change, or HushMic is not found and not updated."""
    def test_kept_names(self):
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "installer", "YetiNoise.iss"), encoding="utf-8-sig") as f:
            text = f.read()
        self.assertEqual(text.count("{6F3B2C1E-8A4D-4E9B-B7C2-2020A0F0C0DE}"), 2)
        self.assertIn('RunOnceId: "HushMicUninstall"', text)
        self.assertNotIn("UsePreviousAppDir", text)
        self.assertIn(f'#define AppVer "{config.VERSION}"', text)
        self.assertEqual(config.SINGLE_PORT, 47821)


if __name__ == "__main__":
    unittest.main()
