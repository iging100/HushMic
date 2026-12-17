# -*- coding: utf-8 -*-
"""HushMic - background noise blocker for any microphone on Windows.

License: GPL-3.0-or-later.

How it works:
- Equalizer APO (installed by our installer) runs filters directly on the microphone in Windows,
  so every app (Discord, Zoom, OBS...) hears the cleaned voice.
- This app writes the filter file HushMic.txt into Equalizer APO's config folder and makes
  config.txt include it. Equalizer APO applies every change immediately.
- Plugins (in <install dir>/plugins): RNNoise (rnnoise_stereo.dll, AI noise suppression, GPL-3.0,
  github.com/werman/noise-suppression-for-voice).

Command line:
  HushMic.exe            open the window (or show the running one)
  HushMic.exe --tray     start hidden next to the clock (used at Windows start)
  HushMic.exe --register [guid]  (admin) connect Equalizer APO to the chosen microphone, restart audio
  HushMic.exe --fix guid         (admin) connect it and set the microphone to 48000 Hz, restart audio
  HushMic.exe --cleanup  remove our filter file and config.txt line (used by the uninstaller)
  HushMic.exe --write    write the filter file from the saved settings and print it
"""
import ctypes
import hashlib
import json
import os
import queue
import re
import socket
import subprocess
import sys
import tempfile
import threading
import struct
import time
import urllib.request
import winreg
from ctypes import wintypes

VERSION = "1.0.2"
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
DF_DLL = os.path.join(PLUGIN_DIR, "hushmic_df.dll")          # wraps DeepFilterNet (deep_filter_ladspa.dll next to it)
DATA_DIR = os.path.join(os.environ.get("APPDATA", APP_DIR), APP_NAME)
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")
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

# Noise-blocking levels. rnn = RNNoise saved state (ChunkData; RNNoise ignores parameters by name).
#   low: VAD 0 (never mutes), grace 200 ms, mix 0.85
#   high (recommended): VAD 0.85 (the plugin's official default), grace 200 ms, mix 1
LEVELS = {
    "low": dict(lowcut=80, rnn="VkMyIe4AAAA8P3htbCB2ZXJzaW9uPSIxLjAiIGVuY29kaW5nPSJVVEYtOCI/PiA8Uk5Ob2lzZT48UEFSQU0gaWQ9Im1peCIgdmFsdWU9IjAuODQ5OTk5OTY0MjM3MjEzMSIvPjxQQVJBTSBpZD0idmFkX2dyYWNlX3BlcmlvZCIgdmFsdWU9IjIwLjAiLz48UEFSQU0gaWQ9InZhZF9yZXRyb2FjdGl2ZV9ncmFjZV9wZXJpb2QiIHZhbHVlPSIwLjAiLz48UEFSQU0gaWQ9InZhZF90aHJlc2hvbGQiIHZhbHVlPSIwLjAiLz48L1JOTm9pc2U+AA=="),
    "high": dict(lowcut=90, rnn="VkMyIe4AAAA8P3htbCB2ZXJzaW9uPSIxLjAiIGVuY29kaW5nPSJVVEYtOCI/PiA8Uk5Ob2lzZT48UEFSQU0gaWQ9Im1peCIgdmFsdWU9IjEuMCIvPjxQQVJBTSBpZD0idmFkX2dyYWNlX3BlcmlvZCIgdmFsdWU9IjIwLjAiLz48UEFSQU0gaWQ9InZhZF9yZXRyb2FjdGl2ZV9ncmFjZV9wZXJpb2QiIHZhbHVlPSIwLjAiLz48UEFSQU0gaWQ9InZhZF90aHJlc2hvbGQiIHZhbHVlPSIwLjg0OTk5OTk2NDIzNzIxMzEiLz48L1JOTm9pc2U+AA=="),
}
DEFAULT_LEVEL = "high"
OLD_LEVELS = {"gentle": "low", "normal": "high", "strong": "high"}   # names saved by older versions

# Noise engines. DeepFilterNet runs on the official defaults of its plugin (user's decision 2026-12-17, no controls in the
# window): attenuation limit 100 dB (no limit), min processing threshold -15 dB, max ERB 35, max DF 35, min buffer 0,
# post filter beta 0. Our wrapper (dsp\df_wrapper.c) sets all of them; Atten 1.0 / Gate 0.0 in the filter file mean 100 / -15.
ENGINES = ("rnnoise", "deepfilter")
DEFAULT_ENGINE = "rnnoise"

LANG_NAMES = {"he": "עברית", "ar": "العربية", "en": "English", "ru": "Русский"}
RTL_LANGS = ("he", "ar")   # written right to left
TEXTS = {
    "he": dict(
        title="HushMic  |  חסימת רעשי רקע", enable="חסום רעשי רקע",
        enable_hint="בלי סימון: הקול הרגיל של המיקרופון, בלי שינוי", level_title="עוצמת החסימה:",
        rec_tag="מומלץ",
        levels={"low": ("נמוכה", "מנקה רעשים גם בזמן דיבור, בלי להשתיק אף פעם. הכי טבעי"),
                "high": ("גבוהה", "מנקה רעשים בזמן דיבור, ומשתיק כשלא מדברים. מתאימה לרוב המצבים")},
        engine_title="מנוע הסינון:",
        engines={"rnnoise": ("RNNoise", "קל, מתאים גם למחשב חלש"),
                 "deepfilter": ("DeepFilterNet", "איכות גבוהה יותר, דורש מחשב חזק יותר")},
        custom_level="מותאמת",
        autostart="הפעל עם הדלקת המחשב",
        meter="עוצמת הקול כמו שאחרים שומעים:",
        test="הקלט 5 שניות", test_hint="מקליט ומשמיע לך: ככה בדיוק שומעים אותך בזום ובדיסקורד",
        tips="טיפים", update_check="בדוק עדכונים", version="גרסה {v}",
        on="פועל: חסימה {level} ✓", off="כבוי: הקול הרגיל של המיקרופון", save_err="לא הצלחתי לשמור את השינוי. נסה ללחוץ עליו שוב.",
        rec="מקליט {n} שניות... דבר עכשיו", play="משמיע את ההקלטה...", done="הבדיקה הסתיימה",
        test_err="הבדיקה נכשלה: {e}",
        mic_ok="המיקרופון מחובר ✓", mic_missing="המיקרופון {name} לא מחובר", mic_none="לא נמצא מיקרופון במחשב",
        mic_title="מיקרופון", mic_title_auto="מיקרופון (אוטומטי)", mic_auto="אוטומטי (המיקרופון הראשי במחשב)",
        mic_unreg="התוכנה עוד לא מחוברת למיקרופון הזה.",
        fix="חבר עכשיו", fix_rate="שנה ל-48000 הרץ", fixing="מתקן... (Windows ישאל אישור)", fix_done="מחובר ✓", fix_fail="החיבור נכשל",
        no_eapo="רכיב המסננים (Equalizer APO) לא מותקן. התקן מחדש את HushMic.",
        rate_warn="המיקרופון מוגדר ל-{r} הרץ, וחסימת הרעש צריכה 48000 הרץ.", open_sound="פתח הגדרות צליל",
        rate_manual="במחשב הזה צריך לשנות ידנית: בהגדרות הצליל, לחץ פעמיים על המיקרופון, ובלשונית מתקדם בחר 48000 הרץ.",
        fx_pick="הגדרה של Windows חוסמת את הסינון.\nבהגדרות המיקרופון, בשורה Audio enhancements\nבחר: Device Default Effects",
        fx_on="הגדרה של Windows חוסמת את הסינון.\nבהגדרות המיקרופון, הדלק את Audio enhancements",
        tips_title="טיפים", tips_text=[
            "כבה את חסימת הרעש המובנית בדיסקורד, בזום ובטימס. שתי חסימות יחד גורמות לקול רובוטי.",
            "בכל תוכנה, בחר את אותו מיקרופון שמופיע בחלון של HushMic.",
            "דבר מלפנים, במרחק של 15 עד 30 ס\"מ מהמיקרופון.",
            "עוצמת המיקרופון ב-Windows: בערך 70% עד 80%. חזק מדי גורם לרעש ולעיוותים.",
            "חיברת את המיקרופון לחיבור אחר במחשב? פתח את HushMic ולחץ \"חבר עכשיו\".",
            "סגירת החלון לא עוצרת את התוכנה. היא ממשיכה לעבוד ליד השעון."],
        credits="עובדת עם כל מיקרופון",
        donate_title="אהבת את HushMic?", donate_sub="אפשר לפנק אותי בקפה",
        upd_none="יש לך את הגרסה האחרונה ✓", upd_fail="לא הצלחתי לבדוק עדכונים: {e}",
        upd_title="יש גרסה חדשה", upd_text="גרסה {v} זמינה (לך יש {cur}). לעדכן עכשיו?",
        upd_now="עדכן עכשיו", later="אחר כך", upd_dl="מוריד את העדכון...",
        theme_dark="מצב כהה", theme_light="מצב בהיר", tray_open="פתח את HushMic", tray_toggle="חסום רעשי רקע", tray_exit="יציאה",
        tray_ok="‏HushMic: הרעש חסום, הכול פועל", tray_paused="‏HushMic: מושהה, הסינון כבוי",
        tray_bad="‏HushMic: יש בעיה, לחץ לפרטים",
        n_hidden="HushMic ממשיכה לעבוד ליד השעון.", n_gone="המיקרופון נותק.",
        n_back="המיקרופון חובר שוב.", n_update="יש גרסה חדשה של HushMic: {v}"),
    "ar": dict(
        title="HushMic  |  حجب ضجيج الخلفية", enable="احجب ضجيج الخلفية",
        enable_hint="بدون تحديد: صوت الميكروفون العادي، بدون أي تغيير", level_title="قوة الحجب:",
        rec_tag="موصى به",
        levels={"low": ("منخفضة", "تزيل الضجيج حتى أثناء الكلام، ولا تكتم الصوت أبدًا. الأكثر طبيعية"),
                "high": ("عالية", "تزيل الضجيج أثناء الكلام، وتكتم الصوت عندما لا تتكلم. مناسبة لمعظم الحالات")},
        engine_title="محرك التنقية:",
        engines={"rnnoise": ("RNNoise", "خفيف، مناسب حتى للكمبيوتر الضعيف"),
                 "deepfilter": ("DeepFilterNet", "جودة أعلى، يحتاج كمبيوتر أقوى")},
        custom_level="مخصصة",
        autostart="التشغيل مع بدء الكمبيوتر",
        meter="مستوى صوتك كما يسمعه الآخرون:",
        test="سجّل 5 ثوانٍ", test_hint="يسجّل ثم يشغّل لك: هكذا تمامًا يسمعونك في Zoom وDiscord",
        tips="نصائح", update_check="التحقق من التحديثات", version="الإصدار {v}",
        on="يعمل: الحجب بقوة {level} ✓", off="متوقف: صوت الميكروفون العادي", save_err="تعذّر حفظ التغيير. حاول الضغط عليه مرة أخرى.",
        rec="يسجّل {n} ثوانٍ... تكلّم الآن", play="يشغّل التسجيل...", done="انتهى الاختبار",
        test_err="فشل الاختبار: {e}",
        mic_ok="الميكروفون متصل ✓", mic_missing="الميكروفون {name} غير متصل", mic_none="لم يتم العثور على ميكروفون في الكمبيوتر",
        mic_title="الميكروفون", mic_title_auto="الميكروفون (تلقائي)", mic_auto="تلقائي (الميكروفون الرئيسي في الكمبيوتر)",
        mic_unreg="البرنامج غير متصل بهذا الميكروفون بعد.",
        fix="اتصل الآن", fix_rate="غيّر إلى 48000 هرتز", fixing="جارٍ الإصلاح... (سيطلب Windows الإذن)", fix_done="تم الاتصال ✓", fix_fail="فشل الاتصال",
        no_eapo="مكوّن المرشحات (Equalizer APO) غير مثبت. أعد تثبيت HushMic.",
        rate_warn="الميكروفون مضبوط على {r} هرتز، وحجب الضجيج يحتاج إلى 48000 هرتز.", open_sound="افتح إعدادات الصوت",
        rate_manual="في هذا الكمبيوتر يجب التغيير يدويًا: في إعدادات الصوت، انقر مرتين على الميكروفون، وفي علامة التبويب خيارات متقدمة اختر 48000 هرتز.",
        fx_pick="هناك إعداد في Windows يمنع التنقية.\nفي إعدادات الميكروفون، في سطر Audio enhancements\nاختر: Device Default Effects",
        fx_on="هناك إعداد في Windows يمنع التنقية.\nفي إعدادات الميكروفون، شغّل Audio enhancements",
        tips_title="نصائح", tips_text=[
            "أوقف خاصية إلغاء الضجيج المدمجة في Discord وZoom وTeams. تشغيل خاصيتين معًا يجعل الصوت روبوتيًا.",
            "في كل برنامج، اختر نفس الميكروفون الظاهر في نافذة HushMic.",
            "تكلّم من الأمام، على بعد 15 إلى 30 سم من الميكروفون.",
            "مستوى الميكروفون في Windows: حوالي 70% إلى 80%. المستوى العالي جدًا يسبب ضجيجًا وتشويهًا.",
            "وصلت الميكروفون بمنفذ آخر؟ افتح HushMic واضغط \"اتصل الآن\".",
            "إغلاق النافذة لا يوقف البرنامج. يستمر في العمل بجانب الساعة."],
        credits="يعمل مع أي ميكروفون",
        donate_title="هل أعجبك HushMic؟", donate_sub="يمكنك أن تدعمني بكوب قهوة",
        upd_none="لديك أحدث إصدار ✓", upd_fail="تعذّر التحقق من التحديثات: {e}",
        upd_title="يوجد إصدار جديد", upd_text="الإصدار {v} متاح (لديك {cur}). هل تريد التحديث الآن؟",
        upd_now="حدّث الآن", later="لاحقًا", upd_dl="جارٍ تنزيل التحديث...",
        theme_dark="الوضع الداكن", theme_light="الوضع الفاتح", tray_open="افتح HushMic", tray_toggle="احجب ضجيج الخلفية", tray_exit="خروج",
        tray_ok="\u200fHushMic: الضجيج محجوب، كل شيء يعمل", tray_paused="\u200fHushMic: متوقف مؤقتًا، التنقية متوقفة",
        tray_bad="\u200fHushMic: توجد مشكلة، انقر للتفاصيل",
        n_hidden="يستمر HushMic في العمل بجانب الساعة.", n_gone="تم فصل الميكروفون.",
        n_back="تم توصيل الميكروفون مرة أخرى.", n_update="يوجد إصدار جديد من HushMic: {v}"),
    "en": dict(
        title="HushMic  |  Background Noise Blocker", enable="Block background noise",
        enable_hint="Unchecked: the normal microphone sound, unchanged", level_title="Blocking strength:",
        rec_tag="recommended",
        levels={"low": ("Low", "Cleans noise even while you talk, never mutes. Most natural"),
                "high": ("High", "Cleans noise while you talk, and mutes when you don't. Good for most cases")},
        engine_title="Noise engine:",
        engines={"rnnoise": ("RNNoise", "Light, fine even on a weak computer"),
                 "deepfilter": ("DeepFilterNet", "Higher quality, needs a stronger computer")},
        custom_level="custom",
        autostart="Start with Windows",
        meter="Your level, as others hear it:",
        test="Record 5 seconds",
        test_hint="Records and plays it back: exactly how you sound in Zoom and Discord",
        tips="Tips", update_check="Check for updates", version="Version {v}",
        on="On: {level} blocking ✓", off="Off: the normal microphone sound", save_err="Couldn't save the change. Please click it again.",
        rec="Recording {n} seconds... speak now", play="Playing the recording...", done="Test finished",
        test_err="Test failed: {e}",
        mic_ok="Microphone connected ✓", mic_missing="The microphone {name} is not connected",
        mic_none="No microphone found on this computer", mic_title="Microphone",
        mic_title_auto="Microphone (automatic)", mic_auto="Automatic: Windows' main microphone",
        mic_unreg="The microphone is connected, but HushMic isn't attached to it yet (e.g. another USB port).",
        fix="Attach now", fix_rate="Set to 48000 Hz", fixing="Fixing... (Windows will ask)", fix_done="Attached ✓", fix_fail="Attaching failed",
        no_eapo="The filter engine (Equalizer APO) is not installed. Please reinstall HushMic.",
        rate_warn="The microphone is set to {r} Hz, and noise blocking needs 48000 Hz.", open_sound="Open sound settings",
        rate_manual="On this PC it must be changed by hand: in sound settings, double-click the microphone, and on the Advanced tab choose 48000 Hz.",
        fx_pick="A Windows setting is blocking the filters. In the microphone's settings, set Audio enhancements to Device Default Effects.",
        fx_on="A Windows setting is blocking the filters. In the microphone's settings, turn on Audio enhancements.",
        tips_title="Tips", tips_text=[
            "Turn off the built-in noise suppression in Discord, Zoom and Teams. Two at once sound robotic.",
            "In every app, choose the same microphone that HushMic shows.",
            "Speak from the front, 15 to 30 cm (6 to 12 in) from the microphone.",
            "Windows microphone level: about 70% to 80%. Too high adds noise and distortion.",
            "Plugged the mic into another USB port? Open HushMic and press \"Attach now\".",
            "Closing the window doesn't stop HushMic. It keeps working next to the clock."],
        credits="Works with any microphone",
        donate_title="Enjoying HushMic?", donate_sub="You can buy me a coffee",
        upd_none="You have the latest version ✓", upd_fail="Couldn't check for updates: {e}",
        upd_title="New version available", upd_text="Version {v} is available (you have {cur}). Update now?",
        upd_now="Update now", later="Later", upd_dl="Downloading the update...",
        theme_dark="Dark mode", theme_light="Light mode", tray_open="Open HushMic", tray_toggle="Block background noise", tray_exit="Exit",
        tray_ok="HushMic: noise blocked, all working", tray_paused="HushMic: paused, filtering is off",
        tray_bad="HushMic: problem, click for details",
        n_hidden="HushMic keeps working next to the clock.", n_gone="The microphone was disconnected.",
        n_back="The microphone is connected again.", n_update="A new HushMic version is available: {v}"),
    "ru": dict(
        title="HushMic  |  Подавление фонового шума", enable="Подавлять фоновый шум",
        enable_hint="Без галочки: обычный звук микрофона, без изменений", level_title="Сила подавления:",
        rec_tag="рекомендуется",
        levels={"low": ("Низкое", "Убирает шум даже во время речи, никогда не глушит. Самое естественное"),
                "high": ("Высокое", "Убирает шум во время речи и глушит, когда вы молчите. Подходит почти всегда")},
        engine_title="Движок шумоподавления:",
        engines={"rnnoise": ("RNNoise", "Лёгкий, подходит даже слабому компьютеру"),
                 "deepfilter": ("DeepFilterNet", "Качество выше, нужен более мощный компьютер")},
        custom_level="своё",
        autostart="Запускать вместе с Windows",
        meter="Ваша громкость, как её слышат другие:",
        test="Записать 5 секунд",
        test_hint="Запишет и воспроизведёт: так вас слышат в Zoom и Discord",
        tips="Советы", update_check="Проверить обновления", version="Версия {v}",
        on="Включено: подавление «{level}» ✓", off="Выключено: обычный звук микрофона",
        save_err="Не удалось сохранить изменение. Нажмите ещё раз.",
        rec="Запись {n} секунд... говорите", play="Воспроизведение записи...", done="Проверка завершена",
        test_err="Проверка не удалась: {e}",
        mic_ok="Микрофон подключён ✓", mic_missing="Микрофон {name} не подключён",
        mic_none="Микрофон не найден", mic_title="Микрофон", mic_title_auto="Микрофон (автоматически)",
        mic_auto="Автоматически: основной микрофон Windows",
        mic_unreg="Микрофон подключён, но HushMic к нему ещё не подключена (например, другой USB-порт).",
        fix="Подключить", fix_rate="Установить 48000 Гц", fixing="Исправление... (Windows спросит разрешение)", fix_done="Подключено ✓",
        fix_fail="Не удалось подключить",
        no_eapo="Модуль фильтров (Equalizer APO) не установлен. Переустановите HushMic.",
        rate_warn="Микрофон настроен на {r} Гц, а для подавления шума нужно 48000 Гц.", open_sound="Открыть настройки звука",
        rate_manual="На этом ПК нужно изменить вручную: в настройках звука дважды щёлкните микрофон и на вкладке «Дополнительно» выберите 48000 Гц.",
        fx_pick="Настройка Windows блокирует фильтры. В настройках микрофона в пункте Audio enhancements выберите Device Default Effects.",
        fx_on="Настройка Windows блокирует фильтры. В настройках микрофона включите Audio enhancements.",
        tips_title="Советы", tips_text=[
            "Выключите встроенное шумоподавление в Discord, Zoom и Teams. Два сразу звучат «по-роботски».",
            "В каждой программе выберите тот же микрофон, что показан в HushMic.",
            "Говорите спереди, на расстоянии 15–30 см от микрофона.",
            "Уровень микрофона в Windows: примерно 70–80%. Слишком высокий добавляет шум и искажения.",
            "Подключили микрофон в другой USB-порт? Откройте HushMic и нажмите «Подключить».",
            "Закрытие окна не останавливает HushMic. Она продолжает работать рядом с часами."],
        credits="Работает с любым микрофоном",
        donate_title="Нравится HushMic?", donate_sub="Можно угостить меня кофе",
        upd_none="У вас последняя версия ✓", upd_fail="Не удалось проверить обновления: {e}",
        upd_title="Доступна новая версия", upd_text="Доступна версия {v} (у вас {cur}). Обновить сейчас?",
        upd_now="Обновить", later="Позже", upd_dl="Загрузка обновления...",
        theme_dark="Тёмная тема", theme_light="Светлая тема", tray_open="Открыть HushMic", tray_toggle="Подавлять фоновый шум", tray_exit="Выход",
        tray_ok="HushMic: шум подавлен, всё работает", tray_paused="HushMic: пауза, фильтры выключены",
        tray_bad="HushMic: проблема, нажмите для подробностей",
        n_hidden="HushMic продолжает работать рядом с часами.", n_gone="Микрофон отключён.",
        n_back="Микрофон снова подключён.", n_update="Доступна новая версия HushMic: {v}"),
}


# ---------------------------------------------------------------- settings

# Comment line written by very old versions (Hebrew text, kept escaped); removed on cleanup.
OLD_MARK = "# \u05de\u05e0\u05d5\u05d4\u05dc \u05e2\u05dc \u05d9\u05d3\u05d9 HushMic"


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
    "dark": dict(bg="#1f1f1f", fg="#e8eaed", muted="#a8a8a8", faint="#757575", warn="#e0a040", ok="#34d399",
                 err="#f87171", link="#7fb0ff", meter_bg="#333333", field="#262626", btn="#262626", sel="#3a3a3a",
                 card="#262626", border="#383838", track="#333333", accent="#3b82f6", on="#22c55e",
                 off="#575757", on_fg="#4ade80", off_fg="#f87171", pick="#60a5fa", pick_fg="#0b1a33",
                 pick_off="#444444", btn_bg="#1a2638", btn_hover="#22324a", btn_line="#2f4a73"),
}


def windows_lang():
    try:
        lid = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF
        return {0x0D: "he", 0x01: "ar", 0x19: "ru"}.get(lid, "en")
    except Exception:  # noqa: BLE001
        return "en"


def load_settings():
    s = {"enabled": True, "level": DEFAULT_LEVEL, "engine": DEFAULT_ENGINE, "lang": None, "skip_version": "", "theme": None,
         "mic": ""}   # mic: "" = automatic (Windows' main microphone), else the endpoint guid
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            saved = json.load(f)
        for k in s:
            if k in saved:
                s[k] = saved[k]
    except (OSError, ValueError):
        pass
    s["level"] = OLD_LEVELS.get(s["level"], s["level"])
    if s["level"] not in LEVELS:
        s["level"] = DEFAULT_LEVEL
    if s["lang"] not in TEXTS:   # first run: the installer's language, else the Windows language
        arg = sys.argv[sys.argv.index("--lang") + 1] if "--lang" in sys.argv[:-1] else ""
        s["lang"] = arg if arg in TEXTS else windows_lang()
    if s["theme"] not in PALETTES:   # first run: follow the Windows app theme
        s["theme"] = windows_theme()
    s["enabled"] = bool(s["enabled"])
    if s["engine"] not in ENGINES:
        s["engine"] = DEFAULT_ENGINE
    if not isinstance(s["mic"], str):
        s["mic"] = ""
    return s


def save_settings(s):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = SETTINGS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=2)
    os.replace(tmp, SETTINGS_FILE)


# ---------------------------------------------------------------- Equalizer APO

def eapo_config_dir():
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\EqualizerAPO", 0, winreg.KEY_READ | KEY64) as k:
            path = winreg.QueryValueEx(k, "ConfigPath")[0]
        return path if os.path.isdir(path) else None
    except OSError:
        return None


def build_filters(s, ep=None):
    ep = ep or target_endpoint(s)
    # Equalizer APO matches "Device:" against the device name, connection name and guid
    lines = ["# Written by HushMic automatically. Manual changes will be overwritten.",
             f"Device: {ep['guid'] if ep else 'HushMic-no-microphone'}"]
    if s["enabled"]:
        lv = LEVELS[s["level"]]
        deep = s["engine"] == "deepfilter"
        if not deep:   # DeepFilterNet runs alone, without a low-cut filter before it
            lines.append(f"Filter: ON HPQ Fc {lv['lowcut']:g} Hz Q 0.707")
        if deep:   # needs 48 kHz
            lines.append(f'VSTPlugin: Library "{DF_DLL}" Atten 1.0000 Gate 0.0000')
        else:
            lines.append(f'VSTPlugin: Library "{RNN_DLL}" ChunkData "{lv["rnn"]}"')
    else:
        lines.append("# noise blocking is off")
    lines.append("Device: all")
    return "\r\n".join(lines) + "\r\n"


def _is_stale_include(cfg_dir, line):
    """True for an Include line of ours from an older version that used another file name: the file it
    points to (inside the config folder) loads our RNNoise plugin. Such a file is removed too."""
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
    if os.path.basename(RNN_DLL).lower() not in text.lower():
        return False
    try:
        os.remove(path)
    except OSError:
        pass
    return True


def ensure_main_config(cfg_dir, include=True):
    """Adds (or removes) our Include line in config.txt, keeping everything else the user has there."""
    path = os.path.join(cfg_dir, "config.txt")
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        raw = b""
    old = raw.decode("utf-8-sig", errors="replace")
    keep = [ln for ln in old.splitlines()
            if ln.strip() != f"Include: {FILTER_NAME}" and not _is_stale_include(cfg_dir, ln)
            and not ln.startswith(OLD_MARK)]
    while keep and not keep[-1].strip():
        keep.pop()
    if include:
        keep.append(f"Include: {FILTER_NAME}")
    new = ("\r\n".join(keep) + ("\r\n" if keep else "")).encode("utf-8")
    if new != raw:   # written without BOM: Equalizer APO skips a first line that starts with a BOM
        _retry(lambda: _write_bytes(path, new))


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


def write_filters(s):
    cfg = eapo_config_dir()
    if not cfg:
        raise OSError("Equalizer APO is not installed")
    target = os.path.join(cfg, FILTER_NAME)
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
            os.remove(os.path.join(cfg, FILTER_NAME))
        except OSError:
            pass
    set_autostart(False)


# ---------------------------------------------------------------- microphone endpoints

def _q(key, name):
    try:
        return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def _rate_of(blob):
    """Sample rate inside a PKEY_AudioEngine_DeviceFormat value (None if unknown)."""
    if isinstance(blob, (bytes, bytearray)) and len(blob) >= 24:
        return struct.unpack_from("<I", blob, 12)[0]
    return None


def mic_endpoints():
    """All capture endpoints Windows knows: guid, name, active, registered (Equalizer APO on it), rate."""
    res = []
    try:
        root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, MMDEV, 0, winreg.KEY_READ | KEY64)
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
                    ifname = str(_q(p, PK_IFNAME) or "")
                    desc = str(_q(p, PK_DESC) or "")
                    rates = [r for r in (_rate_of(_q(p, key)) for key in PK_RATE_KEYS) if r]
                    # a rate other than 48000 in any of the places counts (they must all agree)
                    rate = next((r for r in rates if r != NEED_RATE), rates[0] if rates else None)
                    inst = str(_q(p, PK_INSTANCE) or "")
                    choice = _q(p, PK_FX_CHOICE)
                with winreg.OpenKey(root, guid) as k:
                    state = _q(k, "DeviceState") or 0
                sfx = sysfx_off = None
                try:
                    with winreg.OpenKey(root, guid + r"\FxProperties") as fx:
                        sfx = _q(fx, PK_FX % 5)
                        sysfx_off = _q(fx, PK_SYSFX_OFF)
                except OSError:
                    pass
                # fx: "ok"; "off" = Windows' audio enhancements are off; "other" = another enhancement (for
                # example Windows' Voice Clarity) is chosen instead of Device Default Effects. pick: Windows
                # shows a list to choose from (else just an on/off switch)
                if sysfx_off == 1:
                    fx_state = "off"
                elif isinstance(choice, str) and choice.upper() != FX_DEVICE_DEFAULT:
                    fx_state = "other"
                else:
                    fx_state = "ok"
                name = f"{desc} ({ifname})" if desc and ifname else (desc or ifname or guid)
                res.append(dict(guid=guid, name=name, active=(state & 0xF) == 1, rate=rate,
                                registered=str(sfx or "").upper() == EAPO_CLSID, inst=inst.lower(),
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
    if ep["rate"] not in (None, NEED_RATE):
        return "rate", ep
    return "ok", ep


def set_rate(guid, rate=NEED_RATE):
    """(admin) Set the microphone's shared-mode sample rate (like Windows' sound settings do). True if changed."""
    path = MMDEV + "\\" + guid + r"\Properties"
    changed = False
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE | KEY64) as k:
        # Windows keeps the rate in several places; all must agree or the microphone cannot be opened at all
        for key in PK_RATE_KEYS:
            blob = _q(k, key)
            if _rate_of(blob) in (None, rate):
                continue
            b = bytearray(blob)
            align = struct.unpack_from("<H", b, 20)[0]
            struct.pack_into("<II", b, 12, rate, rate * align)
            winreg.SetValueEx(k, key, 0, winreg.REG_BINARY, bytes(b))
            changed = True
    return changed


def read_rate_keys(guid):
    """The microphone's rate values as they are now (to undo a fix that did not work)."""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, MMDEV + "\\" + guid + r"\Properties", 0,
                            winreg.KEY_READ | KEY64) as k:
            return {key: v for key in PK_RATE_KEYS if (v := _q(k, key)) is not None}
    except OSError:
        return {}


def write_rate_keys(guid, values):
    """(admin) Put back values saved by read_rate_keys."""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, MMDEV + "\\" + guid + r"\Properties", 0,
                            winreg.KEY_SET_VALUE | KEY64) as k:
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
                with sd.InputStream(device=dev, channels=1, samplerate=NEED_RATE):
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
    w = winreg.KEY_READ | winreg.KEY_SET_VALUE | KEY64
    want = {g.lower() for g in guids if g}
    for ep in mic_endpoints():
        if ep["guid"].lower() not in want:
            continue
        if fix_rate:
            try:
                changed += set_rate(ep["guid"])
            except OSError:
                pass
        if ep["registered"]:
            continue
        guid = ep["guid"]
        fx = winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, MMDEV + "\\" + guid + r"\FxProperties", 0, w)
        child = winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\EqualizerAPO\Child APOs" + "\\" + guid, 0, w)
        with fx, child:
            orig = {}
            for idx in (1, 2, 5, 6, 7):
                v = _q(fx, PK_FX % idx)
                orig[idx] = v if isinstance(v, str) and v else "!VALUE"
                winreg.SetValueEx(child, PK_FX % idx, 0, winreg.REG_SZ, orig[idx])
            winreg.SetValueEx(child, "PreMixChild", 0, winreg.REG_SZ, "" if orig[5] == "!VALUE" else orig[5])
            winreg.SetValueEx(child, "PostMixChild", 0, winreg.REG_SZ, "")
            winreg.SetValueEx(child, "AllowSilentBufferModification", 0, winreg.REG_SZ, "false")
            winreg.SetValueEx(child, "Version", 0, winreg.REG_SZ, "2")
            winreg.SetValueEx(fx, PK_FX % 5, 0, winreg.REG_SZ, EAPO_CLSID)
            if _q(fx, PK_SFX_MODES) is None:
                winreg.SetValueEx(fx, PK_SFX_MODES, 0, winreg.REG_MULTI_SZ, [MODE_DEFAULT])
        changed += 1
        _remember_registered(guid)
    return changed


OUR_KEY = r"SOFTWARE\HushMic"


def _adopt_old_key():
    """A key of ours from an older version (it has the value InstalledEAPO or Registered and another name):
    copy its values to OUR_KEY and delete it, so uninstalling still restores the microphone."""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, "SOFTWARE", 0, winreg.KEY_READ | KEY64) as soft:
            n = winreg.QueryInfoKey(soft)[0]
            names = [winreg.EnumKey(soft, i) for i in range(n)]
    except OSError:
        return
    own = OUR_KEY.split("\\")[-1].lower()
    for name in names:
        if name.lower() == own:
            continue
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\" + name, 0, winreg.KEY_READ | KEY64) as k:
                vals = {n2: (v, t) for n2, v, t in _enum_values(k)}
        except OSError:
            continue
        if not _looks_like_ours(vals):
            continue
        try:
            with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, OUR_KEY, 0, winreg.KEY_SET_VALUE | KEY64) as dst:
                for n2, (v, t) in vals.items():
                    winreg.SetValueEx(dst, n2, 0, t, v)
            winreg.DeleteKeyEx(winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\" + name, KEY64, 0)
        except OSError:
            pass
        return


def _looks_like_ours(vals):
    """Only our own two values, and nothing else (so another program's key is never touched)."""
    if not vals or not set(vals) <= {"Registered", "InstalledEAPO"}:
        return False
    reg = vals.get("Registered")
    if reg is not None and not (isinstance(reg[0], list) and all(str(g).startswith("{") for g in reg[0])):
        return False
    inst = vals.get("InstalledEAPO")
    return inst is None or inst[0] in (0, 1)


def _enum_values(k):
    i = 0
    while True:
        try:
            yield winreg.EnumValue(k, i)
        except OSError:
            return
        i += 1


def _our_values():
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, OUR_KEY, 0, winreg.KEY_READ | KEY64))
    except OSError:
        _adopt_old_key()
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, OUR_KEY, 0, winreg.KEY_READ | KEY64) as k:
            return list(_q(k, "Registered") or []), _q(k, "InstalledEAPO") == 1
    except OSError:
        return [], False


def _remember_registered(guid):
    reg, _ = _our_values()
    if guid not in reg:
        reg.append(guid)
    with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, OUR_KEY, 0, winreg.KEY_SET_VALUE | KEY64) as k:
        winreg.SetValueEx(k, "Registered", 0, winreg.REG_MULTI_SZ, reg)


def unregister_ours():
    """(admin) Take Equalizer APO off the inputs that HushMic attached it to, restoring the original effects."""
    reg, _ = _our_values()
    w = winreg.KEY_READ | winreg.KEY_SET_VALUE | KEY64
    for guid in reg:
        child_path = r"SOFTWARE\EqualizerAPO\Child APOs" + "\\" + guid
        try:
            fx = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, MMDEV + "\\" + guid + r"\FxProperties", 0, w)
            child = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, child_path, 0, winreg.KEY_READ | KEY64)
        except OSError:
            continue
        with fx, child:
            for idx in (1, 2, 5, 6, 7):
                v = _q(child, PK_FX % idx)
                if v is None:
                    continue
                if v == "!VALUE":
                    try:
                        winreg.DeleteValue(fx, PK_FX % idx)
                    except OSError:
                        pass
                else:
                    winreg.SetValueEx(fx, PK_FX % idx, 0, winreg.REG_SZ, v)
        try:
            winreg.DeleteKeyEx(winreg.HKEY_LOCAL_MACHINE, child_path, KEY64, 0)
        except OSError:
            pass
    if reg:
        restart_audio()


def install_eapo(setup_path):
    """(admin) Install Equalizer APO silently. Its installer opens Device Selector even with /S, so we close
    that window and attach to the microphone ourselves (register)."""
    p = subprocess.Popen([setup_path, "/S"])
    end = None
    while True:
        subprocess.run(["taskkill", "/f", "/im", "DeviceSelector.exe"], capture_output=True, creationflags=0x08000000)
        if p.poll() is not None:
            end = end or time.time()
            if time.time() - end > 8:
                break
        time.sleep(0.5)
    ok = eapo_config_dir() is not None
    if ok:
        with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, OUR_KEY, 0, winreg.KEY_SET_VALUE | KEY64) as k:
            winreg.SetValueEx(k, "InstalledEAPO", 0, winreg.REG_DWORD, 1)
    return ok


def unload():
    """Stop Equalizer APO from using our plugins (so the installer can replace them)."""
    cfg = eapo_config_dir()
    if cfg:
        ensure_main_config(cfg, False)


def uninstall():
    """(admin, used by the uninstaller) Put the computer back the way it was before HushMic."""
    cleanup()
    reg, installed_eapo = _our_values()
    if installed_eapo:
        un = os.path.join(r"C:\Program Files\EqualizerAPO", "Uninstall.exe")
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\EqualizerAPO", 0, winreg.KEY_READ | KEY64) as k:
                un = os.path.join(_q(k, "InstallPath") or r"C:\Program Files\EqualizerAPO", "Uninstall.exe")
        except OSError:
            pass
        if os.path.exists(un):
            subprocess.run([un, "/S"], timeout=300)
    else:
        unregister_ours()
    try:
        winreg.DeleteKeyEx(winreg.HKEY_LOCAL_MACHINE, OUR_KEY, KEY64, 0)
    except OSError:
        pass


def restart_audio():
    subprocess.run(["powershell", "-NoProfile", "-Command", "Restart-Service -Name Audiosrv -Force"],
                   creationflags=0x08000000, timeout=60)


# ---------------------------------------------------------------- Windows helpers

def self_command():
    """(file, extra args) to start this program again."""
    if FROZEN:
        return sys.executable, ""
    return sys.executable.replace("python.exe", "pythonw.exe"), f'"{os.path.abspath(__file__)}" '


class SHELLEXECUTEINFOW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG), ("hwnd", wintypes.HWND),
                ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                ("dwHotKey", wintypes.DWORD), ("hIconOrMonitor", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]


def run_elevated(args, wait=True):
    """Run this program as admin with args (Windows shows the yes/no prompt). Returns exit code or None."""
    exe, pre = self_command()
    info = SHELLEXECUTEINFOW(cbSize=ctypes.sizeof(SHELLEXECUTEINFOW), fMask=0x40, lpVerb="runas",
                             lpFile=exe, lpParameters=pre + args, nShow=0)
    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(info)):
        return None
    if not wait:
        return 0
    ctypes.windll.kernel32.WaitForSingleObject(info.hProcess, 120000)
    code = wintypes.DWORD()
    ctypes.windll.kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(info.hProcess)
    return code.value


def _our_run_names(k):
    """Names of the start-with-Windows entries that start a program from our folder (also an older name)."""
    here = os.path.normcase(APP_DIR)
    out = []
    for name, val, _t in _enum_values(k):
        if name == APP_NAME or (isinstance(val, str) and here in os.path.normcase(val)):
            out.append(name)
    return out


def _run_disabled(name):
    """True if the user switched this Run entry off in Task Manager's startup list."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_APPROVED) as k:
            data, _t = winreg.QueryValueEx(k, name)
        return bool(data) and data[0] % 2 == 1   # 2 = on, 3 = off
    except (OSError, TypeError, IndexError):
        return False


def _task_text():
    try:
        with open(TASK_FILE, "rb") as f:
            raw = f.read()
    except OSError:
        return None
    for enc in ("utf-16", "utf-8"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return ""


def _schtasks(*args):
    try:
        return subprocess.run(["schtasks", *args], capture_output=True, creationflags=0x08000000,
                              timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _make_task(exe, args):
    """Logon task for this user only (no admin needed when the trigger names the user).
    No time limit (the default stops it after 3 days) and it also starts on battery."""
    from xml.sax.saxutils import escape
    user = escape(f'{os.environ.get("USERDOMAIN", "")}\\{os.environ.get("USERNAME", "")}'.lstrip("\\"))
    xml = f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>{APP_NAME}</Description></RegistrationInfo>
  <Triggers><LogonTrigger><Enabled>true</Enabled><UserId>{user}</UserId></LogonTrigger></Triggers>
  <Principals><Principal id="Author"><UserId>{user}</UserId><LogonType>InteractiveToken</LogonType>
    <RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>4</Priority>
  </Settings>
  <Actions Context="Author"><Exec><Command>{escape(exe)}</Command><Arguments>{escape(args)}</Arguments></Exec></Actions>
</Task>
"""
    path = os.path.join(tempfile.gettempdir(), f"{APP_NAME}-task.xml")
    try:
        with open(path, "w", encoding="utf-16") as f:
            f.write(xml)
        return _schtasks("/create", "/tn", TASK_NAME, "/xml", path, "/f")
    except OSError:
        return False
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def get_autostart():
    if os.path.exists(TASK_FILE):
        return True
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return any(not _run_disabled(n) for n in _our_run_names(k))
    except OSError:
        return False


def set_autostart(on):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        for name in _our_run_names(k):
            if name != APP_NAME:   # an entry of an older name (it points to an old .exe)
                try:
                    winreg.DeleteValue(k, name)
                except OSError:
                    pass
        if on:
            exe, pre = self_command()
            text = _task_text()
            if (text and os.path.normcase(exe) in os.path.normcase(text)) or _make_task(exe, pre + "--tray"):
                try:
                    winreg.DeleteValue(k, APP_NAME)   # the task starts it; a Run entry too would start it twice
                except OSError:
                    pass
            else:   # no task on this PC (blocked?): the plain Run entry still works, a few seconds later
                winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, f'"{exe}" {pre}--tray')
        else:
            try:
                winreg.DeleteValue(k, APP_NAME)
            except OSError:
                pass
            if os.path.exists(TASK_FILE):
                _schtasks("/delete", "/tn", TASK_NAME, "/f")


# ---------------------------------------------------------------- updates

def parse_ver(v):
    """'1.0.2' -> (1, 0, 2). Only the leading numbers count, so '1.0.2-rc1' is read as 1.0.2."""
    m = re.match(r"\s*[vV]?(\d+(?:\.\d+)*)", v or "")
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


RELEASE_PREFIX = f"https://github.com/{REPO}/releases/download/"


def check_update():
    """Returns dict(version, notes, url, sha256) if a newer release exists on GitHub, else None.
    url is None when the release has no installer (.exe) that we can verify."""
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                                 headers={"User-Agent": "HushMic-updater",
                                          "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        data = json.load(r)
    ver = data.get("tag_name", "").lstrip("vV")
    if not ver or parse_ver(ver) <= parse_ver(VERSION):
        return None
    url = sha = None
    for a in data.get("assets", []):
        link = a.get("browser_download_url") or ""
        digest = a.get("digest") or ""   # GitHub fills this in by itself: "sha256:<hex>"
        if a.get("name", "").lower().endswith(".exe") and link.startswith(RELEASE_PREFIX) \
                and re.fullmatch(r"sha256:[0-9a-fA-F]{64}", digest):
            url, sha = link, digest[7:].lower()
            break
    return dict(version=ver, notes=data.get("body") or "", url=url, sha256=sha)


def download_and_install(url, sha256):
    """Downloads the installer, checks it against the SHA-256 that GitHub reports for the release file,
    and only then runs it. A missing or wrong hash stops everything."""
    if not url or not sha256 or not url.startswith(RELEASE_PREFIX):
        raise ValueError("this release has no verifiable installer")
    d = os.path.join(tempfile.gettempdir(), "HushMic-update")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, "HushMic-Setup.exe")
    req = urllib.request.Request(url, headers={"User-Agent": "HushMic-updater"})
    h = hashlib.sha256()
    with urllib.request.urlopen(req, timeout=120) as r, open(path, "wb") as f:
        while True:
            b = r.read(1 << 16)
            if not b:
                break
            h.update(b)
            f.write(b)
    if h.hexdigest() != sha256.lower():
        try:
            os.remove(path)
        except OSError:
            pass
        raise ValueError("the downloaded file does not match its checksum")
    os.startfile(path, arguments="/SILENT /SUPPRESSMSGBOXES /NORESTART")   # the installer restarts the app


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


# ---------------------------------------------------------------- the app

def taskbar_is_light():
    """True when Windows' taskbar uses the light theme (the icon colors are picked to fit)."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "SystemUsesLightTheme")[0] == 1
    except OSError:
        return False


# colors of the icon next to the clock: (microphone, badge, slash) for a dark / light taskbar
TRAY_COLORS = {
    "ok":     {False: ("#3DBA5E", "#23863F", None), True: ("#2E9E4A", "#1D7436", None)},
    "paused": {False: ("#8A8A8A", "#6B6B6B", "#D0D0D0"), True: ("#7A7A7A", "#6B6B6B", "#444444")},
    "bad":    {False: ("#FF6B5E", "#E5322D", None), True: ("#E5322D", "#C42620", None)},
}


def tray_image(state, light):
    """The icon next to the clock, drawn without a background: a microphone plus a small badge.
    state: 'ok' (green + check), 'paused' (grey, slashed + pause), 'bad' (red + exclamation)."""
    from PIL import Image, ImageDraw
    N = 512
    k = N / 70.0                       # design units (72-grid, cropped to x 4..74, y 3..73) -> pixels

    def p(x, y):
        return ((x - 4) * k, (y - 3) * k)

    def line(d, a, b, w, fill):
        (x1, y1), (x2, y2) = p(*a), p(*b)
        d.line((x1, y1, x2, y2), fill=fill, width=int(w * k))
        r = w * k / 2
        for x, y in ((x1, y1), (x2, y2)):
            d.ellipse((x - r, y - r, x + r, y + r), fill=fill)

    def disc(d, c, r, fill):
        x, y = p(*c)
        d.ellipse((x - r * k, y - r * k, x + r * k, y + r * k), fill=fill)

    mic, badge, slash = TRAY_COLORS[state][bool(light)]
    img = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    x1, y1 = p(28, 6)
    x2, y2 = p(44, 36)
    d.rounded_rectangle((x1, y1, x2, y2), radius=8 * k, fill=mic)
    cx, cy = p(36, 28)
    r = 18.5 * k
    d.arc((cx - r, cy - r, cx + r, cy + r), 0, 180, fill=mic, width=int(5 * k))
    disc(d, (20, 28), 2.5, mic)
    disc(d, (52, 28), 2.5, mic)
    line(d, (36, 44), (36, 54), 5, mic)
    line(d, (26, 54), (46, 54), 5, mic)
    if slash:   # a see-through gap around the slash, then the slash itself
        cut = Image.new("L", (N, N), 0)
        line(ImageDraw.Draw(cut), (10, 6), (54, 54), 11, 255)
        img.paste((0, 0, 0, 0), mask=cut)
        d = ImageDraw.Draw(img)
        line(d, (10, 6), (54, 54), 5, slash)
    cut = Image.new("L", (N, N), 0)     # see-through ring around the badge
    disc(ImageDraw.Draw(cut), (57, 57), 17.5, 255)
    img.paste((0, 0, 0, 0), mask=cut)
    d = ImageDraw.Draw(img)
    disc(d, (57, 57), 14.5, badge)
    white = "#FFFFFF"
    if state == "ok":
        line(d, (50, 57), (55, 62), 4, white)
        line(d, (55, 62), (64, 52), 4, white)
    elif state == "paused":
        line(d, (53, 51), (53, 63), 4, white)
        line(d, (61, 51), (61, 63), 4, white)
    else:
        line(d, (57, 50), (57, 59), 4, white)
        disc(d, (57, 65), 2.2, white)
    return img.resize((64, 64), Image.LANCZOS)


def run_app(start_hidden):
    import tkinter as tk
    from tkinter import ttk, messagebox
    import numpy as np
    import sounddevice as sd

    # single instance: if already running, ask it to show its window
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        srv.bind(("127.0.0.1", SINGLE_PORT))
        srv.listen(2)
    except OSError:
        try:
            with socket.create_connection(("127.0.0.1", SINGLE_PORT), timeout=3) as c:
                c.sendall(b"show")
        except OSError:
            pass
        return
    ctypes.windll.kernel32.CreateMutexW(None, False, MUTEX_NAME)
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("HushMic.app")
    except Exception:  # noqa: BLE001
        pass

    s = load_settings()
    first_run = not os.path.exists(SETTINGS_FILE)
    events = queue.Queue()          # work coming from other threads, handled in the window's thread
    st = dict(frm=None, visible=False, stream=None, peak=0.0, mic=None, tray=None, hidden_note=False,
              status="", fix_btn=None, testing=False)

    def listen():
        while True:
            try:
                c, _ = srv.accept()
                with c:
                    if c.recv(16) == b"show":
                        events.put(("show",))
            except OSError:
                return
    threading.Thread(target=listen, daemon=True).start()

    root = tk.Tk()
    try:
        root.iconbitmap(default=os.path.join(RES_DIR, "icon.ico"))
    except tk.TclError:
        pass
    root.resizable(False, False)
    root.option_add("*Font", ("Segoe UI", 11))
    P = dict(PALETTES["light"])
    style = ttk.Style(root)

    imgs = {}
    try:
        from PIL import Image, ImageDraw, ImageTk
    except Exception:  # noqa: BLE001
        Image = None

    def rr_image(w, h, r, fill, outline=None, under=None, knob=None):
        """A smooth rounded rectangle (drawn 4x bigger, then scaled down). None without PIL."""
        if Image is None or w < 2 or h < 2:
            return None
        k = 4
        im = Image.new("RGBA", (w * k, h * k), (0, 0, 0, 0))   # see-through corners
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, w * k - 1, h * k - 1), r * k, fill=fill, outline=outline,
                            width=k if outline else 0)
        if knob is not None:   # (x0, y0, size): white circle of the switch
            x, y, n = knob
            d.ellipse((x * k, y * k, (x + n) * k, (y + n) * k), fill="#ffffff")
        return ImageTk.PhotoImage(im.resize((w, h), Image.LANCZOS))

    # ---- donate button picture (drawn 4x bigger, then scaled down)
    def donate_img():
        """Small yellow "Buy me a coffee" button with a cup."""
        from PIL import ImageFont
        k = 4
        ink, yellow = "#000000", "#FFDD00"
        h, icon = 30, 20
        ft = None
        for f in ("comicbd.ttf", "segoeuib.ttf"):
            try:
                ft = ImageFont.truetype(f, 13 * k)
                break
            except Exception:  # noqa: BLE001
                pass
        if ft is None:
            ft = ImageFont.load_default()
        text = "Buy me a coffee"
        w = icon + int(ft.getlength(text) / k) + 30
        im = Image.new("RGBA", (w * k, h * k), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, w * k - 1, h * k - 1), 8 * k, fill=yellow)
        u, ox, oy = icon * k / 24.0, 12 * k, (h - icon) * k / 2
        wd = max(2, int(1.7 * u))
        d.rounded_rectangle((ox + 5 * u, oy + 9 * u, ox + 17 * u, oy + 19.5 * u), 4 * u, fill="#ffffff", outline=ink, width=wd)
        d.arc((ox + 13 * u, oy + 10 * u, ox + 20.5 * u, oy + 16.5 * u), -90, 90, fill=ink, width=wd)
        for sx in (8, 12):
            d.line((ox + sx * u, oy + 3 * u, ox + (sx + 1) * u, oy + 5.5 * u), fill=ink, width=wd)
        d.line((ox + 3.5 * u, oy + 21.5 * u, ox + 18.5 * u, oy + 21.5 * u), fill=ink, width=wd)
        d.text(((12 + icon + 8) * k, h * k / 2), text, font=ft, fill=ink, anchor="lm")
        return ImageTk.PhotoImage(im.resize((w, h), Image.LANCZOS))

    def rr_draw(cv, x0, y0, x1, y1, r, fill, outline=None, tag="bg"):
        """Draw a rounded rectangle on a canvas (picture if possible, else a polygon)."""
        img = rr_image(x1 - x0, y1 - y0, r, fill, outline, under=cv["bg"])
        if img is not None:
            cv.__dict__.setdefault("_imgs", []).append(img)
            cv.create_image(x0, y0, image=img, anchor="nw", tags=tag)
            return
        pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
               x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
        cv.create_polygon(pts, smooth=True, fill=fill, outline=outline or fill, tags=tag)

    def color_ref(hexc):
        r, g, b = int(hexc[1:3], 16), int(hexc[3:5], 16), int(hexc[5:7], 16)
        return ctypes.c_int(r | (g << 8) | (b << 16))

    def paint_frame(win):
        """Window frame (title bar) in the same colors as the window: dark in dark mode."""
        try:
            win.update_idletasks()
            hwnd = int(win.wm_frame(), 16)
            dwm = ctypes.windll.dwmapi
            dark = ctypes.c_int(1 if s["theme"] == "dark" else 0)
            for attr in (20, 19):   # immersive dark mode (19 = older Windows 10)
                if dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(dark), 4) == 0:
                    break
            dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(color_ref(P["bg"])), 4)   # caption color
            dwm.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(color_ref(P["fg"])), 4)   # caption text
            dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(color_ref(P["border"])), 4)  # border
            ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0027)   # redraw the frame
        except Exception:  # noqa: BLE001
            pass

    def round_corners(win):
        try:
            win.update_idletasks()
            hwnd = int(win.wm_frame(), 16)
            dwm = ctypes.windll.dwmapi
            dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(ctypes.c_int(3)), 4)          # small round corners
            dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(color_ref(P["border"])), 4)  # thin border color
        except Exception:  # noqa: BLE001
            pass

    def apply_theme():
        P.update(PALETTES[s["theme"]])
        style.theme_use("clam")
        style.configure(".", background=P["bg"], foreground=P["fg"], fieldbackground=P["field"],
                        bordercolor=P["border"], lightcolor=P["btn"], darkcolor=P["btn"],
                        troughcolor=P["field"], focuscolor=P["bg"])
        style.configure("TButton", background=P["btn"], foreground=P["fg"], padding=(10, 4))
        style.map("TButton", background=[("active", P["sel"]), ("disabled", P["bg"])],
                  foreground=[("disabled", P["faint"])])
        root.configure(bg=P["bg"])
        paint_frame(root)
        for w in root.winfo_children():
            if isinstance(w, tk.Toplevel) and w.winfo_exists():
                paint_frame(w)
    apply_theme()

    def tk_bg():
        return P["bg"]
    small = ("Segoe UI", 9)
    bold = ("Segoe UI", 11, "bold")
    status = tk.StringVar(value="")
    micvar = tk.StringVar(value="")

    def t():
        return TEXTS[s["lang"]]

    def notify(msg):
        if st["tray"] is not None:
            try:
                st["tray"].notify(msg, APP_NAME)
            except Exception:  # noqa: BLE001
                pass

    def set_status(msg, error=False):
        status.set(msg)
        lbl = st.get("status_lbl")
        if lbl is not None and lbl.winfo_exists():
            lbl.config(fg=P["err"] if error else P["ok"])

    def apply_now():
        try:
            write_filters(s)
            save_settings(s)
            set_status("")
        except OSError:
            set_status(t()["save_err"], error=True)
        show_state()
        update_tray()
        if st["tray"] is not None:
            st["tray"].update_menu()

    def tray_state():
        """'paused' when the user switched blocking off, 'bad' when it is on but the microphone setup is broken."""
        if not s["enabled"]:
            return "paused"
        if st["mic"] not in (None, "ok"):
            return "bad"
        return "ok"

    def update_tray():
        """Icon next to the clock: color and badge + hover text follow the real state. Only redraws on a change."""
        tray = st.get("tray")
        if tray is None:
            return
        key = (tray_state(), taskbar_is_light(), s["lang"])
        if key == st.get("tray_key"):
            return
        st["tray_key"] = key
        try:
            tray.icon = tray_image(key[0], key[1])
            tray.title = t()["tray_" + {"ok": "ok", "paused": "paused", "bad": "bad"}[key[0]]]
        except Exception:  # noqa: BLE001
            pass

    def show_state():
        """The line under the main switch: green when on, red when off."""
        lbl = st.get("state_lbl")
        if lbl is None or not lbl.winfo_exists():
            return
        if s["enabled"]:
            lvl = t()["custom_level"] if s["engine"] == "deepfilter" else t()["levels"][s["level"]][0]
            lbl.config(text="\u25CF " + t()["on"].format(level=lvl).rstrip(" \u2713"),
                       fg=P["on_fg"])
        else:
            lbl.config(text="\u25CF " + t()["off"], fg=P["off_fg"])
        sw = st.get("main_sw")
        if sw is not None and sw.winfo_exists():
            sw.set(s["enabled"])
        for cv in [st.get("seg")] + st.get("redraws", []):   # strips and sliders turn grey when blocking is off
            if cv is not None and cv.winfo_exists():
                cv.redraw()

    # ---- level meter (only while the window is visible)
    def meter_start():
        if st["stream"] is not None or st["testing"]:
            return
        try:
            dev = find_mic(sd)
            if dev is None:
                return

            def cb(indata, frames, ti, stt):
                p = float(np.max(np.abs(indata))) if frames else 0.0
                st["peak"] = max(p, st["peak"])
            st["stream"] = sd.InputStream(device=dev, channels=1, samplerate=48000, blocksize=1024, callback=cb)
            st["stream"].start()
        except Exception:  # noqa: BLE001
            st["stream"] = None

    def meter_stop():
        if st["stream"] is not None:
            try:
                st["stream"].stop()
                st["stream"].close()
            except Exception:  # noqa: BLE001
                pass
            st["stream"] = None

    def meter_tick():
        cv = st.get("meter")
        if cv is not None and cv.winfo_exists():
            p = st["peak"]
            st["peak"] = p * 0.6
            db = 20 * np.log10(p + 1e-9)
            frac = min(max((db + 60) / 60, 0), 1)
            w = int(cv.winfo_width() * frac)
            color = P["ok"] if db < -12 else ("#d90" if db < -3 else P["err"])
            if s["lang"] in RTL_LANGS:
                cv.coords("bar", cv.winfo_width() - w, 0, cv.winfo_width(), 8)
            else:
                cv.coords("bar", 0, 0, w, 8)
            cv.itemconfig("bar", fill=color)
        root.after(60, meter_tick)

    # ---- microphone state (every 3 s)
    def refresh_mic(rebuild=False):
        """Read which microphone HushMic works on and its state. When the microphone changed (another
        one chosen, or Windows' main microphone changed in automatic mode) point the filters at it."""
        old_state, old_ep = st["mic"], st.get("ep")
        new, ep = mic_status(s)
        if s.get("mic") and ep and ep["guid"].lower() != s["mic"].lower():
            s["mic"] = ep["guid"]   # Windows gave the chosen microphone a new entry: remember the new one
            save_settings(s)
        moved = (old_ep or {}).get("guid") != (ep or {}).get("guid")
        st["mic"], st["ep"] = new, ep
        if old_state is not None and new != old_state and not moved:
            if new == "missing":
                notify(t()["n_gone"])
                meter_stop()
            elif old_state == "missing":
                notify(t()["n_back"])
                if st["visible"]:
                    root.after(1500, meter_start)
        if old_state is not None and (new == "fx") != (old_state == "fx"):
            rebuild = True   # the button under the microphone changes ("open sound settings" for this one)
        if moved or rebuild:
            meter_stop()
            apply_now()
            if st["frm"] is not None:
                build()
            if st["visible"]:
                root.after(500, meter_start)
        show_mic()
        update_tray()

    def mic_tick():
        if not st.get("fixing"):
            refresh_mic()
        root.after(3000, mic_tick)

    def show_mic():
        m, ep = st["mic"], st.get("ep")
        name = ep["name"] if ep else ""
        top = {"missing": t()["mic_missing"].format(name=name) if ep else t()["mic_none"],
               "no_eapo": t()["no_eapo"]}.get(m, "")
        fixing = st.get("fixing")
        need_fix = m in ("unreg", "rate", "fx") or fixing
        rate_text = t()["rate_manual"] if st.get("manual") else t()["rate_warn"]
        fx_text = t()["fx_pick"] if (ep or {}).get("pick") else t()["fx_on"]
        why = t()["fixing"] if fixing else {"unreg": t()["mic_unreg"], "fx": fx_text,
                                            "rate": rate_text.format(r=(ep or {}).get("rate") or "?")}.get(m, "")
        he = s["lang"] in RTL_LANGS
        micvar.set(he_lines(top, small, CARD_W - 20) if he and top else top)
        lbl, anchor = st.get("mic_lbl"), st.get("mic_anchor")
        if lbl is not None and lbl.winfo_exists():
            if top:
                lbl.pack(anchor=st["side"], pady=(0, 6), before=anchor)
            else:
                lbl.pack_forget()
        box, fl, b = st.get("fix_box"), st.get("fix_lbl"), st.get("fix_btn")
        if box is not None and box.winfo_exists():
            if need_fix:
                fl.config(text=he_lines(why, small, TEXT_W) if he else why,
                          wraplength=0 if he else TEXT_W, justify="right" if he else "left")
                b.set_enabled(not fixing)
                box.pack(fill="x")
            else:
                box.pack_forget()

    def fix_mic():
        ep = st.get("ep")
        if ep is None:
            return
        if st["mic"] == "fx":   # only the user can change it: open this microphone's page in Windows' settings
            try:
                os.startfile("ms-settings:sound-properties?endpointId={0.0.1.00000000}." + ep["guid"])
            except OSError:
                subprocess.Popen(["control", "mmsys.cpl,,1"], creationflags=0x08000000)
            return
        if st.get("manual") and st["mic"] == "rate":   # our fix did not work on this PC: Windows' own settings
            subprocess.Popen(["control", "mmsys.cpl,,1"], creationflags=0x08000000)
            return
        st["fixing"] = True
        show_mic()

        def work():
            code = run_elevated(f"--fix {ep['guid']}")
            events.put(("fixed", code))
        threading.Thread(target=work, daemon=True).start()

    # ---- updates
    def update_check(manual):
        def work():
            try:
                events.put(("update", check_update(), manual, None))
            except Exception as e:  # noqa: BLE001
                events.put(("update", None, manual, e))
        threading.Thread(target=work, daemon=True).start()

    def on_update(info, manual, err):
        if err is not None:
            if manual:
                messagebox.showinfo(APP_NAME, t()["upd_fail"].format(e=err))
            return
        if info is None:
            if manual:
                messagebox.showinfo(APP_NAME, t()["upd_none"])
            return
        if not manual and s.get("skip_version") == info["version"]:
            return
        if not st["visible"]:
            notify(t()["n_update"].format(v=info["version"]))
            show()
        dlg = tk.Toplevel(root)
        dlg.title(t()["upd_title"])
        dlg.resizable(False, False)
        dlg.transient(root)
        dlg.configure(bg=tk_bg())
        paint_frame(dlg)
        side = "e" if s["lang"] in RTL_LANGS else "w"
        f = ttk.Frame(dlg, padding=16)
        f.pack(fill="both")
        ttk.Label(f, text=t()["upd_text"].format(v=info["version"], cur=VERSION), font=bold).pack(anchor=side)
        if info["notes"]:
            ttk.Label(f, text=info["notes"][:1500], font=small, wraplength=420,
                      justify="right" if s["lang"] in RTL_LANGS else "left").pack(anchor=side, pady=(8, 0))
        msg = tk.StringVar(value="")
        ttk.Label(f, textvariable=msg, foreground=P["ok"]).pack(anchor=side, pady=(8, 0))
        row = ttk.Frame(f)
        row.pack(anchor=side, pady=(10, 0))

        def go():
            msg.set(t()["upd_dl"])
            for w in row.winfo_children():
                w.config(state="disabled")

            def work():
                try:
                    download_and_install(info["url"], info["sha256"])
                    events.put(("quit",))
                except Exception as e:  # noqa: BLE001
                    events.put(("msg", msg, t()["upd_fail"].format(e=e)))
            threading.Thread(target=work, daemon=True).start()

        def later():
            s["skip_version"] = info["version"]
            save_settings(s)
            dlg.destroy()
        ttk.Button(row, text=t()["upd_now"], command=go).pack(side="right" if s["lang"] in RTL_LANGS else "left")
        ttk.Button(row, text=t()["later"], command=later).pack(side="right" if s["lang"] in RTL_LANGS else "left",
                                                               padx=8)

    def daily_update():
        update_check(False)
        root.after(24 * 3600 * 1000, daily_update)

    # ---- tips
    RLE, PDF = "\u202b", "\u202c"

    def he_lines(text, font, width):
        """Tk shows a line that mixes Hebrew and English in a jumbled order. So Hebrew text is wrapped
        here by hand, and every line is put inside a right-to-left mark (RLE ... PDF)."""
        out = []
        for para in text.split("\n"):
            cur = ""
            for w in para.split(" "):
                test = (cur + " " + w).strip()
                if cur and int(root.tk.call("font", "measure", font, test)) > width:
                    out.append(cur)
                    cur = w
                else:
                    cur = test
            out.append(cur)
        return "\n".join(RLE + ln + PDF for ln in out)

    def text_label(parent, text, font, width, **kw):
        """A label whose text wraps at width; Hebrew is laid out right to left correctly."""
        if s["lang"] in RTL_LANGS:
            return tk.Label(parent, text=he_lines(text, font, width), font=font, justify="right", **kw)
        return tk.Label(parent, text=text, font=font, wraplength=width, justify="left", **kw)

    def show_tips():
        dlg = tk.Toplevel(root)
        dlg.title(t()["tips_title"])
        dlg.resizable(False, False)
        dlg.transient(root)
        dlg.configure(bg=tk_bg())
        paint_frame(dlg)
        rtl = s["lang"] in RTL_LANGS
        f = tk.Frame(dlg, bg=P["bg"], padx=16, pady=16)
        f.pack(fill="both")
        a = "e" if rtl else "w"
        for tip in t()["tips_text"]:
            text_label(f, "• " + tip, body, 460, bg=P["bg"], fg=P["fg"]).pack(anchor=a, pady=3)
        tk.Frame(f, bg=P["border"], height=1).pack(fill="x", pady=8)
        text_label(f, t()["credits"], small, 460, bg=P["bg"], fg=P["muted"]).pack(anchor=a)
        tk.Label(f, text=f"github.com/{REPO}", font=small, bg=P["bg"], fg=P["link"]).pack(anchor=a)

    # ---- window
    body = ("Segoe UI", 10)
    title_font = ("Segoe UI", 14, "bold")

    CARD_W = 424        # width of the boxes; text inside wraps at TEXT_W
    TEXT_W = CARD_W - 40

    def card(parent, pady=(0, 6)):
        """A white box with rounded corners. Returns the frame to put things in."""
        cv = tk.Canvas(parent, width=CARD_W, bg=P["bg"], highlightthickness=0, bd=0)
        cv.pack(fill="x", pady=pady)
        inner = tk.Frame(cv, bg=P["card"], padx=8, pady=3)
        win = cv.create_window(6, 6, window=inner, anchor="nw")   # inset, so the round corners show

        def redraw(_e=None):
            w, h = cv.winfo_width(), inner.winfo_reqheight() + 12
            if w < 14:
                return
            cv.itemconfig(win, width=w - 12)
            cv.config(height=h)
            cv.delete("bg")
            cv.__dict__["_imgs"] = []
            rr_draw(cv, 0, 0, w - 1, h, 12, P["card"], P["border"])
            cv.tag_lower("bg")
        cv.bind("<Configure>", redraw)
        inner.bind("<Configure>", redraw)
        return inner

    def switch(parent, value, command, label):
        """On/off switch: green when on, grey when off. Click, Space or Enter flips it."""
        W, H = 44, 24
        cv = tk.Canvas(parent, width=W, height=H, bg=parent["bg"], highlightthickness=1,
                       highlightbackground=parent["bg"], highlightcolor=P["accent"], bd=0,
                       cursor="hand2", takefocus=1)
        state = {"on": value}

        def draw():
            cv.delete("all")
            on = state["on"]
            fill = P["on"] if on else P["off"]
            # on: knob toward the reading end (right in English, left in Hebrew)
            right = on != (s["lang"] in RTL_LANGS)
            kx = W - H + 3 if right else 3
            o = 1   # the canvas's 1px focus ring sits on top of coordinates 0..1
            img = rr_image(W, H, H // 2, fill, knob=(kx, 3, H - 6))
            if img is not None:
                cv._img = img
                cv.create_image(o, o, image=img, anchor="nw")
            else:
                rr_draw(cv, o, o, W + o, H + o, H // 2, fill)
                cv.create_oval(kx + o, 3 + o, kx + o + H - 6, H - 3 + o, fill="#ffffff", outline="#ffffff")

        def flip(_e=None):
            state["on"] = not state["on"]
            draw()
            command(state["on"])
        cv.bind("<Button-1>", flip)
        cv.bind("<space>", flip)
        cv.bind("<Return>", flip)
        cv.set = lambda v: (state.update(on=v), draw())
        draw()
        return cv

    def setting_row(parent, text, hint, value, command, divider=False, recommended=False):
        row = tk.Frame(parent, bg=P["card"])
        row.pack(fill="x")
        if divider:
            tk.Frame(row, bg=P["border"], height=1).pack(fill="x", pady=(0, 10))
        rtl = s["lang"] in RTL_LANGS
        sw = switch(row, value, command, text)
        sw.pack(side="left" if rtl else "right", padx=(0, 10) if rtl else (10, 0))
        txt = tk.Frame(row, bg=P["card"])
        txt.pack(side="right" if rtl else "left", fill="x", expand=True)
        a = "e" if rtl else "w"
        just = "right" if rtl else "left"
        head = tk.Frame(txt, bg=P["card"])
        head.pack(anchor=a)
        tk.Label(head, text=text, font=body, bg=P["card"], fg=P["fg"], wraplength=TEXT_W - 140,
                 justify=just).pack(side="right" if rtl else "left")
        if recommended:   # small grey "(recommended)" right after the name
            tk.Label(head, text="(" + t()["rec_tag"] + ")", font=small, bg=P["card"], fg=P["muted"]).pack(
                side="right" if rtl else "left", padx=(0, 6) if rtl else (6, 0))
        sub = None
        if hint is not None:
            sub = tk.Label(txt, text=hint, font=small, bg=P["card"], fg=P["muted"], wraplength=TEXT_W - 60, justify=just)
            sub.pack(anchor=a)
        return sw, sub

    def segments(parent, keys, choose, field="level", label=None, recommend=DEFAULT_LEVEL):
        """Buttons in one strip (e.g. low / high). The chosen one is light blue."""
        label = label or (lambda key: t()["levels"][key][0])
        H = 52
        cv = tk.Canvas(parent, width=TEXT_W, height=H, bg=P["card"], highlightthickness=0, bd=0, cursor="hand2")
        rtl = s["lang"] in RTL_LANGS

        def order():
            return list(reversed(keys)) if rtl else list(keys)

        def draw(_e=None):
            w = cv.winfo_width()
            if w < 10:
                return
            cv.delete("all")
            cv.__dict__["_imgs"] = []
            rr_draw(cv, 0, 0, w, H, 10, P["track"], tag="track")
            n = len(keys)
            cw = (w - 8) / n
            for i, key in enumerate(order()):
                x0 = 4 + i * cw
                sel = key == s[field]
                if sel:
                    rr_draw(cv, int(x0), 4, int(x0 + cw), H - 4, 8,
                            P["pick"] if s["enabled"] else P["pick_off"], tag="pill")
                fg = (P["pick_fg"] if sel else P["muted"]) if s["enabled"] else P["faint"]
                name = label(key)
                cx = x0 + cw / 2
                if key == recommend:
                    cv.create_text(cx, H / 2 - 8, text=name, font=("Segoe UI", 10, "bold" if sel else "normal"), fill=fg)
                    cv.create_text(cx, H / 2 + 10, text="(" + t()["rec_tag"] + ")", font=("Segoe UI", 8), fill=fg)
                else:
                    cv.create_text(cx, H / 2, text=name, font=("Segoe UI", 10, "bold" if sel else "normal"), fill=fg)

        def click(e):
            if not s["enabled"]:
                return
            w = cv.winfo_width()
            i = int((e.x - 4) // ((w - 8) / len(keys)))
            if 0 <= i < len(keys):
                choose(order()[i])
                draw()
        cv.bind("<Configure>", draw)
        cv.bind("<Button-1>", click)
        cv.redraw = draw
        return cv

    def chip(parent, draw_inside, width, command, tip):
        """Small rounded button at the top (language, theme)."""
        H = 32
        cv = tk.Canvas(parent, width=width, height=H, bg=parent["bg"], highlightthickness=0, bd=0, cursor="hand2")

        def paint(hover=False):
            cv.delete("all")
            cv.__dict__["_imgs"] = []
            base = P["card"] if parent["bg"] == P["bg"] else P["bg"]
            rr_draw(cv, 0, 0, width, H, 8, P["track"] if hover else base, P["border"])
            draw_inside(cv, width, H)
        cv.bind("<Enter>", lambda e: paint(True))
        cv.bind("<Leave>", lambda e: paint(False))
        cv.bind("<Button-1>", lambda e: command(cv))
        paint()
        return cv

    def big_button(parent, text, command, width=180, dot=True, small_size=False):
        """Rounded button with a blue border and a red record dot, so it clearly looks clickable.
        small_size: a lower button with smaller text (the record button)."""
        H = 30 if small_size else 38
        cv = tk.Canvas(parent, width=width, height=H, bg=parent["bg"], highlightthickness=0, bd=0, cursor="hand2",
                       takefocus=1)
        state = {"on": True, "hover": False}

        def paint(_e=None):
            w = cv.winfo_width()
            if w < 10:
                return
            cv.delete("all")
            cv.__dict__["_imgs"] = []
            on = state["on"]
            fill = (P["btn_hover"] if state["hover"] else P["btn_bg"]) if on else P["track"]
            rr_draw(cv, 0, 0, w, H, 8 if small_size else 10, fill, P["btn_line"] if on else P["border"])
            f = ("Segoe UI", 9, "bold") if small_size else ("Segoe UI", 10, "bold")
            tw = cv.tk.call("font", "measure", f, text)
            d, gap = ((8, 6) if small_size else (10, 8)) if dot else (0, 0)
            x0 = (w - (tw + d + gap)) / 2            # dot + text, centered together
            rtl = s["lang"] in RTL_LANGS
            dx = x0 + tw + gap if rtl else x0        # the dot sits before the text in reading order
            tx = x0 if rtl else x0 + d + gap
            if dot:
                cv.create_oval(dx, H / 2 - d / 2, dx + d, H / 2 + d / 2, width=0,
                               fill=P["err"] if on else P["faint"])
            cv.create_text(tx, H / 2, text=text, anchor="w", font=f, fill=P["link"] if on else P["faint"])

        def hover(v):
            state["hover"] = v
            cv.config(cursor="hand2" if state["on"] else "arrow")
            paint()

        def press(_e=None):
            if state["on"]:
                command()
        cv.bind("<Configure>", paint)
        cv.bind("<Enter>", lambda e: hover(True))
        cv.bind("<Leave>", lambda e: hover(False))
        cv.bind("<Button-1>", press)
        cv.bind("<space>", press)
        cv.bind("<Return>", press)
        cv.set_enabled = lambda v: (state.update(on=v), hover(state["hover"]))
        return cv

    def slider(parent, value, command, lo=0, hi=100):
        """A slider lo..hi (drawn like the rest of the window). Low end is at the reading start side.
        command(v) is called on every move; the pill shows the chosen part."""
        H, R = 30, 10
        cv = tk.Canvas(parent, width=TEXT_W, height=H, bg=P["card"], highlightthickness=0, bd=0, cursor="hand2")
        state = {"v": value}
        rtl = s["lang"] in RTL_LANGS

        def xs():
            w = cv.winfo_width()
            return R + 2, w - R - 2

        def draw(_e=None):
            w = cv.winfo_width()
            if w < 10:
                return
            a, b = xs()
            frac = (state["v"] - lo) / (hi - lo)
            kx = (b - (b - a) * frac) if rtl else (a + (b - a) * frac)
            cv.delete("all")
            cv.__dict__["_imgs"] = []
            on = s["enabled"]
            rr_draw(cv, a - 2, H // 2 - 3, b + 2, H // 2 + 3, 3, P["track"], tag="track")
            x0, x1 = (kx, b + 2) if rtl else (a - 2, kx)
            if x1 - x0 > 6:
                rr_draw(cv, int(x0), H // 2 - 3, int(x1), H // 2 + 3, 3, P["pick"] if on else P["pick_off"], tag="fill")
            rr_draw(cv, int(kx - R), H // 2 - R, int(kx + R), H // 2 + R, R, P["pick"] if on else P["pick_off"],
                    P["card"], tag="knob")

        def move(e):
            if not s["enabled"]:
                return
            a, b = xs()
            frac = (e.x - a) / max(1, b - a)
            frac = 1 - frac if rtl else frac
            v = int(round(lo + max(0, min(1, frac)) * (hi - lo)))
            if v != state["v"]:
                state["v"] = v
                draw()
                command(v)
        cv.bind("<Configure>", draw)
        cv.bind("<Button-1>", move)
        cv.bind("<B1-Motion>", move)
        cv.redraw = draw
        return cv

    def build():
        # the new window content is made out of sight and swapped in at the end, so the window does not
        # stretch and flicker while it is being made (seen when switching language)
        old = st["frm"]
        rtl = s["lang"] in RTL_LANGS
        side = "e" if rtl else "w"
        just = "right" if rtl else "left"
        near, far = ("right", "left") if rtl else ("left", "right")
        st["side"] = side
        root.title(t()["title"])
        frm = tk.Frame(root, bg=P["bg"], padx=20, pady=10, width=460)
        st["frm"] = frm

        def switch_lang(lang):
            if lang == s["lang"]:
                return
            s["lang"] = lang
            save_settings(s)
            build()
            apply_now()
            show_mic()

        def switch_theme(_cv=None):
            s["theme"] = "light" if s["theme"] == "dark" else "dark"
            save_settings(s)
            apply_theme()
            build()
            apply_now()
            show_mic()

        # -- top: icon, name and version | language and theme
        top = tk.Frame(frm, bg=P["bg"])
        top.pack(fill="x", pady=(0, 8))
        brand = tk.Frame(top, bg=P["bg"])
        brand.pack(side=near)
        if "logo" not in imgs:
            try:
                if Image is not None:
                    im = Image.open(os.path.join(RES_DIR, "icon.png")).convert("RGBA").resize((40, 40), Image.LANCZOS)
                    imgs["logo"] = ImageTk.PhotoImage(im)
                else:
                    imgs["logo"] = tk.PhotoImage(file=os.path.join(RES_DIR, "icon.png")).subsample(13)
            except Exception:  # noqa: BLE001
                imgs["logo"] = None
        if imgs["logo"] is not None:
            tk.Label(brand, image=imgs["logo"], bg=P["bg"]).pack(side=near, padx=(10, 0) if rtl else (0, 10))
        names = tk.Frame(brand, bg=P["bg"])
        names.pack(side=near)
        tk.Label(names, text=APP_NAME, font=title_font, bg=P["bg"], fg=P["fg"]).pack(anchor=side)
        tk.Label(names, text=t()["version"].format(v=VERSION), font=small, bg=P["bg"], fg=P["muted"]).pack(anchor=side)

        def globe(cv, w, h):
            x, y, r = (w - 18, h / 2, 6) if rtl else (14, h / 2, 6)
            c = P["fg"]
            cv.create_oval(x - r, y - r, x + r, y + r, outline=c)
            cv.create_oval(x - r / 2.4, y - r, x + r / 2.4, y + r, outline=c)
            cv.create_line(x - r, y, x + r, y, fill=c)
            tx = w - 32 if rtl else 26
            cv.create_text(tx, h / 2, text=s["lang"].upper() + " ▾", font=("Segoe UI", 9, "bold"),
                           fill=c, anchor="e" if rtl else "w")

        def pick_list(cv, items, current, on_pick):
            """Small rounded list under a button. items: (key, text). Click outside or Esc closes it."""
            old = st.get("pop")
            if old is not None and old.winfo_exists():
                old.destroy()
                return
            if time.time() - st.get("pop_closed", 0) < 0.3:   # the click that closed it
                return
            pop = tk.Toplevel(root)
            pop.overrideredirect(True)
            pop.attributes("-topmost", True)
            pop.configure(bg=P["card"])
            st["pop"] = pop
            box = tk.Frame(pop, bg=P["card"], padx=4, pady=4)
            box.pack(fill="both", expand=True)

            def close(_e=None):
                if pop.winfo_exists():
                    st["pop_closed"] = time.time()
                    pop.destroy()

            def pick(key):
                close()
                on_pick(key)
            for key, name in items:
                cur = key == current
                row = tk.Frame(box, bg=P["card"], cursor="hand2")
                row.pack(fill="x")
                mark = tk.Label(row, text="✓" if cur else "", width=2, font=("Segoe UI", 10, "bold"),
                                bg=P["card"], fg=P["accent"])
                lab = tk.Label(row, text=name, font=("Segoe UI", 10, "bold" if cur else "normal"),
                               bg=P["card"], fg=P["fg"], anchor=side, pady=5)
                mark.pack(side=near, padx=(0, 4) if not rtl else (4, 0))
                lab.pack(side=near, fill="x", expand=True, padx=(0, 10) if not rtl else (10, 0))
                parts = (row, mark, lab)
                for wdg in parts:
                    wdg.bind("<Enter>", lambda e, p=parts: [x.config(bg=P["track"]) for x in p])
                    wdg.bind("<Leave>", lambda e, p=parts: [x.config(bg=P["card"]) for x in p])
                    wdg.bind("<Button-1>", lambda e, k=key: pick(k))
            pop.update_idletasks()
            w = max(pop.winfo_reqwidth(), 140)
            # line up with the button's outer edge (left in Hebrew, right in English)
            left_edge = cv.winfo_rootx() + cv.winfo_width() / 2 < root.winfo_rootx() + root.winfo_width() / 2
            x = cv.winfo_rootx() if left_edge else cv.winfo_rootx() + cv.winfo_width() - w
            pop.geometry(f"{w}x{pop.winfo_reqheight()}+{int(x)}+{cv.winfo_rooty() + cv.winfo_height() + 4}")
            round_corners(pop)
            pop.bind("<Escape>", close)

            def lost(_e=None):
                if not pop.winfo_exists():
                    return
                f = pop.focus_get()
                if f is None or not str(f).startswith(str(pop)):
                    close()
            pop.bind("<FocusOut>", lambda e: pop.after(60, lost))
            pop.focus_force()

        def lang_menu(cv):
            pick_list(cv, list(LANG_NAMES.items()), s["lang"], switch_lang)

        def mic_menu(cv):
            items = [("", t()["mic_auto"])]
            items += [(e["guid"], e["name"]) for e in mic_endpoints() if e["active"]]
            pick_list(cv, items, s["mic"], choose_mic)

        def theme_icon(cv, w, h):
            cv.create_text(w / 2, h / 2, text="☀" if s["theme"] == "dark" else "☾",
                           font=("Segoe UI Symbol", 12), fill=P["fg"])

        chips = tk.Frame(top, bg=P["bg"])
        chips.pack(side=far)
        chip(chips, theme_icon, 34, switch_theme, t()["theme_light" if s["theme"] == "dark" else "theme_dark"]).pack(
            side=far)
        chip(chips, globe, 66, lang_menu, "").pack(side=far, padx=6)

        def open_donate(_e=None):
            try:
                os.startfile(DONATE_URL)   # the default browser, like the other links
            except Exception:  # noqa: BLE001
                import webbrowser
                webbrowser.open(DONATE_URL)

        def choose_mic(guid):
            if guid == s["mic"]:
                return
            s["mic"] = guid
            save_settings(s)
            refresh_mic(rebuild=True)
            if st["mic"] in ("unreg", "rate"):
                fix_mic()   # attach to it right away (Windows asks for approval once)

        # -- microphone state (only when something needs attention)
        st["mic_lbl"] = tk.Label(frm, textvariable=micvar, font=small, bg=P["bg"], fg=P["warn"],
                                 justify=just, wraplength=0 if rtl else CARD_W)
        st["mic_anchor"] = tk.Frame(frm, bg=P["bg"], height=0)
        st["mic_anchor"].pack(fill="x")

        # -- main switch
        c1 = card(frm)

        def on_toggle(v):
            s["enabled"] = v
            apply_now()
        st["main_sw"], st["state_lbl"] = setting_row(c1, t()["enable"], "", s["enabled"], on_toggle)

        # microphone: which one HushMic works on (automatic = Windows' main microphone)
        tk.Frame(c1, bg=P["border"], height=1).pack(fill="x", pady=(6, 5))
        mrow = tk.Frame(c1, bg=P["card"])
        mrow.pack(fill="x")
        tk.Label(mrow, text=t()["mic_title_auto" if not s["mic"] else "mic_title"], font=body, bg=P["card"],
                 fg=P["fg"]).pack(side=near)
        ep = st.get("ep")
        mic_text = (ep["name"] if ep else t()["mic_none"])
        if len(mic_text) > 30:
            mic_text = mic_text[:29] + "…"
        mfont = ("Segoe UI", 9)

        def mic_inside(cv, w, h):
            cv.create_text(w / 2, h / 2, text=mic_text + "  ▾", font=mfont, fill=P["fg"])
        mw = int(root.tk.call("font", "measure", mfont, mic_text + "  ▾")) + 24
        chip(mrow, mic_inside, mw, mic_menu, "").pack(side=far)
        # only when needed: why the microphone needs fixing, and the button that fixes it
        fixbox = tk.Frame(c1, bg=P["card"])
        st["fix_box"] = fixbox
        st["fix_lbl"] = tk.Label(fixbox, text="", font=small, bg=P["card"], fg=P["warn"])
        st["fix_lbl"].pack(anchor=side, pady=(8, 6))
        manual = (st.get("manual") and st["mic"] == "rate") or st["mic"] == "fx"
        fix_text = t()["open_sound"] if manual else t()["fix_rate"] if st["mic"] == "rate" else t()["fix"]
        fw = int(root.tk.call("font", "measure", ("Segoe UI", 10, "bold"), fix_text)) + 48
        st["fix_btn"] = big_button(fixbox, fix_text, fix_mic, width=fw, dot=False)
        st["fix_btn"].pack(anchor=side)

        # -- noise engine
        ce = card(frm)
        tk.Label(ce, text=t()["engine_title"].rstrip(":"), font=("Segoe UI", 10, "bold"), bg=P["card"],
                 fg=P["muted"]).pack(anchor=side, pady=(0, 8))
        edesc = tk.Label(ce, text="", font=small, bg=P["card"], fg=P["muted"], wraplength=TEXT_W, justify=just)

        def choose_engine(key):
            if key == s["engine"]:
                return
            s["engine"] = key
            apply_now()

            def swap():   # a different engine has different controls: build the window again
                build()
                show_mic()
            root.after(30, swap)
        eseg = segments(ce, list(ENGINES), choose_engine, field="engine", label=lambda k: t()["engines"][k][0],
                        recommend=None)
        eseg.pack(fill="x")
        edesc.config(text=t()["engines"][s["engine"]][1])
        edesc.pack(anchor=side, pady=(8, 0))
        st["eseg"] = eseg
        st["redraws"] = [eseg]

        if s["engine"] == "rnnoise":
            c2 = card(frm)
            # -- blocking strength (RNNoise)
            tk.Label(c2, text=t()["level_title"].rstrip(":"), font=("Segoe UI", 10, "bold"), bg=P["card"],
                     fg=P["muted"]).pack(anchor=side, pady=(0, 8))
            desc = tk.Label(c2, text="", font=small, bg=P["card"], fg=P["muted"], wraplength=TEXT_W, justify=just)

            def choose(key):
                s["level"] = key
                desc.config(text=t()["levels"][key][1])
                apply_now()
            seg = segments(c2, list(LEVELS), choose)
            seg.pack(fill="x")
            desc.config(text=t()["levels"][s["level"]][1])
            desc.pack(anchor=side, pady=(8, 0))
            st["seg"] = seg
        else:   # DeepFilterNet runs on its official settings: nothing to choose
            st["seg"] = None

        # -- start with Windows
        c3 = card(frm)
        setting_row(c3, t()["autostart"], None, get_autostart(), set_autostart, recommended=True)

        # -- level meter and test
        c4 = card(frm)
        tk.Label(c4, text=t()["meter"].rstrip(":"), font=("Segoe UI", 10, "bold"), bg=P["card"],
                 fg=P["muted"]).pack(anchor=side)
        text_label(c4, t()["test_hint"], small, TEXT_W, bg=P["card"], fg=P["muted"]).pack(anchor=side, pady=(2, 0))
        cv = tk.Canvas(c4, width=TEXT_W, height=8, bg=P["track"], highlightthickness=0, bd=0)
        cv.pack(fill="x", pady=(6, 7))
        cv.create_rectangle(0, 0, 0, 8, fill=P["ok"], width=0, tags="bar")
        st["meter"] = cv

        def test_recording():
            lang = s["lang"]

            def say(m):
                root.after(0, status.set, m)

            def work():
                try:
                    dev = find_mic(sd)
                    sr = 48000
                    say(TEXTS[lang]["rec"].format(n=5))
                    rec = sd.rec(int(5 * sr), samplerate=sr, channels=1, device=dev, dtype="float32")
                    sd.wait()
                    say(TEXTS[lang]["play"])
                    sd.play(rec, sr)
                    sd.wait()
                    say(TEXTS[lang]["done"])
                except Exception as e:  # noqa: BLE001
                    say(TEXTS[lang]["test_err"].format(e=e))
                finally:
                    events.put(("test_end",))
            st["testing"] = True
            meter_stop()
            test_btn.set_enabled(False)
            threading.Thread(target=work, daemon=True).start()
        test_btn = big_button(c4, t()["test"], test_recording, width=136, small_size=True)
        test_btn.pack()
        st["test_btn"] = test_btn
        st["status_lbl"] = tk.Label(c4, textvariable=status, font=small, bg=P["card"], fg=P["ok"],
                                    wraplength=TEXT_W, justify=just)

        def show_status(*_a):
            lbl = st["status_lbl"]
            if not lbl.winfo_exists():
                return
            if status.get():
                lbl.pack(anchor=side, pady=(6, 0))
            else:
                lbl.pack_forget()
        if st.get("status_trace"):
            status.trace_remove("write", st["status_trace"])
        st["status_trace"] = status.trace_add("write", show_status)
        show_status()

        # -- donate: one small card, text on one side and the yellow button on the other
        if Image is not None and imgs.get("donate") is None:   # a failed drawing is tried again on the next rebuild
            try:
                imgs["donate"] = donate_img()
            except Exception:  # noqa: BLE001   # no picture = no card, never a broken window
                imgs["donate"] = None
        if imgs.get("donate") is not None:
            cd = card(frm)
            row = tk.Frame(cd, bg=P["card"])
            row.pack(fill="x")
            btn = tk.Label(row, image=imgs["donate"], bg=P["card"], bd=0, cursor="hand2",
                           takefocus=1, highlightthickness=1, highlightbackground=P["card"], highlightcolor=P["fg"])
            btn.pack(side=far)
            btn.bind("<Button-1>", open_donate)
            btn.bind("<Return>", open_donate)   # keyboard: Tab to the button, then Enter or Space
            btn.bind("<space>", open_donate)
            tx = tk.Frame(row, bg=P["card"])
            tx.pack(side=near)
            text_label(tx, t()["donate_title"], ("Segoe UI", 10, "bold"), 220, bg=P["card"], fg=P["fg"]).pack(anchor=side)
            text_label(tx, t()["donate_sub"], small, 220, bg=P["card"], fg=P["muted"]).pack(anchor=side)

        # -- links at the bottom
        bottom = tk.Frame(frm, bg=P["bg"])
        bottom.pack(pady=(0, 0))
        for text, cmd in ((t()["tips"], show_tips), (t()["update_check"], lambda: update_check(True))):
            lb = tk.Label(bottom, text=text, font=body, bg=P["bg"], fg=P["link"], cursor="hand2")
            lb.pack(side=near, padx=10)
            lb.bind("<Button-1>", lambda e, c=cmd: c())
        show_mic()
        show_state()   # the "On: ..." line under the main switch (else it stays empty after a rebuild)
        if old is not None:
            # each card starts at Tk's default canvas height (~265 px) and shrinks a moment later, which
            # stretched the whole window: keep the window at its size until the cards have measured themselves
            root.geometry(f"{root.winfo_width()}x{root.winfo_height()}")
            old.destroy()
            frm.pack(fill="both")
            root.update_idletasks()
            root.after(30, lambda: root.geometry(""))
        else:
            frm.pack(fill="both")

    def show():
        root.deiconify()
        paint_frame(root)
        root.lift()
        root.focus_force()
        st["visible"] = True
        meter_start()

    def hide():
        meter_stop()
        root.withdraw()
        st["visible"] = False
        if st["tray"] is None:
            quit_app()
        elif not st["hidden_note"]:
            st["hidden_note"] = True
            notify(t()["n_hidden"])

    def quit_app():
        meter_stop()
        if st["tray"] is not None:
            try:
                st["tray"].stop()
            except Exception:  # noqa: BLE001
                pass
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", hide)

    # ---- icon next to the clock
    try:
        import pystray
        from PIL import Image

        def tray_toggle(icon, item):
            events.put(("toggle",))
        menu = pystray.Menu(
            pystray.MenuItem(lambda i: t()["tray_open"], lambda i, it: events.put(("show",)), default=True),
            pystray.MenuItem(lambda i: t()["tray_toggle"], tray_toggle, checked=lambda it: s["enabled"]),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(lambda i: t()["tray_exit"], lambda i, it: events.put(("quit",))))
        st["tray"] = pystray.Icon("HushMic", tray_image(tray_state(), taskbar_is_light()), APP_NAME, menu)
        st["tray"].run_detached()
        update_tray()
    except Exception:  # noqa: BLE001
        st["tray"] = None

    def pump():
        while True:
            try:
                ev = events.get_nowait()
            except queue.Empty:
                break
            kind = ev[0]
            if kind == "show":
                show()
            elif kind == "quit":
                quit_app()
                return
            elif kind == "toggle":
                s["enabled"] = not s["enabled"]
                apply_now()
            elif kind == "update":
                on_update(*ev[1:])
            elif kind == "fixed":
                st["fixing"] = False
                st["manual"] = ev[1] == 3
                refresh_mic(rebuild=True)
                status.set(t()["fix_done"] if ev[1] == 0 else "" if ev[1] == 3 else t()["fix_fail"])
            elif kind == "test_end":
                st["testing"] = False
                if st["test_btn"].winfo_exists():
                    st["test_btn"].set_enabled(True)
                if st["visible"]:
                    meter_start()
            elif kind == "msg":
                ev[1].set(ev[2])
        root.after(100, pump)

    st["mic"], st["ep"] = mic_status(s)
    build()
    apply_now()
    if first_run:
        save_settings(s)
    if FROZEN and (first_run or "--fresh" in sys.argv or get_autostart()):
        set_autostart(True)   # on for a new install; updates keep the user's choice (checkbox in the window)
    if start_hidden and st["tray"] is not None:
        root.withdraw()
    else:
        show()
    root.after(100, pump)
    root.after(60, meter_tick)
    root.after(3000, mic_tick)
    root.after(10000, daily_update)
    root.mainloop()


def say(msg):
    if sys.stdout is not None:   # the windowed .exe has no console
        print(msg)


def main():
    args = sys.argv[1:]
    if "--version" in args:
        say(VERSION)
    elif "--register" in args or "--fix" in args:
        flag = "--fix" if "--fix" in args else "--register"
        i = args.index(flag)
        guid = args[i + 1] if i + 1 < len(args) and args[i + 1].startswith("{") else None
        if guid is None:
            ep = target_endpoint()
            guid = ep["guid"] if ep else None
        fix = flag == "--fix"
        before = read_rate_keys(guid) if fix and guid else {}
        n = register([guid], fix_rate=fix)
        if n:
            restart_audio()
        code = 0
        if fix and before and read_rate_keys(guid) != before and not mic_opens(guid):
            # this PC keeps the rate somewhere we don't know: undo, so the microphone keeps working,
            # and the window asks the user to pick 48000 Hz in Windows' own sound settings
            write_rate_keys(guid, before)
            restart_audio()
            code = 3
        say(f"changed {n}")
        try:
            write_filters(load_settings())
        except OSError:
            pass
        if code:
            sys.exit(code)
    elif "--install-eapo" in args:
        sys.exit(0 if install_eapo(args[args.index("--install-eapo") + 1]) else 2)
    elif "--unload" in args:
        unload()
    elif "--uninstall" in args:
        uninstall()
    elif "--cleanup" in args:
        cleanup()
    elif "--write" in args:
        s = load_settings()
        write_filters(s)
        say(build_filters(s))
    else:
        run_app(start_hidden="--tray" in args)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        try:
            with open(os.path.join(tempfile.gettempdir(), "HushMic-error.txt"), "a", encoding="utf-8") as f:
                f.write(f"{time.ctime()} {sys.argv[1:]}: {e!r}\n")
        except OSError:
            pass
        sys.exit(1)
