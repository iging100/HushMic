"""Start with Windows, and running this program as administrator."""
import ctypes
import os
import subprocess
import sys
import tempfile
import winreg
from ctypes import wintypes
import config
from regutil import _enum_values


# ---------------------------------------------------------------- Windows helpers

def self_command():
    """(file, extra args) to start this program again."""
    if config.FROZEN:
        return sys.executable, ""
    main_py = os.path.join(os.path.dirname(os.path.abspath(__file__)), "yetinoise.py")   # not this file: the entry point
    return sys.executable.replace("python.exe", "pythonw.exe"), f'"{main_py}" '


class SHELLEXECUTEINFOW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG), ("hwnd", wintypes.HWND),
                ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                ("dwHotKey", wintypes.DWORD), ("hIconOrMonitor", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]


def run_elevated(args, wait=True, timeout_ms=120000):
    """Run this program as admin with args (Windows shows the yes/no prompt). Returns exit code or None."""
    exe, pre = self_command()
    info = SHELLEXECUTEINFOW(cbSize=ctypes.sizeof(SHELLEXECUTEINFOW), fMask=0x40, lpVerb="runas",
                             lpFile=exe, lpParameters=pre + args, nShow=0)
    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(info)):
        return None
    if not wait:
        return 0
    ctypes.windll.kernel32.WaitForSingleObject(info.hProcess, timeout_ms)
    code = wintypes.DWORD()
    ctypes.windll.kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(info.hProcess)
    return code.value


def _our_run_names(k):
    """Names of the start-with-Windows entries that start a program from our folder (also an older name)."""
    here = os.path.normcase(config.APP_DIR)
    out = []
    for name, val, _t in _enum_values(k):
        if name == config.APP_NAME or (isinstance(val, str) and here in os.path.normcase(val)):
            out.append(name)
    return out


def _run_disabled(name):
    """True if the user switched this Run entry off in Task Manager's startup list."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, config.STARTUP_APPROVED) as k:
            data, _t = winreg.QueryValueEx(k, name)
        return bool(data) and data[0] % 2 == 1   # 2 = on, 3 = off
    except (OSError, TypeError, IndexError):
        return False


def _task_text():
    try:
        with open(config.TASK_FILE, "rb") as f:
            raw = f.read()
    except OSError:
        return None
    for enc in ("utf-16", "utf-8"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return ""


def _schtasks(*args):
    try:
        return subprocess.run(["schtasks", *args], capture_output=True, creationflags=0x08000000,
                              timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _make_task(exe, args):
    """Logon task for this user only (no admin needed when the trigger names the user).
    No time limit (the default stops it after 3 days) and it also starts on battery."""
    from xml.sax.saxutils import escape
    user = escape(f'{os.environ.get("USERDOMAIN", "")}\\{os.environ.get("USERNAME", "")}'.lstrip("\\"))
    xml = f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>{config.APP_NAME}</Description></RegistrationInfo>
  <Triggers><LogonTrigger><Enabled>true</Enabled><UserId>{user}</UserId></LogonTrigger></Triggers>
  <Principals><Principal id="Author"><UserId>{user}</UserId><LogonType>InteractiveToken</LogonType>
    <RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>4</Priority>
  </Settings>
  <Actions Context="Author"><Exec><Command>{escape(exe)}</Command><Arguments>{escape(args)}</Arguments></Exec></Actions>
</Task>
"""
    path = os.path.join(tempfile.gettempdir(), f"{config.APP_NAME}-task.xml")
    try:
        with open(path, "w", encoding="utf-16") as f:
            f.write(xml)
        return _schtasks("/create", "/tn", config.TASK_NAME, "/xml", path, "/f")
    except OSError:
        return False
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def get_autostart():
    if os.path.exists(config.TASK_FILE):
        return True
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, config.RUN_KEY) as k:
            return any(not _run_disabled(n) for n in _our_run_names(k))
    except OSError:
        return False


def set_autostart(on):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, config.RUN_KEY) as k:
        for name in _our_run_names(k):
            if name != config.APP_NAME:   # an entry of an older name (it points to an old .exe)
                try:
                    winreg.DeleteValue(k, name)
                except OSError:
                    pass
        if on:
            exe, pre = self_command()
            text = _task_text()
            if (text and os.path.normcase(exe) in os.path.normcase(text)) or _make_task(exe, pre + "--tray"):
                try:
                    winreg.DeleteValue(k, config.APP_NAME)   # the task starts it; a Run entry too would start it twice
                except OSError:
                    pass
            else:   # no task on this PC (blocked?): the plain Run entry still works, a few seconds later
                winreg.SetValueEx(k, config.APP_NAME, 0, winreg.REG_SZ, f'"{exe}" {pre}--tray')
        else:
            try:
                winreg.DeleteValue(k, config.APP_NAME)
            except OSError:
                pass
            if os.path.exists(config.TASK_FILE):
                _schtasks("/delete", "/tn", config.TASK_NAME, "/f")
