"""Settings that never change while the program runs: names, file places, Windows registry keys."""
import os
import sys
import winreg


VERSION = "1.0.4"


REPO = "iging100/HushMic"


DONATE_URL = "https://buymeacoffee.com/iging100"


APP_NAME = "HushMic"


SINGLE_PORT = 47821


MUTEX_NAME = "HushMic_running"   # the installer closes the app when this exists


FROZEN = getattr(sys, "frozen", False)


APP_DIR = os.path.dirname(sys.executable) if FROZEN else os.path.dirname(os.path.abspath(__file__))


RES_DIR = getattr(sys, "_MEIPASS", os.path.join(APP_DIR, "..", "assets") if not FROZEN else APP_DIR)


PLUGIN_DIR = os.environ.get("HUSHMIC_PLUGINS") or (
    os.path.join(APP_DIR, "plugins") if FROZEN else os.path.join(APP_DIR, "..", "plugins"))


RNN_DLL = os.path.join(PLUGIN_DIR, "rnnoise_stereo.dll")


DATA_DIR = os.path.join(os.environ.get("APPDATA", APP_DIR), APP_NAME)


SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")


UPDATE_DIR = os.path.join(DATA_DIR, "update")   # the downloaded installer (deleted at the next start)


ERROR_LOG = os.path.join(DATA_DIR, "error.txt")


FILTER_NAME = "HushMic.txt"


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


NEED_RATE = 48000                                          # RNNoise works only at 48 kHz


PK_FX = "{d04e05a6-594b-4fb6-a80d-01af5eed7d1d},%d"         # 1 LFX, 2 GFX, 5 SFX, 6 MFX, 7 EFX


PK_SFX_MODES = "{d3993a3f-99c2-4402-b5ec-a92a0367664b},5"


EAPO_CLSID = "{EACD2258-FCAC-4FF4-B36D-419E924A6D79}"       # "EqualizerAPO Pre-Mix Class"


MODE_DEFAULT = "{C18E2F7E-933D-4965-B7D1-1EEF228D2AF3}"


PK_INSTANCE = "{b3f8fa53-0004-438e-9003-51a46e139bfc},2"   # the hardware behind the endpoint (same after a new guid)


PK_SYSFX_OFF = "{1da5d803-d492-4edd-8c23-e0c0ffee7f0e},5"  # 1 = Windows "Audio enhancements" off: no APO runs


PK_FX_CHOICE = "{c876062a-a276-4ed6-b15b-3962e69007f8},2"  # newer Windows: which enhancement is chosen in Settings


FX_DEVICE_DEFAULT = "{00D5B26C-4D0F-4A83-BB69-C2F12DC5FB10}"  # "Device Default Effects" (the one Equalizer APO is in)


KEY64 = winreg.KEY_WOW64_64KEY


# Noise-blocking levels. The plugin's saved state (ChunkData; RNNoise ignores parameters by name) is built by
# filters.rnn_chunk from three numbers in the plugin's own units: threshold in 1/100, periods in 10 ms.
#   recommended: always CUSTOM_DEFAULT (what the "reset to recommended" button restores)
#   custom: the three sliders of the window (settings thr / grace / retro, ranges CUSTOM_RANGE)
LEVELS = {
    "recommended": dict(lowcut=90),
    "custom": dict(lowcut=90),
}


DEFAULT_LEVEL = "recommended"


CUSTOM_DEFAULT = dict(thr=80, grace=30, retro=3)     # = the recommended level: threshold 0.80, wait 300 ms, restore 30 ms


CUSTOM_RANGE = dict(thr=(0, 99), grace=(0, 100), retro=(0, 10))   # plugin limits: retro 0..10, grace 0..500, threshold < 1


# names saved by older versions: gentle/low never muted (= threshold 0), so they become "custom" with threshold 0
OLD_LEVELS = {"gentle": "custom", "normal": "recommended", "strong": "recommended", "high": "recommended",
              "low": "custom"}


# ---------------------------------------------------------------- settings

# Comment line written by very old versions (Hebrew text, kept escaped); removed on cleanup.
OLD_MARK = "# \u05de\u05e0\u05d5\u05d4\u05dc \u05e2\u05dc \u05d9\u05d3\u05d9 HushMic"


OUR_KEY = r"SOFTWARE\HushMic"

MIC_VOL_DEFAULT = 80   # microphone volume (%) set on a new install and by the reset button
