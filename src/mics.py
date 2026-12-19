"""Finding the microphone, its state and sample rate, and connecting Equalizer APO to it."""
import ctypes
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


def mic_endpoints():
    """All capture endpoints Windows knows: guid, name, active, registered (Equalizer APO on it), rate."""
    res = []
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
                name = f"{desc} ({ifname})" if desc and ifname else (desc or ifname or guid)
                res.append(dict(guid=guid, name=name, active=(state & 0xF) == 1, rate=rate,
                                registered=str(sfx or "").upper() == config.EAPO_CLSID, inst=inst.lower(),
                                fx=fx_state, pick=isinstance(choice, str)))
            except OSError:
                continue
    return res


def default_capture_guid():
    """Guid of Windows' main recording device (IMMDeviceEnumerator through ctypes), or None."""
    ole = ctypes.windll.ole32
    ole.CoInitializeEx(None, 2)

    def guid(text):
        g = (ctypes.c_byte * 16)()
        ole.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(g))
        return g

    def call(obj, index, restype, argtypes=(), *args):
        vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        fn = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtbl[index])
        return fn(obj, *args)
    pp = ctypes.POINTER(ctypes.c_void_p)
    enum, dev, pid = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_wchar_p()
    try:
        if ole.CoCreateInstance(ctypes.byref(guid("{BCDE0395-E52F-467C-8E3D-C4579291692E}")), None, 1,
                                ctypes.byref(guid("{A95664D2-9614-4F35-A746-DE8DB63617E6}")),
                                ctypes.byref(enum)) != 0:
            return None
        # GetDefaultAudioEndpoint(eCapture = 1, eConsole = 0)
        if call(enum, 4, ctypes.c_long, (ctypes.c_int, ctypes.c_int, pp), 1, 0, ctypes.byref(dev)) != 0:
            return None
        if call(dev, 5, ctypes.c_long, (ctypes.POINTER(ctypes.c_wchar_p),), ctypes.byref(pid)) != 0:   # GetId: "{0.0.1.00000000}.{guid}"
            return None
        text = pid.value or ""
        ole.CoTaskMemFree(ctypes.cast(pid, ctypes.c_void_p))
        return text[text.rfind("{"):] if "}.{" in text else None
    except Exception:  # noqa: BLE001
        return None
    finally:
        for o in (dev, enum):
            if o.value:
                call(o, 2, ctypes.c_ulong)   # Release


def mic_volume(guid, value=None):
    """Windows' own recording level of the microphone guid, 0..100 (IAudioEndpointVolume through ctypes).
    With value: sets it first. Returns the level, or None if it cannot be read."""
    if not guid:
        return None
    ole = ctypes.windll.ole32
    ole.CoInitializeEx(None, 2)

    def iid(text):
        g = (ctypes.c_byte * 16)()
        ole.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(g))
        return g

    def call(obj, index, restype, argtypes=(), *args):
        vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        fn = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtbl[index])
        return fn(obj, *args)
    pp = ctypes.POINTER(ctypes.c_void_p)
    enum, dev, vol = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    try:
        if ole.CoCreateInstance(ctypes.byref(iid("{BCDE0395-E52F-467C-8E3D-C4579291692E}")), None, 1,
                                ctypes.byref(iid("{A95664D2-9614-4F35-A746-DE8DB63617E6}")),
                                ctypes.byref(enum)) != 0:
            return None
        # GetDevice(id) with a capture endpoint id
        if call(enum, 5, ctypes.c_long, (ctypes.c_wchar_p, pp), "{0.0.1.00000000}." + guid, ctypes.byref(dev)) != 0:
            return None
        vol_iid = iid("{5CDF2C82-841E-4546-9722-0CF74078229A}")
        # Activate(IID_IAudioEndpointVolume, CLSCTX_ALL, NULL, &vol)
        if call(dev, 3, ctypes.c_long, (ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, pp),
                ctypes.addressof(vol_iid), 23, None, ctypes.byref(vol)) != 0:
            return None
        if value is not None:   # SetMasterVolumeLevelScalar
            call(vol, 7, ctypes.c_long, (ctypes.c_float, ctypes.c_void_p), max(0, min(100, value)) / 100.0, None)
        f = ctypes.c_float()
        if call(vol, 9, ctypes.c_long, (ctypes.POINTER(ctypes.c_float),), ctypes.byref(f)) != 0:   # Get...Scalar
            return None
        return int(round(f.value * 100))
    except Exception:  # noqa: BLE001
        return None
    finally:
        for o in (vol, dev, enum):
            if o.value:
                call(o, 2, ctypes.c_ulong)   # Release


def target_endpoint(s=None, eps=None):
    """The microphone HushMic works on: the chosen one, else Windows' main microphone. None if there is none."""
    s = s or load_settings()
    eps = mic_endpoints() if eps is None else eps
    by_guid = {e["guid"].lower(): e for e in eps}
    if s.get("mic") and s["mic"].lower() in by_guid:
        chosen = by_guid[s["mic"].lower()]
        if not chosen["active"] and chosen["inst"]:
            # Windows sometimes gives the same microphone a new entry (another USB port, driver reinstall):
            # then the old one stays "not present" and the new one, same hardware, is the one to use
            twin = next((e for e in eps if e["active"] and e["inst"] == chosen["inst"]), None)
            if twin is not None:
                return twin
        return chosen   # chosen (maybe unplugged right now)
    g = default_capture_guid()
    if g and g.lower() in by_guid and by_guid[g.lower()]["active"]:
        return by_guid[g.lower()]
    return next((e for e in eps if e["active"]), None)


def mic_status(s=None):
    """(state, endpoint). state: 'no_eapo', 'missing', 'unreg', 'fx', 'rate' or 'ok'."""
    ep = target_endpoint(s)
    if not eapo_config_dir():
        return "no_eapo", ep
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
    import sounddevice as sd
    name = next((e["name"] for e in mic_endpoints() if e["guid"].lower() == guid.lower()), None)
    for _ in range(tries):
        try:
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

def find_mic(sd, name=None):
    """Device index of HushMic's microphone through MME (that path goes through Equalizer APO).
    MME cuts names to 31 letters, so the names are compared that way."""
    if name is None:
        ep = target_endpoint()
        if ep is None:
            return None
        name = ep["name"]
    sd._terminate()
    sd._initialize()   # refresh the device list (the mic may have been plugged in after start)
    mme = next((i for i, h in enumerate(sd.query_hostapis()) if "MME" in h["name"]), None)
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0 and d["hostapi"] == mme and name[:31].lower() == d["name"][:31].lower():
            return i
    return None
