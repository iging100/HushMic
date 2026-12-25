"""Moving over from HushMic (the program's name until 1.0.8). Everything here is safe to run again and again."""
import os
import shutil
import tempfile
import winreg

import config
import updater
from autostart import _run_disabled, _schtasks, set_autostart


def move_in():
    """At the start of the signed-in user's program: take over the settings and "start with Windows"."""
    _copy_settings()
    if _old_autostart():
        set_autostart(True)   # the new one first, so there is no moment without any
        drop_autostart()
    updater.clean_download(os.path.join(config.OLD_DATA_DIR, "update"), "HushMic-Setup.exe")
    updater.clean_download(os.path.join(tempfile.gettempdir(), "HushMic-update"), "HushMic-Setup.exe")


def _copy_settings():
    old = os.path.join(config.OLD_DATA_DIR, "settings.json")
    if os.path.exists(config.SETTINGS_FILE) or not os.path.isfile(old):
        return
    try:
        os.makedirs(config.DATA_DIR, exist_ok=True)
        shutil.copyfile(old, config.SETTINGS_FILE + ".tmp")
        os.replace(config.SETTINGS_FILE + ".tmp", config.SETTINGS_FILE)   # whole or not at all
    except OSError:
        pass


def _old_autostart():
    """True if HushMic was set to start with Windows (and not switched off in Task Manager)."""
    if os.path.exists(config.OLD_TASK_FILE):
        return True
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, config.RUN_KEY) as k:
            winreg.QueryValueEx(k, config.OLD_NAME)
    except OSError:
        return False
    return not _run_disabled(config.OLD_NAME)


def drop_autostart():
    """Remove HushMic's own start-with-Windows entries."""
    if os.path.exists(config.OLD_TASK_FILE):
        _schtasks("/delete", "/tn", config.OLD_NAME, "/f")
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, config.RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, config.OLD_NAME)
    except OSError:
        pass
