"""The live sound picture of the window: how strong the voice and the noise are, before and after cleaning.

It runs its own copy of the noise engine on the microphone's raw sound, inside the window's process, so it cannot
disturb a call. The copy always gives the recommended (untouched) output; the page applies the filter slider itself,
so moving the slider redraws the last seconds at once."""
import ctypes
import os
import queue
import threading
import time

import numpy as np

import config

STEP = 960   # samples in one column of the picture (20 ms)
BLOCK = 480


class _Effect(ctypes.Structure):
    pass


_Ref = ctypes.POINTER(_Effect)
_Floats = ctypes.POINTER(ctypes.c_float)
_Dispatch = ctypes.CFUNCTYPE(ctypes.c_ssize_t, _Ref, ctypes.c_int, ctypes.c_int, ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_float)
_Process = ctypes.CFUNCTYPE(None, _Ref, ctypes.POINTER(_Floats), ctypes.POINTER(_Floats), ctypes.c_int)
# the start of the plugin's AEffect (engine/src/lib.rs), as far as it is used here
_Effect._fields_ = [("magic", ctypes.c_int), ("dispatcher", _Dispatch), ("process", _Process),
                    ("set_parameter", ctypes.c_void_p), ("get_parameter", ctypes.c_void_p),
                    ("counts", ctypes.c_int * 5), ("reserved", ctypes.c_ssize_t * 2), ("delay", ctypes.c_int),
                    ("qualities", ctypes.c_int * 2), ("ratio", ctypes.c_float), ("object", ctypes.c_void_p),
                    ("user", ctypes.c_void_p), ("id", ctypes.c_int), ("version", ctypes.c_int),
                    ("process_replacing", _Process)]


class Live:
    """feed() takes the raw microphone (48000 Hz, one channel, float32, any length) and returns the new columns:
    [(before, after, top), ...]: the loudness 0..1 of 20 ms, both for the same moment, and the microphone's highest point there.
    close() frees the engine."""

    def __init__(self, dll=None):
        path = dll or config.ENGINE_DLL
        if not os.path.isfile(path):
            raise OSError("the noise engine's file is missing")
        lib = ctypes.CDLL(path)
        lib.VSTPluginMain.restype, lib.VSTPluginMain.argtypes = _Ref, [ctypes.c_void_p]
        self._e = lib.VSTPluginMain(None)
        if not self._e:
            raise OSError("the noise engine did not start")
        self._call(10, float(config.NEED_RATE))
        self._raw = np.zeros(self._e.contents.delay, np.float32)   # the microphone, held back by the engine's delay
        self._clean = np.zeros(0, np.float32)
        self._in = np.zeros(0, np.float32)
        self._cuts = _LowCut(), _LowCut()

    def _call(self, code, value=0.0):
        self._e.contents.dispatcher(self._e, code, 0, 0, None, value)

    def feed(self, sound):
        if not self._e:
            return []
        sound = np.asarray(sound, np.float32).reshape(-1)
        self._raw = np.concatenate([self._raw, sound])
        self._in = np.concatenate([self._in, sound])
        done = []
        while len(self._in) >= BLOCK:
            block, self._in = self._in[:BLOCK].copy(), self._in[BLOCK:]
            out, spare = np.empty(BLOCK, np.float32), np.empty(BLOCK, np.float32)
            p = block.ctypes.data_as(_Floats)
            self._e.contents.process_replacing(self._e, (_Floats * 2)(p, p),
                                               (_Floats * 2)(out.ctypes.data_as(_Floats), spare.ctypes.data_as(_Floats)), BLOCK)
            done.append(out)
        self._clean = np.concatenate([self._clean, *done])
        columns = []
        while len(self._clean) >= STEP:
            raw, clean = self._raw[:STEP], self._clean[:STEP]
            columns.append((_loudness(self._cuts[0](raw)), _loudness(self._cuts[1](clean)), float(np.abs(raw).max())))
            self._raw, self._clean = self._raw[STEP:], self._clean[STEP:]
        return columns

    def close(self):
        if self._e:
            self._call(1)
            self._e = None


def left_of(sounds, up, dll=None):
    """These sounds again from the start, had the microphone been `up` dB louder: the loudness of every column after cleaning."""
    live = Live(dll)
    try:
        return [after for _, after, _ in live.feed(np.clip(np.concatenate(sounds) * 10 ** (up / 20), -1, 1))]
    finally:
        live.close()


class Feed(threading.Thread):
    """Runs Live on its own thread, so the sound library's callback only hands the sound over (put) and never waits.
    Nothing is kept but the columns, and those only until they are taken. heard(sound, columns) is told of each, on this thread."""

    def __init__(self, heard):
        super().__init__(daemon=True)
        self._heard = heard
        self._in = queue.Queue(100)
        self._cols = []
        self._lock = threading.Lock()
        self.last = time.monotonic()   # when sound came in: a microphone that died just goes silent
        self.failed = False
        self.start()

    def put(self, sound):
        self.last = time.monotonic()
        try:
            self._in.put_nowait(sound)
        except queue.Full:   # the computer is too slow for the picture: skip some
            pass

    def take(self):
        with self._lock:
            cols, self._cols = self._cols, []
        return cols

    def run(self):
        live = None
        try:
            live = Live()
            while (sound := self._in.get()) is not None:
                new = live.feed(sound)
                self._heard(sound, new)
                with self._lock:
                    self._cols = (self._cols + [[before, after] for before, after, _ in new])[-500:]   # 10 seconds, if nobody takes them
        except Exception:  # noqa: BLE001   # no engine, no picture: never a guess
            self.failed = True
        finally:
            if live is not None:
                live.close()

    def stop(self):
        """Call after the stream is closed."""
        while self.is_alive():
            try:
                self._in.put(None, timeout=0.2)
                break
            except queue.Full:
                pass
        self.join(2)


class _LowCut:
    """Takes out what lies below 40 Hz (all of it from 160 Hz up stays). A microphone picks up the shaking of the desk and the
    building there: nobody hears it, but the picture would show it as sound in a silent room."""
    TAPS = 2113
    DELAY = TAPS // 2
    _n = np.arange(TAPS) - DELAY
    _f = np.sinc(_n * 200 / config.NEED_RATE) * np.blackman(TAPS)
    _f = (_n == 0) - _f / _f.sum()
    _H = np.fft.rfft(_f, TAPS - 1 + STEP)

    def __init__(self):
        self._x = np.zeros(self.TAPS - 1 + STEP, np.float32)

    def __call__(self, x):
        self._x = np.concatenate([self._x[STEP:], x])
        return np.fft.irfft(np.fft.rfft(self._x) * self._H, len(self._x))[-STEP:]


def _loudness(x):
    return round(float(min(1.0, np.sqrt(np.mean(x * x)))), 5)
