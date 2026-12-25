"""Finding the microphone.   Run: python -m unittest discover tests"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import mics  # noqa: E402


class Active(unittest.TestCase):
    def test_what_windows_says_counts(self):
        # 0x10000001: switched off in Windows' sound settings, though it ends with the 1 of "active"
        self.assertFalse(mics._is_active("{A}", 0x10000001, {"{b}"}))
        self.assertTrue(mics._is_active("{A}", 1, {"{a}"}))
        self.assertFalse(mics._is_active("{A}", 1, set()))

    def test_without_an_answer_the_registry_is_read(self):
        for state, active in ((1, True), (0x10000001, False), (2, False), (4, False), (8, False), (0x30000004, False), (0, False)):
            self.assertIs(mics._is_active("{a}", state, None), active)

    def test_this_computer(self):
        """Whatever microphones it has: Windows' list and ours are the same."""
        live = mics.active_guids()
        if live is None:
            self.skipTest("no Windows sound")
        self.assertEqual({e["guid"].lower() for e in mics.mic_endpoints() if e["active"]}, live)


class Names(unittest.TestCase):
    """Moved to another USB port, a microphone comes back as "Microphone (2- AT2020USB+)". The registry has no "2- "."""

    def test_the_name_is_the_one_windows_gives(self):
        known = mics.mic_endpoints()
        if not known:
            self.skipTest("no microphones")
        guid, name = known[0]["guid"], "Microphone (2- Made up)"
        with mock.patch.object(mics, "active_mics", lambda: {guid.lower(): name}):
            self.assertEqual([e["name"] for e in mics.mic_endpoints() if e["active"]], [name])
        with mock.patch.object(mics, "active_mics", lambda: {guid.lower(): ""}):   # no answer: the registry's
            self.assertEqual([e["name"] for e in mics.mic_endpoints() if e["active"]], [known[0]["name"]])

    def test_the_right_one_is_found(self):
        """Windows lists whole names through WASAPI and 31 letters of them through MME."""
        for names in (["Microphone (2- AT2020USB+)"],
                      ["Microphone (Yeti Stereo Microphone)", "Microphone (2- Yeti Stereo Microphone)"],
                      ["Headset Microphone (12- Logitech G PRO X Gaming Headset)", "Headset Microphone (Logitech G PRO X Gaming Headset)"],
                      ["מיקרופון (2- Blue Snowball)", "מיקרופון (Realtek(R) Audio)"],
                      ["Микрофон (2- USB Audio Device)", "Микрофон (USB Audio Device)"]):
            sd = mock.Mock(_initialized=0)
            sd.query_hostapis.return_value = [{"name": n, "default_output_device": -1} for n in ("MME", "Windows WASAPI")]
            sd.query_devices.return_value = [{"name": n[:cut], "max_input_channels": 1, "hostapi": api}
                                             for api, cut in ((0, 31), (1, None)) for n in names]
            for i, name in enumerate(names):
                self.assertEqual(mics.find_devices(sd, name), {"MME": i, "WASAPI": len(names) + i, "out": None}, name)

    def test_the_sound_library_knows_every_name(self):
        """On this computer. Only the list is read, no microphone is opened."""
        try:
            import sounddevice as sd
        except (ImportError, OSError):
            self.skipTest("no sound library")
        for e in mics.mic_endpoints():
            if e["active"]:
                found = mics.find_devices(sd, e["name"])
                self.assertNotIn(None, (found["MME"], found["WASAPI"]), e["name"])


PORT_1, PORT_2 = r"{1}.usb\vid_0909&pid_001c&mi_00\9&496a1e0&0&0000", r"{1}.usb\vid_0909&pid_001c&mi_00\a&1c4b7ce9&0&0000"


def end(guid, active, inst=PORT_1, desc="Microphone"):
    return dict(guid=guid, active=active, inst=inst, model=mics._model(inst, desc))


class AnotherPort(unittest.TestCase):
    """Windows makes a new entry for a microphone on another USB port, and only the model tells that it is the same one."""

    def found(self, *eps, two=""):
        return mics.target_endpoint({"mic": "{old}", "two": two}, list(eps))["guid"]

    def test_the_model(self):
        self.assertEqual(mics._model(PORT_1, "Microphone"), mics._model(PORT_2, "Microphone"))
        self.assertNotEqual(mics._model(PORT_1, "Line 1"), mics._model(PORT_2, "Line 2"))   # two inputs of one sound card
        self.assertNotEqual(mics._model(PORT_1, "Microphone"), mics._model(PORT_1.replace("001c", "001d"), "Microphone"))
        for inst in ("", r"{1}.hdaudio\func_01&ven_10ec&dev_0897\5&1&0&0001", r"{1}.root\media\0000"):   # not USB: they never move
            self.assertEqual(mics._model(inst, "Microphone"), "")

    def test_it_is_followed(self):
        self.assertEqual(self.found(end("{old}", False), end("{new}", True, PORT_2)), "{new}")

    def test_one_that_is_there_stays(self):
        self.assertEqual(self.found(end("{old}", True), end("{new}", True, PORT_2)), "{old}")

    def test_no_guess(self):
        other = end("{other}", True, PORT_2.replace("001c", "001d"))
        self.assertEqual(self.found(end("{old}", False), other), "{old}")                                # another model
        self.assertEqual(self.found(end("{old}", False), end("{new}", False, PORT_2)), "{old}")          # not plugged in either
        self.assertEqual(self.found(end("{old}", False), end("{x}", True, PORT_2), end("{y}", True, PORT_2 + "1")), "{old}")
        self.assertEqual(self.found(end("{old}", False), end("{new}", True, PORT_2), two=mics._model(PORT_1, "Microphone")), "{old}")
        self.assertEqual(self.found(end("{old}", False, ""), end("{new}", True, "")), "{old}")


class Volume(unittest.TestCase):
    """Windows' volume control of a microphone from -8 to 21 dB, that moves in steps of half a dB."""

    def setUp(self):
        self.now, self.asked = 12.5, []

        def call(obj, index, _restype, _argtypes=(), *args):
            self.assertEqual(obj, "volume")
            if index == 6:
                self.asked.append(args[0])
                self.now = round(args[0] * 2) / 2
            answers = {8: [self.now], 20: [-8.0, 21.0, 0.5]}.get(index, [])
            for to, value in zip(args, answers):
                to._obj.value = value
            return 0 if index in (6, 8, 20) else -1
        for name, fake in dict(_call=call, _with_volume=lambda guid, fn: fn("volume") if guid else None).items():
            p = mock.patch.object(mics, name, fake)
            p.start()
            self.addCleanup(p.stop)

    def test_read(self):
        self.assertEqual((mics.mic_level("{a}"), self.asked), ((12.5, -8.0, 21.0), []))

    def test_set(self):
        self.assertEqual(mics.mic_level("{a}", 3.2), (3.0, -8.0, 21.0))   # where it really stands

    def test_never_past_the_ends(self):
        self.assertEqual((mics.mic_level("{a}", 99)[0], mics.mic_level("{a}", -99)[0], self.asked), (21, -8, [21, -8]))

    def test_a_strange_answer(self):
        for self.now in (float("-inf"), float("nan"), -99.0):
            self.assertEqual(mics.mic_level("{a}")[0], -8)

    def test_no_microphone(self):
        self.assertIsNone(mics.mic_level(None))


class ThisComputer(unittest.TestCase):
    def test_the_levels_can_be_read(self):
        """Only read. Whatever microphones it has: both ways to ask agree on where the ends are."""
        for guid in mics.active_guids() or ():
            now, low, high = mics.mic_level(guid)
            percent = mics.mic_volume(guid)
            self.assertTrue(low <= now <= high and 0 <= percent <= 100, (now, low, high, percent))
            self.assertEqual((percent == 100, percent == 0), (high - now < .3, now - low < .3))
        self.assertIsNone(mics.mic_level("{no such microphone}"))
        self.assertIsNone(mics.mic_volume("{no such microphone}"))


class Library:
    """sounddevice, as far as its start and end go: ending it when it is not running is an error."""
    def __init__(self, failures):
        self._initialized, self.failures = 1, failures

    def _terminate(self):
        if not self._initialized:
            raise OSError("not initialized")
        self._initialized -= 1

    def _initialize(self):
        if self.failures:
            self.failures -= 1
            raise OSError("Windows is not ready")
        self._initialized += 1


class Refresh(unittest.TestCase):
    def test_one_failure_is_not_for_ever(self):
        sd = Library(failures=1)
        with self.assertRaises(OSError):
            mics._refresh_devices(sd)
        for _ in range(2):
            mics._refresh_devices(sd)
            self.assertEqual(sd._initialized, 1)

    def test_no_name_is_no_microphone(self):
        sd = mock.Mock()
        sd.query_hostapis.return_value = [{"name": "MME", "default_output_device": 1}, {"name": "Windows WASAPI", "default_output_device": 1}]
        sd.query_devices.return_value = [{"name": "", "max_input_channels": 1, "hostapi": 0}, {"name": "Speakers", "max_input_channels": 0, "hostapi": 0}]
        self.assertEqual(mics.find_devices(sd, ""), {"MME": None, "WASAPI": None, "out": 1})


if __name__ == "__main__":
    unittest.main()
