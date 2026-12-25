"""Building and writing the filter file Equalizer APO reads."""
import os

import config
import legacy
from autostart import set_autostart
from eapo_cfg import _retry, _write_bytes, eapo_config_dir, ensure_main_config
from mics import target_endpoint


def build_filters(s, ep=None):
    ep = ep or target_endpoint(s)
    # Equalizer APO matches "Device:" against the device name, connection name and guid
    lines = ["# Written by YetiNoise automatically. Manual changes will be overwritten.",
             f"Device: {ep['guid'] if ep else 'YetiNoise-no-microphone'}"]
    if s["enabled"]:
        if os.path.isfile(config.ENGINE_DLL):
            lines.append(f'VSTPlugin: Library "{config.ENGINE_DLL}" Filter {s["filter"] / 100:.2f}')
        else:   # mics.mic_status reports it, so the window never says that noise is blocked
            lines.append("# the noise engine's file is missing")
    else:
        lines.append("# noise blocking is off")
    lines.append("Device: all")
    return "\r\n".join(lines) + "\r\n"


def write_filters(s):
    cfg = eapo_config_dir()
    if not cfg:
        raise OSError("Equalizer APO is not installed")
    target = os.path.join(cfg, config.FILTER_NAME)
    data = build_filters(s).encode("utf-8")
    try:
        with open(target, "rb") as f:
            same = f.read() == data
    except OSError:
        same = False
    if not same:   # nothing changed (e.g. only the language): don't touch the file
        tmp = target + ".tmp"
        _retry(lambda: _write_bytes(tmp, data))
        _retry(lambda: os.replace(tmp, target))
    ensure_main_config(cfg, True)


def cleanup():
    cfg = eapo_config_dir()
    if cfg:
        ensure_main_config(cfg, False)
        try:
            os.remove(os.path.join(cfg, config.FILTER_NAME))
        except OSError:
            pass
    set_autostart(False)
    legacy.drop_autostart()
