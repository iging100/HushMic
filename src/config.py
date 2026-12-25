"""Settings that never change while the program runs: names, file places, Windows registry keys."""
import os
import sys
import winreg


VERSION = "1.2.1"


REPO = "iging100/YetiNoise"


DONATE_URL = "https://buymeacoffee.com/iging100"


APP_NAME = "YetiNoise"


SINGLE_PORT = 47821   # the first of 100, see port() in yetinoise.py; the same as in HushMic


MUTEX_NAME = "YetiNoise_running"   # the installer closes the app when this exists


FROZEN = getattr(sys, "frozen", False)


APP_DIR = os.path.dirname(sys.executable) if FROZEN else os.path.dirname(os.path.abspath(__file__))


RES_DIR = getattr(sys, "_MEIPASS", os.path.join(APP_DIR, "..", "assets") if not FROZEN else APP_DIR)


PLUGIN_DIR = os.environ.get("YETINOISE_PLUGINS") or (
    os.path.join(APP_DIR, "plugins") if FROZEN else os.path.join(APP_DIR, "..", "plugins"))


ENGINE_DLL = os.path.join(PLUGIN_DIR, "yetinoise_engine.dll")   # Yeti Noise = DeepFilterNet3 packaged by us (source in engine\)


# LEGACY: until 1.0.8 the program was called HushMic. These names are only for moving its settings over and for clean-up.
OLD_NAME = "HushMic"                                          # program, data folder, logon task and Run entry
OLD_FILTER = "HushMic.txt"
OLD_DATA_DIR = os.path.join(os.environ.get("APPDATA", APP_DIR), OLD_NAME)
OLD_TASK_FILE = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "Tasks", OLD_NAME)
# plugin files of older versions: a filter file that loads one of them is ours and is removed
OLD_PLUGINS = ("rnnoise_stereo.dll", "hushmic_dpd.dll")



DATA_DIR = os.path.join(os.environ.get("APPDATA", APP_DIR), APP_NAME)


SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")


UPDATE_DIR = os.path.join(DATA_DIR, "update")   # the downloaded installer (deleted at the next start)


ERROR_LOG = os.path.join(DATA_DIR, "error.txt")


FILTER_NAME = "YetiNoise.txt"


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


STARTUP_APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"


# start with Windows through a logon task: it starts right at sign-in, while Run-key programs wait their turn
TASK_NAME = APP_NAME


TASK_FILE = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "Tasks", TASK_NAME)


# Equalizer APO registration on a capture endpoint (same format Equalizer APO's Device Selector uses)
MMDEV = r"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\Capture"


PK_IFNAME = "{b3f8fa53-0004-438e-9003-51a46e139bfc},6"     # device name


PK_DESC = "{a45c254e-df1c-4efd-8020-67d146a850e0},2"       # e.g. "Microphone"


PK_FORMAT = "{f19f064d-082c-4e27-bc73-6882a1bb8e4c},0"     # shared-mode format: 8-byte header + WAVEFORMATEX


PK_RATE_KEYS = (PK_FORMAT,                                   # every place Windows keeps the mic's rate
                "{e4870e26-3cc5-4cd2-ba46-ca0a9a70ed04},0",
                "{3d6e1656-2e50-4c4c-8d85-d0acae3c6c68},2",
                "{624f56de-fd24-473e-814a-de40aacaed16},3")


NEED_RATE = 48000                                          # the noise engine works only at 48 kHz


PK_FX = "{d04e05a6-594b-4fb6-a80d-01af5eed7d1d},%d"         # 1 LFX, 2 GFX, 5 SFX, 6 MFX, 7 EFX


PK_SFX_MODES = "{d3993a3f-99c2-4402-b5ec-a92a0367664b},5"


EAPO_CLSID = "{EACD2258-FCAC-4FF4-B36D-419E924A6D79}"       # "EqualizerAPO Pre-Mix Class"


MODE_DEFAULT = "{C18E2F7E-933D-4965-B7D1-1EEF228D2AF3}"


PK_INSTANCE = "{b3f8fa53-0004-438e-9003-51a46e139bfc},2"   # the hardware behind the endpoint (same after a new guid)


PK_SYSFX_OFF = "{1da5d803-d492-4edd-8c23-e0c0ffee7f0e},5"  # 1 = Windows "Audio enhancements" off: no APO runs


PK_FX_CHOICE = "{c876062a-a276-4ed6-b15b-3962e69007f8},2"  # newer Windows: which enhancement is chosen in Settings


FX_DEVICE_DEFAULT = "{00D5B26C-4D0F-4A83-BB69-C2F12DC5FB10}"  # "Device Default Effects" (the one Equalizer APO is in)


KEY64 = winreg.KEY_WOW64_64KEY


# The filter slider: 0 (gentle) .. 50 (recommended, the engine's own output) .. 100 (strong). See engine\src\tune.rs
FILTER_DEFAULT = 50


# ---------------------------------------------------------------- settings

# Comment line written by very old versions (Hebrew text, kept escaped); removed on cleanup.
OLD_MARK = "# \u05de\u05e0\u05d5\u05d4\u05dc \u05e2\u05dc \u05d9\u05d3\u05d9 HushMic"


OUR_KEY = r"SOFTWARE\YetiNoise"

MIC_VOL_DEFAULT = 90  # microphone volume (%) set on a new install and by the reset button
