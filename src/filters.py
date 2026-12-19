"""Building and writing the filter file Equalizer APO reads."""
import base64
import os
import struct

import config
from autostart import set_autostart
from eapo_cfg import _retry, _write_bytes, eapo_config_dir, ensure_main_config
from mics import target_endpoint


# "Studio sound": gentle podcast-style EQ (warmth, less mud, clarity, air). Preamp keeps the boosts from clipping.
STUDIO_EQ = ["Preamp: -1 dB",
             "Filter: ON PK Fc 110 Hz Gain 5 dB Q 0.8",
             "Filter: ON PK Fc 300 Hz Gain -3 dB Q 1.0",
             "Filter: ON PK Fc 3500 Hz Gain 3.5 dB Q 0.9",
             "Filter: ON HSC Fc 8000 Hz Gain 3 dB"]


def _f32(v):
    """The plugin stores its numbers as 32-bit floats."""
    return repr(struct.unpack("<f", struct.pack("<f", v))[0])


def rnn_chunk(thr, grace, retro):
    """The saved state (ChunkData) of the RNNoise plugin for the "custom" level.
    thr = threshold in 1/100, grace and retro in 10 ms units (the plugin's own units). Format: "VC2!" + length + XML + NUL."""
    xml = ('<?xml version="1.0" encoding="UTF-8"?> <RNNoise><PARAM id="mix" value="1.0"/>'
           '<PARAM id="vad_grace_period" value="%d.0"/><PARAM id="vad_retroactive_grace_period" value="%d.0"/>'
           '<PARAM id="vad_threshold" value="%s"/></RNNoise>' % (grace, retro, _f32(thr / 100))).encode("ascii")
    return base64.b64encode(b"VC2!" + struct.pack("<I", len(xml)) + xml + b"\0").decode("ascii")


def build_filters(s, ep=None):
    ep = ep or target_endpoint(s)
    # Equalizer APO matches "Device:" against the device name, connection name and guid
    lines = ["# Written by HushMic automatically. Manual changes will be overwritten.",
             f"Device: {ep['guid'] if ep else 'HushMic-no-microphone'}"]
    if s["enabled"]:
        lv = config.LEVELS[s["level"]]
        lines.append(f"Filter: ON HPQ Fc {lv['lowcut']:g} Hz Q 0.707")
        v = s if s["level"] == "custom" else config.CUSTOM_DEFAULT   # recommended = the fixed default values
        rnn = rnn_chunk(v["thr"], v["grace"], v["retro"])
        lines.append(f'VSTPlugin: Library "{config.RNN_DLL}" ChunkData "{rnn}"')
    else:
        lines.append("# noise blocking is off")
    if s.get("studio"):   # its own switch, works with blocking on or off; after the noise removal, so it never lifts noise
        lines += STUDIO_EQ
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
