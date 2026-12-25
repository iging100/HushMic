"""Tests for src\\live.py with the real engine. They need the built engine file (build.ps1, or cargo build --release in
engine\\); without it they are skipped.   Run:  python -m unittest discover tests"""
import glob
import os
import sys
import unittest
import unittest.mock

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "src"))
FOUND = [p for d in ("engine/target_b/release", "engine/target/release", "third_party")
         for n in ("yetinoise_engine.dll", "libyetinoise_engine.so") for p in glob.glob(os.path.join(ROOT, d, n))]


@unittest.skipUnless(FOUND, "the engine is not built")
class LivePicture(unittest.TestCase):
    def setUp(self):
        import live
        self.live = live.Live(FOUND[0])
        self.addCleanup(self.live.close)

    def test_noise_is_seen_before_and_gone_after(self):
        import numpy as np
        noise = np.random.default_rng(1).normal(0, 0.02, 48000 * 2).astype(np.float32)
        columns = []
        for i in range(0, len(noise), 1024):   # the size the sound library gives
            columns += self.live.feed(noise[i:i + 1024])
        self.assertAlmostEqual(len(columns), 100, delta=2)
        before, after, _top = zip(*columns[50:])
        self.assertAlmostEqual(sum(before) / len(before), 0.02, delta=0.002)
        self.assertLess(max(after), 0.002)

    def test_before_and_after_show_the_same_moment(self):
        import numpy as np
        x = np.zeros(48000, np.float32)
        x[24000:] = np.random.default_rng(2).normal(0, 0.02, 24000)
        first = next(i for i, c in enumerate(self.live.feed(x)) if c[0] > 0.01)
        self.assertAlmostEqual(first * 960, 24000 + self.live._e.contents.delay + 1056, delta=960)

    def test_shaking_nobody_hears_is_not_a_voice(self):
        import numpy as np
        t = np.arange(48000 * 3) / 48000
        x = sum(0.02 * np.sin(2 * np.pi * hz * t) for hz in (8, 13, 21, 34)) + np.random.default_rng(3).normal(0, 0.0003, len(t))
        columns = self.live.feed(x)[50:]
        self.assertLess(max(max(c[:2]) for c in columns), 0.001)

    def test_a_voice_is_as_loud_as_it_was(self):
        import live
        import numpy as np
        t = np.arange(9600) / 48000
        for hz in (170, 440, 3000):
            cut, x = live._LowCut(), 0.1 * np.sin(2 * np.pi * hz * t)
            last = [live._loudness(cut(x[i:i + 960])) for i in range(0, 9600, 960)][-1]
            self.assertAlmostEqual(last, 0.0707, delta=0.004)

    def test_the_tip_of_every_column_is_the_microphones_own(self):
        import numpy as np
        x = np.full(48000, 0.01, np.float32)
        x[24000] = -0.9
        columns = self.live.feed(x)
        tips = [i for i, c in enumerate(columns) if c[2] > 0.5]
        self.assertEqual([round(columns[i][2], 3) for i in tips], [0.9])
        self.assertAlmostEqual(tips[0] * 960, 24000 + self.live._e.contents.delay, delta=960)

    def test_the_same_sound_louder(self):
        import live
        import numpy as np
        t, sound = np.arange(48000) / 48000, np.random.default_rng(4).normal(0, 0.002, 48000)
        noise = [sound[i:i + 960].astype(np.float32) for i in range(0, 48000, 960)]
        self.assertEqual(live.left_of(noise, 0, FOUND[0]), [c[1] for c in self.live.feed(np.concatenate(noise))])
        self.assertLess(max(live.left_of(noise, 20, FOUND[0])[30:]), 0.004)   # noise is taken out at any loudness
        tone = [(0.01 * np.sin(2 * np.pi * 300 * t)).astype(np.float32)]
        with unittest.mock.patch.object(live.Live, "feed", lambda _, x: [(0, float(np.abs(x).max()), 0)]):
            self.assertAlmostEqual(live.left_of(tone, 20, FOUND[0])[0], 0.1, places=3)
            self.assertEqual(live.left_of(tone, 60, FOUND[0]), [1.0])

    def test_closed_gives_nothing(self):
        self.live.close()
        self.live.close()
        self.assertEqual(self.live.feed([0.0] * 4800), [])


if __name__ == "__main__":
    unittest.main()
