"""Tests for src\\texts.py: every language has the same texts and the same {placeholders}.
Run:  python -m unittest discover tests"""
import os
import re
import string
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import texts  # noqa: E402


def fields(text):
    return {f for _, f, _, _ in string.Formatter().parse(text) if f} if isinstance(text, str) else set()


class Texts(unittest.TestCase):
    def test_languages_listed(self):
        self.assertEqual(set(texts.TEXTS), set(texts.LANG_NAMES))
        self.assertTrue(set(texts.RTL_LANGS) <= set(texts.TEXTS))

    def test_same_keys_as_english(self):
        en = set(texts.TEXTS["en"])
        for lang, d in texts.TEXTS.items():
            self.assertEqual(en - set(d), set(), f"{lang} lacks keys")
            self.assertEqual(set(d) - en, set(), f"{lang} has extra keys")

    def test_same_placeholders_as_english(self):
        for lang, d in texts.TEXTS.items():
            for k, v in d.items():
                self.assertEqual(fields(v), fields(texts.TEXTS["en"][k]), f"{lang}.{k}")

    def test_texts_used_by_the_program_exist(self):
        src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
        for name in os.listdir(src):
            if name.endswith(".py"):
                with open(os.path.join(src, name), encoding="utf-8-sig") as f:
                    for key in re.findall(r'\bt\(\)\["(\w+)"\]', f.read()):
                        self.assertIn(key, texts.TEXTS["en"], name)

    def test_texts_used_by_the_window_exist(self):
        web = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "web")
        for name in os.listdir(web):
            if name.endswith((".html", ".js")):
                with open(os.path.join(web, name), encoding="utf-8-sig") as f:
                    for key in re.findall(r"""\bdata-(?:t|al)="(\w+)"|\bt\(['"](\w+)['"]""", f.read()):
                        self.assertIn(key[0] or key[1], texts.TEXTS["en"], name)

    def test_texts_of_the_automatic_adjustment_exist(self):
        """The page makes these names out of what adjust.py and core.py say."""
        names = [w + part for w in ("talked", "silent", "loud", "far", "deaf") for part in ("_h", "_1", "_2")]
        names += ["lost", "tip_far", "tip_noisy", "v_top", "f_blocked", "f_loud"]
        self.assertEqual([n for n in names if "fit_" + n not in texts.TEXTS["en"]], [])


if __name__ == "__main__":
    unittest.main()
