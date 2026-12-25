"""The list of what YetiNoise registered in Windows (to undo it later)."""
import winreg
import config
from regutil import _enum_values, _q


def _adopt_old_key():
    """A key of ours from an older version (it has the value InstalledEAPO or Registered and another name):
    copy its values to OUR_KEY and delete it, so uninstalling still restores the microphone."""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, "SOFTWARE", 0, winreg.KEY_READ | config.KEY64) as soft:
            n = winreg.QueryInfoKey(soft)[0]
            names = [winreg.EnumKey(soft, i) for i in range(n)]
    except OSError:
        return
    own = config.OUR_KEY.split("\\")[-1].lower()
    for name in names:
        if name.lower() == own:
            continue
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\" + name, 0, winreg.KEY_READ | config.KEY64) as k:
                vals = {n2: (v, t) for n2, v, t in _enum_values(k)}
        except OSError:
            continue
        if not _looks_like_ours(vals):
            continue
        try:
            with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, config.OUR_KEY, 0, winreg.KEY_SET_VALUE | config.KEY64) as dst:
                for n2, (v, t) in vals.items():
                    winreg.SetValueEx(dst, n2, 0, t, v)
            winreg.DeleteKeyEx(winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\" + name, config.KEY64, 0)
        except OSError:
            pass
        return


def _looks_like_ours(vals):
    """Only our own two values, and nothing else (so another program's key is never touched)."""
    if not vals or not set(vals) <= {"Registered", "InstalledEAPO"}:
        return False
    reg = vals.get("Registered")
    if reg is not None and not (isinstance(reg[0], list) and all(str(g).startswith("{") for g in reg[0])):
        return False
    inst = vals.get("InstalledEAPO")
    return inst is None or inst[0] in (0, 1)


def _our_values():
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, config.OUR_KEY, 0, winreg.KEY_READ | config.KEY64))
    except OSError:
        _adopt_old_key()
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, config.OUR_KEY, 0, winreg.KEY_READ | config.KEY64) as k:
            return list(_q(k, "Registered") or []), _q(k, "InstalledEAPO") == 1
    except OSError:
        return [], False


def _remember_registered(guid):
    reg, _ = _our_values()
    if guid not in reg:
        reg.append(guid)
    with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, config.OUR_KEY, 0, winreg.KEY_SET_VALUE | config.KEY64) as k:
        winreg.SetValueEx(k, "Registered", 0, winreg.REG_MULTI_SZ, reg)
