"""The window: one page (web/index.html) in a WebView2 control, opened with pywebview.
run(core) shows it and returns when it is closed, again and again in one process. The page asks and core.py answers; the
only way between them is METHODS. pywebview's own bridge is replaced, because it needs eval, which the page forbids.
Imported at the first opening only, so the tray program stays light until then."""
import ctypes
import gc
import json
import os
import shutil
import threading
import time
import winreg
from pathlib import Path

import config

METHODS = ("boot", "poll", "set_on", "set_lang", "set_theme", "set_filter", "set_mic", "set_volume", "reset_volume",
           "adjust", "set_autostart", "fix", "check_update", "update_now", "update_later", "record", "stop", "replay", "set_monitor",
           "coffee", "minimize", "close", "ready")
WEB = os.path.join(config.RES_DIR if config.FROZEN else config.APP_DIR, "web")
PAGE = Path(WEB, "index.html").resolve().as_uri()
WIDTH, HEIGHT = 800, 560
COLORS = {"dark": ("#0a0a0a", "#2a2a2a"), "light": ("#f7fafd", "#9fb2cc")}   # background, frame (as in the page)
GET_WEBVIEW2 = "https://developer.microsoft.com/microsoft-edge/webview2/"
RUNTIME = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
SHOW_AFTER = 5   # seconds: a page that never says it is ready is shown anyway

# numpy comes in with the live picture, after this file. Its maths library sets aside about 20 MB for every processor thread
# (480 MB on a big one) and we never use it: one thread is enough.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

user32 = ctypes.windll.user32
_open = None      # the _Window that is being opened or shown


def runtime_there():
    """True when WebView2 is installed. Asked before pywebview is loaded: without WebView2 it would fall back to
    Internet Explorer and write to the registry."""
    for root, key in ((winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\" + RUNTIME), (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\" + RUNTIME),
                      (winreg.HKEY_CURRENT_USER, "SOFTWARE\\" + RUNTIME)):
        try:
            with winreg.OpenKey(root, key) as k:
                if winreg.QueryValueEx(k, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            pass
    return False


def run(core):
    """Open the window and wait until it is closed. Must be called on the main thread."""
    global _open
    while not (state := core.boot()["state"]):   # opened in the very first moment: core.py has not looked round yet
        time.sleep(.02)
    win = _open = core.window = _Window(core, state["theme"])
    try:
        if not runtime_there():
            win.error = "WebView2 is not installed"
        else:
            try:
                win.show()
            except Exception as e:  # noqa: BLE001 - whatever breaks here, the tray program goes on
                win.error = win.error or e
    finally:
        _open = core.window = None
        win.forget()
        core.window_closed()
    if win.error:
        ask_for_webview2(core, state["lang"])


def ask_for_webview2(core, lang):
    boot = core.boot()
    # Yes and No, information sign, in front; right-to-left languages are aligned to the right
    look = 0x4 | 0x40 | 0x10000 | (0x180000 if lang in boot["rtl"] else 0)
    if user32.MessageBoxW(None, boot["texts"][lang]["wv_missing"], config.APP_NAME, look) == 6:
        os.startfile(GET_WEBVIEW2)


def _load():
    """pywebview with our changes, made from outside: the installed package stays as it is."""
    import webview
    from webview.platforms import edgechromium, winforms
    if hasattr(winforms, "_yeti"):
        return webview, winforms
    webview.settings["ALLOW_FILE_URLS"] = False   # the page may not read other files
    Base = edgechromium.EdgeChrome

    class Browser(Base):
        def on_webview_ready(self, sender, args):
            _open.browser_ready(self.webview, args)

        def on_navigation_start(self, sender, args):
            args.Cancel = str(args.Uri) != PAGE   # our page and nothing else

        def on_navigation_completed(self, sender, args):
            if not args.IsSuccess and not _open.shown:   # later it is only a refused way out of our page
                _open.fail(f"the page did not load: {args.WebErrorStatus}")

        def on_script_notify(self, sender, args):
            if _open:
                _open.question(args)

    def guarded(work):
        def safe():
            try:
                work()
            except Exception as e:  # noqa: BLE001 - an error on this .NET thread would end the whole program
                _open.error = e
        return start(safe)

    start = winforms.ThreadStart
    edgechromium.EdgeChrome = Browser
    winforms.SystemEvents = _Sink()
    winforms.ThreadStart = guarded
    winforms._yeti = True
    return webview, winforms


class _Sink:
    """Takes "+= handler" and keeps nothing. pywebview hangs every window on a system event for ever, so closed windows
    would stay in memory."""
    def __getattr__(self, name):
        return self

    def __iadd__(self, handler):
        return self


class _Window:
    """What core.window is while the window is open. Its public methods may be called from any thread."""

    def __init__(self, core, theme):
        self.core, self.theme = core, theme
        self.form = self.web = self.error = None
        self.shown = self.over = False
        self.small = False   # minimised
        self.timer = self.pyweb = None
        self.last_error = ""   # for tools/preview_window.py

    # ---- for core.py
    def raise_(self):
        self._later(self._raise)

    def minimize(self):
        self._later(self._minimize)

    def destroy(self):
        self.over = True   # also when the window is still being made
        self._later(self._close)

    # ---- opening
    def show(self):
        webview, winforms = _load()
        try:
            w = webview.create_window(config.APP_NAME, PAGE, width=WIDTH, height=HEIGHT, resizable=False, frameless=True, easy_drag=False,
                                      min_size=(1, 1), background_color=COLORS[self.theme][0])
            w.events.before_show += self._prepare
            self.pyweb = w
            webview.start(gui="edgechromium", icon=os.path.join(config.RES_DIR, "icon.ico"))
        finally:
            webview.windows.clear()   # normally empty already; after a failure the next opening must start clean
            winforms.BrowserView.instances.clear()
            if winforms.cache_dir:   # the page's temporary folder: pywebview leaves it behind when the browser broke
                shutil.rmtree(winforms.cache_dir, ignore_errors=True)

    def _prepare(self):
        """On the window's thread, just before it is shown: it stays cloaked until the page has drawn itself."""
        import System.Windows.Forms as Forms
        self.form = form = self.pyweb.native
        self.hwnd = hwnd = form.Handle.ToInt64()
        dwm(hwnd, 13, 1)    # cloak
        dwm(hwnd, 33, 2)    # round corners (Windows 11)
        dwm(hwnd, 38, 1)    # no see-through backdrop
        self.paint(self.theme)
        form.TabStop = False   # its bit is also Windows' "may be maximised": a double click on the title bar filled the screen
        style = user32.GetWindowLongW(hwnd, -16)
        user32.SetWindowLongW(hwnd, -16, style | 0x20000 | 0x80000)   # a click on the taskbar minimises only with these
        scale = user32.GetDpiForWindow(hwnd) / 96
        form.AutoScaleMode = Forms.AutoScaleMode(0)   # the size below is already in real pixels
        form.StartPosition = Forms.FormStartPosition.Manual
        form.SetBounds(*place(Forms.Screen.PrimaryScreen.WorkingArea, scale))
        form.Resize += self._resized
        self.timer = threading.Timer(SHOW_AFTER, self._later, (self.reveal,))
        self.timer.daemon = True
        self.timer.start()
        if self.over:   # it failed, or was closed, while it was still being made
            self._later(self._close)

    def browser_ready(self, web, args):
        if not args.IsSuccess:
            return self.fail(str(args.InitializationException))
        try:
            self._set_up(web)
        except Exception as e:  # noqa: BLE001
            self.fail(e)

    def _set_up(self, web):
        from System import Uri
        self.web = web
        view, s = web.CoreWebView2, web.CoreWebView2.Settings
        for name in ("AreBrowserAcceleratorKeysEnabled", "AreDefaultContextMenusEnabled", "AreDefaultScriptDialogsEnabled", "AreDevToolsEnabled",
                     "AreHostObjectsAllowed", "IsBuiltInErrorPageEnabled", "IsGeneralAutofillEnabled", "IsPasswordAutosaveEnabled",
                     "IsPinchZoomEnabled", "IsReputationCheckingRequired", "IsStatusBarEnabled", "IsSwipeNavigationEnabled", "IsZoomControlEnabled"):
            setattr(s, name, False)
        try:
            s.IsNonClientRegionSupportEnabled = True   # the page's title bar (app-region: drag) moves the window
        except Exception:  # noqa: BLE001 - a very old WebView2: the window works, it only cannot be dragged
            pass
        web.AllowExternalDrop = False
        view.NewWindowRequested += lambda _, a: setattr(a, "Handled", True)
        view.DownloadStarting += lambda _, a: setattr(a, "Cancel", True)
        view.PermissionRequested += lambda _, a: setattr(a, "State", type(a.State)(2))   # deny
        view.ProcessFailed += self._crashed
        web.Source = Uri(PAGE)

    def _crashed(self, _, args):
        if int(args.ProcessFailedKind) in (0, 1):   # the browser or the page itself; the others start again alone
            self.destroy()

    def fail(self, why):
        self.error = why
        self.destroy()

    def reveal(self):
        """The page has drawn itself (or takes too long): uncover the window. Later calls do nothing."""
        if self.shown or self.over:
            return
        self.shown = True
        self.timer.cancel()
        dwm(self.hwnd, 13, 0)
        self._raise()
        self.core.window_visible(True)

    # ---- the page's questions: [number, name, arguments...] -> [number, answer]
    def question(self, args):
        try:
            if str(args.Source) != PAGE:
                return
            number, name, *rest = json.loads(args.WebMessageAsJson)
            if name not in METHODS:
                return
            answer = None
            try:
                if name == "ready":
                    self.reveal()
                answer = getattr(self.core, name)(*rest)
            except Exception as e:  # noqa: BLE001 - one bad call must not stop the window; None = no answer
                self.last_error = f"{name}: {e!r}"
            state = answer.get("state") if name in ("boot", "poll") and answer else None
            if state and state["theme"] != self.theme:
                self.paint(state["theme"])
            self.web.CoreWebView2.PostWebMessageAsJson(json.dumps([number, answer]))
        except Exception as e:  # noqa: BLE001 - e.g. the page is closing
            self.last_error = repr(e)

    def paint(self, theme):
        from System.Drawing import ColorTranslator
        self.theme = theme
        back, frame = COLORS[theme]
        dwm(self.hwnd, 34, int(frame[5:7] + frame[3:5] + frame[1:3], 16))
        self.form.BackColor = color = ColorTranslator.FromHtml(back)
        if self.web:
            self.web.DefaultBackgroundColor = color

    # ---- on the window's thread
    def _later(self, work):
        """Run on the window's thread, without waiting for it."""
        form = self.form
        if form is None:
            return
        from System import Action
        try:
            form.BeginInvoke(Action(work))
        except Exception:  # noqa: BLE001 - the window is gone
            pass

    def _raise(self):
        from System.Windows.Forms import FormWindowState
        if not self.shown:
            return
        if self.form.WindowState == FormWindowState.Minimized:
            self.form.WindowState = FormWindowState.Normal
        user32.SetForegroundWindow(self.hwnd)
        self.form.Activate()
        self.web and self.web.Focus()

    def _minimize(self):
        from System.Windows.Forms import FormWindowState
        self.form.WindowState = FormWindowState.Minimized

    def _close(self):
        self.form.Close()

    def _resized(self, *_):
        from System.Windows.Forms import FormWindowState
        small = self.form.WindowState == FormWindowState.Minimized
        if small != self.small:
            self.small = small
            if self.web:
                self.web.Visible = not small   # the page then knows that it is hidden and stops drawing
            if self.shown:
                self.core.window_visible(not small)

    def forget(self):
        """Give the memory back."""
        if self.timer:
            self.timer.cancel()
        self.form = self.web = self.pyweb = None
        self.over = True
        gc.collect()


def place(area, scale):
    """x, y, width, height in real pixels: the middle of the work area, smaller only when it does not fit."""
    fit = min(1, area.Width / (WIDTH * scale), area.Height / (HEIGHT * scale))
    w, h = round(WIDTH * scale * fit), round(HEIGHT * scale * fit)
    return area.X + (area.Width - w) // 2, area.Y + (area.Height - h) // 2, w, h


def dwm(hwnd, what, value):
    """One look setting of Windows' window manager. A Windows that does not know it ignores it."""
    v = ctypes.c_uint(value)
    ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), what, ctypes.byref(v), 4)
