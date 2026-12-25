"""Tests for src\\updater.py (no internet, no Windows audio). Run:  python -m unittest discover tests"""
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import updater  # noqa: E402

DATA = b"fake installer bytes" * 1000
SHA = hashlib.sha256(DATA).hexdigest()


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def release(tag="v1.2.0", name="YetiNoise-1.2.0-Setup.exe", digest="sha256:" + SHA,
            url="https://github.com/iging100/YetiNoise/releases/download/v1.2.0/x.exe"):
    asset = {"name": name, "browser_download_url": url}
    if digest is not None:
        asset["digest"] = digest
    return Resp(json.dumps({"tag_name": tag, "body": "notes", "assets": [asset]}).encode())


class ParseVer(unittest.TestCase):
    def test_values(self):
        self.assertEqual(updater.parse_ver("v1.0.2-beta"), (1, 0, 2))
        self.assertEqual(updater.parse_ver(""), ())
        self.assertGreater(updater.parse_ver("1.10.0"), updater.parse_ver("1.9.9"))


class CheckUpdate(unittest.TestCase):
    def run_check(self, resp, current="1.0.2"):
        with mock.patch("urllib.request.urlopen", return_value=resp):
            return updater.check_update("iging100/YetiNoise", current)

    def test_newer_release(self):
        info = self.run_check(release())
        self.assertEqual((info["version"], info["sha256"]), ("1.2.0", SHA))

    def test_same_or_older_is_ignored(self):
        self.assertIsNone(self.run_check(release(tag="v1.0.2")))
        self.assertIsNone(self.run_check(release(tag="v1.0.1")))

    def test_no_installer_or_foreign_host(self):
        self.assertIsNone(self.run_check(release(name="notes.txt")))
        self.assertIsNone(self.run_check(release(url="https://evil.example/x.exe")))

    def test_missing_digest_gives_empty_sha(self):
        self.assertEqual(self.run_check(release(digest=None))["sha256"], "")


class Download(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = os.path.join(self.tmp.name, "update")

    def tearDown(self):
        self.tmp.cleanup()

    def get(self, sha, data=DATA):
        with mock.patch("urllib.request.urlopen", return_value=Resp(data)):
            return updater.download("https://github.com/x.exe", sha, self.folder)

    def test_good_checksum(self):
        path = self.get(SHA)
        self.assertEqual(open(path, "rb").read(), DATA)

    def test_wrong_checksum_deletes_file(self):
        with self.assertRaises(updater.UpdateVerifyError):
            self.get("0" * 64)
        self.assertFalse(os.path.exists(os.path.join(self.folder, "YetiNoise-Setup.exe")))

    def test_tampered_bytes(self):
        with self.assertRaises(updater.UpdateVerifyError):
            self.get(SHA, DATA + b"x")

    def test_missing_checksum_downloads_nothing(self):
        with mock.patch("urllib.request.urlopen") as m:
            for bad in ("", None, "abc", "G" * 64):
                with self.assertRaises(updater.UpdateVerifyError):
                    updater.download("https://github.com/x.exe", bad, self.folder)
            m.assert_not_called()

    def test_clean_download(self):
        self.get(SHA)
        updater.clean_download(self.folder)
        self.assertFalse(os.path.exists(self.folder))


if __name__ == "__main__":
    unittest.main()
