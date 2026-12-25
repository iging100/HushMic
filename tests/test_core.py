"""Tests for src\\core.py: the program's state and actions. Nothing here touches the PC: files, registry, microphone,
speakers, elevation, internet and links are all replaced.   Run:  python -m unittest discover tests"""
import json
import os
import socket
import sys
import threading
import time
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import core as core_module  # noqa: E402
import live  # noqa: E402
import updater  # noqa: E402
import yetinoise  # noqa: E402
from texts import TEXTS  # noqa: E402

KEYS = {"on", "lang", "theme", "filter", "mic", "mics", "name", "vol", "vol_default", "mon", "auto", "ver", "prob", "fixing",
        "manual", "pick", "rate", "rec", "has_rec", "upd", "upd_err", "offer", "note", "adj", "adjusted"}
METHODS = ("set_on", "set_lang", "set_theme", "set_filter", "set_mic", "set_volume", "set_autostart", "set_monitor", "poll", "adjust")
INFO = dict(version="9.0.0", notes="new <b>things</b>", url="https://github.com/x.exe", sha256="0" * 64)


def mic(guid="{a}", name="Mic A", **more):
    return dict(dict(guid=guid, name=name, active=True, rate=48000, registered=True, inst="", fx="ok", pick=False), **more)


class Stream:
    def __init__(self, sd, kind, kw):
        self.sd, self.kind, self.kw, self.active = sd, kind, kw, False

    def start(self):
        self.active = True
        self.sd.log.append("open " + self.kind)

    def _end(self):
        if self.active:
            self.active = False
            self.sd.log.append("close " + self.kind)
            if self.kw.get("finished_callback"):
                self.sd.answers.append(self.kw["finished_callback"]())
    stop = abort = close = _end


class Sound:
    """Stands in for the sound library."""
    class CallbackStop(Exception):
        pass

    def __init__(self):
        self.log, self.fail, self.streams, self.answers = [], set(), [], []

    def _make(self, kind, kw):
        if kind in self.fail:
            raise OSError("busy")
        self.streams.append(Stream(self, kind, kw))
        return self.streams[-1]

    def InputStream(self, **kw):  # noqa: N802
        return self._make("live" if kw.get("extra_settings") else "rec", kw)

    def OutputStream(self, **kw):  # noqa: N802
        return self._make("play", kw)

    def Stream(self, **kw):  # noqa: N802
        return self._make("mon", kw)

    def query_devices(self, i):
        return {"max_input_channels": 2, "default_samplerate": 48000.0}

    def now(self):
        return sorted(s.kind for s in self.streams if s.active)

    def last(self, kind):
        return [s for s in self.streams if s.kind == kind][-1]


class Engine:
    """Stands in for live.Live: one column for every 20 ms block."""
    def __init__(self, dll=None):
        pass

    def feed(self, sound):
        assert sound.ndim == 1
        top = round(float(np.abs(sound).max()), 3)
        return [(top, 0.0, top)] * (len(sound) // 960)

    def close(self):
        pass


class Window:
    def __init__(self, calls):
        self.calls = calls

    def raise_(self):
        self.calls.append("raise")

    def minimize(self):
        self.calls.append("minimize")

    def destroy(self):
        self.calls.append("destroy")


class Tray:
    def __init__(self, calls):
        self.calls, self.said, self.icon, self.title = calls, [], None, ""

    def notify(self, text, title):
        self.said.append(text)

    def update_menu(self):
        pass

    def stop(self):
        self.calls.append("tray stop")


class Base(unittest.TestCase):
    def setUp(self):
        self.calls, self.sd = [], Sound()
        self.eps, self.eapo, self.auto, self.volume = [mic(), mic("{b}", "Mic B")], True, False, 70
        self.saved = None
        self.elevated = threading.Event()    # the administrator prompt is answered when this is set
        self.elevated.set()
        self.code = 0

        def status(s, eps=None):
            ep = next((e for e in self.eps if e["guid"] == s["mic"]), self.eps[0] if self.eps else None)
            if not self.eapo:
                return "no_eapo", ep
            if ep is None or not ep["active"]:
                return "missing", ep
            if not ep["registered"]:
                return "unreg", ep
            return ("fx" if ep["fx"] != "ok" else "rate" if ep["rate"] != 48000 else "ok"), ep

        def volume(guid, value=None):
            if value is not None:
                self.volume = value
                self.calls.append(("volume", guid, value))
            return self.volume

        def level(guid, db=None):   # half a dB for every percent; 70% is 0
            if not any(e["guid"] == guid and e["active"] for e in self.eps):
                return None
            if db is not None:
                volume(guid, round(70 + 2 * db))
            return (self.volume - 70) / 2, -35.0, 15.0

        def autostart(on):
            self.auto = on
            self.calls.append(("autostart", on))

        def elevate(args):
            self.calls.append(("elevate", args))
            self.elevated.wait(5)
            return self.code

        def save(s):
            self.saved = dict(s)
            self.calls.append("save")
        self.find = mock.Mock(return_value={"MME": 1, "WASAPI": 2, "out": 3})
        for name, fake in dict(
                mic_endpoints=lambda: [dict(e) for e in self.eps], mic_status=status, mic_volume=volume, mic_level=level,
                find_devices=self.find, raw_ok=lambda guid: True, raw_input_settings=lambda sd: "raw",
                load_sd=lambda: self.sd, get_autostart=lambda: self.auto, set_autostart=autostart, run_elevated=elevate,
                save_settings=save, write_filters=lambda s: self.calls.append(("filters", s["enabled"], s["filter"])),
                find_update=mock.Mock(return_value=None), install_update=mock.Mock(),
                open_link=lambda url: self.calls.append(("link", url)),
                open_sound=lambda guid: self.calls.append(("sound settings", guid)),
                tray_image=lambda state, light: state, taskbar_is_light=lambda: False,
                log_error=lambda text: self.calls.append(("error", text)),
                FILTER_WAIT=0.05, CHECK_SEC=3600, FIRST_UPDATE_SEC=3600).items():
            p = mock.patch.object(core_module, name, fake)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(live, "Live", Engine)
        p.start()
        self.addCleanup(p.stop)

    def make(self, first_run=False, window=True, tray=True, **settings):
        s = {"enabled": True, "lang": "he", "skip_version": "", "theme": "dark", "mic": "", "filter": 50, "adjusted": "", "vol": None, "vol_mic": "", "two": "",
             **settings}
        self.core = c = core_module.Core(s, first_run)
        self.addCleanup(self.end, c)
        if tray:
            c.tray = Tray(self.calls)
        self.wait()
        if window:
            c.show()
            self.assertTrue(c.wait_show())
            c.window = Window(self.calls)
            c.window_visible(True)
            self.wait()
        self.calls.clear()
        return c

    def end(self, c):
        c.quit()
        while c.wait_show():
            pass
        self.assertEqual([x for x in self.calls if x[0] == "error"], [])
        self.assertEqual(set(getattr(self.sd, "answers", ())) - {None}, set())   # see _safely in core.py

    def wait(self):
        """Until everything asked so far is done."""
        e = threading.Event()
        self.core.post(e.set)
        self.assertTrue(e.wait(5))

    def until(self, test):
        end = time.monotonic() + 5
        while not test():
            self.assertLess(time.monotonic(), end, "too late")
            time.sleep(0.005)
        self.wait()

    @property
    def state(self):
        return self.core.poll(None)["state"]

    def filters(self):
        return [c for c in self.calls if c[0] == "filters"]


class State(Base):
    def test_shape(self):
        c = self.make()
        b = c.boot()
        self.assertEqual(set(b), {"texts", "langs", "rtl", "state"})
        s = b["state"]
        self.assertEqual(set(s), KEYS)
        self.assertEqual((s["on"], s["lang"], s["theme"], s["filter"], s["mic"], s["name"], s["vol"], s["prob"], s["note"], s["offer"]),
                         (True, "he", "dark", 50, "", "Mic A", 70, "", None, None))
        self.assertEqual(s["mics"], [["{a}", "Mic A"], ["{b}", "Mic B"]])
        json.dumps(b), json.dumps(c.poll(0))

    def test_poll_sends_the_state_only_when_it_is_new(self):
        c = self.make()
        p = c.poll(0)
        self.assertEqual(set(p), {"rev", "state", "cols", "live", "part"})
        self.assertIsNone(c.poll(p["rev"])["state"])
        c.set_on(False)
        self.wait()
        self.assertFalse(c.poll(p["rev"])["state"]["on"])

    def test_a_quiet_check_is_not_news(self):
        c = self.make()
        rev = c.poll(0)["rev"]
        c.post(c._check)
        self.wait()
        self.assertEqual(c.poll(0)["rev"], rev)

    def test_bad_input_changes_nothing_but_answers(self):
        c = self.make()
        before = self.state
        for name in METHODS:
            for bad in (None, "x", 7.5, float("nan"), -1, 101, 10 ** 30, [], [1], {}, {"a": 1}, "{zzz}", "DARK"):
                getattr(c, name)(bad)
        for bad in (0, 1, "true"):
            for name in ("set_on", "set_autostart", "set_monitor"):
                getattr(c, name)(bad)
        for bad in (True, False):   # in Python these are numbers too
            for name in ("set_filter", "set_volume", "set_mic", "set_lang", "set_theme"):
                getattr(c, name)(bad)
        rev = c.poll(0)["rev"]
        c.set_theme("pink")
        self.wait()
        time.sleep(0.1)
        self.wait()
        self.assertEqual(self.state, before)
        self.assertEqual(self.calls, [])
        self.assertGreater(c.poll(0)["rev"], rev)   # the page puts its control back

    def test_an_error_does_not_stop_the_program(self):
        c = self.make()
        c.post(lambda: 1 / 0)
        c.set_on(False)
        self.wait()
        self.assertFalse(self.state["on"])
        self.assertTrue(any(x[0] == "error" for x in self.calls))
        self.calls.clear()

    def test_a_failed_first_look_does_not_say_all_is_well(self):
        with mock.patch.object(core_module, "mic_status", side_effect=ValueError):
            self.make(window=False)
            self.assertEqual(self.state["prob"], "missing")
        self.addCleanup(self.calls.clear)
        self.calls.clear()

    def test_first_run_sets_the_volume_only_once(self):
        self.make(first_run=True, window=False)
        self.assertEqual(self.volume, 90)
        self.volume = 40
        self.make(window=False)
        self.assertEqual(self.volume, 40)

    def test_start_with_windows_at_the_first_start_of_the_installed_program(self):
        with mock.patch.object(core_module.config, "FROZEN", True), mock.patch.object(core_module, "AUTOSTART_SEC", 0):
            self.make(window=False)
            self.until(lambda: True)
            self.assertFalse(self.auto)   # an update keeps the choice "off"
            self.make(first_run=True, window=False)
            self.until(lambda: self.auto)


class Choices(Base):
    def test_on_and_off(self):
        c = self.make()
        c.set_on(False)
        self.wait()
        self.assertEqual((self.state["on"], self.saved["enabled"], self.filters()), (False, False, [("filters", False, 50)]))
        self.assertEqual((c.tray.icon, c.tray.title), ("paused", TEXTS["he"]["tray_paused"]))
        c.toggle()
        self.wait()
        self.assertTrue(self.state["on"])
        self.assertEqual(c.tray.icon, "ok")

    def test_the_new_state_is_shown_before_a_slow_write(self):
        c, gate, entered = self.make(), threading.Event(), threading.Event()
        self.addCleanup(gate.set)

        def slow(s):
            entered.set()
            gate.wait(5)
        with mock.patch.object(core_module, "write_filters", slow):
            c.set_on(False)
            self.assertTrue(entered.wait(5))
            self.assertFalse(self.state["on"])
            gate.set()
            self.wait()

    def test_theme_and_language(self):
        c = self.make()
        c.set_theme("light")
        c.set_lang("ru")
        self.wait()
        self.assertEqual((self.state["theme"], self.state["lang"]), ("light", "ru"))
        self.assertEqual((self.saved["theme"], self.saved["lang"]), ("light", "ru"))
        self.assertEqual(c.tray.title, TEXTS["ru"]["tray_ok"])

    def test_filter_is_written_once_the_hand_rests(self):
        c = self.make()
        for v in range(60, 81):
            c.set_filter(v)
        self.wait()
        self.assertEqual((self.state["filter"], self.filters()), (80, []))
        self.until(self.filters)
        time.sleep(0.1)
        self.wait()
        self.assertEqual((self.filters(), self.saved["filter"]), ([("filters", True, 80)], 80))

    def test_every_filter_value_can_be_chosen(self):
        c = self.make()   # the page makes the middle easy to hit with the mouse; the arrow keys go one by one
        for v in (51, 52, 49, 48, 50):
            c.set_filter(v)
            self.wait()
            self.assertEqual(self.state["filter"], v)

    def test_a_waiting_filter_is_saved_when_hiding_and_quitting(self):
        with mock.patch.object(core_module, "FILTER_WAIT", 3600):
            c = self.make()
            c.set_filter(10)
            c.window_visible(False)
            self.wait()
            self.assertEqual(self.filters(), [("filters", True, 10)])
            c.set_filter(90)
            c.quit()
            self.assertFalse(c.wait_show())
            self.assertEqual(self.filters()[1:], [("filters", True, 90)])

    def test_failed_save_is_told_each_time(self):
        c = self.make()
        with mock.patch.object(core_module, "write_filters", side_effect=OSError):
            c.set_on(False)
            self.wait()
            n = self.state["note"]
            self.assertEqual(n["key"], "save_err")
            self.assertFalse(self.saved["enabled"])   # a locked filter file does not lose the settings
            c.set_on(True)
            self.wait()
            self.assertNotEqual(self.state["note"]["id"], n["id"])

    def test_choosing_a_microphone_moves_the_filters(self):
        c = self.make()
        c.set_mic("{b}")
        self.wait()
        self.assertEqual((self.state["mic"], self.state["name"], self.saved["mic"], len(self.filters())), ("{b}", "Mic B", "{b}", 1))
        c.set_mic("{b}")
        self.wait()
        self.assertEqual(len(self.filters()), 1)
        c.set_mic("")
        self.wait()
        self.assertEqual((self.state["mic"], self.state["name"]), ("", "Mic A"))

    def test_choosing_an_unconnected_microphone_connects_it(self):
        self.eps[1]["registered"] = False
        c = self.make()
        c.set_mic("{b}")
        self.wait()
        self.assertIn(("elevate", "--fix {b}"), self.calls)

    def test_main_microphone_changed_in_windows(self):
        c = self.make()
        self.eps.reverse()
        c.post(c._check)
        self.wait()
        self.assertEqual((self.state["name"], len(self.filters())), ("Mic B", 1))

    def test_unplugged_and_back(self):
        c = self.make()
        self.eps[0]["active"] = False
        c.post(c._check)
        self.wait()
        self.assertEqual((self.state["prob"], self.state["vol"], c.tray.icon), ("missing", None, "bad"))
        self.eps[0]["active"] = True
        c.post(c._check)
        self.wait()
        self.assertEqual(c.tray.said, [TEXTS["he"]["n_gone"], TEXTS["he"]["n_back"]])

    def test_chosen_microphone_stays_in_the_list_when_unplugged(self):
        self.eps[1]["active"] = False
        self.make(mic="{b}")
        self.assertIn(["{b}", "Mic B"], self.state["mics"])

    def test_volume(self):
        c = self.make()
        c.set_volume(35)
        self.wait()
        self.assertEqual((self.state["vol"], self.calls), (35, [("volume", "{a}", 35)]))
        c.reset_volume()
        self.wait()
        self.assertEqual(self.state["vol"], self.state["vol_default"])
        self.volume = 12   # moved in Windows' own settings
        c.post(c._check)
        self.wait()
        self.assertEqual(self.state["vol"], 12)

    def test_volume_without_a_microphone(self):
        self.eps = []
        c = self.make()
        c.set_volume(35)
        c.reset_volume()
        self.wait()
        self.assertEqual((self.state["vol"], self.state["name"], self.calls), (None, "", []))

    def test_autostart_shows_what_really_happened(self):
        c = self.make()
        c.set_autostart(True)
        self.wait()
        self.assertTrue(self.state["auto"])
        with mock.patch.object(core_module, "set_autostart", side_effect=OSError):
            c.set_autostart(False)
            self.wait()
        self.assertEqual((self.state["auto"], self.state["note"]["key"]), (True, "save_err"))

    def test_coffee_and_minimize(self):
        c = self.make()
        c.coffee()
        c.minimize()
        self.until(lambda: len(self.calls) == 2)
        self.assertEqual(set(self.calls), {("link", core_module.config.DONATE_URL), "minimize"})


class Problems(Base):
    def press(self, **ep):
        self.eps[0].update(ep)
        c = self.make()
        self.assertEqual(c.tray.icon, "bad" if self.state["prob"] else "ok")
        c.fix()
        self.wait()
        return c

    def test_our_fix(self):
        for ep, prob in (({"registered": False}, "unreg"), ({"fx": "off"}, "fx"), ({"rate": 44100}, "rate")):
            with self.subTest(prob):
                self.eps, self.sd = [mic()], Sound()
                self.elevated.clear()
                c = self.press(**ep)
                self.assertEqual((self.state["prob"], self.state["fixing"]), (prob, True))
                self.assertEqual(self.sd.now(), [])   # Windows' sound is about to restart
                c.fix()   # a second press while Windows asks
                self.wait()
                self.assertEqual(self.calls, [("elevate", "--fix {a}")])
                self.eps = [mic()]
                self.elevated.set()
                self.until(lambda: not self.state["fixing"])
                self.assertEqual((self.state["prob"], self.state["note"]["key"]), ("", "fix_done"))

    def test_refused_or_useless_fix(self):
        for code in (None, 1, 0):
            with self.subTest(code):
                self.code = code
                self.press(registered=False)
                self.until(lambda: not self.state["fixing"])
                self.assertEqual((self.state["prob"], self.state["note"]["key"]), ("unreg", "fix_fail"))

    def test_by_hand_when_our_fix_does_not_work(self):
        for code, ep in ((3, {"rate": 44100}), (4, {"fx": "other", "pick": True})):
            with self.subTest(code):
                self.eps, self.code = [mic()], code
                c = self.press(**ep)
                self.until(lambda: not self.state["fixing"])
                s = self.state
                self.assertEqual((s["manual"], s["note"], s["pick"], s["rate"]), (True, None, "pick" in ep, ep.get("rate", 48000)))
                self.calls.clear()
                c.fix()
                self.wait()
                self.assertEqual(self.calls, [("sound settings", "{a}" if code == 4 else None)])
                self.eps = [mic()]
                c.post(c._check)
                self.wait()
                self.assertFalse(self.state["manual"])

    def test_no_microphone(self):
        self.eps = []
        c = self.make()
        self.assertEqual(self.state["prob"], "missing")
        c.fix()
        self.wait()
        self.assertEqual(self.calls, [("sound settings", None)])

    def test_missing_part_opens_the_download_page(self):
        self.eapo = False
        self.press()
        self.assertEqual(self.state["prob"], "no_eapo")
        self.assertEqual(self.calls, [("link", core_module.RELEASES_URL)])

    def test_no_problem_no_action(self):
        self.press()
        self.assertEqual(self.calls, [])

    def test_no_eapo_is_not_also_a_save_error(self):
        self.eapo = False
        c = self.make()
        with mock.patch.object(core_module, "write_filters", side_effect=OSError):
            c.set_on(False)
            self.wait()
        self.assertIsNone(self.state["note"])


class Updates(Base):
    def test_nothing_new_and_failure(self):
        c = self.make()
        c.check_update()
        self.until(lambda: self.state["upd"] == "upd_none")
        core_module.find_update.side_effect = OSError("no net")
        c.check_update()
        self.until(lambda: self.state["upd"] == "upd_fail")
        self.assertEqual(self.state["upd_err"], "no net")

    def test_offer_skip_and_ask_again(self):
        core_module.find_update.return_value = INFO
        c = self.make()
        c.check_update()
        self.until(lambda: self.state["offer"])
        self.assertEqual((self.state["offer"], self.state["upd"]), ({"v": "9.0.0", "notes": INFO["notes"]}, ""))
        c.update_later()
        self.wait()
        self.assertEqual((self.state["offer"], self.saved["skip_version"]), (None, "9.0.0"))
        c.post(c._look_for_update, False)
        self.until(lambda: not c._looking)
        self.assertIsNone(self.state["offer"])   # by itself it does not come back
        c.check_update()
        self.until(lambda: self.state["offer"])

    def test_found_while_hidden_opens_the_window(self):
        core_module.find_update.return_value = INFO
        c = self.make(window=False)
        c.post(c._look_for_update, False)
        self.assertTrue(c.wait_show())
        self.assertEqual(c.tray.said, [TEXTS["he"]["n_update"].format(v="9.0.0")])

    def test_quiet_check_says_nothing(self):
        core_module.find_update.side_effect = OSError
        c = self.make()
        c.post(c._look_for_update, False)
        self.until(lambda: not c._looking)
        self.assertEqual(self.state["upd"], "")

    def offered(self):
        core_module.find_update.return_value = INFO
        c = self.make()
        c.check_update()
        self.until(lambda: self.state["offer"])
        return c

    def test_download_failures_keep_the_offer(self):
        c = self.offered()
        for error, upd in ((OSError("cut"), "upd_fail"), (updater.UpdateVerifyError(), "upd_unsafe")):
            core_module.install_update.side_effect = error
            c.update_now()
            self.until(lambda: self.state["upd"] == upd)
            self.assertTrue(self.state["offer"])
        self.assertFalse(c.quitting.is_set())

    def test_update_now_downloads_once_and_quits(self):
        c, gate = self.offered(), threading.Event()
        self.addCleanup(gate.set)
        core_module.install_update.side_effect = lambda info: gate.wait(5)
        c.update_now()
        c.update_now()
        c.update_later()
        c.check_update()
        self.wait()
        self.assertEqual((self.state["upd"], bool(self.state["offer"])), ("upd_dl", True))
        gate.set()
        self.assertFalse(c.wait_show())
        core_module.install_update.assert_called_once_with(INFO)

    def test_update_now_without_an_offer(self):
        c = self.make()
        c.update_now()
        c.update_later()
        self.wait()
        core_module.install_update.assert_not_called()
        self.assertEqual(self.calls, [])


class Recording(Base):
    def talk(self, value=0.5, n=960):
        self.sd.last("rec").kw["callback"](np.full((n, 1), value, np.float32), n, None, None)

    def recorded(self):
        c = self.make()
        c.record()
        self.wait()
        self.talk()
        c.stop()
        self.wait()
        return c

    def test_record_stop_play_and_again(self):
        c = self.make()
        c.record()
        self.wait()
        self.assertEqual((self.state["rec"], self.sd.now()), ("rec", ["live", "rec"]))   # the picture goes on
        self.assertEqual(self.sd.last("rec").kw["device"], 1)
        self.talk()
        self.talk(0.25, 100)
        c.stop()
        self.wait()
        self.assertEqual((self.state["rec"], self.state["has_rec"], self.sd.now()), ("play", True, ["live", "play"]))
        play, out = self.sd.last("play"), np.zeros((2000, 1), np.float32)
        with self.assertRaises(self.sd.CallbackStop):
            play.kw["callback"](out, 2000, None, None)
        self.assertEqual((out[0, 0], out[1000, 0], out[1100, 0]), (0.5, 0.25, 0))
        play._end()
        self.wait()
        self.assertEqual(self.state["rec"], "")
        c.replay()
        self.wait()
        self.assertEqual(self.state["rec"], "play")
        c.stop()
        self.wait()
        self.assertEqual((self.state["rec"], self.state["has_rec"], self.sd.now()), ("", True, ["live"]))

    def test_record_while_playing(self):
        c = self.recorded()
        c.record()
        self.wait()
        self.assertEqual((self.state["rec"], self.sd.now()), ("rec", ["live", "rec"]))

    def test_an_old_ending_does_not_end_a_new_playback(self):
        c = self.recorded()
        old = self.sd.last("play")
        c.stop()
        c.replay()
        self.wait()
        old.kw["finished_callback"]()
        self.wait()
        self.assertEqual(self.state["rec"], "play")

    def test_nothing_to_stop_or_replay(self):
        c = self.make()
        c.stop()
        c.replay()
        self.wait()
        self.assertEqual((self.state["rec"], self.sd.now()), ("", ["live"]))
        c.record()
        c.stop()   # before any sound came
        self.wait()
        self.assertEqual((self.state["rec"], self.state["has_rec"]), ("", False))

    def test_stops_by_itself(self):
        with mock.patch.object(core_module, "REC_MAX_SEC", 0.05):
            c = self.make()
            c.record()
            self.wait()
            self.talk()
            self.until(lambda: self.state["rec"] == "play")

    def test_errors_are_told(self):
        c = self.make()
        self.sd.fail = {"rec"}
        c.record()
        self.wait()
        self.assertEqual((self.state["rec"], self.state["note"]["key"], self.state["note"]["args"]), ("", "test_err", {"e": "busy"}))
        self.assertEqual(self.sd.now(), ["live"])
        self.find.return_value = {"MME": None, "WASAPI": 2, "out": 3}
        c.record()
        self.wait()
        self.assertEqual(self.state["note"]["args"], {"e": TEXTS["he"]["mic_none"]})
        self.sd.fail = {"mon"}
        self.find.return_value = {"MME": 1, "WASAPI": 2, "out": 3}
        c.set_monitor(True)
        self.wait()
        self.assertEqual((self.state["mon"], self.state["note"]["key"]), (False, "mon_err"))

    def test_monitor(self):
        c = self.make()
        c.set_monitor(True)
        self.wait()
        self.assertEqual((self.state["mon"], self.sd.now()), (True, ["live", "mon"]))
        self.assertEqual(self.sd.last("mon").kw["device"], (1, 3))
        out = np.zeros((4, 2), np.float32)
        self.sd.last("mon").kw["callback"](np.full((4, 1), 0.5, np.float32), out, 4, None, None)
        self.assertTrue((out == 0.5).all())
        c.record()   # turns it off first
        self.wait()
        self.assertEqual((self.state["mon"], self.state["rec"], self.sd.now()), (False, "rec", ["live", "rec"]))
        c.set_monitor(True)
        self.wait()
        self.assertEqual((self.state["mon"], self.state["rec"]), (False, "rec"))
        self.talk()
        c.stop()
        c.set_monitor(True)
        self.wait()
        self.assertEqual((self.state["mon"], self.state["rec"]), (False, "play"))
        c.stop()
        c.set_monitor(True)
        c.set_monitor(False)
        self.wait()
        self.assertEqual((self.state["mon"], self.sd.now()), (False, ["live"]))

    def test_the_device_list_is_read_with_everything_closed(self):
        c = self.make()
        open_then = []
        self.find.side_effect = lambda *a: open_then.append(self.sd.now()) or {"MME": 1, "WASAPI": 2, "out": 3}
        c.set_monitor(True)
        c.record()
        self.wait()
        self.talk()
        c.stop()
        self.wait()
        self.assertEqual(open_then, [[], [], []])

    def test_hiding_stops_everything(self):
        c = self.recorded()
        for start in (c.replay, c.record, lambda: c.set_monitor(True)):
            c.window_visible(True)
            c.stop()
            start()
            self.wait()
            self.assertEqual(len(self.sd.now()), 2)
            c.window_visible(False)
            self.wait()
            self.assertEqual((self.sd.now(), self.state["rec"], self.state["mon"]), ([], "", False))
        c.record()
        c.replay()
        c.set_monitor(True)
        self.wait()
        self.assertEqual(self.sd.now(), [])   # a late click of a hidden page

    def test_unplugging_ends_a_recording(self):
        c = self.make()
        c.record()
        self.wait()
        self.eps[0]["active"] = False
        c.post(c._check)
        self.wait()
        self.assertEqual((self.state["rec"], self.sd.now()), ("", []))


class LivePicture(Base):
    def feed(self, value=0.5, n=960):
        self.sd.last("live").kw["callback"](np.full((n, 2), value, np.float32), n, None, None)

    def test_columns_arrive_once(self):
        c, got = self.make(), []
        kw = self.sd.last("live").kw
        self.assertEqual((kw["device"], kw["samplerate"], kw["extra_settings"]), (2, 48000, "raw"))
        self.feed()
        self.feed(0.25)
        self.until(lambda: got.extend(c.poll(0)["cols"]) or len(got) == 2)
        self.assertEqual(got, [[0.5, 0.0], [0.25, 0.0]])
        self.assertEqual((c.poll(0)["cols"], c.poll(0)["live"]), ([], True))

    def test_never_a_guess(self):
        for why in ("not raw", "no wasapi", "44100", "device 44100", "cannot open"):
            with self.subTest(why):
                self.eps, self.sd = [mic(rate=44100 if why == "44100" else 48000)], Sound()
                self.find.return_value = {"MME": 1, "WASAPI": None if why == "no wasapi" else 2, "out": 3}
                self.sd.fail = {"live"} if why == "cannot open" else set()
                if why == "device 44100":
                    self.sd.query_devices = lambda i: {"max_input_channels": 1, "default_samplerate": 44100.0}
                with mock.patch.object(core_module, "raw_ok", lambda guid: why != "not raw"):
                    c = self.make()
                    self.assertEqual((c.poll(0)["live"], c.poll(0)["cols"], self.sd.now()), (False, [], []))

    def test_runs_only_while_visible(self):
        c = self.make(window=False)
        self.assertEqual(self.sd.streams, [])
        c.window_visible(True)
        self.wait()
        self.assertEqual(self.sd.now(), ["live"])
        c.window_visible(False)
        self.wait()
        self.assertEqual((self.sd.now(), c.poll(0)["live"]), ([], False))
        c.post(c._check)
        self.wait()
        self.assertEqual(self.sd.now(), [])

    def test_comes_back_after_it_died(self):
        c = self.make()
        self.sd.last("live").active = False
        self.assertFalse(c.poll(0)["live"])
        c.post(c._check)
        self.wait()
        self.assertEqual((self.sd.now(), c.poll(0)["live"]), (["live"], True))

    def test_silent_death_is_noticed(self):
        with mock.patch.object(core_module, "LIVE_DEAD_SEC", 0.05):
            c = self.make()
            time.sleep(0.1)
            self.assertFalse(c.poll(0)["live"])
            c.post(c._check)
            self.wait()
            self.assertEqual(len(self.sd.streams), 2)

    def test_dead_picture_does_not_disturb_a_recording(self):
        c = self.make()
        c.record()
        self.wait()
        self.sd.last("live").active = False
        c.post(c._check)
        self.wait()
        self.assertEqual((self.state["rec"], self.sd.now()), ("rec", ["rec"]))

    def test_engine_that_does_not_start(self):
        with mock.patch.object(live, "Live", side_effect=OSError):
            c = self.make()
            self.until(lambda: not c.poll(0)["live"])


class Adjusting(Base):
    """The automatic adjustment. What it decides is tested in test_adjust.py; here is what the program does with it."""
    ROOM, VOICES, FAR, WEAK, GOOD, TORN = .0002, .003, .004, 10 ** (-35 / 20), 10 ** (-23 / 20), 1.0

    def setUp(self):
        super().setUp()

        class Filter(Engine):
            def feed(self, sound):
                return [(b, b if b > .002 else 0.0, t) for b, _, t in super().feed(sound)]
        p = mock.patch.object(live, "Live", Filter)
        p.start()
        self.addCleanup(p.stop)

    def hear(self, value, seconds):
        """This much sound from the microphone, and louder or weaker if the volume is not at 70% any more."""
        for _ in range(round(seconds / .1)):
            now = min(1.0, value * 10 ** ((self.volume - 70) / 40))
            self.sd.last("live").kw["callback"](np.full((4800, 2), now, np.float32), 4800, None, None)
            end, columns = time.monotonic() + 5, 0
            while (columns := columns + len(self.core.poll(0)["cols"])) < 5:
                self.assertLess(time.monotonic(), end, "the sound did not arrive")
                time.sleep(.0002)   # lets the other threads work
            self.wait()

    def start(self, quiet=None, speech=None, seconds=5.2, **settings):
        """Start it, with these loudnesses for the quiet seconds and for the speech."""
        c = self.make(**settings)
        c.adjust("start")
        self.wait()
        if quiet is not None:
            self.hear(quiet, 3.7)
        if speech is not None:
            self.hear(speech, seconds)
        return c

    def end_it(self, how="leave"):
        self.core.adjust(how)
        self.wait()

    @property
    def adj(self):
        return self.state["adj"]

    def test_from_start_to_finish(self):
        c = self.start()
        self.assertEqual(self.adj, dict(step="quiet", hint="", why="", tip="", voices="", vol=[70, 70], filter=[50, 50]))
        self.assertIs(self.state["adjusted"], False)
        self.hear(self.ROOM, 3.7)
        self.assertEqual(self.adj["step"], "talk")
        self.hear(self.WEAK, 5.2)
        self.assertEqual(self.adj, dict(step="done", hint="", why="", tip="", voices="", vol=[70, 94], filter=[50, 50]))
        self.assertEqual(self.calls, [("volume", "{a}", 94), "save"])   # the filter file is not touched for nothing
        self.assertEqual((self.state["adjusted"], self.state["vol"], self.saved["adjusted"]), (True, 94, "{a}"))
        self.end_it()
        self.assertEqual((self.adj, self.volume, self.state["adjusted"]), (None, 94, True))
        c.set_mic("{b}")
        self.wait()
        self.assertIs(self.state["adjusted"], False)   # that one was not

    def test_the_way_there_is_told_without_a_new_state(self):
        c = self.start()
        self.hear(self.ROOM, .6)
        p = c.poll(0)
        self.assertEqual(p["part"], 0)
        self.hear(self.ROOM, 1.5)
        q = c.poll(0)
        self.assertEqual((q["rev"], q["part"]), (p["rev"], .5))
        self.end_it()
        self.assertEqual(c.poll(0)["part"], 0)

    def test_voices_move_the_slider(self):
        self.start(self.VOICES, self.GOOD, filter=30)
        self.assertEqual((self.adj["voices"], self.adj["filter"], self.adj["vol"]), ("blocked", [30, 78], [70, 70]))
        self.assertEqual((self.calls, self.saved["filter"]), (["save", ("filters", True, 78)], 78))
        self.calls.clear()
        self.end_it("undo")
        self.assertEqual((self.adj, self.calls, self.saved["filter"], self.saved["adjusted"]), (None, ["save", ("filters", True, 30)], 30, ""))

    def test_undo_the_volume(self):
        self.start(self.ROOM, self.WEAK)
        self.end_it("undo")
        self.assertEqual((self.adj, self.volume, self.state["vol"], self.filters()), (None, 70, 70, []))

    def test_the_program_says_when_it_was_too_loud(self):
        self.start(self.ROOM, self.TORN, .3)
        self.assertEqual((self.adj["step"], self.adj["hint"], self.volume), ("talk", "loud", 46))
        self.end_it()
        self.assertEqual((self.adj, self.volume, "save" in self.calls), (None, 70, False))

    def test_try_again_and_as_loud_as_it_gets(self):
        self.start(self.ROOM, self.ROOM, 8.1)
        self.assertEqual((self.adj["step"], self.adj["why"], self.volume, self.state["adjusted"]), ("stop", "silent", 70, False))
        self.end_it("force")   # not for this one
        self.assertEqual((self.adj["step"], self.volume), ("stop", 70))
        self.end_it("start")
        self.hear(self.ROOM, 3.7)
        self.hear(self.FAR, 5.2)
        self.assertEqual((self.adj["why"], self.volume), ("far", 70))
        self.end_it("force")
        self.assertEqual((self.adj["step"], self.adj["tip"], self.adj["vol"], self.state["adjusted"]), ("done", "far", [70, 100], True))

    def test_the_window_goes_away_in_the_middle(self):
        for how in ("hidden", "closed", "quit"):
            with self.subTest(how):
                self.volume = 70
                c = self.start(self.ROOM, self.TORN, .3)
                self.assertEqual(self.volume, 46)
                c.window_visible(False) if how == "hidden" else c.window_closed() if how == "closed" else c.quit()
                self.wait()
                self.assertEqual((self.volume, how == "quit" or self.adj), (70, how == "quit" or None))

    def test_a_result_stays_while_the_window_is_minimised_and_goes_when_it_is_closed(self):
        c = self.start(self.ROOM, self.WEAK)
        c.window_visible(False)
        self.wait()
        self.assertEqual((self.adj["step"], self.volume), ("done", 94))
        c.window_closed()
        self.wait()
        self.assertEqual((self.adj, self.volume), (None, 94))

    def test_the_microphone_changes_in_the_middle(self):
        for change in ("unplugged", "another", "a problem"):
            with self.subTest(change):
                self.volume, self.eps = 70, [mic(), mic("{b}", "Mic B")]
                c = self.start(self.ROOM, self.TORN, .3)
                self.eps = dict(unplugged=[mic(active=False)], another=[mic("{b}", "Mic B"), mic()])\
                    .get(change, [mic(fx="off")])
                self.calls.clear()
                c.post(c._check)
                self.wait()
                self.assertIsNone(self.adj)
                if change == "a problem":
                    self.assertIsNone(self.state["note"])   # the first page says what it is
                else:
                    self.assertEqual(self.state["note"]["key"], "fit_lost")
                if change == "unplugged":
                    self.assertEqual(self.volume, 46)   # nothing to turn
                    with mock.patch.object(core_module, "mic_level") as level:
                        c.post(c._check)
                        self.wait()
                    level.assert_not_called()   # not asked again and again while it is away
                    self.eps = [mic()]
                    c.post(c._check)
                    self.wait()
                self.assertEqual((self.volume, [x for x in self.calls if x[0] == "volume"]), (70, [("volume", "{a}", 70)]))
                self.calls.clear()
                c.post(c._check)
                self.wait()
                self.assertEqual(self.calls, [])   # once

    def test_the_microphone_changes_afterwards(self):
        """The window has something else to show then. A result stays."""
        for speech, volume in ((self.WEAK, 94), (self.ROOM, 70)):
            for eps in ([mic(active=False)], [mic("{b}", "Mic B"), mic()]):
                with self.subTest(volume=volume, eps=eps):
                    self.volume, self.eps = 70, [mic(), mic("{b}", "Mic B")]
                    c = self.start(self.ROOM, speech, 8.1)
                    self.assertEqual(self.adj["step"], "done" if volume == 94 else "stop")
                    self.eps = eps
                    c.post(c._check)
                    self.wait()
                    self.assertEqual((self.adj, self.state["note"], self.volume), (None, None, volume))

    def test_unplugged_just_now(self):
        c = self.make()
        self.eps = [mic(active=False)]
        c.adjust("start")
        self.wait()
        self.assertEqual((self.adj, self.state["prob"]), (None, "missing"))

    def test_only_when_there_is_something_to_adjust(self):
        c = self.make(window=False)
        c.adjust("start")
        self.wait()
        self.assertIsNone(self.adj)
        for eps in ([], [mic(active=False)], [mic(registered=False)], [mic(fx="off")]):
            self.eps = eps
            c = self.start()
            self.assertIsNone(self.adj)
        for what in ("leave", "undo", "force"):   # nothing is open
            self.end_it(what)
        self.assertEqual((self.adj, self.calls), (None, []))

    def test_other_sounds_end(self):
        c = self.make()
        c.set_monitor(True)
        c.adjust("start")
        self.wait()
        self.assertEqual((self.adj["step"], self.state["mon"], self.sd.now()), ("quiet", False, ["live"]))
        self.end_it()
        c.record()
        c.adjust("start")
        self.wait()
        self.assertEqual((self.adj["step"], self.state["rec"], self.sd.now()), ("quiet", "", ["live"]))

    def test_a_microphone_that_cannot_be_listened_to(self):
        with mock.patch.object(core_module, "raw_ok", lambda guid: False):
            self.start()
            self.assertEqual((self.adj["step"], self.adj["why"]), ("stop", "deaf"))

    def test_the_sound_stops_coming(self):
        with mock.patch.object(core_module, "DEAF_SEC", .2):
            self.start(self.ROOM, self.TORN, .3)
            self.assertEqual((self.adj["step"], self.volume), ("talk", 46))
            self.until(lambda: self.adj["step"] == "stop")
            self.assertEqual((self.adj["why"], self.volume), ("deaf", 70))

    def test_a_failure_ends_it(self):
        with mock.patch.object(live, "left_of", side_effect=OSError("no engine")):
            self.start(self.ROOM, self.TORN, .3)
        self.assertEqual((self.adj["step"], self.adj["why"], self.volume), ("stop", "deaf", 70))
        self.assertEqual([x for x in self.calls if x[0] == "error"], [("error", "_listen: OSError('no engine')")])
        self.calls.clear()


class AnotherPort(Base):
    """The microphone was moved to another USB port: a new entry in Windows, with Windows' own volume, not attached yet."""
    def setUp(self):
        super().setUp()
        self.eps = [mic("{old}", "Mic", inst="1", model="usb x"), mic("{new}", "Mic (2-)", inst="2", model="usb x", active=False, registered=False), mic("{c}", "Other")]
        self.levels = {"{old}": 84, "{new}": 51, "{c}": 30}

        def status(s, eps=None):
            ep = core_module.mics_target(s, self.eps)
            return ("missing" if not ep["active"] else "ok" if ep["registered"] else "unreg"), ep

        def volume(guid, value=None):
            if not any(e["guid"] == guid and e["active"] for e in self.eps):
                return None
            if value is not None:
                self.levels[guid] = value
            return self.levels[guid]
        import mics
        for name, fake in dict(mics_target=mics.target_endpoint, mic_status=status, mic_volume=volume).items():
            p = mock.patch.object(core_module, name, fake, create=name == "mics_target")
            p.start()
            self.addCleanup(p.stop)

    def move(self, c, a, b):
        for off, on in ((a, None), (None, b)):   # pulled out, and a moment later plugged in
            for e in self.eps:
                e["active"] = e["active"] and e["guid"] != off or e["guid"] == on
            c.post(c._check)
            self.wait()

    def test_the_volume_comes_along(self):
        c = self.make(mic="{old}", adjusted="{old}")
        self.move(c, "{old}", "{new}")
        self.assertEqual((self.state["mic"], self.state["vol"], self.levels["{new}"], self.state["prob"]), ("{new}", 84, 84, "unreg"))
        self.assertTrue(self.state["adjusted"])
        self.assertEqual((self.saved["mic"], self.saved["vol_mic"], self.saved["vol"]), ("{new}", "{new}", 84))
        self.assertEqual(c.tray.said, [TEXTS["he"]["n_gone"], TEXTS["he"]["mic_unreg"]])
        c.set_volume(60)
        c.post(c._check)   # the next look, 3 seconds later at most
        self.wait()
        self.move(c, "{new}", "{old}")   # and back
        self.assertEqual((self.state["mic"], self.state["vol"], c.tray.said[-1]), ("{old}", 60, TEXTS["he"]["n_back"]))

    def test_moved_while_the_program_was_off(self):
        self.eps[0]["active"], self.eps[1]["active"] = False, True
        self.make(mic="{old}", vol=84, vol_mic="{old}")
        self.assertEqual((self.state["mic"], self.state["vol"]), ("{new}", 84))

    def test_windows_main_microphone_too(self):
        """Automatic: which one it is Windows decides, its volume comes along all the same."""
        with mock.patch.object(core_module, "mics_target", lambda s, eps: next(e for e in eps if e["active"])):
            c = self.make()
            self.eps[0]["active"], self.eps[1]["active"] = False, True
            c.post(c._check)
            self.wait()
        self.assertEqual((self.state["mic"], self.state["name"], self.state["vol"]), ("", "Mic (2-)", 84))

    def test_another_microphone_keeps_its_own_volume(self):
        c = self.make(mic="{old}")
        c.set_mic("{c}")
        self.wait()
        self.assertEqual((self.state["vol"], self.levels), (30, {"{old}": 84, "{new}": 51, "{c}": 30}))

    def test_two_of_a_kind_are_two(self):
        self.eps[1]["active"] = True
        c = self.make(mic="{old}")
        self.eps[0]["active"] = False
        c.post(c._check)
        self.wait()
        self.assertEqual((self.state["mic"], self.state["prob"], self.levels["{new}"]), ("{old}", "missing", 51))
        self.assertEqual(self.saved["two"], "usb x")

    def test_a_volume_that_cannot_be_set_yet_is_tried_again(self):
        c = self.make(mic="{old}")
        real = core_module.mic_volume
        with mock.patch.object(core_module, "mic_volume", lambda guid, value=None: None):
            self.move(c, "{old}", "{new}")
        self.assertEqual(self.levels["{new}"], 51)
        self.assertIs(core_module.mic_volume, real)
        c.post(c._check)
        self.wait()
        self.assertEqual((self.state["vol"], self.levels["{new}"]), (84, 84))

    def test_pulled_out_while_it_is_adjusted(self):
        """The volume from before the adjustment comes along, not one it was just trying."""
        c = self.make(mic="{old}")
        c.adjust("start")
        self.wait()
        self.levels["{old}"] = 97
        c.post(c._check)
        self.wait()
        self.move(c, "{old}", "{new}")
        self.assertEqual(self.levels["{new}"], 84)
        c.set_volume(60)
        c.post(c._check)
        self.wait()
        self.assertEqual((self.saved["vol_mic"], self.saved["vol"]), ("{new}", 60))   # and it is kept from here on

    def test_not_saved_for_nothing(self):
        c = self.make(mic="{old}")
        for _ in range(3):
            c.post(c._check)
        self.wait()
        self.assertNotIn("save", self.calls)


class OtherDevice(Base):
    """The sound library's device numbers and rates are those of the last look (find_devices)."""
    def setUp(self):
        super().setUp()
        self.devices = {"Mic A": 2, "Mic B": 12}   # by name, as Windows has them now
        self.find.side_effect = lambda sd, name: {"MME": self.devices.get(name), "WASAPI": self.devices.get(name), "out": 3}

    def shown(self):
        return [s.kw["device"] for s in self.sd.streams if s.active and s.kind == "live"]

    def test_the_picture_follows_the_microphone(self):
        c = self.make()
        self.assertEqual(self.shown(), [2])
        c.set_mic("{b}")
        self.wait()
        self.assertEqual((self.state["name"], self.shown()), ("Mic B", [12]))

    def test_the_picture_follows_windows_main_microphone_also_while_hidden(self):
        c = self.make()
        c.window_visible(False)
        self.wait()
        self.eps.reverse()
        c.post(c._check)
        c.window_visible(True)
        self.wait()
        self.assertEqual((self.state["name"], self.shown()), ("Mic B", [12]))

    def test_the_picture_comes_once_the_rate_is_right(self):
        self.eps, rate = [mic(rate=44100)], [44100.0]
        looked = [44100.0]   # what the library learned at its last look

        def find(sd, name):
            looked[0] = rate[0]
            return {"MME": 1, "WASAPI": 2, "out": 3}
        self.find.side_effect = find
        self.sd.query_devices = lambda i: {"max_input_channels": 2, "default_samplerate": looked[0]}
        c = self.make()
        c.record()
        c.stop()
        self.wait()
        self.assertEqual(self.shown(), [])
        self.eps, rate[0] = [mic()], 48000.0
        c.post(c._check)
        self.wait()
        self.assertEqual((self.state["prob"], self.shown()), ("", [2]))

    def test_the_picture_comes_once_the_microphone_is_plugged_in(self):
        self.eps, self.devices = [mic(active=False)], {}
        c = self.make(mic="{a}")
        c.record()
        self.wait()
        self.eps, self.devices = [mic()], {"Mic A": 7}
        c.post(c._check)
        self.wait()
        self.assertEqual((self.state["prob"], self.shown()), ("", [7]))

    def test_listening_again_needs_no_microphone(self):
        c = self.make()
        c.record()
        self.wait()
        self.sd.last("rec").kw["callback"](np.full((960, 1), .5, np.float32), 960, None, None)
        c.stop()
        c.stop()
        self.wait()
        self.eps, self.devices = [], {}
        c.post(c._check)
        c.replay()
        self.wait()
        self.assertEqual((self.state["prob"], self.state["rec"], self.state["note"], self.sd.now()), ("missing", "play", None, ["play"]))

    def test_a_microphone_with_many_channels(self):
        self.sd.query_devices = lambda i: {"max_input_channels": 4, "default_samplerate": 48000.0}
        c = self.make()
        live_stream = self.sd.last("live")
        self.assertEqual(live_stream.kw["channels"], 4)   # Windows refuses any other number
        sound = np.zeros((960, 4), np.float32)
        sound[:, 0] = sound[:, 1] = .5   # the first two are listened to
        live_stream.kw["callback"](sound, 960, None, None)
        cols = []
        self.until(lambda: cols.extend(c.poll(0)["cols"]) or cols)
        self.assertEqual([list(x) for x in cols], [[.5, 0.0]])


class OpenAndClose(Base):
    def test_open_close_open(self):
        c = self.make()
        c.show()
        self.until(lambda: "raise" in self.calls)
        c.close()
        self.until(lambda: "destroy" in self.calls)
        c.window_closed()
        c.window_closed()
        self.wait()
        self.assertEqual((c.window, self.sd.now(), c.tray.said), (None, [], [TEXTS["he"]["n_hidden"]]))
        c.show()
        self.assertTrue(c.wait_show())
        c.window = Window(self.calls)
        c.window_visible(True)
        c.window_closed()
        self.wait()
        self.assertEqual(len(c.tray.said), 1)   # the hint comes once

    def test_show_while_closing_opens_again(self):
        c = self.make()
        c.close()
        c.show()
        c.window_closed()
        self.assertTrue(c.wait_show())

    def test_a_new_window_starts_clean(self):
        c = self.make()
        with mock.patch.object(core_module, "write_filters", side_effect=OSError):
            c.set_on(False)
        c.check_update()
        self.until(lambda: self.state["upd"] == "upd_none")
        c.window_closed()
        self.wait()
        self.assertEqual((self.state["note"], self.state["upd"]), (None, ""))

    def test_closing_without_a_tray_quits(self):
        c = self.make(tray=False)
        c.window_closed()
        self.assertFalse(c.wait_show())

    def test_quit_order(self):
        with mock.patch.object(core_module, "FILTER_WAIT", 3600):
            c = self.make()
            c.set_filter(20)
            c.quit()
            self.assertFalse(c.wait_show())
        self.assertEqual(self.calls, ["save", ("filters", True, 20), "tray stop", "destroy"])
        self.assertEqual((self.sd.now(), c.quitting.is_set()), ([], True))
        self.assertFalse(c.wait_show())


REAL_TRAY = yetinoise.make_tray


class Program(Base):
    """run_app itself: one running copy, a window that can fail, and the end."""
    def setUp(self):
        super().setUp()
        self.app = yetinoise
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.left = threading.Event()
        for where, fakes in ((core_module.config, dict(SINGLE_PORT=port, MUTEX_NAME="YetiNoise_test")),
                             (yetinoise.updater, dict(clean_download=lambda *a: None)),
                             (yetinoise.legacy, dict(move_in=lambda: self.calls.append("move in"))),
                             (yetinoise, dict(leave=lambda core: core.quitting.wait() and self.left.set(), make_tray=self.tray,
                                              log_error=lambda text: self.calls.append("logged " + text),
                                              load_settings=lambda: {"enabled": True, "lang": "he", "skip_version": "", "theme": "dark", "adjusted": "",
                                                                     "mic": "", "filter": 50, "vol": None, "vol_mic": "", "two": ""}))):
            for name, fake in fakes.items():
                p = mock.patch.object(where, name, fake)
                p.start()
                self.addCleanup(p.stop)
        self.has_tray = True

    def tray(self, core):
        self.core = core
        return Tray(self.calls) if self.has_tray else None

    def run_app(self, run, hidden):
        with mock.patch.dict(sys.modules, window=mock.Mock(run=run)):
            t = threading.Thread(target=self.app.run_app, args=(hidden,), daemon=True)
            t.start()
            yield t
            t.join(5)
            self.assertFalse(t.is_alive())
        self.assertTrue(self.left.wait(5))

    def test_hidden_start_second_start_and_a_broken_window(self):
        opened = []

        def run(core):
            opened.append(core)
            if len(opened) == 1:
                raise RuntimeError("no WebView2")
            core.quit()   # chosen in the tray menu while the window is open
        for _ in self.run_app(run, True):
            self.until_true(lambda: getattr(self, "core", None))
            self.wait()
            self.assertEqual(opened, [])
            for n in (1, 2):
                self.app.run_app(False)   # started again by the user: only calls the running one
                self.until_true(lambda: len(opened) == n)
        self.assertEqual(self.calls.count("move in"), 1)
        self.assertIn("logged window: RuntimeError('no WebView2')", self.calls)
        self.assertIn("tray stop", self.calls)

    def test_without_a_tray_it_opens_and_ends_with_the_window(self):
        self.has_tray, opened = False, []
        for _ in self.run_app(opened.append, True):
            pass
        self.assertEqual(len(opened), 1)

    def test_two_people_signed_in_at_once(self):
        """Switch user: the program of the second one must not find the first one's and end."""
        def session(n):
            def ask(pid, answer):
                answer._obj.value = n
                return 1
            return mock.patch.object(self.app.ctypes.windll.kernel32, "ProcessIdToSessionId", ask)
        ports = []
        for n in (1, 2, 3):
            with session(n):
                ports.append(self.app.port())
        self.assertEqual(ports, [core_module.config.SINGLE_PORT + n for n in (0, 1, 2)])

    def test_windows_may_shut_down(self):
        """The hidden window of the icon next to the clock is asked too (WM_QUERYENDSESSION); no answer means "wait"."""
        import ctypes
        from pystray._util import win32
        with mock.patch.object(win32, "Shell_NotifyIcon", lambda *a: 1):   # no icon is shown
            icon = REAL_TRAY(self.make(window=False))
            self.until_true(lambda: icon.visible)
            send = ctypes.WinDLL("user32").SendMessageW
            send.argtypes, send.restype = (ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t), ctypes.c_ssize_t
            answer = send(icon._hwnd, 0x11, 0, 0)
            icon.stop()
        self.assertEqual(answer, 1)

    def test_setup_prepares_a_new_user_before_the_restart(self):
        done = []
        fakes = dict(load_settings=lambda: dict(lang="ar"), save_settings=lambda s: done.append(s), target_endpoint=lambda s: mic(),
                     mic_volume=lambda guid, v: done.append((guid, v)), set_autostart=lambda on: done.append(on))
        with mock.patch.multiple(self.app, **fakes), mock.patch.object(sys, "argv", ["YetiNoise.exe", "--prepare", "--lang", "ar"]):
            self.app.main()
        self.assertEqual(done, [{"lang": "ar"}, ("{a}", 90), True])

    def until_true(self, test):
        end = time.monotonic() + 5
        while not test():
            self.assertLess(time.monotonic(), end, "too late")
            time.sleep(0.005)


if __name__ == "__main__":
    unittest.main()
