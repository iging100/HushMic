"""Tests for src\\texts.py: every language has the same texts and the same {placeholders}.
Run:  python -m unittest discover tests"""
import os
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


if __name__ == "__main__":
    unittest.main()
