"""config.txt handling: our Include line is added, and Equalizer APO's untouched sample lines (-6 dB etc.)
are removed, while lines the user wrote stay. Works in a temporary folder, never in the real config.
Run:  python -m unittest discover tests"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import config  # noqa: E402
import eapo_cfg  # noqa: E402

FRESH = "Preamp: -6 dB\r\nInclude: example.txt\r\n" + eapo_cfg.EAPO_SAMPLE[2] + "\r\n"


class MainConfig(unittest.TestCase):
    def run_on(self, text):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "config.txt"), "wb") as f:
                f.write(text.encode("utf-8"))
            eapo_cfg.ensure_main_config(d, True)
            with open(os.path.join(d, "config.txt"), "rb") as f:
                return f.read().decode("utf-8").splitlines()

    def test_fresh_sample_removed(self):
        self.assertEqual(self.run_on(FRESH), [f"Include: {config.FILTER_NAME}"])

    def test_fresh_sample_with_our_line_removed(self):
        self.assertEqual(self.run_on(FRESH + f"Include: {config.FILTER_NAME}\r\n"), [f"Include: {config.FILTER_NAME}"])

    def test_user_changed_preamp_kept(self):
        txt = FRESH.replace("Preamp: -6 dB", "Preamp: -3 dB")
        out = self.run_on(txt)
        self.assertIn("Preamp: -3 dB", out)
        self.assertIn("Include: example.txt", out)

    def test_user_lines_kept(self):
        out = self.run_on("Device: Speakers\r\nPreamp: -6 dB\r\n")
        self.assertEqual(out, ["Device: Speakers", "Preamp: -6 dB", f"Include: {config.FILTER_NAME}"])

    def test_filter_files_of_old_engines_are_removed(self):
        for dll in ("rnnoise_stereo.dll", "HushMic_dpd.dll"):
            with tempfile.TemporaryDirectory() as d:
                for name, text in (("old.txt", f'VSTPlugin: Library "C:\\x\\{dll}"'), ("mine.txt", "Preamp: -1 dB"),
                                   ("config.txt", "Include: old.txt\r\nInclude: mine.txt\r\n")):
                    with open(os.path.join(d, name), "w", encoding="utf-8", newline="") as f:
                        f.write(text)
                eapo_cfg.ensure_main_config(d, True)
                with open(os.path.join(d, "config.txt"), encoding="utf-8") as f:
                    self.assertEqual(f.read().splitlines(), ["Include: mine.txt", f"Include: {config.FILTER_NAME}"])
                self.assertFalse(os.path.exists(os.path.join(d, "old.txt")))
                self.assertTrue(os.path.exists(os.path.join(d, "mine.txt")))


if __name__ == "__main__":
    unittest.main()
