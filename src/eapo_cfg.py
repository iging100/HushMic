"""Where Equalizer APO keeps its files, and writing them safely."""
import os
import time
import winreg
import config


# ---------------------------------------------------------------- Equalizer APO

def eapo_config_dir():
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\EqualizerAPO", 0, winreg.KEY_READ | config.KEY64) as k:
            path = winreg.QueryValueEx(k, "ConfigPath")[0]
        return path if os.path.isdir(path) else None
    except OSError:
        return None


def _is_stale_include(cfg_dir, line):
    """True for an Include line of ours from an older version that used another file name: the file it
    points to (inside the config folder) loads a plugin of an older version. Such a file is removed too."""
    ln = line.strip()
    if not ln.lower().startswith("include:"):
        return False
    name = ln.split(":", 1)[1].strip()
    if not name or os.path.isabs(name) or ".." in name:
        return False
    path = os.path.join(cfg_dir, name)
    try:
        with open(path, "rb") as f:
            text = f.read().decode("utf-8-sig", errors="replace")
    except OSError:
        return False
    if not any(dll in text.lower() for dll in config.OLD_PLUGINS):
        return False
    try:
        os.remove(path)
    except OSError:
        pass
    return True


# The sample lines a fresh Equalizer APO writes into config.txt. They apply to EVERY device (microphone,
# speakers, headphones): -6 dB and a small bass boost from example.txt. Nobody chose them, so they make
# the user's voice and the whole PC quieter. Removed only when all three are there exactly as shipped.
EAPO_SAMPLE = (
    "Preamp: -6 dB",
    "Include: example.txt",
    "GraphicEQ: 25 0; 40 0; 63 0; 100 0; 160 0; 250 0; 400 0; 630 0; 1000 0; 1600 0; 2500 0; 4000 0; "
    "6300 0; 10000 0; 16000 0",
)


def _drop_eapo_sample(lines):
    stripped = [ln.strip() for ln in lines]
    if all(stripped.count(s) == 1 for s in EAPO_SAMPLE):
        return [ln for ln in lines if ln.strip() not in EAPO_SAMPLE]
    return lines


def ensure_main_config(cfg_dir, include=True):
    """Adds (or removes) our Include line in config.txt, keeping everything else the user has there
    (except Equalizer APO's own untouched sample lines, see EAPO_SAMPLE)."""
    path = os.path.join(cfg_dir, "config.txt")
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        raw = b""
    old = raw.decode("utf-8-sig", errors="replace")
    keep = [ln for ln in _drop_eapo_sample(old.splitlines())
            if ln.strip() not in (f"Include: {config.FILTER_NAME}", f"Include: {config.OLD_FILTER}") and not _is_stale_include(cfg_dir, ln)
            and not ln.startswith(config.OLD_MARK)]
    while keep and not keep[-1].strip():
        keep.pop()
    if include:
        keep.append(f"Include: {config.FILTER_NAME}")
    new = ("\r\n".join(keep) + ("\r\n" if keep else "")).encode("utf-8")
    if new != raw:   # written without BOM: Equalizer APO skips a first line that starts with a BOM
        _retry(lambda: _write_bytes(path, new))
    try:
        os.remove(os.path.join(cfg_dir, config.OLD_FILTER))
    except OSError:
        pass


def _write_bytes(path, data):
    with open(path, "wb") as f:
        f.write(data)


def _retry(fn, tries=40):
    """Equalizer APO reads our files right after they change, and for that moment Windows refuses to
    replace them (WinError 5 / 32). Wait a little and try again."""
    for i in range(tries):
        try:
            return fn()
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.1)
