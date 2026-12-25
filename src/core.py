"""The program's state and actions, without a window. The window's page asks for the state (poll) and calls the actions.

All state changes happen on one worker thread, one after the other (post, after), and so does every call to the sound
library. Only waiting for Windows' administrator prompt, for GitHub and for the live picture's engine have threads of
their own; they report back through post."""
import heapq
import itertools
import os
import subprocess
import threading
import time

import config
import updater
from adjust import Adjust
from autostart import get_autostart, run_elevated, set_autostart
from filters import write_filters
from mics import find_devices, mic_endpoints, mic_level, mic_status, mic_volume, moved_to, raw_input_settings, raw_ok
from settings import save_settings
from texts import LANG_NAMES, RTL_LANGS, TEXTS
from theme import THEMES, taskbar_is_light
from tray import tray_image

RELEASES_URL = f"https://github.com/{config.REPO}/releases/latest"
FILTER_WAIT = 0.25          # the filter file is written once the slider rests (every write can make a short gap in the sound)
CHECK_SEC = 3               # how often the microphone is looked at
FIRST_UPDATE_SEC = 10
UPDATE_SEC = 24 * 3600
AUTOSTART_SEC = 1
REC_MAX_SEC = 120
LIVE_DEAD_SEC = 1.5         # raw sound never pauses, so silence this long means that the stream died
DEAF_SEC = 4                # and after this long the automatic adjustment gives up


# ---------------------------------------------------------------- the outside world (replaced in the tests)

def find_update():
    """Returns dict(version, notes, url, sha256) if a newer release exists on GitHub, else None."""
    return updater.check_update(config.REPO, config.VERSION)


def install_update(info):
    """Download and check the installer (see updater.py), then start it: it restarts the app."""
    path = updater.download(info["url"], info.get("sha256", ""), config.UPDATE_DIR)
    os.startfile(path, arguments="/SILENT /SUPPRESSMSGBOXES /NORESTART")


def open_link(url):
    try:
        os.startfile(url)   # the default browser
    except OSError:
        import webbrowser
        webbrowser.open(url)


def open_sound(guid=None):
    """Windows' own sound settings: the page of one microphone, or the list of recording devices."""
    if guid:
        try:
            os.startfile("ms-settings:sound-properties?endpointId={0.0.1.00000000}." + guid)
            return
        except OSError:
            pass
    subprocess.Popen(["control", "mmsys.cpl,,1"], creationflags=0x08000000)


def load_sd():
    """The sound library. Loaded at the first use, so the program stays light next to the clock."""
    import sounddevice
    return sounddevice


def log_error(text):
    try:
        with open(os.path.join(config.DATA_DIR, "error.txt"), "a", encoding="utf-8") as f:
            f.write(f"{time.ctime()} {text}\n")
    except OSError:
        pass


def _whole(v, low, high):
    return type(v) is int and low <= v <= high   # type: True is an int too


class Core:
    def __init__(self, settings, first_run):
        """first_run: a new install, so the microphone volume and "start with Windows" get their defaults."""
        self.s = settings
        self.window = None                  # while open: has raise_(), minimize(), destroy()
        self.tray = None                    # pystray's icon, or None
        self.quitting = threading.Event()   # set as soon as somebody asks to quit

        # the worker's list of things to do: [when, number, function, arguments]
        self._jobs, self._number, self._cond = [], itertools.count(), threading.Condition()

        # the window's thread waits on _show
        self._lock = threading.Lock()
        self._show, self._open, self._closing, self._done = threading.Event(), False, False, False
        self.visible = False
        self._hidden_note = False

        # what the page is shown
        self._pub_lock, self._rev, self._state = threading.Lock(), 0, None
        self.prob, self.ep, self.eps, self.vol, self.auto = None, None, [], None, False
        self.fixing = self.manual = False
        self.upd = self.upd_err = ""
        self._info, self._looking, self._asked = None, False, False   # the offered version; a check runs; the user asked for it
        self._note, self._note_id = None, 0
        self._tray_key = None
        self._filter_job = None
        self._logged = set()

        # sound
        self._sd, self._dev = None, None    # _dev: the device numbers since the last look, None = look again
        self._live, self._feed = None, None
        self.rec, self._rec, self._chunks, self._rec_job, self._audio = "", None, [], None, None
        self._play, self._mon = None, None

        # the automatic adjustment
        self._adj, self._adj_was = None, {}            # what it goes back to
        self._adj_sounds, self._adj_last = [], 0.0     # the quiet seconds, and when the last sound came
        self._owed = None                              # (microphone, dB): one that was pulled out gets its volume when it is back

        self.post(self._start, first_run)
        threading.Thread(target=self._work, daemon=True).start()

    # ---------------------------------------------------------------- worker

    def post(self, fn, *args):
        """Do fn(*args) on the worker thread, in the order asked."""
        return self.after(0, fn, *args)

    def after(self, seconds, fn, *args):
        """The same, later. Returns the job, for _cancel."""
        with self._cond:
            job = [time.monotonic() + seconds, next(self._number), fn, args]
            heapq.heappush(self._jobs, job)
            self._cond.notify()
        return job

    @staticmethod
    def _cancel(job):
        if job is not None:
            job[2] = None

    def _work(self):
        while True:
            with self._cond:
                while not self._jobs or self._jobs[0][0] > time.monotonic():
                    self._cond.wait(self._jobs[0][0] - time.monotonic() if self._jobs else None)
                _when, _n, fn, args = heapq.heappop(self._jobs)
            if fn is None:
                continue
            try:
                fn(*args)
            except Exception as e:  # noqa: BLE001   # one failed action must not stop the program
                text = f"{getattr(fn, '__name__', fn)}: {e!r}"
                if text not in self._logged:   # a check that fails every 3 seconds is written once
                    self._logged.add(text)
                    log_error(text)

    def _act(self, fn, *args):
        """An action of the page. The state is sent again even if nothing came of it, so its controls show the truth."""
        def run():
            try:
                fn(*args)
            finally:
                self._publish(force=True)
        self.post(run)

    @staticmethod
    def _aside(fn, *args):
        threading.Thread(target=fn, args=args, daemon=True).start()

    # ---------------------------------------------------------------- state

    def text(self, key, **args):
        return TEXTS[self.s["lang"]][key].format(**args)

    def _snapshot(self):
        ep, s, a = self.ep or {}, self.s, self._adj
        mics = [[e["guid"], e["name"]] for e in self.eps if e["active"] or e["guid"] == s["mic"]]   # also the chosen one, unplugged
        return dict(on=s["enabled"], lang=s["lang"], theme=s["theme"], filter=s["filter"], mic=s["mic"], mics=mics,
                    name=ep.get("name", ""), vol=self.vol, vol_default=config.MIC_VOL_DEFAULT, mon=self._mon is not None,
                    auto=self.auto, ver=config.VERSION, prob=self.prob or "", fixing=self.fixing,
                    manual=self.manual and self.prob in ("fx", "rate"), pick=bool(ep.get("pick")), rate=ep.get("rate"),
                    rec=self.rec, has_rec=self._audio is not None, upd=self.upd, upd_err=self.upd_err,
                    offer=self._info and dict(v=self._info["version"], notes=self._info["notes"]), note=self._note,
                    adjusted=bool(ep) and s["adjusted"] == ep["guid"],
                    adj=a and dict(step=a.step, hint=a.hint, why=a.why, tip=a.tip, voices=a.voices,
                                   vol=[self._adj_was["vol"], self.vol], filter=[self._adj_was["filter"], s["filter"]]))

    def _publish(self, force=False):
        state = self._snapshot()
        with self._pub_lock:
            if force or state != self._state:
                self._state = state
                self._rev += 1
        self._update_tray()

    def _say(self, key, **args):
        """A short message in the window."""
        self._note_id += 1
        self._note = dict(id=self._note_id, key=key, args=args)
        self._publish()

    def _notify(self, key, **args):
        """A message from the icon next to the clock."""
        if self.tray is not None:
            try:
                self.tray.notify(self.text(key, **args), config.APP_NAME)
            except Exception:  # noqa: BLE001
                pass

    def tray_state(self):
        """'paused' when the user switched blocking off, 'bad' when it is on but does not work."""
        return "paused" if not self.s["enabled"] else "bad" if self.prob else "ok"

    def _update_tray(self):
        """Icon and hover text follow the real state. Only redrawn on a change."""
        if self.tray is None:
            return
        key = (self.tray_state(), taskbar_is_light(), self.s["lang"])
        if key == self._tray_key:
            return
        try:
            self.tray.icon = tray_image(key[0], key[1])
            self.tray.title = self.text("tray_" + key[0])
            self.tray.update_menu()
            self._tray_key = key
        except Exception:  # noqa: BLE001   # tried again at the next change
            pass

    # ---------------------------------------------------------------- saving

    def _save(self):
        try:
            save_settings(self.s)
        except OSError:
            self._say("save_err")

    def _apply(self):
        """Save the settings first (always), then write the filter file. A locked filter file must not lose the settings."""
        self._cancel(self._filter_job)
        self._filter_job = None
        self._save()
        if self.prob == "no_eapo":   # nowhere to write; the window already says so
            return
        try:
            write_filters(self.s)
        except OSError:
            self._say("save_err")

    def _flush(self):
        """The slider moved a moment ago and its delayed write has not run yet: write now."""
        if self._filter_job is not None:
            self._apply()

    # ---------------------------------------------------------------- microphone

    def _start(self, first_run):
        self.after(CHECK_SEC, self._check_again)
        self.after(FIRST_UPDATE_SEC, self._daily)
        try:
            self._check(first=True)
            if first_run and self.ep:
                self.vol = mic_volume(self.ep["guid"], config.MIC_VOL_DEFAULT)
            self.auto = get_autostart()
            self._apply()
            if config.FROZEN and (first_run or self.auto):   # on for a new install; updates keep the user's choice
                self.after(AUTOSTART_SEC, self._autostart, True)
        finally:   # whatever happened, the window gets a state, and not one that says all is well
            self.prob = "missing" if self.prob is None else self.prob
            self._publish(force=True)

    def _check_again(self):
        self.after(CHECK_SEC, self._check_again)
        if not self.fixing:
            self._check()

    def _check(self, first=False):
        """Which microphone YetiNoise works on, and its state. When it changed (another one chosen, or Windows' main
        microphone changed in automatic mode) the filters are pointed at it."""
        s, old, old_ep = self.s, self.prob, self.ep
        self.eps = mic_endpoints()
        models = [e["model"] for e in self.eps if e["active"] and e.get("model")]
        s["two"] = next((m for m in models if models.count(m) > 1), s["two"])
        status, ep = mic_status(s, self.eps)
        self.prob, self.ep = "" if status == "ok" else status, ep
        renewed = bool(s["mic"] and ep and ep["guid"].lower() != s["mic"].lower())
        if renewed:
            s["mic"] = ep["guid"]   # Windows gave the chosen microphone a new entry: remember the new one
        moved = not first and (old_ep or {}).get("guid") != (ep or {}).get("guid")
        if moved or not self.prob:
            self.manual = False   # the by-hand instructions were for an earlier problem or another microphone
        if self._owed and any(e["guid"] == self._owed[0] and e["active"] for e in self.eps):
            self._turn(*self._owed)
        lost = False
        if self._adj is not None and (moved or self.prob):
            lost = self._adj.busy and (moved or self.prob == "missing")   # any other problem the first page explains
            self._end_adjusting()
        self.vol = self._volume_now(ep) if ep and self.prob != "missing" else None
        if moved or renewed or self.prob != old or (ep or {}).get("rate") != (old_ep or {}).get("rate"):
            self._dev = None   # what the last look found belongs to another microphone, or to what this one was then
        if moved or self.prob == "missing":
            self._stop_sound()
            self._stop_live()
        if not first and not moved and self.prob != old and "missing" in (old, self.prob):
            self._notify("n_gone" if self.prob == "missing" else "n_back")
        elif renewed and not first:   # on another USB port. Usually it must be attached once more
            self._notify("mic_unreg" if self.prob == "unreg" else "n_back")
        if not first and (moved or renewed or self.prob != old):
            self._apply()
        self._keep_live()
        if lost:
            self._say("fit_lost")
        self._publish()

    def _volume_now(self, ep):
        """The microphone's volume, kept for the day it is plugged into another USB port: Windows makes a new entry for it there, with a
        volume of its own, and it gets the kept one."""
        s, guid = self.s, ep["guid"]
        old = next((e for e in self.eps if e["guid"] == s["vol_mic"]), None)
        now = moved_to(old, self.eps, s["two"]) if old and s["vol"] is not None else None
        same = now is not None and now["guid"] == guid
        vol = mic_volume(guid, s["vol"]) if same else mic_volume(guid)
        if vol is None or (self._owed or [""])[0] == guid or (self._adj is not None and self._adj.busy):   # not one that is only being tried
            return vol
        if same and s["adjusted"] == old["guid"]:
            s["adjusted"] = guid
        if (s["vol_mic"], s["vol"]) != (guid, vol):
            s["vol_mic"], s["vol"] = guid, vol
            self._save()
        return vol

    def _fix(self):
        if self.fixing or not self.prob:
            return
        guid = self.ep["guid"] if self.ep else None
        if self.prob in ("no_eapo", "no_engine"):   # setup puts both back
            open_link(RELEASES_URL)
        elif self.prob == "missing" or (self.manual and self.prob in ("fx", "rate")):   # our fix does not work on this PC
            open_sound(guid if self.prob == "fx" else None)
        else:
            self.fixing = True
            self._publish()
            self._stop_sound()   # Windows' sound is restarted
            self._stop_live()
            self._aside(self._elevate, guid)

    def _elevate(self, guid):
        code = None
        try:
            code = run_elevated(f"--fix {guid}")
        finally:
            self.post(self._fixed, code)

    def _fixed(self, code):
        self.fixing = False
        self.manual = code in (3, 4)   # see main() in yetinoise.py
        self._dev = None   # Windows' sound was restarted
        self._check()
        if not self.manual:
            self._say("fix_done" if code == 0 and not self.prob else "fix_fail")

    def _set_mic(self, guid):
        eps = {e["guid"].lower(): e["guid"] for e in self.eps if e["active"]}
        guid = eps.get(guid.lower()) if guid else ""
        if guid is None or guid == self.s["mic"] or self.fixing:
            return
        self.s["mic"] = guid
        self._save()
        self._check()
        if self.prob in ("unreg", "rate"):
            self._fix()   # attach to it right away (Windows asks for approval once)

    def _set_volume(self, v):
        if self.ep and self.vol is not None:
            self.vol = mic_volume(self.ep["guid"], v)

    # ---------------------------------------------------------------- the automatic adjustment (adjust.py decides)

    def _adjust(self, what):
        """start: also again, after it failed. force: as loud as the microphone gets. leave: a result stays. undo: it does not."""
        if what == "force":
            if self._adj is not None and self._adj.why == "far":
                self._adj.force()
                self._use_result()
            return
        self._end_adjusting(undo=what == "undo")
        if what == "start":
            self._start_adjusting()

    def _start_adjusting(self):
        if not self.visible or self.fixing or self.prob or self.vol is None:
            return
        guid, sounds = self.ep["guid"], []
        level = mic_level(guid)
        if level is None:   # pulled out just now
            self._check()
            return
        self._stop_sound()
        self._keep_live()

        def room(up):
            from live import left_of   # here, for the same reason as Feed
            return left_of(sounds, up)
        self._adj = adj = Adjust(*level, lambda db: self._turn(guid, db), room)
        self._adj_was = dict(vol=self.vol, filter=self.s["filter"], adjusted=self.s["adjusted"])
        self._adj_sounds, self._adj_last = sounds, time.monotonic()
        if self._live is None:
            adj.stop("deaf")
        self._still_heard(adj)

    def _still_heard(self, adj):
        if adj is not self._adj or not adj.busy:
            return
        left = self._adj_last + DEAF_SEC - time.monotonic()
        if left > 0:
            self.after(left, self._still_heard, adj)
        else:
            adj.stop("deaf")
            self._publish()

    def _turn(self, guid, db):
        """The volume of the microphone that is adjusted. If it was pulled out, _check tries again once it is back."""
        now = mic_level(guid, db)
        self._owed = None if now else (guid, db)
        if self.ep and self.ep["guid"] == guid and self.vol is not None:
            self.vol = mic_volume(guid)
        return now[0] if now else db

    def _heard(self, sound, columns):
        """New sound of the live picture. Called on the picture's own thread."""
        adj = self._adj
        if adj is not None and adj.busy:
            self.post(self._listen, adj, sound, columns)

    def _listen(self, adj, sound, columns):
        if adj is not self._adj or not adj.busy:   # it ended in the meantime
            return
        self._adj_last = time.monotonic()
        if adj.step == "quiet":
            self._adj_sounds.append(sound)
        was = adj.step, adj.hint
        try:
            for column in columns:
                adj.hear(*column)
        except Exception:
            adj.stop("deaf")
            self._publish()
            raise
        if adj.step == "done":
            self._use_result()
        if (adj.step, adj.hint) != was:
            self._publish()

    def _use_result(self):
        """The volume is set already."""
        self._keep_filter(self._adj.filter, self.ep["guid"])

    def _keep_filter(self, v, adjusted):
        self.s["adjusted"] = adjusted
        if self.s["filter"] == v:   # not written for nothing: every write can make a short gap in the sound
            self._save()
        else:
            self.s["filter"] = v
            self._apply()

    def _end_adjusting(self, undo=False):
        """In the middle everything goes back to what it was; a result stays, unless undo."""
        adj, self._adj, self._adj_sounds = self._adj, None, []
        if adj is not None and (undo or adj.step != "done"):
            adj.back()
            if adj.step == "done":
                self._keep_filter(self._adj_was["filter"], self._adj_was["adjusted"])

    # ---------------------------------------------------------------- small choices

    def _set(self, key, v):
        if self.s[key] != v:
            self.s[key] = v
            self._publish()
            self._apply() if key == "enabled" else self._save()

    def _set_filter(self, v):
        if v != self.s["filter"]:
            self.s["filter"] = v
            self._cancel(self._filter_job)
            self._filter_job = self.after(FILTER_WAIT, self._flush)

    def _autostart(self, on):
        self.auto = on
        self._publish()   # Windows needs a moment for it
        try:
            set_autostart(on)
        except OSError:
            pass
        self.auto = get_autostart()
        if self.auto != on:
            self._say("save_err")
        self._publish()

    # ---------------------------------------------------------------- updates

    def _daily(self):
        self.after(UPDATE_SEC, self._daily)
        self._look_for_update(False)

    def _look_for_update(self, asked):
        if self.upd == "upd_dl":
            return
        if asked:
            self._asked, self.upd, self.upd_err = True, "chk", ""
            self._publish()
        if not self._looking:
            self._looking = True
            self._aside(self._ask_github)

    def _ask_github(self):
        info = error = None
        try:
            info = find_update()
        except Exception as e:  # noqa: BLE001
            error = e
        self.post(self._found, info, error)

    def _found(self, info, error):
        asked, self._asked, self._looking = self._asked, False, False
        if asked:
            self.upd = "upd_fail" if error is not None else "" if info else "upd_none"
            self.upd_err = str(error)[:200] if error is not None else ""
        if info and (asked or info["version"] != self.s["skip_version"]):
            self._info = info
            if not self.visible:
                self._notify("n_update", v=info["version"])
                self._show_window()
        self._publish()

    def _update_now(self):
        if self._info is None or self.upd == "upd_dl":
            return
        self.upd, self.upd_err = "upd_dl", ""
        self._publish()
        self._aside(self._download, self._info)

    def _download(self, info):
        try:
            install_update(info)
        except updater.UpdateVerifyError:
            self.post(self._not_updated, "upd_unsafe", "")
        except Exception as e:  # noqa: BLE001
            self.post(self._not_updated, "upd_fail", str(e)[:200])
        else:
            self.quit()

    def _not_updated(self, upd, error):
        self.upd, self.upd_err = upd, error   # the offer stays, so the user can try again
        self._publish()

    def _update_later(self):
        if self._info is None or self.upd == "upd_dl":
            return
        self.s["skip_version"] = self._info["version"]
        self._info, self.upd, self.upd_err = None, "", ""
        self._publish()
        self._save()

    # ---------------------------------------------------------------- sound: recording, playing, hearing yourself

    @staticmethod
    def _close(stream, now=True):
        if stream is not None:
            try:
                stream.abort() if now else stream.stop()   # stop: the last sound still arrives
                stream.close()
            except Exception:  # noqa: BLE001
                pass

    def _safely(self, fn):
        """fn, for the sound library to call. An error in it, or an answer where none is allowed, makes the library open a
        technical message box in front of the user. This way it is a line in error.txt, and that sound ends."""
        sd = self._sd

        def run(*args):
            try:
                fn(*args)
            except sd.CallbackStop:
                raise
            except Exception as e:  # noqa: BLE001
                text = f"sound: {fn.__name__}: {e!r}"
                if text not in self._logged:   # the picture is tried again and again
                    self._logged.add(text)
                    log_error(text)
                if args:   # the call at the end of a sound has none, and nothing left to end
                    raise sd.CallbackAbort from None
        return run

    def _find(self):
        """Look for the devices again. Every stream is closed first, because this restarts the sound library."""
        self._close_live()
        self._dev = None
        if self._sd is None:
            self._sd = load_sd()   # here, on the worker: the library belongs to the thread that loaded it
        self._dev = find_devices(self._sd, self.ep["name"] if self.ep else "")
        return self._dev

    def _find_mic(self):
        dev = self._find()
        if self.ep is None or dev["MME"] is None:
            raise OSError(self.text("mic_none"))
        return dev

    def _record(self):
        if self.rec == "rec" or not self.visible:
            return
        self._stop_sound()
        self.rec = "rec"
        self._publish()
        try:
            dev, chunks = self._find_mic(), []

            def got(indata, _frames, _time, _status):
                chunks.append(indata.copy())
            stream = self._sd.InputStream(device=dev["MME"], channels=1, samplerate=48000, blocksize=1024, dtype="float32",
                                          callback=self._safely(got))
            stream.start()
        except Exception as e:  # noqa: BLE001
            self.rec = ""
            self._say("test_err", e=str(e)[:200])
        else:
            self._rec, self._chunks = stream, chunks
            self._rec_job = self.after(REC_MAX_SEC, self._stop)
        self._keep_live()

    def _end_recording(self):
        """Close the microphone and keep what was recorded. True if there is something to play."""
        self._close(self._rec, now=False)
        self._cancel(self._rec_job)
        chunks, self._rec, self._chunks, self._rec_job, self.rec = self._chunks, None, [], None, ""
        if not chunks:
            return False
        import numpy as np
        self._audio = np.concatenate(chunks)
        return True

    def _stop(self):
        """Stop: a recording is played at once, a playback just ends."""
        if self.rec == "rec":
            if self._end_recording():
                self._start_playing()
        elif self.rec == "play":
            self._stop_sound()

    def _replay(self):
        if self._audio is not None and not self.rec and self.visible:
            self._stop_sound()
            self._start_playing()

    def _start_playing(self):
        self.rec = "play"
        self._publish()
        sd = self._sd
        try:
            out = self._find()["out"]
            audio, at = self._audio, [0]

            def give(outdata, frames, _time, _status):
                part = audio[at[0]:at[0] + frames]
                outdata[:len(part)], outdata[len(part):] = part, 0
                at[0] += frames
                if at[0] >= len(audio):
                    raise sd.CallbackStop

            def ended():
                self.post(self._played, give)
            stream = sd.OutputStream(device=out, channels=1, samplerate=48000, dtype="float32",
                                     callback=self._safely(give), finished_callback=self._safely(ended))
            self._play = (give, stream)   # give: which playback this is, a late end of an earlier one does not count
            stream.start()
        except Exception as e:  # noqa: BLE001
            self._stop_sound()
            self._say("test_err", e=str(e)[:200])
        self._keep_live()

    def _played(self, which):
        if self._play is not None and self._play[0] is which:
            self._stop_sound()
            self._publish()

    def _set_monitor(self, on):
        """Hear yourself live, through the headphones (the voice after all the filters)."""
        if not on:
            self._stop_monitor()
            return
        if self._mon is not None or self.rec or not self.visible:
            return
        try:
            dev = self._find_mic()

            def through(indata, outdata, _frames, _time, _status):
                outdata[:] = indata[:, [0] * outdata.shape[1]]
            stream = self._sd.Stream(device=(dev["MME"], dev["out"]), channels=(1, 2), samplerate=48000, latency="low",
                                     dtype="float32", callback=self._safely(through))
            stream.start()
            self._mon = stream
        except Exception as e:  # noqa: BLE001
            self._say("mon_err", e=str(e)[:200])
        self._keep_live()

    def _stop_monitor(self):
        mon, self._mon = self._mon, None
        self._close(mon)

    def _stop_sound(self):
        """End hearing yourself, a recording (what was recorded is kept) and a playback."""
        self._stop_monitor()
        if self.rec == "rec":
            self._end_recording()
        play, self._play = self._play, None
        if play is not None:
            self._close(play[1])
        self.rec = ""

    # ---------------------------------------------------------------- sound: the live picture

    def _live_ok(self):
        live, feed = self._live, self._feed   # also read by poll, from another thread
        return (live is not None and feed is not None and live.active and not feed.failed
                and time.monotonic() - feed.last < LIVE_DEAD_SEC)

    def _keep_live(self):
        """The live picture runs while the window can be seen. Called again by every check, so it comes back if it died."""
        if not self.visible or self.fixing or self.ep is None or self.prob == "missing":
            self._stop_live()
            return
        if self._live_ok():
            return
        if self._live is not None or (self._feed is not None and self._feed.failed):
            self._stop_live()
            self._dev = None   # it died: the devices may have changed
        if self.ep["rate"] not in (None, config.NEED_RATE) or not raw_ok(self.ep["guid"]):
            return   # no picture rather than a wrong one
        try:
            if self._dev is None:
                if self.rec or self._mon is not None:   # looking again would cut these off; the next check tries
                    return
                self._find()
            i = self._dev["WASAPI"]
            if i is None:
                return
            info = self._sd.query_devices(i)
            if info["default_samplerate"] != config.NEED_RATE:
                return
            from live import Feed   # here: it needs numpy, which the program next to the clock does without
            if self._feed is None:
                self._feed = Feed(self._heard)
            feed = self._feed
            feed.last = time.monotonic()

            def got(indata, _frames, _time, _status):
                feed.put(indata[:, :2].mean(axis=1))
            # all the channels it has (some laptops have four microphones): Windows refuses any other number
            live = self._sd.InputStream(device=i, channels=info["max_input_channels"],
                                        samplerate=config.NEED_RATE, blocksize=960, dtype="float32",
                                        extra_settings=raw_input_settings(self._sd), callback=self._safely(got))
            live.start()
            self._live = live
        except Exception:  # noqa: BLE001   # the page shows no picture
            self._stop_live()
            self._dev = None

    def _close_live(self):
        """Only the stream. The engine stays ready, for when it is opened again at once."""
        live, self._live = self._live, None
        self._close(live)

    def _stop_live(self):
        self._close_live()
        feed, self._feed = self._feed, None
        if feed is not None:
            feed.stop()

    # ---------------------------------------------------------------- the window comes and goes

    def show(self):
        """Open the window, or bring it to the front."""
        self.post(self._show_window)

    def _show_window(self):
        with self._lock:
            window = self.window if self._open and not self._closing else None
            if not self._open or self._closing:
                self._show.set()
        if window is not None:
            self._aside(window.raise_)

    def wait_show(self):
        """For the main thread: waits until the window should open. False when the program ends."""
        while True:
            self._show.wait()
            with self._lock:
                if self._done:
                    return False
                self._show.clear()
                if not self.quitting.is_set():
                    self._open, self._closing = True, False
                    return True

    def window_visible(self, on):
        """The window tells whether it can be seen (not hidden, not minimised)."""
        self.post(self._set_visible, on is True)

    def _set_visible(self, on):
        if on == self.visible:
            return
        self.visible = on
        if on:
            self.auto = get_autostart()
            self._check()
        else:
            if self._adj is not None and self._adj.busy:
                self._end_adjusting()
            self._stop_sound()
            self._stop_live()
            self._flush()
        self._publish()

    def window_closed(self):
        """The window is gone (told by the window, and again by run_app in case it could not)."""
        with self._lock:
            if not self._open:
                return
            self.window, self._open, self._closing = None, False, False
        self.post(self._closed)

    def _closed(self):
        self._set_visible(False)
        self._end_adjusting()
        self._audio = self._note = None
        if self.upd not in ("chk", "upd_dl"):
            self.upd = self.upd_err = ""
        self._publish()
        if self.tray is None:
            self.quit()   # there would be no way back to it
        elif not self._hidden_note and not self.quitting.is_set():
            self._hidden_note = True
            self._notify("n_hidden")

    def quit(self):
        self.quitting.set()
        self.post(self._quit)

    def _quit(self):
        if self._done:
            return
        try:
            self._end_adjusting()
            self._stop_sound()
            self._stop_live()
            self._flush()
        finally:
            window = self.window
            for end in (self.tray and self.tray.stop, window and window.destroy):
                try:
                    if end:
                        end()
                except Exception:  # noqa: BLE001
                    pass
            with self._lock:
                self._done = True
            self._show.set()

    def toggle(self):
        """The menu of the icon next to the clock."""
        self.post(lambda: self._set("enabled", not self.s["enabled"]))

    # ---------------------------------------------------------------- what the page may call. Bad input is ignored.

    def boot(self):
        self._take_columns()   # old ones, from before this page
        with self._pub_lock:
            return {"texts": TEXTS, "langs": LANG_NAMES, "rtl": list(RTL_LANGS), "state": self._state}

    def poll(self, rev=None):
        with self._pub_lock:
            now, state = self._rev, self._state
        same, adj = type(rev) is int and rev == now, self._adj
        return {"rev": now, "state": None if same else state, "cols": self._take_columns(), "live": self._live_ok(),
                "part": 0 if adj is None else adj.part}

    def _take_columns(self):
        feed = self._feed
        return feed.take() if feed is not None else []

    def _nothing(self):
        pass

    def set_on(self, v):
        self._act(self._set, "enabled", v) if type(v) is bool else self._act(self._nothing)

    def set_lang(self, v):
        self._act(self._set, "lang", v) if isinstance(v, str) and v in TEXTS else self._act(self._nothing)

    def set_theme(self, v):
        self._act(self._set, "theme", v) if v in THEMES else self._act(self._nothing)

    def set_filter(self, v):
        self._act(self._set_filter, v) if _whole(v, 0, 100) else self._act(self._nothing)

    def set_mic(self, v):
        self._act(self._set_mic, v) if isinstance(v, str) else self._act(self._nothing)

    def set_volume(self, v):
        self._act(self._set_volume, v) if _whole(v, 0, 100) else self._act(self._nothing)

    def reset_volume(self):
        self._act(self._set_volume, config.MIC_VOL_DEFAULT)

    def adjust(self, v):
        self._act(self._adjust, v) if v in ("start", "force", "leave", "undo") else self._act(self._nothing)

    def set_autostart(self, v):
        self._act(self._autostart, v) if type(v) is bool else self._act(self._nothing)

    def fix(self):
        self._act(self._fix)

    def check_update(self):
        self._act(self._look_for_update, True)

    def update_now(self):
        self._act(self._update_now)

    def update_later(self):
        self._act(self._update_later)

    def record(self):
        self._act(self._record)

    def stop(self):
        self._act(self._stop)

    def replay(self):
        self._act(self._replay)

    def set_monitor(self, v):
        self._act(self._set_monitor, v) if type(v) is bool else self._act(self._nothing)

    def coffee(self):
        self.post(open_link, config.DONATE_URL)

    def minimize(self):
        window = self.window
        if window is not None:
            self._aside(window.minimize)

    def close(self):
        """Close to the clock. Not on the worker, so the window goes at once even while something slow runs."""
        with self._lock:
            window, self._closing = self.window, self._open
        if window is not None:
            self._aside(window.destroy)

    def ready(self):
        """The page has drawn itself. The window shows itself then, so there is nothing to do here."""
