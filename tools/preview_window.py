"""Look at the window without touching this computer: the real page, window.py and core.py, but nothing is
written (filters, settings, registry, volume), started, recorded or played, and unless --visible is given the window is
fully see-through, takes no focus and has no taskbar button.

  python tools/preview_window.py --lang he --page tune --fake-sound --shot build/tune.png

It also writes the fingerprints of the style and the script into web/index.html again when they changed."""
import argparse
import base64
import ctypes
import hashlib
import json
import math
import os
import random
import re
import sys
import threading
import time

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "src"))
INDEX = os.path.join(ROOT, "src", "web", "index.html")
OUT = os.path.join(ROOT, "build", "preview")   # what the program would write to the user's folder
user32 = ctypes.windll.user32


def stamp():
    """The page runs only the style and the script whose fingerprints stand in its first lines."""
    with open(INDEX, encoding="utf-8") as f:
        page = f.read()
    new = page
    for tag, name in (("style", "style-src"), ("script", "script-src")):
        body = re.search(rf"<{tag}>(.*?)</{tag}>", page, re.S).group(1)
        code = base64.b64encode(hashlib.sha256(body.encode("utf-8")).digest()).decode()
        new = re.sub(rf"{name} 'sha256-[^']*'", lambda _: f"{name} 'sha256-{code}'", new, count=1)
    if new != page:
        with open(INDEX, "w", encoding="utf-8", newline="\n") as f:
            f.write(new)
        print("index.html: fingerprints written again")


class Sound:
    """Made-up speech and noise as core.poll gives it: (before, after) for every 20 ms since the last question."""

    def __init__(self):
        self.t, self.n = time.monotonic(), 0
        self.rnd = random.Random(4)

    def one(self):
        i, r = self.n, self.rnd
        self.n += 1
        word = i % 110 < 78 and i % 13 < 11
        voice = (.02 + .16 * abs(math.sin(i / 6.1)) * (.6 + .4 * math.sin(i / 37))) * r.uniform(.6, 1.1) if word else .0002
        noise = .006 * r.uniform(.6, 1.4) + (.03 * r.random() if i % 71 < 9 else 0)
        return [round(math.hypot(voice, noise), 5), round(voice, 5)]

    def take(self):
        n = int((time.monotonic() - self.t) / .02) - self.n
        return [self.one() for _ in range(max(0, min(n, 900)))]


NOTES = """## What is new
- **New name and new window.** HushMic is now YetiNoise.
- A quieter engine: Yeti Noise uses much less of the processor.
- One slider instead of many.

<img src=x onerror=alert(1)> stays plain text."""


def see_through():
    """Every window from now on is invisible, cannot be clicked, takes no focus and has no taskbar button."""
    import window
    real = window._Window._prepare
    refuse = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, ctypes.c_size_t, ctypes.c_ssize_t)(
        lambda code, w, p: 1 if code in (5, 9) else user32.CallNextHookEx(None, code, ctypes.c_size_t(w), ctypes.c_ssize_t(p)))
    see_through.keep = refuse   # Windows calls it later

    def prepare(self):
        real(self)
        hwnd = self.hwnd
        look = user32.GetWindowLongW(hwnd, -20)
        # layered, click-through, tool window, never active; not an "app window"
        user32.SetWindowLongW(hwnd, -20, (look | 0x80000 | 0x20 | 0x80 | 0x8000000) & ~0x40000)
        user32.SetLayeredWindowAttributes(hwnd, 0, 0, 2)
        user32.EnableWindow(hwnd, False)
    window._Window._prepare = prepare
    window._Window._raise = lambda self: None
    load = window._load

    def quiet_load():
        webview, winforms = load()
        if not hasattr(winforms, "_quiet"):
            winforms._quiet = start = winforms.ThreadStart

            def refusing(work):
                def first():   # from the first moment of the window's thread: nobody makes its windows active (WH_CBT)
                    user32.SetWindowsHookExW(5, refuse, None, ctypes.windll.kernel32.GetCurrentThreadId())
                    work()
                return start(first)
            winforms.ThreadStart = refusing
        return webview, winforms
    window._load = quiet_load


class Eyes:
    """Look into the open window from another thread."""

    def __init__(self, win):
        self.win = win

    def _wait(self, start):
        from System import Func, Object
        task = self.win.form.Invoke(Func[Object](start))
        end = time.monotonic() + 15
        while not task.IsCompleted:
            if time.monotonic() > end:
                raise TimeoutError("the page did not answer")
            time.sleep(.01)
        return task

    def js(self, code):
        return json.loads(self._wait(lambda: self.win.web.CoreWebView2.ExecuteScriptAsync(code)).Result or "null")

    def shot(self, path):
        from Microsoft.Web.WebView2.Core import CoreWebView2CapturePreviewImageFormat as Format
        from System.IO import File
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        f = File.Create(os.path.abspath(path))
        try:
            task = self._wait(lambda: self.win.web.CoreWebView2.CapturePreviewAsync(Format.Png, f))
            if task.IsFaulted:
                raise OSError(str(task.Exception))
        finally:
            f.Close()


def eyes(core, timeout=20):
    """Wait until the window is open and its page has drawn itself."""
    core._open = True   # what core.wait_show() notes for the window
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        win = core.window
        if win and win.shown and win.web:
            return Eyes(win)
        time.sleep(.02)
    raise TimeoutError("the window did not open")


def options(args=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--lang", default="he", choices=("he", "ar", "en", "ru"))
    p.add_argument("--theme", default="dark", choices=("dark", "light"))
    p.add_argument("--page", default="home", choices=("home", "tune", "test", "gen"))
    p.add_argument("--prob", default="", choices=("", "unreg", "fx", "rate", "missing", "no_eapo", "no_engine"))
    p.add_argument("--manual", action="store_true", help="the problem must be fixed by hand")
    p.add_argument("--pick", action="store_true", help="with --prob fx --manual: the setting must be chosen, not turned on")
    p.add_argument("--filter", type=int, default=50)
    p.add_argument("--offer", action="store_true", help="a new version is offered")
    p.add_argument("--off", action="store_true", help="noise blocking is off")
    p.add_argument("--fake-sound", action="store_true", help="made-up sound, no microphone")
    p.add_argument("--shot", help="save a picture and close")
    p.add_argument("--seconds", type=float, default=0, help="close after this time (0 = when it is closed by hand, or 6 when see-through)")
    p.add_argument("--visible", action="store_true", help="a normal window (ask the owner first)")
    return p.parse_args(args)


def make_core(o):
    """The real Core with every way to change this computer cut off. Reading (microphones, volume, live levels) is real."""
    os.environ["YETINOISE_PLUGINS"] = os.path.join(ROOT, "third_party")
    import winreg

    import config
    config.DATA_DIR, config.SETTINGS_FILE = OUT, os.path.join(OUT, "settings.json")
    config.UPDATE_DIR, config.ERROR_LOG = os.path.join(OUT, "update"), os.path.join(OUT, "error.txt")
    os.makedirs(OUT, exist_ok=True)

    def refuse(*_args, **_kw):
        raise OSError("the preview changes nothing")
    for name in ("SetValueEx", "SetValue", "CreateKey", "CreateKeyEx", "DeleteKey", "DeleteKeyEx", "DeleteValue"):
        setattr(winreg, name, refuse)
    os.startfile = lambda *a, **k: print("would open:", a[0])

    import core
    from core import Core
    say = lambda name, answer=None: lambda *a, **k: (print(f"would {name}:", *a), answer)[1]   # noqa: E731
    vol, start = core.mic_volume, []
    core.mic_volume = lambda guid, value=None: (start.append(value), value)[1] if value is not None else start[-1] if start else vol(guid)

    def mic_level(guid, db=None):   # the same volume in dB. This made-up microphone goes from -20 to 10
        return core.mic_volume(guid, None if db is None else round((db + 20) / .3)) * .3 - 20, -20, 10
    core.mic_level = mic_level
    auto = [True]
    core.get_autostart = lambda: auto[0]
    core.set_autostart = lambda on: auto.__setitem__(0, on)
    core.write_filters = say("write the filters")
    core.save_settings = lambda s: None
    core.run_elevated = lambda a: (print("would ask for administrator rights:", a), time.sleep(1.5), prob.clear(), 3 if o.manual else 0)[-1]
    core.open_link, core.open_sound = say("open"), say("open the sound settings")
    core.find_update = lambda: dict(version="9.0.0", notes=NOTES, url="", sha256="") if o.offer else None
    core.install_update = lambda info: (time.sleep(3), refuse())

    prob, status = [o.prob] if o.prob else [], core.mic_status

    def mic_status(s, eps):
        state, ep = status(s, eps)
        if not prob:
            return "ok" if ep else state, ep   # the real problem of this computer is not what is looked at
        ep = dict(ep or {"guid": "{0}", "name": "USB Microphone", "active": True, "rate": 48000}, pick=o.pick)
        if prob[0] == "rate":
            ep["rate"] = 44100
        return prob[0], ep
    core.mic_status = mic_status

    class Preview(Core):
        def _record(self):
            self._stop_sound()
            self.rec = "rec"

        def _stop(self):
            if self.rec == "play":
                self.rec = ""
                return
            self.rec, self._audio, self._until = "play", [], time.monotonic() + 3
            self.after(3, self._ended)

        def _replay(self):
            if self._audio is not None:
                self.rec = "rec"
                self._stop()

        def _ended(self):
            if self.rec == "play" and time.monotonic() >= self._until - .1:
                self.rec = ""
                self._publish()

        def _set_monitor(self, on):
            self._mon = object() if on else None

        def _start(self, first_run):
            super()._start(first_run)
            self.manual = o.manual
            if o.offer:
                self._look_for_update(True)
            self._publish()

    if o.fake_sound:
        sound = Sound()
        Preview._keep_live = lambda self: None
        Preview._live_ok = lambda self: True
        Preview._take_columns = lambda self: sound.take()
    c = Preview(dict(enabled=not o.off, lang=o.lang, skip_version="", theme=o.theme, mic="", filter=o.filter, adjusted="",
                     vol=None, vol_mic="", two=""), False)
    c.tray = None
    return c


def main():
    o = options()
    stamp()
    import window
    if not o.visible:
        see_through()
    core = make_core(o)

    def look():
        try:
            e = eyes(core)
            if o.page != "home":
                e.js(f"go({json.dumps(o.page)})")
                time.sleep(.2)
            time.sleep(o.seconds or (4 if o.shot or not o.visible else 0))
            if o.shot:
                e.shot(o.shot)
                print(o.shot)
        finally:
            if core.window and (o.shot or o.seconds or not o.visible):
                core.window.destroy()
    threading.Thread(target=look, daemon=True).start()
    window.run(core)
    sys.stdout.flush()
    os._exit(0)   # as the program does: nothing may keep it alive


if __name__ == "__main__":
    main()
