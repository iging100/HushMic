"""The user's saved settings (settings.json) and the first-run language."""
import ctypes
import json
import os
import sys
from texts import TEXTS
import config
from theme import PALETTES


def windows_lang():
    try:
        lid = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF
        return {0x0D: "he", 0x01: "ar", 0x19: "ru"}.get(lid, "en")
    except Exception:  # noqa: BLE001
        return "en"


def load_settings():
    s = {"enabled": True, "studio": True, "level": config.DEFAULT_LEVEL, "lang": None, "skip_version": "", "theme": None,
         "mic": ""}   # mic: "" = automatic (Windows' main microphone), else the endpoint guid
    s.update(config.CUSTOM_DEFAULT)   # thr / grace / retro: the three sliders of the "custom" level (whole numbers)
    saved_num = {}
    try:
        with open(config.SETTINGS_FILE, encoding="utf-8") as f:
            saved = json.load(f)
        saved_num = {k: saved[k] for k in config.CUSTOM_DEFAULT if isinstance(saved, dict) and k in saved}
        for k in s:
            if k not in config.CUSTOM_DEFAULT and k in saved and (k in ("enabled", "studio") or isinstance(saved[k], str) or saved[k] is None):
                s[k] = saved[k]   # a list or number in a text setting (hand-edited file) would crash the checks below
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    old = s["level"] if isinstance(s["level"], str) else ""
    s["level"] = config.OLD_LEVELS.get(old, s["level"])
    for k, (lo, hi) in config.CUSTOM_RANGE.items():
        v = saved_num.get(k)
        s[k] = max(lo, min(hi, int(v))) if isinstance(v, (int, float)) and not isinstance(v, bool) else s[k]
    if old in ("low", "gentle") and "thr" not in saved_num:
        s["thr"] = 0   # the old gentle level never muted
    if s["level"] not in config.LEVELS:
        s["level"] = config.DEFAULT_LEVEL
    if s["lang"] not in TEXTS:   # first run: the installer's language, else the Windows language
        arg = sys.argv[sys.argv.index("--lang") + 1] if "--lang" in sys.argv[:-1] else ""
        s["lang"] = arg if arg in TEXTS else windows_lang()
    if s["theme"] not in PALETTES:   # first run: dark mode (user's choice)
        s["theme"] = "dark"
    s["enabled"] = bool(s["enabled"])
    s["studio"] = bool(s["studio"])
    if not isinstance(s["mic"], str):
        s["mic"] = ""
    return s


def save_settings(s):
    os.makedirs(config.DATA_DIR, exist_ok=True)
    tmp = config.SETTINGS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=2)
    os.replace(tmp, config.SETTINGS_FILE)
