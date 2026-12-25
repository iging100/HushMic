"""Recording, playing, hearing yourself and the live picture through the REAL sound library, with a made-up sound card under it:
no microphone is opened and nothing is heard. test_core.py uses a stand-in for the library, which forgives mistakes that the
real one shows to the user in a message box (what a callback returns, for example).   Run: python -m unittest discover tests"""
import contextlib
import io
import os
import sys
import unittest
import warnings
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_core  # noqa: E402   # puts src on the path
import core as core_module  # noqa: E402
import mics  # noqa: E402

try:
    import sounddevice as sd
except (ImportError, OSError):   # a computer without PortAudio
    sd = None


class Card:
    """PortAudio's functions, as far as the program needs them. Only the test moves the sound."""

    def __init__(self):
        f = sd._ffi
        self.name = f.new("char[]", b"Made-up card")
        self.device = f.new("PaDeviceInfo*", dict(structVersion=2, name=self.name, hostApi=0, maxInputChannels=2, maxOutputChannels=2,
                                                  defaultLowInputLatency=.01, defaultLowOutputLatency=.01, defaultHighInputLatency=.1,
                                                  defaultHighOutputLatency=.1, defaultSampleRate=48000.0))
        self.api = f.new("PaHostApiInfo*", dict(structVersion=1, type=2, name=self.name, deviceCount=4))
        self.info = f.new("PaStreamInfo*", dict(structVersion=1, inputLatency=.01, outputLatency=.01, sampleRate=48000.0))
        self.time = f.new("PaStreamCallbackTimeInfo*")
        self.streams, self._real = {}, sd._lib

    def __getattr__(self, name):
        if name.startswith("pa"):   # a constant. A function (Pa_...) of the real card is never reached
            return getattr(self._real, name)
        raise AttributeError(name)

    def Pa_GetDeviceCount(self):  # noqa: N802
        return 4

    def Pa_GetHostApiCount(self):  # noqa: N802
        return 1

    def Pa_GetDefaultHostApi(self):  # noqa: N802
        return 0

    def Pa_GetDeviceInfo(self, _i):  # noqa: N802
        return self.device

    def Pa_GetHostApiInfo(self, _i):  # noqa: N802
        return self.api

    def Pa_GetSampleSize(self, _format):  # noqa: N802
        return 4

    def Pa_GetStreamInfo(self, _p):  # noqa: N802
        return self.info

    def Pa_OpenStream(self, pp, i, o, _rate, _block, _flags, callback, user):  # noqa: N802
        n = len(self.streams) + 1
        pp[0] = sd._ffi.cast("PaStream*", n)
        self.streams[n] = dict(i=i.channelCount if i else 0, o=o.channelCount if o else 0, cb=callback, user=user, on=False, end=None)
        return 0

    def _of(self, p):
        return self.streams[int(sd._ffi.cast("intptr_t", p))]

    def Pa_SetStreamFinishedCallback(self, p, cb):  # noqa: N802
        self._of(p)["end"] = cb
        return 0

    def Pa_StartStream(self, p):  # noqa: N802
        self._of(p)["on"] = True
        return 0

    def _finish(self, s):
        if s["on"]:
            s["on"] = False
            if s["end"]:
                s["end"](s["user"])

    def Pa_StopStream(self, p):  # noqa: N802
        self._finish(self._of(p))
        return 0
    Pa_AbortStream = Pa_CloseStream = Pa_StopStream

    def Pa_IsStreamActive(self, p):  # noqa: N802
        return int(self._of(p)["on"])

    def open(self):
        return sorted((s["i"], s["o"]) for s in self.streams.values() if s["on"])

    def move(self, i, o, level=0.0, n=960):
        """One block of sound through the open stream with i inputs and o outputs. Returns what it gave out."""
        s = next(s for s in self.streams.values() if s["on"] and (s["i"], s["o"]) == (i, o))
        given, out = np.full((n, max(i, 1)), level, np.float32), np.full((n, max(o, 1)), 9, np.float32)
        point = lambda a, used: sd._ffi.cast("void*", a.ctypes.data) if used else sd._ffi.NULL  # noqa: E731
        if s["cb"](point(given, i), point(out, o), n, self.time, 0, s["user"]):
            self._finish(s)
        return out


@unittest.skipUnless(sd, "no sound library")
class RealLibrary(test_core.Base):
    LIVE, REC, PLAY, MON = (2, 0), (1, 0), (0, 1), (1, 2)

    def setUp(self):
        super().setUp()
        self.card, self.sd = Card(), sd
        for target, name, value in ((sd, "_lib", self.card), (core_module, "raw_input_settings", mics.raw_input_settings)):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        # numpy 2.5 tells the library about its own old style; nobody sees that in the program, and it is not ours
        warnings.filterwarnings("ignore", category=DeprecationWarning, module="sounddevice")
        self.said = io.StringIO()   # where the library complains; the finished program has no such place, so it opens a box
        c = contextlib.redirect_stderr(self.said)
        c.__enter__()
        self.addCleanup(lambda: self.assertEqual(self.said.getvalue(), ""))
        self.addCleanup(c.__exit__, None, None, None)

    def test_record_listen_and_listen_again(self):
        c = self.make()
        self.assertEqual(self.card.open(), [self.LIVE])
        self.card.move(*self.LIVE, .5)
        c.record()
        self.wait()
        self.assertEqual(self.card.open(), [self.REC, self.LIVE])
        self.card.move(*self.REC, .5)
        self.card.move(*self.REC, .25)
        c.stop()
        self.wait()
        self.assertEqual((self.state["rec"], self.card.open()), ("play", [self.PLAY, self.LIVE]))
        out = self.card.move(*self.PLAY, n=1500)
        self.assertEqual((out[0, 0], out[1200, 0]), (.5, .25))
        out = self.card.move(*self.PLAY, n=1500)   # the recording ends in this block
        self.assertEqual((out[0, 0], out[1000, 0]), (.25, 0))
        self.until(lambda: self.state["rec"] == "")
        c.replay()
        self.wait()
        self.assertEqual(self.state["rec"], "play")
        c.stop()   # in the middle
        self.wait()
        self.assertEqual((self.state["rec"], self.state["has_rec"], self.state["note"], self.card.open()), ("", True, None, [self.LIVE]))

    def test_record_again_while_it_plays(self):
        c = self.make()
        for _ in range(3):
            c.record()
            self.wait()
            self.card.move(*self.REC, .5)
            c.stop()
            self.wait()
            self.assertEqual(self.state["rec"], "play")
        self.assertIsNone(self.state["note"])

    def test_hear_yourself(self):
        c = self.make()
        c.set_monitor(True)
        self.wait()
        self.assertEqual((self.state["mon"], self.card.open()), (True, [self.MON, self.LIVE]))
        self.assertTrue((self.card.move(*self.MON, .5) == .5).all())
        c.set_monitor(False)
        self.wait()
        self.assertEqual((self.state["mon"], self.state["note"], self.card.open()), (False, None, [self.LIVE]))

    def test_an_error_in_our_code_is_a_line_in_the_log_and_not_a_box(self):
        c = self.make()
        with mock.patch.object(c._feed, "put", side_effect=ValueError("oops")):
            self.card.move(*self.LIVE, .5)
        self.assertEqual(self.card.open(), [])   # that sound ended
        self.assertEqual(self.calls, [("error", "sound: got: ValueError('oops')")])
        self.calls.clear()
        c.post(c._check)   # and the next check brings the picture back
        self.wait()
        self.assertEqual(self.card.open(), [self.LIVE])
        with mock.patch.object(c._feed, "put", side_effect=ValueError("oops")):
            self.card.move(*self.LIVE, .5)
        self.assertEqual(self.calls, [])   # said once


if __name__ == "__main__":
    unittest.main()
