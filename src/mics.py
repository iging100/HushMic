"""Finding the microphone, its state and sample rate, and connecting Equalizer APO to it."""
import ctypes
import os
import re
import struct
import winreg
import config
from eapo_cfg import eapo_config_dir
from eapo_keys import _remember_registered
from regutil import _q
from settings import load_settings


def _rate_of(blob):
    """Sample rate inside a PKEY_AudioEngine_DeviceFormat value (None if unknown)."""
    if isinstance(blob, (bytes, bytearray)) and len(blob) >= 24:
        return struct.unpack_from("<I", blob, 12)[0]
    return None


def _is_active(guid, state, live):
    """live: active_guids(). Without it the registry's DeviceState decides: exactly 1. One that is switched off in Windows'
    sound settings can be 0x10000001."""
    return state == 1 if live is None else guid.lower() in live


def _model(inst, desc):
    """What a USB microphone still is on another port: maker, product and which of its inputs. "" for any other, which never moves."""
    m = re.search(r"\busb\\(vid_\w{4}&pid_\w{4}(?:&mi_\w\w)?)", inst, re.I)
    return f"{m[1]} {desc}".lower() if m else ""


def moved_to(old, eps, two=""):
    """The entry (of eps) that the unplugged microphone `old` has now on another USB port, or None. Never a guess: there must be
    just one of its model, and `two` is a model of which this computer has had two at the same time."""
    like = [e for e in eps if e["active"] and e.get("model") and e["model"] == old.get("model")]
    return like[0] if len(like) == 1 and not old["active"] and old["model"] != two else None


def mic_endpoints():
    """All capture endpoints Windows knows: guid, name, active, registered (Equalizer APO on it), rate."""
    res, live = [], active_mics()
    try:
        root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, config.MMDEV, 0, winreg.KEY_READ | config.KEY64)
    except OSError:
        return res
    with root:
        i = 0
        while True:
            try:
                guid = winreg.EnumKey(root, i)
            except OSError:
                break
            i += 1
            try:
                with winreg.OpenKey(root, guid + r"\Properties") as p:
                    ifname = str(_q(p, config.PK_IFNAME) or "")
                    desc = str(_q(p, config.PK_DESC) or "")
                    rates = [r for r in (_rate_of(_q(p, key)) for key in config.PK_RATE_KEYS) if r]
                    # a rate other than 48000 in any of the places counts (they must all agree)
                    rate = next((r for r in rates if r != config.NEED_RATE), rates[0] if rates else None)
                    inst = str(_q(p, config.PK_INSTANCE) or "")
                    choice = _q(p, config.PK_FX_CHOICE)
                with winreg.OpenKey(root, guid) as k:
                    state = _q(k, "DeviceState") or 0
                sfx = sysfx_off = None
                try:
                    with winreg.OpenKey(root, guid + r"\FxProperties") as fx:
                        sfx = _q(fx, config.PK_FX % 5)
                        sysfx_off = _q(fx, config.PK_SYSFX_OFF)
                except OSError:
                    pass
                # fx: "ok"; "off" = Windows' audio enhancements are off; "other" = another enhancement (for
                # example Windows' Voice Clarity) is chosen instead of Device Default Effects. pick: Windows
                # shows a list to choose from (else just an on/off switch)
                if sysfx_off == 1:
                    fx_state = "off"
                elif isinstance(choice, str) and choice.upper() != config.FX_DEVICE_DEFAULT:
                    fx_state = "other"
                else:
                    fx_state = "ok"
                # Windows' own name first: the sound library lists that one, and only it has the "2- " of a microphone
                # that came back on another USB port
                name = (live or {}).get(guid.lower()) or (f"{desc} ({ifname})" if desc and ifname else (desc or ifname or guid))
                res.append(dict(guid=guid, name=name, active=_is_active(guid, state, live), rate=rate,
                                registered=str(sfx or "").upper() == config.EAPO_CLSID, inst=inst.lower(),
                                model=_model(inst, desc),
                                fx=fx_state, pick=isinstance(choice, str)))
            except OSError:
                continue
    return res


def _iid(text):
    g = (ctypes.c_byte * 16)()
    ctypes.windll.ole32.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(g))
    return g


def _call(obj, index, restype, argtypes=(), *args):
    """Call method number `index` of a Windows COM object."""
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    fn = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtbl[index])
    return fn(obj, *args)


def _guid_of(dev):
    """The guid of an IMMDevice (GetId gives "{0.0.1.00000000}.{guid}"), or None."""
    pid = ctypes.c_wchar_p()
    if _call(dev, 5, ctypes.c_long, (ctypes.POINTER(ctypes.c_wchar_p),), ctypes.byref(pid)) != 0:
        return None
    text = pid.value or ""
    ctypes.windll.ole32.CoTaskMemFree(ctypes.cast(pid, ctypes.c_void_p))
    return text[text.rfind("{"):] if "}.{" in text else None


class _PropVariant(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("pad", ctypes.c_ushort * 3), ("text", ctypes.c_void_p), ("more", ctypes.c_void_p)]


def _name_of(dev):
    """The name Windows shows for an IMMDevice, for example "Microphone (2- AT2020USB+)", or "" if it does not tell."""
    store, value = ctypes.c_void_p(), _PropVariant()
    # OpenPropertyStore(STGM_READ = 0)
    if _call(dev, 4, ctypes.c_long, (ctypes.c_ulong, ctypes.POINTER(ctypes.c_void_p)), 0, ctypes.byref(store)) != 0:
        return ""
    try:
        # PKEY_Device_FriendlyName: a guid and the number 14
        key = (ctypes.c_byte * 20)(*_iid("{A45C254E-DF1C-4EFD-8020-67D146A850E0}"), 14)
        if _call(store, 5, ctypes.c_long, (ctypes.c_void_p, ctypes.c_void_p), ctypes.addressof(key), ctypes.addressof(value)) != 0:
            return ""   # GetValue
        return ctypes.wstring_at(value.text) if value.vt == 31 and value.text else ""   # VT_LPWSTR
    finally:
        ctypes.windll.ole32.PropVariantClear(ctypes.byref(value))
        _call(store, 2, ctypes.c_ulong)   # Release


def active_guids():
    """The microphones that can be used now, as Windows itself says (small letters), or None if it does not answer."""
    found = active_mics()
    return None if found is None else set(found)


def active_mics():
    """The same with the names Windows shows for them: {guid: name}. A name can be "" (not told)."""
    ole = ctypes.windll.ole32
    ole.CoInitializeEx(None, 2)
    pp = ctypes.POINTER(ctypes.c_void_p)
    enum, all_, n, res = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_uint(), {}
    try:
        if ole.CoCreateInstance(ctypes.byref(_iid("{BCDE0395-E52F-467C-8E3D-C4579291692E}")), None, 1,
                                ctypes.byref(_iid("{A95664D2-9614-4F35-A746-DE8DB63617E6}")), ctypes.byref(enum)) != 0:
            return None
        # EnumAudioEndpoints(eCapture = 1, DEVICE_STATE_ACTIVE = 1), then GetCount and Item of the list
        if _call(enum, 3, ctypes.c_long, (ctypes.c_int, ctypes.c_uint, pp), 1, 1, ctypes.byref(all_)) != 0:
            return None
        if _call(all_, 3, ctypes.c_long, (ctypes.POINTER(ctypes.c_uint),), ctypes.byref(n)) != 0:
            return None
        for i in range(n.value):
            dev = ctypes.c_void_p()
            if _call(all_, 4, ctypes.c_long, (ctypes.c_uint, pp), i, ctypes.byref(dev)) == 0:
                try:
                    guid = (_guid_of(dev) or "").lower()
                    if guid:
                        res[guid] = _name_of(dev)
                finally:
                    _call(dev, 2, ctypes.c_ulong)   # Release
        return res
    except Exception:  # noqa: BLE001
        return None
    finally:
        for o in (all_, enum):
            if o.value:
                _call(o, 2, ctypes.c_ulong)   # Release


def default_capture_guid():
    """Guid of Windows' main recording device (IMMDeviceEnumerator through ctypes), or None."""
    ole = ctypes.windll.ole32
    ole.CoInitializeEx(None, 2)
    pp = ctypes.POINTER(ctypes.c_void_p)
    enum, dev = ctypes.c_void_p(), ctypes.c_void_p()
    try:
        if ole.CoCreateInstance(ctypes.byref(_iid("{BCDE0395-E52F-467C-8E3D-C4579291692E}")), None, 1,
                                ctypes.byref(_iid("{A95664D2-9614-4F35-A746-DE8DB63617E6}")),
                                ctypes.byref(enum)) != 0:
            return None
        # GetDefaultAudioEndpoint(eCapture = 1, eConsole = 0)
        if _call(enum, 4, ctypes.c_long, (ctypes.c_int, ctypes.c_int, pp), 1, 0, ctypes.byref(dev)) != 0:
            return None
        return _guid_of(dev)
    except Exception:  # noqa: BLE001
        return None
    finally:
        for o in (dev, enum):
            if o.value:
                _call(o, 2, ctypes.c_ulong)   # Release


def _with_volume(guid, fn):
    """fn(volume), with Windows' volume control of the microphone guid (IAudioEndpointVolume through ctypes). None if that fails."""
    if not guid:
        return None
    ole = ctypes.windll.ole32
    ole.CoInitializeEx(None, 2)
    pp = ctypes.POINTER(ctypes.c_void_p)
    enum, dev, vol = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    try:
        if ole.CoCreateInstance(ctypes.byref(_iid("{BCDE0395-E52F-467C-8E3D-C4579291692E}")), None, 1,
                                ctypes.byref(_iid("{A95664D2-9614-4F35-A746-DE8DB63617E6}")),
                                ctypes.byref(enum)) != 0:
            return None
        # GetDevice(id) with a capture endpoint id
        if _call(enum, 5, ctypes.c_long, (ctypes.c_wchar_p, pp), "{0.0.1.00000000}." + guid, ctypes.byref(dev)) != 0:
            return None
        vol_iid = _iid("{5CDF2C82-841E-4546-9722-0CF74078229A}")
        # Activate(IID_IAudioEndpointVolume, CLSCTX_ALL, NULL, &vol)
        if _call(dev, 3, ctypes.c_long, (ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, pp),
                 ctypes.addressof(vol_iid), 23, None, ctypes.byref(vol)) != 0:
            return None
        return fn(vol)
    except Exception:  # noqa: BLE001
        return None
    finally:
        for o in (vol, dev, enum):
            if o.value:
                _call(o, 2, ctypes.c_ulong)   # Release


def _numbers(vol, index, n=1):
    """What method number `index` of the volume control gives."""
    f = [ctypes.c_float() for _ in range(n)]
    if _call(vol, index, ctypes.c_long, (ctypes.POINTER(ctypes.c_float),) * n, *map(ctypes.byref, f)) != 0:
        raise OSError("Windows does not tell the volume")
    return [x.value for x in f]


def mic_volume(guid, value=None):
    """Windows' own recording level of the microphone guid, 0..100.
    With value: sets it first. Returns the level, or None if it cannot be read."""
    def percent(vol):
        if value is not None:   # SetMasterVolumeLevelScalar
            _call(vol, 7, ctypes.c_long, (ctypes.c_float, ctypes.c_void_p), max(0, min(100, value)) / 100.0, None)
        return int(round(_numbers(vol, 9)[0] * 100))   # GetMasterVolumeLevelScalar
    return _with_volume(guid, percent)


def mic_level(guid, db=None):
    """The same level in dB, which says how loud the sound really gets: (now, lowest, highest).
    With db: sets it first. None if it cannot be read."""
    def level(vol):
        low, high, _step = _numbers(vol, 20, 3)   # GetVolumeRange
        if db is not None:   # SetMasterVolumeLevel
            _call(vol, 6, ctypes.c_long, (ctypes.c_float, ctypes.c_void_p), max(low, min(high, db)), None)
        return min(high, max(low, _numbers(vol, 8)[0])), low, high   # GetMasterVolumeLevel
    return _with_volume(guid, level)


def raw_ok(guid):
    """True if Windows can give this microphone's sound without any effect (raw). Asked before opening it that way: the
    sound library ignores Windows' refusal and would silently open the already cleaned sound instead."""
    ole = ctypes.windll.ole32
    ole.CoInitializeEx(None, 2)
    pp = ctypes.POINTER(ctypes.c_void_p)
    enum, dev, client = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    try:
        if ole.CoCreateInstance(ctypes.byref(_iid("{BCDE0395-E52F-467C-8E3D-C4579291692E}")), None, 1,
                                ctypes.byref(_iid("{A95664D2-9614-4F35-A746-DE8DB63617E6}")), ctypes.byref(enum)) != 0:
            return False
        if _call(enum, 5, ctypes.c_long, (ctypes.c_wchar_p, pp), "{0.0.1.00000000}." + guid, ctypes.byref(dev)) != 0:
            return False
        client_iid = _iid("{726778CD-F60A-4EDA-82DE-E47610CD78AA}")   # IAudioClient2
        if _call(dev, 3, ctypes.c_long, (ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, pp),
                 ctypes.addressof(client_iid), 23, None, ctypes.byref(client)) != 0:
            return False
        props = (ctypes.c_int * 4)(16, 0, 0, 1)   # AudioClientProperties: size, no offload, category other, option raw
        return _call(client, 16, ctypes.c_long, (ctypes.c_void_p,), ctypes.addressof(props)) == 0   # SetClientProperties
    except Exception:  # noqa: BLE001
        return False
    finally:
        for o in (client, dev, enum):
            if o.value:
                _call(o, 2, ctypes.c_ulong)   # Release


def target_endpoint(s=None, eps=None):
    """The microphone YetiNoise works on: the chosen one, else Windows' main microphone. None if there is none."""
    s = s or load_settings()
    eps = mic_endpoints() if eps is None else eps
    by_guid = {e["guid"].lower(): e for e in eps}
    if s.get("mic") and s["mic"].lower() in by_guid:
        chosen = by_guid[s["mic"].lower()]
        if not chosen["active"] and chosen["inst"]:
            # Windows sometimes gives the same microphone a new entry (driver reinstall: the same hardware; another
            # USB port: only the same model): then the old one stays "not present" and the new one is the one to use
            twin = next((e for e in eps if e["active"] and e["inst"] == chosen["inst"]), None) or moved_to(chosen, eps, s.get("two", ""))
            if twin is not None:
                return twin
        return chosen   # chosen (maybe unplugged right now)
    g = default_capture_guid()
    if g and g.lower() in by_guid and by_guid[g.lower()]["active"]:
        return by_guid[g.lower()]
    return next((e for e in eps if e["active"]), None)


def mic_status(s=None, eps=None):
    """(state, endpoint). state: 'no_eapo', 'no_engine', 'missing', 'unreg', 'fx', 'rate' or 'ok'."""
    ep = target_endpoint(s, eps)
    if not eapo_config_dir():
        return "no_eapo", ep
    if not os.path.isfile(config.ENGINE_DLL):
        return "no_engine", ep
    if ep is None or not ep["active"]:
        return "missing", ep
    if not ep["registered"]:
        return "unreg", ep
    if ep.get("fx", "ok") != "ok":
        return "fx", ep   # Windows' enhancement setting keeps Equalizer APO from running
    if ep["rate"] not in (None, config.NEED_RATE):
        return "rate", ep
    return "ok", ep


def set_rate(guid, rate=config.NEED_RATE):
    """(admin) Set the microphone's shared-mode sample rate (like Windows' sound settings do). True if changed."""
    path = config.MMDEV + "\\" + guid + r"\Properties"
    changed = False
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE | config.KEY64) as k:
        # Windows keeps the rate in several places; all must agree or the microphone cannot be opened at all
        for key in config.PK_RATE_KEYS:
            blob = _q(k, key)
            if _rate_of(blob) in (None, rate):
                continue
            b = bytearray(blob)
            align = struct.unpack_from("<H", b, 20)[0]
            struct.pack_into("<II", b, 12, rate, rate * align)
            winreg.SetValueEx(k, key, 0, winreg.REG_BINARY, bytes(b))
            changed = True
    return changed


def set_fx_default(guid):
    """(admin) Put the microphone's Windows "Audio enhancements" on Device Default Effects (the one Equalizer APO
    runs in), the same two values Windows' settings page writes: on if it was off, and the chosen enhancement
    (for example Voice Clarity) back to the default one. True if something changed."""
    changed = False
    base = config.MMDEV + "\\" + guid
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base + r"\Properties", 0,
                            winreg.KEY_READ | winreg.KEY_SET_VALUE | config.KEY64) as k:
            choice = _q(k, config.PK_FX_CHOICE)
            if isinstance(choice, str) and choice.upper() != config.FX_DEVICE_DEFAULT:
                winreg.SetValueEx(k, config.PK_FX_CHOICE, 0, winreg.REG_SZ, config.FX_DEVICE_DEFAULT)
                changed = True
    except OSError:
        pass
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base + r"\FxProperties", 0,
                            winreg.KEY_READ | winreg.KEY_SET_VALUE | config.KEY64) as k:
            if _q(k, config.PK_SYSFX_OFF) == 1:
                winreg.SetValueEx(k, config.PK_SYSFX_OFF, 0, winreg.REG_DWORD, 0)
                changed = True
    except OSError:
        pass
    return changed


def read_rate_keys(guid):
    """The microphone's rate values as they are now (to undo a fix that did not work)."""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, config.MMDEV + "\\" + guid + r"\Properties", 0,
                            winreg.KEY_READ | config.KEY64) as k:
            return {key: v for key in config.PK_RATE_KEYS if (v := _q(k, key)) is not None}
    except OSError:
        return {}


def write_rate_keys(guid, values):
    """(admin) Put back values saved by read_rate_keys."""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, config.MMDEV + "\\" + guid + r"\Properties", 0,
                            winreg.KEY_SET_VALUE | config.KEY64) as k:
            for key, v in values.items():
                winreg.SetValueEx(k, key, 0, winreg.REG_BINARY, bytes(v))
    except OSError:
        pass


def mic_opens(guid, tries=5):
    """True if the microphone can really be opened at 48000 Hz (Windows may need a few seconds after
    the audio restart, so it tries a few times)."""
    import time
    name = next((e["name"] for e in mic_endpoints() if e["guid"].lower() == guid.lower()), None)
    for _ in range(tries):
        try:
            import sounddevice as sd   # in here: loading it fails too while Windows' sound is not ready
            dev = find_mic(sd, name)
            if dev is not None:
                with sd.InputStream(device=dev, channels=1, samplerate=config.NEED_RATE):
                    time.sleep(0.2)
                return True
        except Exception:  # noqa: BLE001
            pass
        time.sleep(2)
    return False


def register(guids, fix_rate=False):
    """(admin) Put Equalizer APO on these microphones, the way its Device Selector does, and back up the
    original effects so Equalizer APO's own uninstaller can restore them. fix_rate: also set 48000 Hz.
    Restarts Windows audio once if anything changed. Returns how many were changed."""
    changed = 0
    w = winreg.KEY_READ | winreg.KEY_SET_VALUE | config.KEY64
    want = {g.lower() for g in guids if g}
    for ep in mic_endpoints():
        if ep["guid"].lower() not in want:
            continue
        if fix_rate:
            try:
                changed += set_rate(ep["guid"])
            except OSError:
                pass
        if ep.get("fx", "ok") != "ok":
            changed += set_fx_default(ep["guid"])
        if ep["registered"]:
            continue
        guid = ep["guid"]
        fx = winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, config.MMDEV + "\\" + guid + r"\FxProperties", 0, w)
        child = winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\EqualizerAPO\Child APOs" + "\\" + guid, 0, w)
        with fx, child:
            orig = {}
            for idx in (1, 2, 5, 6, 7):
                v = _q(fx, config.PK_FX % idx)
                orig[idx] = v if isinstance(v, str) and v else "!VALUE"
                winreg.SetValueEx(child, config.PK_FX % idx, 0, winreg.REG_SZ, orig[idx])
            winreg.SetValueEx(child, "PreMixChild", 0, winreg.REG_SZ, "" if orig[5] == "!VALUE" else orig[5])
            winreg.SetValueEx(child, "PostMixChild", 0, winreg.REG_SZ, "")
            winreg.SetValueEx(child, "AllowSilentBufferModification", 0, winreg.REG_SZ, "false")
            winreg.SetValueEx(child, "Version", 0, winreg.REG_SZ, "2")
            winreg.SetValueEx(fx, config.PK_FX % 5, 0, winreg.REG_SZ, config.EAPO_CLSID)
            if _q(fx, config.PK_SFX_MODES) is None:
                winreg.SetValueEx(fx, config.PK_SFX_MODES, 0, winreg.REG_MULTI_SZ, [config.MODE_DEFAULT])
        changed += 1
        _remember_registered(guid)
    return changed


# ---------------------------------------------------------------- recording

def _refresh_devices(sd):
    """Read the device list again (the mic may have been plugged in after start). This restarts the sound library and
    kills every open stream, so the caller closes its streams first."""
    if sd._initialized:   # not after a start that failed: ending it then is an error, and it would never start again
        sd._terminate()
    sd._initialize()


def _mic_index(sd, name, api):
    """Device index of the microphone `name` through the host API `api` ("MME" or "WASAPI"), or None. MME cuts names to
    31 letters, so the names are compared that way when none matches whole."""
    host = next((i for i, h in enumerate(sd.query_hostapis()) if api in h["name"]), None)
    if host is None or not name:
        return None
    ins = [(i, d) for i, d in enumerate(sd.query_devices()) if d["max_input_channels"] > 0 and d["hostapi"] == host]
    for i, d in ins:
        if name.lower() == d["name"].lower():
            return i
    for i, d in ins:
        if name[:31].lower() == d["name"][:31].lower():
            return i
    return None


def find_mic(sd, name=None):
    """Device index of YetiNoise's microphone as other programs hear it (MME goes through Equalizer APO)."""
    if name is None:
        ep = target_endpoint()
        if ep is None:
            return None
        name = ep["name"]
    _refresh_devices(sd)
    return _mic_index(sd, name, "MME")


def find_devices(sd, name):
    """After one refresh: the microphone's index through MME (cleaned: recording, hearing yourself) and through WASAPI
    (raw: the live picture), and the main speakers or headphones. Each is None if it is not there."""
    _refresh_devices(sd)
    out = next((h["default_output_device"] for h in sd.query_hostapis() if "MME" in h["name"]), -1)
    return {"MME": _mic_index(sd, name, "MME"), "WASAPI": _mic_index(sd, name, "WASAPI"), "out": out if out >= 0 else None}


def raw_input_settings(sd):
    """WASAPI settings that open the microphone in RAW mode: Windows skips every effect, Equalizer APO and the noise
    engine included. For the live picture, which needs the sound before cleaning and must not start one more copy of the
    engine in Windows' sound service (several at once made the voice break up). Check raw_ok first."""
    ws = sd.WasapiSettings()
    ws._streaminfo.streamOption = 1   # eStreamOptionRaw. The version field must stay as it is, or opening fails
    return ws
