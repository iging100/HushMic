"""The user's saved settings (settings.json) and the first-run language."""
import ctypes
import json
import os
import sys
from texts import TEXTS
import config
from theme import THEMES


def windows_lang():
    try:
        lid = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF
        return {0x0D: "he", 0x01: "ar", 0x19: "ru"}.get(lid, "en")
    except Exception:  # noqa: BLE001
        return "en"


def load_settings():
    """The saved choices; anything missing, damaged or from an older version's engines falls back to the default."""
    s = {"enabled": True, "lang": None, "skip_version": "", "theme": None,
         "mic": "",   # "" = automatic (Windows' main microphone), else the endpoint guid
         "filter": config.FILTER_DEFAULT,
         "adjusted": "",   # the microphone (guid) that went through the automatic adjustment
         "vol_mic": "", "vol": None,   # the last microphone and its volume (%), for when Windows makes a new entry for it
         "two": ""}   # a model of which this computer has two microphones (mics.moved_to)
    try:
        path = config.SETTINGS_FILE
        if not os.path.exists(path):   # setup runs our administrator commands before legacy.move_in: use the same choices
            path = os.path.join(config.OLD_DATA_DIR, "settings.json")
        with open(path, encoding="utf-8") as f:
            saved = json.load(f)
        for k in s:
            if k not in ("filter", "vol") and k in saved and (k == "enabled" or isinstance(saved[k], str) or saved[k] is None):
                s[k] = saved[k]   # a list or number in a text setting (hand-edited file) would crash the checks below
        v = saved.get("filter")
        if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 100:   # NaN fails the comparison
            s["filter"] = int(v)
        v = saved.get("vol")
        if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 100:
            s["vol"] = v
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    if s["lang"] not in TEXTS:   # first run: the installer's language, else the Windows language
        arg = sys.argv[sys.argv.index("--lang") + 1] if "--lang" in sys.argv[:-1] else ""
        s["lang"] = arg if arg in TEXTS else windows_lang()
    if s["theme"] not in THEMES:   # first run: dark mode (user's choice)
        s["theme"] = "dark"
    s["enabled"] = bool(s["enabled"])
    if not isinstance(s["mic"], str):
        s["mic"] = ""
    return s


def save_settings(s):
    os.makedirs(config.DATA_DIR, exist_ok=True)
    tmp = config.SETTINGS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=2)
    os.replace(tmp, config.SETTINGS_FILE)
