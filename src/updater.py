"""YetiNoise updates: look for a newer release on GitHub, download its installer and check it before it runs.
Kept apart from yetinoise.py so it can be tested without Windows' audio parts (tests\\test_updater.py)."""
import hashlib
import json
import os
import re
import urllib.request

UA = {"User-Agent": "YetiNoise-updater"}


class UpdateVerifyError(Exception):
    """The installer could not be proven to be the one GitHub published."""


def parse_ver(v):
    m = re.match(r"\s*[vV]?(\d+(?:\.\d+)*)", v or "")   # leading number only: "1.0.2-beta" -> (1, 0, 2)
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def check_update(repo, current):
    """Returns dict(version, notes, url, sha256) if a newer release exists on GitHub, else None."""
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases/latest",
                                 headers={**UA, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        data = json.load(r)
    ver = data.get("tag_name", "").lstrip("vV")
    if not ver or parse_ver(ver) <= parse_ver(current):
        return None
    asset = next((a for a in data.get("assets", []) if a["name"].lower().endswith(".exe")), None)
    url = asset["browser_download_url"] if asset else None
    if not url or not url.startswith("https://github.com/"):   # no installer: do not offer a "download" of a web page
        return None
    sha = (asset.get("digest") or "").lower()   # GitHub's own fingerprint of the file: "sha256:<64 hex>"
    sha = sha[7:] if sha.startswith("sha256:") else ""
    return dict(version=ver, notes=data.get("body") or "", url=url, sha256=sha)


def clean_download(folder, name="YetiNoise-Setup.exe"):
    """Remove an installer left from an earlier update."""
    path = os.path.join(folder, name)
    try:
        if os.path.exists(path):
            os.remove(path)
        os.rmdir(folder)
    except OSError:
        pass


def download(url, sha256, folder, name="YetiNoise-Setup.exe"):
    """Download the installer into folder (only this user can write there), check its SHA-256 against the
    fingerprint GitHub gave and return its path. A missing or wrong fingerprint raises UpdateVerifyError."""
    if not re.fullmatch(r"[0-9a-f]{64}", sha256 or ""):
        raise UpdateVerifyError("no checksum from GitHub")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    if os.path.exists(path):
        os.remove(path)
    h = hashlib.sha256()
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r, open(path, "wb") as f:
        while True:
            b = r.read(1 << 16)
            if not b:
                break
            h.update(b)
            f.write(b)
    if h.hexdigest() != sha256:
        os.remove(path)
        raise UpdateVerifyError("the downloaded file does not match its checksum")
    return path
