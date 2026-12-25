"""The window's themes, and Windows' own light/dark mode for the icon next to the clock."""
import winreg

THEMES = ("dark", "light")


def taskbar_is_light():
    """True when Windows' taskbar uses the light theme (the icon colors are picked to fit)."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "SystemUsesLightTheme")[0] == 1
    except OSError:
        return False
