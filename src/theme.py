"""Windows light/dark mode and the window colors."""
import winreg


def windows_theme():
    """'dark' if Windows apps use the dark theme, else 'light'."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return "light" if winreg.QueryValueEx(k, "AppsUseLightTheme")[0] else "dark"
    except Exception:  # noqa: BLE001
        return "light"


PALETTES = {
    "light": dict(bg="#f6f7f9", fg="#1b1f24", muted="#5b6470", faint="#9aa1ab", warn="#a15c00", ok="#1e7f4f",
                  err="#c62828", link="#2563eb", meter_bg="#eef0f2", field="#ffffff", btn="#ffffff", sel="#dbeafe",
                  card="#ffffff", border="#e4e7eb", track="#eef0f2", accent="#2563eb", on="#16a34a",
                  off="#b6bcc5", on_fg="#15803d", off_fg="#b91c1c", pick="#93c5fd", pick_fg="#0b2a5b",
                  pick_off="#d5dae0", btn_bg="#eff6ff", btn_hover="#dbeafe", btn_line="#a9c8f5"),
    "dark": dict(bg="#0b0b0b", fg="#e8eaed", muted="#a8a8a8", faint="#757575", warn="#e0a040", ok="#34d399",
                 err="#f87171", link="#7fb0ff", meter_bg="#1e1e1e", field="#141414", btn="#141414", sel="#262626",
                 card="#141414", border="#2a2a2a", track="#1e1e1e", accent="#3b82f6", on="#22c55e",
                 off="#575757", on_fg="#4ade80", off_fg="#f87171", pick="#60a5fa", pick_fg="#0b1a33",
                 pick_off="#333333", btn_bg="#1a2638", btn_hover="#22324a", btn_line="#2f4a73"),
}


# ---------------------------------------------------------------- the app

def taskbar_is_light():
    """True when Windows' taskbar uses the light theme (the icon colors are picked to fit)."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "SystemUsesLightTheme")[0] == 1
    except OSError:
        return False
