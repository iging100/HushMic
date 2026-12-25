"""Tests for src\\adjust.py, the decisions of the automatic adjustment. No sound: the rooms are made-up columns like those of
live.py.   Run:  python -m unittest discover tests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from adjust import AIM, Adjust  # noqa: E402

SYLLABLE = [2] * 7 + [-10] * 3   # how the loudness of speech moves, 0.2 s of it; on average about the loudness it was asked for


def amount(db):
    return 0.0 if db is None else min(1.0, 10 ** (db / 20))


class Room:
    """A person at a microphone. voice, noise (the room) and rest (what the filter leaves of the room, None = nothing) are in dB at the
    volume it starts with (`level`), and turning the volume moves them all. crest: how far the tips of the voice stand out."""

    def __init__(self, voice=AIM, noise=-70, rest=None, crest=10, level=0.0, low=-20.0, high=20.0, gate=-200, stuck=False):
        self.voice, self.noise, self.rest, self.crest, self.gate, self.stuck = voice, noise, rest, crest, gate, stuck
        self.home = self.mic = level
        self.turns, self.n = [], 0
        self.a = Adjust(level, low, high, self.turn, self.again)

    def turn(self, db):
        self.turns.append(db)
        if not self.stuck:
            self.mic = db
        return self.mic

    def again(self, up):
        return [amount(self.left(up))] * 180

    def left(self, up):
        return None if self.rest is None else self.rest + up

    def hear(self, seconds, talking=False, **other):
        """The next seconds. other: this much of the sound is different."""
        kept = {k: getattr(self, k) for k in other}
        self.__dict__.update(other)
        for _ in range(round(seconds / 0.02)):
            up, self.n = self.mic - self.home, self.n + 1
            before, after, top = self.noise + up, self.left(up), self.noise + up + 10
            if talking:
                v = self.voice + SYLLABLE[self.n % 10] + up
                before, top = max(before, v), max(top, v + self.crest)
                if v > self.gate:   # below it the filter takes the voice for noise
                    after = max(-100 if after is None else after, v)
            self.a.hear(amount(before), amount(after), amount(top))
        self.__dict__.update(kept)
        return self.a

    def run(self, talk=6.0, **other):
        self.hear(3.7)
        return self.hear(talk, True, **other)

    def loudness(self):
        """How loud the voice is now."""
        return self.voice + self.mic - self.home


class Steps(unittest.TestCase):
    def test_first_silence_then_speech_then_the_result(self):
        room = Room()
        self.assertEqual((room.a.step, room.a.part), ("quiet", 0))
        self.assertAlmostEqual(room.hear(2.1).part, .5)   # the first moment, with the click on the button in it, does not count
        room.hear(1.4)
        self.assertEqual(room.a.step, "quiet")
        room.hear(.2)
        self.assertEqual((room.a.step, room.a.hint), ("talk", ""))
        room.hear(2.4, True)
        self.assertAlmostEqual(room.a.part, .5, delta=.05)
        room.hear(2.2, True)
        self.assertEqual(room.a.step, "talk")
        room.hear(.5, True)
        self.assertEqual((room.a.step, room.a.part), ("done", 1))

    def test_nothing_is_heard_after_the_end(self):
        room = Room()
        room.run()
        room.hear(20, True, voice=-3)
        self.assertEqual((room.a.step, room.turns), ("done", []))

    def test_short_pauses_between_words_count(self):
        room = Room()
        room.hear(3.7)
        for _ in range(5):
            room.hear(.8, True)
            room.hear(.24)
        self.assertEqual(room.a.step, "done")

    def test_long_pauses_do_not(self):
        room = Room()
        room.hear(3.7)
        for _ in range(4):
            room.hear(.6, True)
            room.hear(1)
        self.assertEqual(room.a.step, "talk")
        self.assertLess(room.a.part, .85)

    def test_the_end_of_the_sentence_is_enough(self):
        room = Room()
        room.run(3.4)
        self.assertEqual(room.hear(1).step, "talk")
        self.assertEqual(room.hear(.7).step, "done")

    def test_a_person_of_few_words_does_not_wait_for_ever(self):
        room = Room()
        room.hear(3.7)
        for _ in range(4):
            room.hear(.5, True)
            room.hear(3.4)
        self.assertEqual(room.hear(1).step, "done")

    def test_one_sentence_is_enough_and_nobody_waits_long(self):
        for talk in (1.1, 2):
            room = Room()
            room.run(talk)
            self.assertEqual(room.hear(2.9).step, "talk")   # it may be only a pause
            self.assertEqual(room.hear(.2).step, "done")

    def test_one_word_is_not(self):
        room = Room()
        room.run(.8)
        self.assertEqual(room.hear(2.9).hint, "")
        self.assertEqual(room.hear(.2).hint, "wait")   # and time to say something more
        self.assertEqual(room.hear(4.8).step, "talk")
        room.hear(.2)
        self.assertEqual((room.a.step, room.a.why), ("stop", "silent"))

    def test_one_word_and_the_rest_late(self):
        room = Room()
        room.run(.5)
        self.assertEqual(room.hear(7).step, "talk")
        self.assertEqual(room.hear(5, True).step, "done")


class Volume(unittest.TestCase):
    def test_a_good_volume_is_left_alone(self):
        for voice in (AIM - 2.5, AIM, AIM + 2):
            room = Room(voice)
            room.run()
            self.assertEqual((room.a.step, room.turns, room.a.level, room.a.filter, room.a.tip, room.a.voices), ("done", [], 0, 50, "", ""))

    def test_a_weak_voice_is_raised_and_a_strong_one_lowered(self):
        for voice in (-37, -30, -14, -12):
            room = Room(voice, crest=8)
            room.run()
            self.assertEqual((room.a.step, len(room.turns), room.a.level), ("done", 1, room.mic))
            self.assertAlmostEqual(room.loudness(), AIM, delta=1.5)

    def test_raising_stops_before_the_sound_tears(self):
        room = Room(-35, crest=24)   # tips at -9
        room.run()
        self.assertAlmostEqual(room.mic, 3, delta=.5)

    def test_a_good_volume_with_tips_that_nearly_tear_is_lowered(self):
        room = Room(AIM, crest=20)   # tips at -1
        room.run()
        self.assertAlmostEqual(room.mic, -5, delta=.5)

    def test_a_torn_voice_is_lowered_while_the_person_speaks(self):
        room = Room(-9)
        room.run(1)
        self.assertEqual((room.a.step, room.a.hint, room.turns), ("talk", "loud", [-12]))
        self.assertGreaterEqual(room.a.part, .4)   # not all over again
        room.hear(3.6, True)
        self.assertEqual(room.a.step, "done")
        self.assertAlmostEqual(room.loudness(), AIM, delta=3)

    def test_the_sound_of_the_old_volume_does_not_count(self):
        room = Room(-9)
        room.run(.3)
        self.assertEqual(len(room.turns), 1)
        for _ in range(15):   # still on its way through the filter
            room.a.hear(.9, .9, 1.0)
        self.assertEqual(len(room.turns), 1)

    def test_too_loud_at_any_volume(self):
        room = Room(12, low=-40.0)
        room.run(10)
        self.assertEqual((room.a.step, room.a.why, room.mic), ("stop", "loud", 0))
        self.assertLessEqual(len(room.turns), 3)
        room = Room(6, low=-5.0)   # it cannot be turned down far enough
        room.run(10)
        self.assertEqual((room.a.why, room.mic), ("loud", 0))

    def test_too_loud_and_the_volume_does_not_go_down(self):
        for how in (dict(stuck=True), dict(low=0.0, high=0.0), dict(low=-2.0)):
            with self.subTest(how):
                room = Room(-14, crest=8, **how)
                room.run()
                self.assertEqual((room.a.step, room.a.why, room.mic, room.a.level), ("stop", "loud", 0, 0))

    def test_too_far_away(self):
        room = Room(-50, high=10.0)
        room.run()
        self.assertEqual((room.a.step, room.a.why, room.mic, room.a.level), ("stop", "far", 0, 0))
        room.a.force()
        self.assertEqual((room.a.step, room.a.tip, room.mic), ("done", "far", 10))
        room.a.force()   # only once
        self.assertEqual((room.a.step, room.mic), ("done", 10))

    def test_a_little_too_far_away(self):
        room = Room(-39, high=10.0)
        room.run()
        self.assertEqual((room.a.step, room.a.tip, room.mic), ("done", "far", 10))

    def test_a_volume_that_does_not_move(self):
        room = Room(-35, stuck=True)
        room.run()
        self.assertEqual((room.a.step, room.a.tip, room.a.level), ("done", "far", 0))


class Hearing(unittest.TestCase):
    def test_nobody_speaks(self):
        room = Room()
        room.hear(3.7)
        self.assertEqual(room.hear(2.5).hint, "")
        self.assertEqual(room.hear(1).hint, "wait")
        self.assertEqual(room.hear(4).step, "talk")
        room.hear(1)
        self.assertEqual((room.a.step, room.a.why, room.turns), ("stop", "silent", []))

    def test_a_late_start(self):
        room = Room()
        room.hear(3.7)
        self.assertEqual(room.hear(4).hint, "wait")
        self.assertEqual(room.hear(.1, True).hint, "wait")   # a click is not speech
        self.assertEqual(room.hear(.3, True).hint, "")
        self.assertEqual((room.hear(5, True).step, room.turns), ("done", []))

    def test_a_volume_that_is_all_the_way_down(self):
        room = Room(-120, noise=-170, level=-96.0, low=-96.0, high=0.0)
        room.run(9)
        self.assertEqual((room.a.step, room.a.tip), ("done", ""))   # nothing is known about the noise there
        self.assertAlmostEqual(room.loudness(), AIM, delta=3)

    def test_it_goes_back_down_when_even_that_does_not_help(self):
        room = Room(-120, noise=-170, level=-96.0, low=-96.0, high=0.0)
        room.hear(3.7)
        room.hear(4)
        self.assertEqual(room.mic, -6)
        room.hear(5)
        self.assertEqual((room.a.step, room.a.why, room.mic), ("stop", "silent", -96))

    def test_a_voice_so_weak_that_the_filter_takes_it_for_noise(self):
        room = Room(-52, noise=-75, gate=-49)
        room.run(8)
        self.assertEqual((room.a.step, room.a.hint), ("done", ""))
        self.assertGreater(room.loudness(), AIM - 9.5)

    def test_somebody_types_instead_of_talking(self):
        room = Room()
        room.hear(3.7)
        room.hear(9, noise=-12)   # torn, once the volume is up
        self.assertEqual((room.a.why, room.mic, room.turns), ("silent", 0, [14, 0]))


class Voices(unittest.TestCase):
    def test_speech_in_the_quiet_seconds(self):
        room = Room()
        room.hear(3.7, True)
        self.assertEqual((room.a.step, room.a.why), ("stop", "talked"))

    def test_a_cough_in_the_quiet_seconds_does_not_matter(self):
        room = Room()
        room.hear(2)
        room.hear(.2, True, voice=-10)
        room.hear(1.5)
        self.assertEqual((room.hear(6, True).step, room.a.filter), ("done", 50))

    def test_voices_as_loud_as_the_person(self):
        for talking in (True, False):
            room = Room(-36, rest=-40)
            room.hear(3.7)
            room.hear(17, talking)
            self.assertEqual((room.a.step, room.a.why, room.mic), ("stop", "talked", 0))

    def test_a_weak_voice_beside_a_television_is_first_of_all_far_away(self):
        room = Room(-50, rest=-56, high=5.0)
        room.run()
        self.assertEqual((room.a.step, room.a.why), ("stop", "far"))
        room.a.force()
        self.assertEqual((room.a.step, room.a.tip, room.mic), ("done", "far", 5))

    def speak_with_soft_ends(self, rest):
        """The ends of the sentences are weaker than the rest of the speech, for longer than the slider stays open: about -36."""
        room = Room(rest=rest)
        room.hear(3.7)
        for _ in range(8):
            room.hear(.6, True)
            room.hear(.5, True, voice=-38)
        self.assertEqual(room.a.step, "done")
        return room.a, -65 + 35 * (room.a.filter / 50 - 1)   # what the slider silences (engine/src/tune.rs)

    def test_voices_far_behind_are_blocked(self):
        a, line = self.speak_with_soft_ends(-50)
        self.assertEqual(a.voices, "blocked")
        self.assertTrue(-46 < line < -44, line)   # above everything they say

    def test_blocking_them_takes_nothing_from_the_person(self):
        a, line = self.speak_with_soft_ends(-42)
        self.assertEqual(a.voices, "blocked")
        self.assertTrue(-40 < line < -38, line)

    def test_it_stays_well_below_a_clear_voice(self):
        """Speech without one soft moment is no promise for the next hour."""
        room = Room(rest=-39)
        room.run()
        self.assertEqual((room.a.voices, room.a.filter), ("blocked", 90))
        room = Room(rest=-38)
        room.run()
        self.assertEqual((room.a.voices, room.a.filter), ("loud", 50))

    def test_voices_too_loud_to_block(self):
        a, _ = self.speak_with_soft_ends(-39)
        self.assertEqual((a.voices, a.filter), ("loud", 50))

    def test_voices_that_only_the_new_volume_lets_through(self):
        room = Room(-35)
        room.again = room.a._room = lambda up: [amount(-62 + up)] * 180
        room.run()
        self.assertEqual((room.a.step, room.a.voices), ("done", "blocked"))
        self.assertGreater(room.a.filter, 50)

    def test_noise_that_is_nearly_as_loud_as_the_person(self):
        room = Room(noise=AIM - 9)
        room.run()
        self.assertEqual((room.a.step, room.a.tip, room.a.filter), ("done", "noisy", 50))


class Back(unittest.TestCase):
    def test_leaving_in_the_middle(self):
        room = Room(-9)
        room.run(1)
        self.assertEqual(room.mic, -12)
        room.a.back()
        self.assertEqual((room.mic, room.a.level), (0, 0))

    def test_back_after_the_result(self):
        room = Room(-35, level=1.25)
        room.run()
        self.assertGreater(room.mic, 5)
        room.a.back()
        self.assertEqual(room.mic, 1.25)

    def test_stopped_from_outside(self):
        room = Room(-9)
        room.run(1)
        room.a.stop("lost")
        self.assertEqual((room.a.step, room.a.why, room.a.hint, room.a.busy, room.mic), ("stop", "lost", "", False, 0))
        self.assertEqual((room.hear(9, True).step, room.mic), ("stop", 0))

    def test_nothing_to_put_back(self):
        room = Room()
        room.run()
        room.a.back()
        self.assertEqual(room.turns, [])


if __name__ == "__main__":
    unittest.main()
