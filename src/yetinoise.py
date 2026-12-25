# -*- coding: utf-8 -*-
"""YetiNoise - background noise blocker for any microphone on Windows.

License: GPL-3.0-or-later.

How it works:
- Equalizer APO (installed by our installer) runs filters directly on the microphone in Windows,
  so every app (Discord, Zoom, OBS...) hears the cleaned voice.
- This app writes the filter file YetiNoise.txt into Equalizer APO's config folder and makes
  config.txt include it. Equalizer APO applies every change immediately.
- The noise engine (<install dir>/plugins/yetinoise_engine.dll, source in engine/) is DeepFilterNet3
  (Hendrik Schroeter, MIT/Apache-2.0, github.com/Rikorose/DeepFilterNet).

Command line:
  YetiNoise.exe            open the window (or show the running one)
  YetiNoise.exe --tray     start hidden next to the clock (used at Windows start)
  YetiNoise.exe --register [guid]  (admin) connect Equalizer APO to the chosen microphone, restart audio
  YetiNoise.exe --fix guid         (admin) connect it and set the microphone to 48000 Hz, restart audio
  YetiNoise.exe --prepare --lang he  first choices of a new user, without starting (used by setup when Windows must restart)
  YetiNoise.exe --cleanup  remove our filter file and config.txt line (used by the uninstaller)
  YetiNoise.exe --write    write the filter file from the saved settings and print it
"""
import ctypes
import os
import socket
import sys
import threading
import time

import config
import legacy
import updater
from autostart import set_autostart
from config import DATA_DIR, ERROR_LOG, VERSION
from core import Core, log_error
from eapo import install_eapo, restart_audio, uninstall, unload
from filters import build_filters, cleanup, write_filters
from mics import mic_endpoints, mic_opens, mic_volume, read_rate_keys, register, target_endpoint, write_rate_keys
from settings import load_settings, save_settings
from theme import taskbar_is_light
from tray import tray_image


def make_tray(core):
    """The icon next to the clock with its menu, or None if this PC cannot show it."""
    try:
        import pystray
        menu = pystray.Menu(
            pystray.MenuItem(lambda i: core.text("tray_open"), lambda i, it: core.show(), default=True),
            pystray.MenuItem(lambda i: core.text("tray_toggle"), lambda i, it: core.toggle(), checked=lambda it: core.s["enabled"]),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(lambda i: core.text("tray_exit"), lambda i, it: core.quit()))
        icon = pystray.Icon(config.APP_NAME, tray_image(core.tray_state(), taskbar_is_light()), config.APP_NAME, menu)
        # Windows asks every program before it shuts down, also the icon's hidden window. pystray answers 0 to what it does not
        # know, and that means "wait": while our window is open, Windows would stop and ask the user.
        getattr(icon, "_message_handlers", {})[0x11] = lambda wparam, lparam: 1   # WM_QUERYENDSESSION
        icon.run_detached()
        return icon
    except Exception:  # noqa: BLE001
        return None


def port():
    """Two people can be signed in at once ("Switch user") and each runs their own YetiNoise: one port for each session."""
    session = ctypes.c_ulong()
    ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(session))
    return config.SINGLE_PORT + max(0, session.value - 1) % 100


def only_one():
    """The socket that marks the running program, or None if it runs already (then its window is asked to show)."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        srv.bind(("127.0.0.1", port()))
        srv.listen(2)
        return srv
    except OSError:
        try:   # only the program the user just started may bring a window to the front: pass that on
            ctypes.windll.user32.AllowSetForegroundWindow(-1)
            with socket.create_connection(("127.0.0.1", port()), timeout=3) as c:
                c.sendall(b"show")
        except OSError:
            pass
        return None


def leave(core):
    """Exit always ends the program, even if the window or the sound library hangs."""
    core.quitting.wait()
    time.sleep(8)   # the normal way takes a moment: the last slider move is still being written
    os._exit(0)


def run_app(start_hidden):
    updater.clean_download(config.UPDATE_DIR)   # an installer left from the last update (fails safely while it still runs)
    srv = only_one()
    if srv is None:
        return
    ctypes.windll.kernel32.CreateMutexW(None, False, config.MUTEX_NAME)
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("YetiNoise.app")
    except Exception:  # noqa: BLE001
        pass

    legacy.move_in()   # settings and "start with Windows" of HushMic, before the first look at ours
    core = Core(load_settings(), not os.path.exists(config.SETTINGS_FILE) or "--fresh" in sys.argv)

    def listen():
        while True:
            try:
                c, _ = srv.accept()
                with c:
                    if c.recv(16) == b"show":
                        core.show()
            except OSError:
                return

    threading.Thread(target=listen, daemon=True).start()
    threading.Thread(target=leave, args=(core,), daemon=True).start()

    core.tray = make_tray(core)
    core.post(core._update_tray)
    if not start_hidden or core.tray is None:
        core.show()
    while core.wait_show():
        try:
            import window   # at the first opening, so the program next to the clock stays light
            window.run(core)
        except Exception as e:  # noqa: BLE001   # noise blocking goes on without the window
            log_error(f"window: {e!r}")
        core.window_closed()


def prepare():
    """The first choices of a new user. When Windows must restart after setup, setup cannot start the program, and the language
    chosen there would be lost. After the restart it starts by itself next to the clock."""
    s = load_settings()
    save_settings(s)
    ep = target_endpoint(s)
    if ep:
        mic_volume(ep["guid"], config.MIC_VOL_DEFAULT)
    set_autostart(True)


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
        if not code and guid and any(e["guid"].lower() == guid.lower() and e.get("fx", "ok") != "ok"
                                     for e in mic_endpoints()):
            code = 4   # Windows' audio enhancements still block the filters: the window shows how to set it by hand
        say(f"changed {n}")
        try:
            write_filters(load_settings())
        except OSError:
            pass
        if code:
            sys.exit(code)
    elif "--install-eapo" in args:
        sys.exit(0 if install_eapo(args[args.index("--install-eapo") + 1]) else 2)
    elif "--prepare" in args:
        prepare()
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
            os.makedirs(DATA_DIR, exist_ok=True)
            with open(ERROR_LOG, "a", encoding="utf-8") as f:
                f.write(f"{time.ctime()} {sys.argv[1:]}: {e!r}\n")
        except OSError:
            pass
        sys.exit(1)
