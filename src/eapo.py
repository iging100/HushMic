"""Installing, unloading and removing Equalizer APO (run as administrator)."""
import os
import subprocess
import time
import winreg
import config
from eapo_cfg import eapo_config_dir, ensure_main_config
from eapo_keys import _our_values
from filters import cleanup
from regutil import _q


def unregister_ours():
    """(admin) Take Equalizer APO off the inputs that YetiNoise attached it to, restoring the original effects."""
    reg, _ = _our_values()
    w = winreg.KEY_READ | winreg.KEY_SET_VALUE | config.KEY64
    for guid in reg:
        child_path = r"SOFTWARE\EqualizerAPO\Child APOs" + "\\" + guid
        try:
            fx = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, config.MMDEV + "\\" + guid + r"\FxProperties", 0, w)
            child = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, child_path, 0, winreg.KEY_READ | config.KEY64)
        except OSError:
            continue
        with fx, child:
            for idx in (1, 2, 5, 6, 7):
                v = _q(child, config.PK_FX % idx)
                if v is None:
                    continue
                if v == "!VALUE":
                    try:
                        winreg.DeleteValue(fx, config.PK_FX % idx)
                    except OSError:
                        pass
                else:
                    winreg.SetValueEx(fx, config.PK_FX % idx, 0, winreg.REG_SZ, v)
        try:
            winreg.DeleteKeyEx(winreg.HKEY_LOCAL_MACHINE, child_path, config.KEY64, 0)
        except OSError:
            pass
    if reg:
        restart_audio()


def install_eapo(setup_path):
    """(admin) Install Equalizer APO silently. Its installer opens Device Selector even with /S, so we close
    that window and attach to the microphone ourselves (register)."""
    p = subprocess.Popen([setup_path, "/S"])
    end = None
    started = time.time()
    while time.time() - started < 600:   # never wait forever for a stuck installer
        subprocess.run(["taskkill", "/f", "/im", "DeviceSelector.exe"], capture_output=True, creationflags=0x08000000)
        if p.poll() is not None:
            end = end or time.time()
            if time.time() - end > 8:
                break
        time.sleep(0.5)
    else:
        p.kill()
    ok = eapo_config_dir() is not None
    if ok:
        _our_values()   # takes over the record of an older version before a new one is made
        with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, config.OUR_KEY, 0, winreg.KEY_SET_VALUE | config.KEY64) as k:
            winreg.SetValueEx(k, "InstalledEAPO", 0, winreg.REG_DWORD, 1)
    return ok


def unload():
    """Stop Equalizer APO from using our plugins (so the installer can replace them)."""
    cfg = eapo_config_dir()
    if cfg:
        ensure_main_config(cfg, False)


def uninstall():
    """(admin, used by the uninstaller) Put the computer back the way it was before YetiNoise."""
    cleanup()
    reg, installed_eapo = _our_values()
    if installed_eapo:
        un = os.path.join(r"C:\Program Files\EqualizerAPO", "Uninstall.exe")
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\EqualizerAPO", 0, winreg.KEY_READ | config.KEY64) as k:
                un = os.path.join(_q(k, "InstallPath") or r"C:\Program Files\EqualizerAPO", "Uninstall.exe")
        except OSError:
            pass
        if os.path.exists(un):
            subprocess.run([un, "/S"], timeout=300)
    else:
        unregister_ours()
    try:
        winreg.DeleteKeyEx(winreg.HKEY_LOCAL_MACHINE, config.OUR_KEY, config.KEY64, 0)
    except OSError:
        pass


def restart_audio():
    subprocess.run(["powershell", "-NoProfile", "-Command", "Restart-Service -Name Audiosrv -Force"],
                   creationflags=0x08000000, timeout=60)
