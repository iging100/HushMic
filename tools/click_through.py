"""Press everything in the window, the way a user does: the real page, window.py, core.py, engine and sound library in a
see-through window. Only the sound card is made up (tests/test_sound.py) and preview_window.py cuts off every way to change this
computer, so no microphone is opened, nothing is heard and no setting changes. Takes about a minute.

  python tools/click_through.py        the last line says what is wrong, or "FAULTS: none" """
import ctypes
import ctypes.wintypes
import io
import json
import os
import sys
import threading
import time
import traceback

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
os.environ["YETINOISE_PLUGINS"] = os.path.join(ROOT, "third_party")   # before config.py is loaded
sys.path[:0] = [os.path.join(ROOT, d) for d in ("tools", "tests", "src")]
import preview_window as preview  # noqa: E402
import window  # noqa: E402
import test_sound  # noqa: E402
import adjust  # noqa: E402
import core as core_module  # noqa: E402
import numpy as np  # noqa: E402
import sounddevice as sd  # noqa: E402

LIVE, REC, MON = (2, 0), (1, 0), (1, 2)   # inputs and outputs of the open streams
TOO_LONG = 150
bad, printed = [], []


def speech(seconds=8):
    """What the engine takes for a voice: a moving tone with the overtones of vowels, in syllables. As loud as normal speech."""
    t = np.arange(48000 * seconds) / 48000
    tone = 2 * np.pi * np.cumsum(120 * (1 + .12 * np.sin(2 * np.pi * .75 * t))) / 48000
    vowel, x = .5 + .5 * np.sin(2 * np.pi * 1.25 * t), 0
    for h in range(1, 28):
        near = sum(loud * np.exp(-((h * 120 - low - (high - low) * vowel) / wide) ** 2)
                   for low, high, wide, loud in ((300, 750, 130, 1), (1000, 2100, 220, .5), (2500, 2900, 300, .25)))
        x = x + near * np.sin(h * tone) / h ** .3
    x = x * np.clip(np.sin(2 * np.pi * 4 * t) + .75, 0, 1)
    return x * .06 / np.sqrt((x ** 2).mean())


class Card(test_sound.Card):
    """The made-up card, running by itself: a voice that comes and goes, and some noise."""
    says = None   # for the automatic adjustment: how loud somebody speaks, 0 = nobody. It follows the microphone's volume
    speech = speech()

    def Pa_OpenStream(self, *args):  # noqa: N802
        super().Pa_OpenStream(*args)
        self.streams[len(self.streams)].update(lock=threading.RLock(), n=0, loudest=0)
        return 0

    def Pa_StopStream(self, p):  # noqa: N802
        s = self._of(p)
        with s["lock"]:   # like the real one: waits for a callback that is running
            self._finish(s)
        return 0
    Pa_AbortStream = Pa_CloseStream = Pa_StopStream

    def run(self):
        due = time.monotonic()
        while True:
            due += .02
            time.sleep(max(0, due - time.monotonic()))
            for s in list(self.streams.values()):
                with s["lock"]:
                    if s["on"]:
                        self._block(s)

    def _block(self, s):
        t = (np.arange(960) + s["n"] * 960) / 48000
        s["n"] += 1
        x = .1 * np.sin(2 * np.pi * 220 * t) * (np.sin(2 * np.pi * 2 * t) > 0) + np.random.normal(0, .004, 960)
        if self.says is not None:
            voice = self.speech[np.arange(s["n"] * 960, (s["n"] + 1) * 960) % len(self.speech)] * self.says
            x = (voice + np.random.normal(0, .0005, 960)) * 10 ** (core_module.mic_level("")[0] / 20)
        given = np.repeat(x.astype(np.float32)[:, None], max(s["i"], 1), 1).copy()
        out = np.zeros((960, max(s["o"], 1)), np.float32)
        point = lambda a, used: sd._ffi.cast("void*", a.ctypes.data) if used else sd._ffi.NULL  # noqa: E731
        if s["cb"](point(given, s["i"]), point(out, s["o"]), 960, self.time, 0, s["user"]):
            self._finish(s)
        s["loudest"] = max(s["loudest"], float(np.abs(out).max()))


class Tray:
    icon = title = None

    def notify(self, text, title):
        pass

    def update_menu(self):
        pass

    def stop(self):
        pass


def check(what, ok, more=""):
    print("  ok " if ok else "BAD  ", what, "" if ok else more, flush=True)
    if not ok:
        bad.append(what)


def until(test, seconds=4):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(.02)
    return False


class User:
    def __init__(self, core, card):
        self.core, self.card = core, card
        self.look()

    def look(self):
        """At the window that is open now."""
        assert until(lambda: self.core.window and self.core.window.shown and self.core.window.web, 12), "the window did not open"
        self.win = self.core.window
        self.js = preview.Eyes(self.win).js
        self.js("window.__e=[];addEventListener('error',x=>__e.push(x.message));"
                "addEventListener('unhandledrejection',x=>__e.push('promise '+x.reason))")

    @property
    def st(self):
        return self.core._state

    def rec(self, what):
        return until(lambda: self.st["rec"] == what)

    def open(self, *streams):
        return until(lambda: self.card.open() == sorted(streams))

    def click(self, i):
        """As soon as the button can be pressed."""
        return until(lambda: self.js(f"$('{i}').disabled?false:($('{i}').click(),true)"))

    def errors(self, where):
        errors = self.js("__e") + ([self.win.last_error] if self.win.last_error else [])
        check("no errors in the page: " + where, not errors, errors)

    # ---- the sound test
    def sound(self):
        js, card = self.js, self.card
        check("the live picture runs", until(lambda: js("live&&cols.some(c=>c.f.some(q=>q[0]>-60))")))
        js("go('test')")
        check("record", self.click("rb") and self.rec("rec"))
        time.sleep(1.3)
        check("its clock and picture", js("$('rt').textContent") == "0:01" and js("R.c.length") > 30)
        check("stop plays it", self.click("rx") and self.rec("play"))
        check("to the end", self.rec("") and self.st["has_rec"] and self.st["note"] is None, self.st)
        check("and it is heard", max(s["loudest"] for s in card.streams.values() if s["o"] == 1) > .05)
        check("play again, stop in the middle", self.click("rp") and self.rec("play") and self.click("rx") and self.rec(""))
        js("for(let i=0;i<12;i++){ask('record');ask('stop');ask('replay')}")
        time.sleep(.8)
        js("ask('stop')")
        check("very fast clicks", self.rec("") and self.st["note"] is None, self.st)
        check("hear yourself", self.click("mon") and self.open(MON, LIVE), card.open())
        check("a recording ends that", self.click("rb") and self.rec("rec") and self.open(REC, LIVE), card.open())
        js("ask('set_lang','ar');ask('set_theme','dark');go('tune');ask('set_on',false)")
        check("the recording survives another language, theme, page and the main switch",
              until(lambda: not self.st["on"] and self.st["lang"] == "ar") and self.st["rec"] == "rec", self.st)
        js("ask('set_on',true);go('test')")
        check("and plays", self.click("rx") and self.rec("play") and self.click("rx") and self.rec(""))
        core_module.REC_MAX_SEC = 1
        check("the time limit plays it by itself", self.click("rb") and self.rec("rec") and self.rec("play") and self.rec(""))
        core_module.REC_MAX_SEC = 60
        self.errors("sound")

    # ---- words
    ADJUSTING = ([dict(step="quiet")] + [dict(step="talk", hint=x) for x in ("", "wait", "loud")]
                 + [dict(step="done", vol=v, filter=f, voices=x) for v in ([50, 100], [90, 60], [70, 70])
                    for f, x in (([50, 50], ""), ([30, 50], ""), ([50, 78], "blocked"), ([50, 50], "loud"))]
                 + [dict(step="done", vol=v, tip=x) for v in ([50, 100], [70, 70]) for x in ("far", "noisy", "off")]
                 + [dict(step="stop", why=x) for x in ("talked", "silent", "loud", "far", "deaf")])

    def words(self):
        js, wrong = self.js, []

        def look(*where):
            text = js("[...document.querySelectorAll('#win *')].filter(e=>!e.children.length&&e.offsetParent&&e.tagName!='OPTION')"
                      ".map(e=>e.textContent).join('|')")
            cut = js("[...document.querySelectorAll('#win button,#win .hint,#win .n,#win h1,#win .fx,#win .fmsg')].filter(e=>e.offsetParent"
                     "&&e.textContent.trim()&&e.scrollWidth>e.clientWidth+2&&getComputedStyle(e).display!='inline').map(e=>e.textContent)")
            low = js("[...document.querySelectorAll('.pg,#p-home>div,#fit-run,#fit-stop')].filter(e=>e.offsetParent&&e.scrollHeight>e.clientHeight+1)"
                     ".map(e=>(e.id||'card')+' '+(e.scrollHeight-e.clientHeight)).concat([$('ho'),$('fit-hero')].filter(e=>e.offsetParent"
                     "&&!$('win').matches('.small')&&e.offsetTop+e.offsetHeight>286).map(e=>'heading '+(e.offsetTop+e.offsetHeight-286)))")
            if cut or low or any(x in text for x in ("undefined", "NaN", "{")):
                wrong.append((*where, cut, low))
        for lang in ("he", "ar", "en", "ru"):
            js(f"ask('set_lang','{lang}')")
            until(lambda: js("[S.lang,rev]") == [lang, self.core._rev])   # nothing more is on its way
            for page in ("home", "test", "tune", "gen"):
                js(f"go('{page}')")
                look(lang, page)
            for a in self.ADJUSTING:   # only the page is told, so nobody has to wait for these
                off = a.get("tip") == "off"   # that is what it says when the blocking is off
                adj = dict(dict(hint="", why="", tip="", voices="", vol=[70, 70], filter=[50, 50]), **dict(a, tip="" if off else a.get("tip", "")))
                js(f"apply({{on:{json.dumps(not off)},adj:{json.dumps(adj)}}})")
                look(lang, *a.values())
                if js("step()") != a["step"]:
                    wrong.append((lang, *a.values(), "not shown"))
            js("apply({on:true,adj:null})")
        check("words: 4 languages, 4 pages and the automatic adjustment, nothing missing, cut off or too long", not wrong,
              "\n      ".join(map(str, [len(wrong)] + wrong[:40])))

    # ---- everything else that can be pressed
    def controls(self):
        js, core = self.js, self.core
        move = lambda i, v: js(f"$('{i}').value={v};$('{i}').oninput({{target:$('{i}')}});$('{i}').onchange()")   # noqa: E731
        js("go('tune')")
        move("fs", 80)
        check("the filter slider is written", until(lambda: core.s["filter"] == 80) and until(lambda: any("filters" in x for x in printed)))
        js("$('fs').onpointerdown();$('fs').value=52;$('fs').oninput({target:$('fs')});$('fs').onpointerup();$('fs').onchange()")
        check("with the mouse the middle is easy to hit", until(lambda: core.s["filter"] == 50) and js("S.f") == 50)
        move("fs", 51)
        check("with the keys it goes one by one", until(lambda: core.s["filter"] == 51) and js("S.f") == 51, core.s["filter"])
        check("back to the middle", self.click("fr") and until(lambda: core.s["filter"] == 50))
        js("go('home')")
        move("vol", 33)
        check("volume", until(lambda: self.st["vol"] == 33))
        check("volume reset", self.click("vr") and until(lambda: self.st["vol"] == self.st["vol_default"]))
        for guid, name in self.st["mics"][:3] + [["", "automatic"]]:
            js(f"$('mic').value={json.dumps(guid)};$('mic').onchange({{target:$('mic')}})")
            check("choose a microphone", until(lambda: self.st["mic"] == guid) and until(lambda: not self.st["fixing"]), name)
        js("go('gen')")
        was = self.st["auto"]
        check("start with Windows", self.click("aut") and until(lambda: self.st["auto"] != was))
        check("tips", self.click("tb") and js("$('tl').children.length>0&&!$('tl').hidden"))
        js("document.querySelector('.cof').click()")
        check("coffee", until(lambda: any("would open" in x for x in printed)))
        check("no update", self.click("up") and until(lambda: self.st["upd"] == "upd_none"))
        core_module.find_update = lambda: dict(version="9.0.0", notes=preview.NOTES, url="", sha256="")
        core_module.install_update = lambda info: preview.os.remove("")   # fails
        check("an update is offered", self.click("up") and until(lambda: js("$('ud').open")))
        check("a failed one says so and can be tried again",
              self.click("uy") and until(lambda: js("S.upd=='upd_fail'&&!$('uy').disabled&&!$('us').hidden")))
        check("later", self.click("ul") and until(lambda: not js("$('ud').open")))
        core_module.find_update = lambda: None
        self.errors("controls")

    # ---- the automatic adjustment
    def step(self, *what, seconds=4):
        """The program is at this step (and says this), and so is the page."""
        def there():
            a = self.st["adj"]
            return (a and (a["step"], a["why"] or a["hint"])[:len(what)]) == (what if what[0] else None)
        return until(there, seconds) and until(lambda: self.js("S.pg+(S.adj?S.adj.step:'')") == ("fit" + what[0] if what[0] else self.next), 2)
    next = "home"   # the page after it

    def seen(self):
        return self.js("['run','done','stop'].filter(x=>$('fit-'+x).offsetParent).join()+' '+$('fit-h').textContent")

    def talk(self, says=.5):
        """Press the button, be quiet, and speak this loud."""
        self.card.says = 0
        ok = self.click("fit-again" if self.st["adj"] else "fit-go") and self.step("quiet") and self.step("talk", seconds=6)
        self.card.says = says
        return ok

    def adjust(self):
        js, card, core = self.js, self.card, self.core
        words = core_module.TEXTS["ru"]
        js("ask('set_lang','ru');go('home');ask('set_volume',50);ask('set_filter',30)")
        until(lambda: js("S.lang+S.vol+S.filter") == "ru5030")
        card.says = 0
        check("the big button starts it", js("$('fit-go').className") == "b go" and self.click("fit-go") and self.step("quiet"), self.st["adj"])
        check("the Yeti sleeps, three seconds are counted", js("$('ya').className") == "on" and self.seen() == "run " + words["fit_q_h"]
              and until(lambda: js("$('fit-num').textContent") == "3") and until(lambda: js("$('fit-num').textContent") == "1"), self.seen())
        check("then it is my turn", self.step("talk") and js("$('ya').className") == "" and self.seen() == "run " + words["fit_t_h"]
              and js("$('fit-say').offsetParent!=null&&$('fit-num').offsetParent==null"), self.seen())
        check("it says so when it hears nothing", self.step("talk", "wait") and until(lambda: js("$('fit-hint').textContent") == words["fit_t_w"]))
        card.says = .5
        check("the bar fills up", self.step("talk", "") and until(lambda: 20 < js("+$('fit-pb').getAttribute('aria-valuenow')") < 60), js("part"))
        done = self.step("done", seconds=8)
        now = self.st["adj"] or dict(vol=[0, 0])
        check("a weak voice: the volume went up, the filter back to the middle",
              done and now["vol"][0] == 50 and 60 < now["vol"][1] == self.st["vol"] and self.st["filter"] == 50 and self.st["adjusted"], now)
        check("and that is shown", self.seen() == "done " + words["fit_d_h"]
              and js("['fit-v0','fit-v1','fit-f0','fit-f1'].map(x=>$(x).textContent).join()") == f"50%,{now['vol'][1]}%,30,50", self.seen())
        check("undo", self.click("fit-undo") and self.step("") and self.st["vol"] == 50 and self.st["filter"] == 30 and not self.st["adjusted"], self.st)
        for other in ("fe", "fit-go"):   # what stands at that place now
            js(f"$('{other}').dispatchEvent(new MouseEvent('click',{{bubbles:true,detail:2}}))")
        time.sleep(.3)
        check("a double click on it presses nothing else", self.st["adj"] is None and js("S.pg") == "home", js("S.pg"))
        js("$('fh').dispatchEvent(new MouseEvent('click',{bubbles:true,detail:1}))")
        js("$('nav').querySelector('[data-g=tune]').dispatchEvent(new MouseEvent('click',{bubbles:true,detail:2}))")
        check("a click right after one that hit no button still counts", js("S.pg") == "tune", js("S.pg"))
        js("go('home')")

        adjust.QUIET, adjust.TALK, adjust.LEAST, adjust.PATIENCE, adjust.LATE = 600, 1500, 1000, 1500, 1000   # from here on quicker
        js("ask('set_filter',50)")
        check("again, and keep it", self.talk() and self.step("done") and self.click("fit-ok") and self.step("") and self.st["vol"] > 60
              and self.st["adjusted"] and js("$('fit-go').className+($('fit-10').offsetParent?' 10':'')") == "b", self.st)
        check("already right: nothing to undo", self.talk() and self.step("done") and self.seen() == "done " + words["fit_n_h"]
              and js("$('fit-undo').offsetParent==null&&$('fit-v0').offsetParent==null"), self.seen())
        self.next = "test"
        check("from the result to the sound test", js("$('p-fit').querySelector('[data-g=test]').click()") is None and self.step(""), js("S.pg"))
        self.next = "home"
        js("go('home')")
        level = self.st["vol"]
        check("too loud: turned down on the way", self.talk(12) and self.step("talk", "loud") and until(lambda: js("$('fit-hint').textContent") == words["fit_t_l"])
              and self.st["vol"] < level, self.st["adj"])
        js("dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}))")
        check("Escape in the middle: as it was", self.step("") and self.st["vol"] == level, (level, self.st["vol"]))
        check("cancel", self.talk() and self.click("fit-cancel") and self.step("") and self.st["vol"] == level, self.st["vol"])
        self.next = "tune"
        check("another page in the middle ends it", self.talk() and js("$('nav').querySelector('[data-g=tune]').click()") is None and self.step(""), js("S.pg"))
        self.next = "home"
        js("go('home')")
        check("nobody spoke: it says why", self.talk(0) and self.step("stop", "silent") and self.seen() == "stop " + words["fit_silent_h"]
              and js("$('fit-force').offsetParent==null"), self.seen())
        check("far away: as loud as it gets, if I want", self.talk(.06) and self.step("stop", "far") and js("$('fit-force').offsetParent!=null")
              and self.click("fit-force") and self.step("done") and self.st["adj"]["tip"] == "far", self.st["adj"])
        js("apply({adj:{...S.adj,vol:[100,100]}})")   # as if it had stood at the top before
        check("far away at the top: it does not say that the volume is good", js("$('fit-vw').textContent") == words.get("fit_v_top")
              and js("$('fit-h').textContent") == words["fit_far_h"], js("$('fit-vw').textContent"))
        check("close", self.click("fit-ok") and self.step(""))
        card.says = None
        js("ask('record')")
        check("not while recording", self.rec("rec") and until(lambda: js("$('fit-go').disabled")) and js("ask('stop')") is not None and self.rec("play"))
        js("ask('stop')")
        self.rec("")
        self.errors("adjustment")

    # ---- the title bar
    def title(self):
        """Its double click, given to the part of the browser that Windows would give it to."""
        hwnd, found = self.win.hwnd, []
        u = ctypes.WinDLL("user32")
        area = ctypes.wintypes.RECT()
        u.GetWindowRect(hwnd, ctypes.byref(area))
        was = area.left, area.top, area.right, area.bottom
        spot = (area.top + 18) << 16 | (area.left + area.right) // 2 & 0xffff

        def look(child, _):
            if u.SendMessageW(child, 0x84, 0, spot) == 2:   # WM_NCHITTEST: "a title bar"
                found.append(child)
            return 1
        u.EnumChildWindows(hwnd, ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_ssize_t)(look), 0)
        check("the title bar can be dragged", found)
        u.EnableWindow(hwnd, True)   # see_through() locks the window, and Windows then ignores this
        grew = 0
        for child in found:
            for what in (0xA1, 0xA2, 0xA3):   # down, up, double click
                u.PostMessageW(child, what, 2, spot)
            if until(lambda: u.IsZoomed(hwnd), .5):   # looked at after each one: the next would make it small again
                grew += 1
                u.SendMessageW(hwnd, 0x112, 0xF120, 0)
        u.GetWindowRect(hwnd, ctypes.byref(area))
        check("a double click on it leaves the window as it is", not grew and was == (area.left, area.top, area.right, area.bottom), grew)
        u.EnableWindow(hwnd, False)

    # ---- what goes wrong in life
    def trouble(self):
        js, core = self.js, self.core
        real = core_module.mic_endpoints, core_module.mic_status
        js("go('test')")
        self.click("rb") and self.rec("rec")
        core_module.mic_endpoints, core_module.mic_status = lambda: [], lambda s, eps: ("missing", None)
        core.post(core._check)
        check("unplugged while recording: said, all sound closed",
              self.rec("") and self.open() and until(lambda: js("!$('pr').hidden&&S.pg=='home'")), self.card.open())
        core_module.mic_endpoints, core_module.mic_status = real
        core.post(core._check)
        check("plugged in again", until(lambda: not self.st["prob"]) and self.open(LIVE), self.card.open())
        js("go('home')")
        self.talk(0)
        core_module.mic_endpoints, core_module.mic_status = lambda: [], lambda s, eps: ("missing", None)
        core.post(core._check)
        check("unplugged while it adjusts: said, back at the first page", self.step("") and until(lambda: js("!$('pr').hidden&&!$('fn').hidden"))
              and js("$('fn').textContent") == core.text("fit_lost"), js("$('fn').textContent"))
        core_module.mic_endpoints, core_module.mic_status = real
        core.post(core._check)
        until(lambda: not self.st["prob"])
        self.card.says = None
        js("go('test')")
        check("minimised while recording: all sound closed", self.click("rb") and self.rec("rec") and self.click("bm") and self.open())

        def back():
            from System.Windows.Forms import FormWindowState
            self.win.form.WindowState = FormWindowState.Normal
        self.win._later(back)
        check("back again", self.open(LIVE) and self.st["rec"] == "", self.card.open())
        self.errors("trouble")

    def close_during(self, what):
        self.js("go('test')")
        if what == "play":   # a recording is forgotten when the window closes, so this one makes its own
            ok = self.click("rb") and self.rec("rec") and (time.sleep(.5), self.click("rx"))[1] and self.rec("play")
        elif what == "rec":
            ok = self.click("rb") and self.rec("rec")
        else:
            ok = self.click("mon") and until(lambda: self.st["mon"])
        self.js("setTimeout(()=>$('bx').click(),50)")   # later, or the window is gone before the answer is back
        gone = until(lambda: self.core.window is None, 8)
        check(f"closed during {what}: all sound closed", ok and gone and self.open(), (ok, gone, self.card.open()))
        self.core.show()
        self.look()
        check("opened again: at rest", self.open(LIVE) and not (self.st["rec"] or self.st["mon"] or self.st["has_rec"]), self.st)
        self.errors("opened again")

    def quit(self):
        self.js("go('test')")
        ok = self.click("rb") and self.rec("rec")
        self.core.quit()
        check("exit while recording", ok and self.open() and until(lambda: self.core.window is None, 8), self.card.open())


def main():
    preview.see_through()
    complaints = sys.stderr = io.StringIO()   # where the sound library complains; without a console it opens a box instead
    show = print
    preview.print = lambda *a, **k: printed.append(" ".join(map(str, a)))
    card = sd._lib = Card()
    threading.Thread(target=card.run, daemon=True).start()
    log = os.path.join(preview.OUT, "error.txt")
    if os.path.exists(log):
        os.remove(log)
    core = preview.make_core(preview.options([]))
    for name in ("_record", "_stop", "_replay", "_set_monitor"):   # the preview's stand-ins: here the real ones are wanted
        delattr(type(core), name)
    core_module.find_devices = lambda _sd, _name: {"MME": 1, "WASAPI": 2, "out": 3}
    core.tray = Tray()   # without one, closing the window ends the program
    done = threading.Event()

    def press():
        try:
            user = User(core, card)
            user.title(), user.sound(), user.words(), user.controls(), user.adjust(), user.trouble()
            for what in ("rec", "play", "mon"):
                user.close_during(what)
            user.quit()
        except Exception:  # noqa: BLE001
            check("the check itself", False, traceback.format_exc())
        core.quit()
        done.set()

    threading.Thread(target=press, daemon=True).start()
    threading.Timer(TOO_LONG, lambda: (show("BAD   it hangs", flush=True), os._exit(2))).start()
    core.show()
    while core.wait_show():
        window.run(core)
        core.window_closed()
    done.wait()
    check("the sound library did not complain", not complaints.getvalue(), complaints.getvalue()[-1500:])
    said = open(log, encoding="utf-8").read() if os.path.exists(log) else ""
    check("error.txt is empty", not said, said)
    show("FAULTS:", ", ".join(bad) or "none", flush=True)
    os._exit(bool(bad))


if __name__ == "__main__":
    main()
