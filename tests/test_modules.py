"""Smoke test for the split of src\\: every module imports on its own (no circular imports) and the entry point
still exposes what the scripts use. Run:  python -m unittest discover tests"""
import importlib
import os
import subprocess
import sys
import unittest

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
MODULES = ["config", "theme", "tray", "regutil", "eapo_cfg", "settings", "eapo_keys", "autostart", "mics",
           "filters", "eapo", "texts", "updater", "ui_widgets", "hushmic"]


class Modules(unittest.TestCase):
    def test_each_module_imports_alone(self):
        for m in MODULES:   # a fresh interpreter each, so one module cannot hide another's missing import
            r = subprocess.run([sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {SRC!r}); import {m}"],
                               capture_output=True, text=True, env=dict(os.environ, HUSHMIC_PLUGINS=SRC))
            self.assertEqual(r.returncode, 0, f"{m}: {r.stderr[-400:]}")

    def test_version_and_entry(self):
        sys.path.insert(0, SRC)
        hm = importlib.import_module("hushmic")
        self.assertRegex(hm.VERSION, r"^\d+\.\d+\.\d+$")
        self.assertTrue(callable(hm.run_app) and callable(hm.main))


if __name__ == "__main__":
    unittest.main()
