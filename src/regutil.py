"""Two small helpers for reading the Windows registry."""
import winreg


# ---------------------------------------------------------------- microphone endpoints

def _q(key, name):
    try:
        return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def _enum_values(k):
    i = 0
    while True:
        try:
            yield winreg.EnumValue(k, i)
        except OSError:
            return
        i += 1
